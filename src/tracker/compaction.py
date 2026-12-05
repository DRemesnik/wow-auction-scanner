"""Tiered exponential time-series compaction for auction house snapshots.

Retention tiers (relative to latest snapshot):
- 0..3 days (<= 72h):   keep every hourly snapshot (full resolution)
- 3..5 days (72..120h): collapse to median per 4-hour bucket
- 5..7 days (120..168h): collapse to median per 6-hour bucket
- 7..90 days (> 168h):  collapse to median per 1-day bucket
- > 90 days:            prune expired snapshots
"""

from __future__ import annotations

import sqlite3
import statistics
from datetime import datetime, timedelta, timezone


def _parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _bucket_for_age(dt: datetime, age_hours: float) -> tuple[str, str] | None:
    """Return (bucket_key, scan_type) or None if snapshot should be kept raw."""
    if age_hours <= 72.0:
        return None
    day_str = dt.strftime("%Y-%m-%d")
    if age_hours <= 120.0:
        b = (dt.hour // 4) * 4
        return (f"4h:{day_str}T{b:02d}", "tiered_4h")
    if age_hours <= 168.0:
        b = (dt.hour // 6) * 6
        return (f"6h:{day_str}T{b:02d}", "tiered_6h")
    return (f"1d:{day_str}", "tiered_1d")


def compact_snapshots_tiered(conn: sqlite3.Connection, *, max_days: int = 90) -> dict[str, int]:
    """Compact older snapshots into 4h / 6h / 1d medians and VACUUM if reduced."""
    conn.row_factory = sqlite3.Row
    snaps = conn.execute(
        "SELECT snapshot_id, captured_at, source, scan_type, window_tag, ruleset_id, house_id, meta_json "
        "FROM snapshots ORDER BY captured_at ASC, snapshot_id ASC"
    ).fetchall()
    if len(snaps) < 2:
        return {"before_snapshots": len(snaps), "after_snapshots": len(snaps), "buckets_merged": 0, "pruned_old": 0}

    latest_dt = _parse_iso(str(snaps[-1]["captured_at"]))
    cutoff_dt = latest_dt - timedelta(days=max_days)

    expired_ids: list[int] = []
    # Group by (house_id, bucket_key) -> list of snapshot rows
    buckets: dict[tuple[int | None, str, str], list[sqlite3.Row]] = {}
    for row in snaps:
        dt = _parse_iso(str(row["captured_at"]))
        if dt < cutoff_dt:
            expired_ids.append(int(row["snapshot_id"]))
            continue
        age_h = (latest_dt - dt).total_seconds() / 3600.0
        binfo = _bucket_for_age(dt, age_h)
        if binfo is None:
            continue
        bkey, stype = binfo
        hid = int(row["house_id"]) if row["house_id"] is not None else None
        buckets.setdefault((hid, bkey, stype), []).append(row)

    merged_buckets = 0
    removed_snaps = 0

    with conn:
        if expired_ids:
            q_marks = ",".join("?" for _ in expired_ids)
            conn.execute(f"DELETE FROM auction_observations WHERE snapshot_id IN ({q_marks})", expired_ids)
            conn.execute(f"DELETE FROM snapshots WHERE snapshot_id IN ({q_marks})", expired_ids)
            removed_snaps += len(expired_ids)

        for (hid, bkey, stype), group in buckets.items():
            # Already compacted to a single snapshot of the target tier? Skip!
            if len(group) == 1 and bkey in str(group[0]["meta_json"] or ""):
                continue
            if len(group) < 2:
                continue

            snap_ids = [int(r["snapshot_id"]) for r in group]
            mid_row = group[len(group) // 2]
            q_marks = ",".join("?" for _ in snap_ids)
            obs_rows = conn.execute(
                f"SELECT item_id, min_unit_price_copper, median_unit_price_copper, "
                f"p25_unit_price_copper, total_available, sample_size "
                f"FROM auction_observations WHERE snapshot_id IN ({q_marks})",
                snap_ids,
            ).fetchall()

            by_item: dict[int, list[tuple[int, int, int, int, int]]] = {}
            for o in obs_rows:
                by_item.setdefault(int(o["item_id"]), []).append(
                    (
                        int(o["min_unit_price_copper"]),
                        int(o["median_unit_price_copper"]),
                        int(o["p25_unit_price_copper"]),
                        int(o["total_available"]),
                        int(o["sample_size"]),
                    )
                )

            # Insert compacted median snapshot (preserve CHECK-constrained scan_type & window_tag)
            cur = conn.execute(
                "INSERT INTO snapshots (captured_at, source, scan_type, window_tag, ruleset_id, house_id, meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(mid_row["captured_at"]),
                    str(mid_row["source"]),
                    str(mid_row["scan_type"]),
                    str(mid_row["window_tag"]),
                    str(mid_row["ruleset_id"]),
                    hid,
                    f'{{"tier": "{stype}", "bucket": "{bkey}", "compacted_from": {len(snap_ids)}}}',
                ),
            )
            new_snap_id = int(cur.lastrowid)

            agg_rows = []
            for iid, vals in by_item.items():
                agg_rows.append(
                    (
                        new_snap_id,
                        iid,
                        int(round(statistics.median(v[0] for v in vals))),
                        int(round(statistics.median(v[1] for v in vals))),
                        int(round(statistics.median(v[2] for v in vals))),
                        int(round(statistics.median(v[3] for v in vals))),
                        int(round(statistics.median(v[4] for v in vals))),
                    )
                )

            conn.executemany(
                "INSERT INTO auction_observations "
                "(snapshot_id, item_id, min_unit_price_copper, median_unit_price_copper, "
                "p25_unit_price_copper, total_available, sample_size) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                agg_rows,
            )

            # Delete replaced raw snapshots
            conn.execute(f"DELETE FROM auction_observations WHERE snapshot_id IN ({q_marks})", snap_ids)
            conn.execute(f"DELETE FROM snapshots WHERE snapshot_id IN ({q_marks})", snap_ids)
            merged_buckets += 1
            removed_snaps += len(snap_ids) - 1

    if removed_snaps > 0:
        conn.execute("VACUUM")

    after_cnt = int(conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0])
    return {
        "before_snapshots": len(snaps),
        "after_snapshots": after_cnt,
        "buckets_merged": merged_buckets,
        "pruned_old": len(expired_ids),
    }
