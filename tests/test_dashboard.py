"""Unit tests for current-snapshot craft cost calculation and HTML dashboard generation."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from tracker.config import NormalizedLot
from tracker.dashboard import build_dashboard_data, generate_dashboard_file
from tracker.db import connect_db, init_db, save_snapshot


def test_dashboard_current_craft_cost_and_profit(tmp_path: Path) -> None:
    conn = connect_db(":memory:")
    init_db(conn, with_seed=True)

    now = datetime(2026, 11, 24, 10, 30, tzinfo=timezone.utc)
    # Mooncloth (14342) = 2x Felcloth (14256)
    # Felcloth = 10_000c -> craft cost = 20_000c
    # Mooncloth AH min = 50_000c -> after 5% fee = 47_500c -> profit = 27_500c
    # 8 lots x 3 qty = 24 total_available, sample_size=8 -> high-conviction КРАФТИТЬ
    save_snapshot(
        conn,
        [
            NormalizedLot(14256, 10_000, 10),
            NormalizedLot(14342, 50_000, 3),
            NormalizedLot(14342, 51_000, 3),
            NormalizedLot(14342, 52_000, 3),
            NormalizedLot(14342, 52_500, 3),
            NormalizedLot(14342, 53_000, 3),
            NormalizedLot(14342, 53_500, 3),
            NormalizedLot(14342, 54_000, 3),
            NormalizedLot(14342, 55_000, 3),
            # Low-liquidity high-price item (1 lot at 300g) -> must be НЕЛИКВИД
            NormalizedLot(14048, 2_000, 10),
            NormalizedLot(14341, 4_000, 10),
            NormalizedLot(249409, 500, 10),
            NormalizedLot(249430, 500, 10),
            NormalizedLot(249431, 500, 20),
            NormalizedLot(14155, 3_000_000, 1),
        ],
        source="blizzard_api",
        scan_type="full",
        window_tag="morning",
        house_id=113,
        captured_at=now,
    )

    data = build_dashboard_data(conn, house_id=113, now=now)
    mooncloth = next(i for i in data["items"] if i.item_id == 14342)
    assert mooncloth.current_min_copper == 50_000
    assert mooncloth.craft_cost_copper == 20_000
    assert mooncloth.craft_profit_copper == 27_500
    assert mooncloth.roi_pct == 137.5
    assert mooncloth.trade_signal == "КРАФТИТЬ"
    assert mooncloth.signal_score >= 65
    assert mooncloth.liquidity_label in ("Средняя", "Высокая")

    bag = next(i for i in data["items"] if i.item_id == 14155)
    assert bag.trade_signal == "НЕЛИКВИД"
    assert bag.signal_score <= 30

    out_html = generate_dashboard_file(conn, tmp_path / "dashboard.html", house_id=113)
    text = out_html.read_text(encoding="utf-8")
    assert "Луноткань" in text
    assert "Динамика цен" in text
    assert "Торговые сигналы" in text
    assert 'id="liveScanSection"' in text
    assert 'data-view="live_scan"' in text
    assert "Игровой скан (LIVE)" in text
    assert 'id="chartTrendBox"' in text
    assert "По дням" in text


def test_price_trend_classification() -> None:
    from tracker.dashboard import _compute_price_trend

    rising = [
        ["2026-11-24 10:00", 600_000, 610_000, 620_000, 40],
        ["2026-11-25 10:00", 615_000, 620_000, 630_000, 42],
        ["2026-11-26 10:00", 625_000, 630_000, 640_000, 38],
        ["2026-11-29 14:00", 700_000, 705_000, 710_000, 45],
        ["2026-11-30 10:00", 710_000, 715_000, 720_000, 49],
    ]
    pct_up, dir_up = _compute_price_trend(rising)
    assert dir_up == "РАСТЁТ" and pct_up is not None and pct_up > 10.0

    flat = [
        ["2026-11-24 10:00", 700_000, 705_000, 710_000, 40],
        ["2026-11-25 10:00", 698_000, 702_000, 708_000, 42],
        ["2026-11-29 14:00", 702_000, 705_000, 710_000, 45],
        ["2026-11-30 10:00", 701_000, 704_000, 709_000, 44],
    ]
    pct_fl, dir_fl = _compute_price_trend(flat)
    assert dir_fl == "ФЛЭТ" and pct_fl is not None and abs(pct_fl) < 2.5

    falling = [
        ["2026-11-24 10:00", 800_000, 810_000, 820_000, 40],
        ["2026-11-25 10:00", 790_000, 800_000, 810_000, 42],
        ["2026-11-29 14:00", 680_000, 690_000, 700_000, 65],
        ["2026-11-30 10:00", 670_000, 680_000, 690_000, 70],
    ]
    pct_dn, dir_dn = _compute_price_trend(falling)
    assert dir_dn == "ПАДАЕТ" and pct_dn is not None and pct_dn < -10.0


def test_signal_guardrails_reject_stale_gear_flip_and_missing_reagents() -> None:
    from tracker.dashboard import _evaluate_trade_decision

    # 1-unit-per-lot BoE gear with fake P25 gap must NOT be flagged СКУПКА
    sig, _, _ = _evaluate_trade_decision(
        current_min=1_100,
        p25=8_100,
        median=9_001,
        craft_cost=None,
        craft_profit=None,
        roi_pct=None,
        avail=21,
        sample_size=21,
    )
    assert sig != "СКУПКА"

    # Craftable item with < 2 batches of reagents on AH must downgrade to ОСТОРОЖНО
    sig_reag, sc_reag, reason_reag = _evaluate_trade_decision(
        current_min=100_000,
        p25=100_000,
        median=105_000,
        craft_cost=40_000,
        craft_profit=55_000,
        roi_pct=137.5,
        avail=30,
        sample_size=12,
        reagent_batches=1,
    )
    assert sig_reag == "ОСТОРОЖНО"
    assert sc_reag <= 52
    assert "мало реагентов" in reason_reag
