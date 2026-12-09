// Goblin Broker: Forever — Crowdsourced Live Telemetry Worker (v3.0 Hardened)
// 100% read-only anonymized market metrics (0% Blizzard ToS risk, zero PII)

const MAX_BODY_BYTES = 393216; // 384 KB
const MAX_ITEMS = 500;
const MAX_SALES = 500;
const MAX_TOOLTIPS = 2000;
const INGEST_CLIENT_TOKEN = "gb-forever-eu-v3";

const FORBIDDEN_KEYS = [
  "presets", "keybinds", "character", "account",
  "gold", "money", "bait", "watchlist", "sessionLog"
];

const FIELD_BOUNDS = {
  p1:           [1, 1_000_000_000],
  q1:           [0, 10_000_000],
  p2:           [0, 1_000_000_000],
  wallQty:      [0, 10_000_000],
  wall10Qty:    [0, 10_000_000],
  wall15Qty:    [0, 10_000_000],
  resetCost15:  [0, 10_000_000_000],
  totalDepth:   [0, 100_000_000],
  spreadPct:    [0, 10_000],
  vDrain:       [0, 1_000_000],
  cls:          [0, 100],
  sniperScore:  [0, 100],
  confidence:   [0, 100],
  dipCount:     [0, 100_000],
  dipDepthAvg:  [0, 100],
  dipDurAvg:    [0, 86400],
  reboundRatio: [0, 10],
  scans:        [0, 1_000_000],
  updatedAt:    [1_600_000_000, 2_500_000_000],
  ageSec:       [0, 31_536_000],
  dips:         [0, 100_000],
  winRate:      [0, 100],
  attempts:     [0, 1_000_000],
  avgFloor:     [0, 1_000_000_000]
};

const CORS_READ_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type"
};

function jsonResp(obj, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...CORS_READ_HEADERS,
      ...extraHeaders
    }
  });
}

async function dailyClientHash(todayKey, ip) {
  const data = new TextEncoder().encode(`${todayKey}:gb-v4:${ip || "anon"}`);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest)).slice(0, 6).map(b => b.toString(16).padStart(2, "0")).join("");
}

function sanitizeItem(raw, nowSec) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const clean = {};
  for (const [k, v] of Object.entries(raw)) {
    const bounds = FIELD_BOUNDS[k];
    if (!bounds) continue;
    if (typeof v !== "number" || !Number.isFinite(v)) continue;
    if (v < bounds[0] || v > bounds[1]) continue;
    clean[k] = v;
  }
  // Clamp updatedAt strictly to [nowSec - 86400, nowSec] to prevent future-timestamp poisoning
  if (typeof clean.updatedAt === "number") {
    if (clean.updatedAt > nowSec) clean.updatedAt = nowSec;
    if (clean.updatedAt < nowSec - 86400) clean.updatedAt = nowSec - 86400;
  } else {
    clean.updatedAt = nowSec;
  }
  return Object.keys(clean).length > 1 ? clean : null;
}

function sanitizeTooltip(raw, nowSec) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  if (typeof raw.txt !== "string") return null;
  const cleaned = raw.txt.replace(/[<>]/g, "").replace(/[\u0000-\u001f]/g, " ").trim();
  if (!cleaned || cleaned.length > 1200) return null;
  const parts = cleaned.split("||").slice(0, 14).map(p => p.trim()).filter(p => /^[wgy]:.{1,180}$/.test(p));
  if (!parts.length) return null;
  let ts = typeof raw.ts === "number" && Number.isFinite(raw.ts) ? Math.floor(raw.ts) : nowSec;
  if (ts > nowSec) ts = nowSec;
  if (ts < 1_600_000_000) ts = nowSec;
  return { ts, txt: parts.join("||") };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_READ_HEADERS });
    }

    if (request.method === "GET" && url.pathname === "/") {
      return jsonResp({
        service: "goblin-broker-telemetry",
        version: 2,
        endpoints: { read: "/live_telemetry.json", tooltips: "/tooltips.json", ingest: "/ingest" }
      });
    }

    if (request.method === "GET" && url.pathname === "/tooltips.json") {
      const cached = await env.TELEMETRY_KV.get("forever_tooltips_v1");
      if (!cached) {
        return jsonResp({ version: 1, updated_ts: Math.floor(Date.now() / 1000), count: 0, tooltips: {} }, 200, { "Cache-Control": "public, max-age=60" });
      }
      return new Response(cached, {
        status: 200,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "public, max-age=60",
          ...CORS_READ_HEADERS
        }
      });
    }

    if (request.method === "GET" && url.pathname === "/live_telemetry.json") {
      const cached = await env.TELEMETRY_KV.get("live_telemetry_v2");
      if (!cached) {
        return jsonResp({
          version: 2,
          source: "ForeverSniper",
          updated_at: new Date().toISOString(),
          updated_ts: Math.floor(Date.now() / 1000),
          items_count: 0,
          sales_count: 0,
          freshness: { fresh_15m: 0, stale_1h: 0, newest_sec: -1, oldest_sec: -1 },
          items: {},
          salesByName: {}
        }, 200, { "Cache-Control": "public, max-age=15" });
      }
      return new Response(cached, {
        status: 200,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "public, max-age=15",
          ...CORS_READ_HEADERS
        }
      });
    }

    if (request.method === "POST" && url.pathname === "/ingest") {
      const expectedToken = env.INGEST_TOKEN || INGEST_CLIENT_TOKEN;
      if (request.headers.get("x-gb-token") !== expectedToken) {
        return jsonResp({ error: "Unauthorized" }, 401);
      }

      const len = Number(request.headers.get("content-length") || "0");
      if (len > MAX_BODY_BYTES) {
        return jsonResp({ error: "Payload too large" }, 413);
      }

      const rawText = await request.text();
      if (new TextEncoder().encode(rawText).length > MAX_BODY_BYTES) {
        return jsonResp({ error: "Payload too large" }, 413);
      }

      // Server-side Privacy Audit
      const lower = rawText.toLowerCase();
      for (const bad of FORBIDDEN_KEYS) {
        if (lower.includes(`"${bad.toLowerCase()}"`)) {
          return jsonResp({ error: `Privacy audit rejected key: ${bad}` }, 400);
        }
      }

      let incoming;
      try {
        incoming = JSON.parse(rawText);
      } catch {
        return jsonResp({ error: "Invalid JSON" }, 400);
      }

      if (!incoming || incoming.source !== "ForeverSniper" || !incoming.items || typeof incoming.items !== "object" || Array.isArray(incoming.items)) {
        return jsonResp({ error: "Invalid schema" }, 400);
      }

      let existing = { items: {}, salesByName: {}, dailyWrHistory: [] };
      let prevText;
      try {
        prevText = await env.TELEMETRY_KV.get("live_telemetry_v2");
      } catch {
        return jsonResp({ error: "Storage temporarily unavailable" }, 503);
      }
      if (prevText) {
        try {
          const parsed = JSON.parse(prevText);
          if (parsed && parsed.items && typeof parsed.items === "object") existing.items = parsed.items;
          if (parsed && parsed.salesByName && typeof parsed.salesByName === "object") existing.salesByName = parsed.salesByName;
          if (parsed && Array.isArray(parsed.dailyWrHistory)) existing.dailyWrHistory = parsed.dailyWrHistory;
        } catch {
          return jsonResp({ error: "Corrupted storage state" }, 503);
        }
      }

      const nowSec = Math.floor(Date.now() / 1000);
      let updatedCount = 0;
      const sanitizedBatch = [];
      const PRESERVE_SNIPER_KEYS = ["winRate", "attempts", "dips", "avgFloor", "dipDepthAvg", "dipDurAvg", "reboundRatio"];

      for (const [itemId, rawRec] of Object.entries(incoming.items)) {
        if (!/^\d{1,7}$/.test(itemId)) continue;
        const clean = sanitizeItem(rawRec, nowSec);
        if (!clean) continue;
        sanitizedBatch.push(clean);

        const prev = existing.items[itemId];
        const prevTs = prev && typeof prev.updatedAt === "number" ? Math.min(prev.updatedAt, nowSec) : 0;
        if (!prev || clean.updatedAt >= prevTs) {
          // Selective merge: preserve sniper telemetry if incoming instant-sync payload omits it
          const mergedRec = prev ? { ...prev, ...clean } : clean;
          if (prev) {
            for (const sk of PRESERVE_SNIPER_KEYS) {
              if (clean[sk] === undefined && prev[sk] !== undefined) mergedRec[sk] = prev[sk];
            }
          }
          existing.items[itemId] = mergedRec;
          updatedCount++;
        }
      }

      // Enforce max items cap (evict oldest updatedAt)
      const itemEntries = Object.entries(existing.items);
      if (itemEntries.length > MAX_ITEMS) {
        itemEntries.sort((a, b) => (b[1].updatedAt || 0) - (a[1].updatedAt || 0));
        existing.items = Object.fromEntries(itemEntries.slice(0, MAX_ITEMS));
      }

      const SAFE_NAME_RE = /^[\p{L}\p{N}\s:.\-,'()[\]]{1,80}$/u;
      if (incoming.salesByName && typeof incoming.salesByName === "object" && !Array.isArray(incoming.salesByName)) {
        for (const [name, sr] of Object.entries(incoming.salesByName)) {
          if (typeof name !== "string" || !SAFE_NAME_RE.test(name)) continue;
          if (!sr || typeof sr !== "object") continue;
          if (typeof sr.avgSellNet !== "number" || !Number.isFinite(sr.avgSellNet)) continue;
          if (typeof sr.qty !== "number" || !Number.isFinite(sr.qty)) continue;
          if (sr.avgSellNet > 0 && sr.avgSellNet <= 1_000_000_000 && sr.qty > 0 && sr.qty <= 10_000_000) {
            existing.salesByName[name] = {
              avgSellNet: Math.floor(sr.avgSellNet),
              qty: Math.floor(sr.qty),
              deals: (typeof sr.deals === "number" && Number.isFinite(sr.deals) && sr.deals > 0) ? Math.min(100000, Math.floor(sr.deals)) : 1
            };
          }
        }
        const saleKeys = Object.keys(existing.salesByName);
        if (saleKeys.length > MAX_SALES) {
          existing.salesByName = Object.fromEntries(Object.entries(existing.salesByName).slice(-MAX_SALES));
        }
      }

      let fresh15m = 0, stale1h = 0, newestAge = null, oldestAge = null;
      for (const rec of Object.values(existing.items)) {
        if (typeof rec.updatedAt === "number" && rec.updatedAt > 0) {
          const age = Math.max(0, nowSec - rec.updatedAt);
          rec.ageSec = age;
          if (age < 900) fresh15m++;
          if (age >= 3600) stale1h++;
          if (newestAge === null || age < newestAge) newestAge = age;
          if (oldestAge === null || age > oldestAge) oldestAge = age;
        }
      }

      // Aggregate anonymous daily active scanners & per-client attempt-weighted WR (zero PII)
      const todayKey = new Date(nowSec * 1000).toISOString().slice(0, 10);
      let contrib = { date: todayKey, hashes: [], reports: 0, wrByClient: {} };
      try {
        const cText = await env.TELEMETRY_KV.get("contrib_stats_v1");
        if (cText) {
          const parsedC = JSON.parse(cText);
          if (parsedC && parsedC.date === todayKey && Array.isArray(parsedC.hashes)) {
            contrib = {
              date: todayKey,
              hashes: parsedC.hashes.slice(0, 500),
              reports: Number(parsedC.reports || 0),
              wrByClient: (parsedC.wrByClient && typeof parsedC.wrByClient === "object") ? parsedC.wrByClient : {}
            };
          }
        }
      } catch {}
      const clientHash = await dailyClientHash(todayKey, request.headers.get("cf-connecting-ip"));
      if (!contrib.hashes.includes(clientHash)) contrib.hashes.push(clientHash);
      contrib.reports += 1;

      // Compute attempt-weighted WR strictly from sanitized items; deduplicate per clientHash/day
      let wWrSum = 0, wAttSum = 0, incDips = 0;
      for (const rec of sanitizedBatch) {
        const att = Number(rec.attempts || 0);
        if (typeof rec.winRate === "number" && att > 0) {
          wWrSum += rec.winRate * att;
          wAttSum += att;
          incDips += Number(rec.dips || rec.dipCount || 0);
        }
      }
      if (wAttSum > 0) {
        contrib.wrByClient[clientHash] = {
          wr: Math.round((wWrSum / wAttSum) * 10) / 10,
          att: wAttSum,
          dips: incDips
        };
      }
      await env.TELEMETRY_KV.put("contrib_stats_v1", JSON.stringify(contrib));

      const clientEntries = Object.values(contrib.wrByClient);
      if (clientEntries.length > 0) {
        let totW = 0, totA = 0, totDips = 0;
        for (const ce of clientEntries) {
          const a = Math.max(1, Number(ce.att || 1));
          totW += Number(ce.wr || 0) * a;
          totA += a;
          totDips += Number(ce.dips || 0);
        }
        let dayRec = existing.dailyWrHistory.find(d => d && d.date === todayKey);
        if (!dayRec) {
          dayRec = { date: todayKey, avgWr: 0, dips: 0, attempts: 0, reports: 0 };
          existing.dailyWrHistory.push(dayRec);
        }
        dayRec.avgWr = Math.round((totW / Math.max(1, totA)) * 10) / 10;
        dayRec.dips = totDips;
        dayRec.attempts = totA;
        dayRec.reports = clientEntries.length;
        existing.dailyWrHistory.sort((a, b) => String(a.date).localeCompare(String(b.date)));
        if (existing.dailyWrHistory.length > 14) {
          existing.dailyWrHistory = existing.dailyWrHistory.slice(-14);
        }
      }

      const merged = {
        version: 2,
        source: "ForeverSniper",
        updated_at: new Date(nowSec * 1000).toISOString(),
        updated_ts: nowSec,
        items_count: Object.keys(existing.items).length,
        sales_count: Object.keys(existing.salesByName).length,
        freshness: {
          fresh_15m: fresh15m,
          stale_1h: stale1h,
          newest_sec: newestAge === null ? -1 : newestAge,
          oldest_sec: oldestAge === null ? -1 : oldestAge
        },
        community: {
          date: todayKey,
          active_scanners_today: contrib.hashes.length,
          reports_today: contrib.reports
        },
        dailyWrHistory: existing.dailyWrHistory,
        items: existing.items,
        salesByName: existing.salesByName
      };

      await env.TELEMETRY_KV.put("live_telemetry_v2", JSON.stringify(merged));

      // Merge crowdsourced live WoW: Forever in-game tooltips into separate KV key
      let updatedTooltips = 0;
      if (incoming.tooltips && typeof incoming.tooltips === "object" && !Array.isArray(incoming.tooltips)) {
        const incEntries = Object.entries(incoming.tooltips);
        if (incEntries.length > 0) {
          let tipStore = { version: 1, updated_ts: nowSec, count: 0, tooltips: {} };
          let prevTipText = null;
          try {
            prevTipText = await env.TELEMETRY_KV.get("forever_tooltips_v1");
          } catch {
            prevTipText = null;
          }
          if (prevTipText) {
            try {
              const parsedT = JSON.parse(prevTipText);
              if (parsedT && parsedT.tooltips && typeof parsedT.tooltips === "object") {
                tipStore.tooltips = parsedT.tooltips;
              }
            } catch {}
          }
          for (const [tid, rawTip] of incEntries) {
            if (!/^\d{1,7}$/.test(tid)) continue;
            const cleanTip = sanitizeTooltip(rawTip, nowSec);
            if (!cleanTip) continue;
            const prevT = tipStore.tooltips[tid];
            if (!prevT || cleanTip.ts >= (prevT.ts || 0) || prevT.txt !== cleanTip.txt) {
              tipStore.tooltips[tid] = cleanTip;
              updatedTooltips++;
            }
          }
          if (updatedTooltips > 0) {
            const allTips = Object.entries(tipStore.tooltips);
            if (allTips.length > MAX_TOOLTIPS) {
              allTips.sort((a, b) => (b[1].ts || 0) - (a[1].ts || 0));
              tipStore.tooltips = Object.fromEntries(allTips.slice(0, MAX_TOOLTIPS));
            }
            tipStore.updated_ts = nowSec;
            tipStore.count = Object.keys(tipStore.tooltips).length;
            await env.TELEMETRY_KV.put("forever_tooltips_v1", JSON.stringify(tipStore));
          }
        }
      }

      return jsonResp({
        ok: true,
        updated_items: updatedCount,
        updated_tooltips: updatedTooltips,
        total_items: merged.items_count,
        fresh_15m: fresh15m
      });
    }

    return jsonResp({ error: "Not found" }, 404);
  }
};
