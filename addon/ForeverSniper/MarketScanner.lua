local ADDON_NAME, NS = ...
if not NS or not NS.f then return end

local f = NS.f
local state = NS.state

-- ============================================================================
-- MarketScanner: Robust Order-Book Analytics, Anti-Churn Drain & Confidence
-- (0% Ban Risk, 100% Read-Only)
-- ============================================================================
local TOP_K_TIERS = 20
local MAX_MARKET_ITEMS = 450
local FRESH_LIVE_SEC = 120    -- < 2m: LIVE
local FRESH_OK_SEC   = 900    -- < 15m: Fresh
local STALE_SECONDS  = 3600   -- >= 1h: Stale
local DRAIN_MIN_DT   = 8.0    -- minimum seconds between drain baseline snapshots

local function EnsureMarketDB()
  ForeverSniperDB.market = ForeverSniperDB.market or {}
  return ForeverSniperDB.market
end

local function EnsureCoverageDB()
  ForeverSniperDB.coverage24h = ForeverSniperDB.coverage24h or {}
  return ForeverSniperDB.coverage24h
end

-- ============================================================================
-- Live In-Game WoW: Forever Tooltip Capture (0% Ban Risk, 100% Read-Only)
-- Uses C_TooltipInfo.GetItemByID or a private offscreen GameTooltip so third-party
-- addons never pollute the captured stats. Stored in ForeverSniperDB.tooltips[id].
-- ============================================================================
local MAX_CAPTURED_TOOLTIPS = 600
local TOOLTIP_REFRESH_SEC = 604800 -- 7 days
local scanTooltipFrame = nil

local function EnsureTooltipsDB()
  ForeverSniperDB.tooltips = ForeverSniperDB.tooltips or {}
  return ForeverSniperDB.tooltips
end

local function CleanTooltipText(s)
  if type(s) ~= "string" then return "" end
  -- Strip WoW color escape sequences and control chars
  s = s:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")
  s = s:gsub("|T[^|]+|t", ""):gsub("|A[^|]+|a", "")
  s = s:gsub("[\r\n\t]+", " "):gsub("||", " "):gsub("%^", " ")
  s = s:gsub("^%s+", ""):gsub("%s+$", "")
  return s
end

local function ClassifyTooltipColor(r, g, b)
  if type(r) ~= "number" or type(g) ~= "number" or type(b) ~= "number" then return "w" end
  if g >= 0.78 and r <= 0.30 and b <= 0.35 then return "g" end -- green equip/set/use bonus
  if r >= 0.85 and g >= 0.70 and b <= 0.30 then return "y" end -- gold flavor/header text
  return "w"
end

local function ShouldSkipTooltipLine(txt)
  if not txt or txt == "" then return true end
  if txt:find("^Цена продажи") or txt:find("^Sell Price") then return true end
  if txt:find("^Уровень предмета") or txt:find("^Item Level") then return false end
  if txt:find("^<Shift") or txt:find("^<Нажмите") or txt:find("^Правый клик") then return true end
  return false
end

local function CaptureTooltipLines(itemID)
  local out = {}
  if C_TooltipInfo and C_TooltipInfo.GetItemByID then
    local ok, data = pcall(C_TooltipInfo.GetItemByID, itemID)
    if ok and data and data.lines and #data.lines >= 2 then
      for i = 2, #data.lines do
        local ln = data.lines[i]
        if ln and ln.leftText then
          local lt = CleanTooltipText(ln.leftText)
          local rt = ln.rightText and CleanTooltipText(ln.rightText) or ""
          if not ShouldSkipTooltipLine(lt) then
            local c = "w"
            if ln.leftColor then
              c = ClassifyTooltipColor(ln.leftColor.r, ln.leftColor.g, ln.leftColor.b)
            end
            local entry = (rt ~= "") and (c .. ":" .. lt .. "^" .. rt) or (c .. ":" .. lt)
            out[#out + 1] = entry
            if #out >= 14 then break end
          end
        end
      end
      if #out > 0 then return out end
    end
  end

  if not scanTooltipFrame then
    scanTooltipFrame = CreateFrame("GameTooltip", "ForeverSniperScanTip", nil, "GameTooltipTemplate")
    scanTooltipFrame:SetOwner(UIParent, "ANCHOR_NONE")
  end
  scanTooltipFrame:SetOwner(UIParent, "ANCHOR_NONE")
  scanTooltipFrame:ClearLines()
  local ok = pcall(scanTooltipFrame.SetItemByID, scanTooltipFrame, itemID)
  if not ok then return nil end

  local numLines = scanTooltipFrame:NumLines() or 0
  if numLines < 2 then return nil end
  for i = 2, numLines do
    local fsL = _G["ForeverSniperScanTipTextLeft" .. i]
    local fsR = _G["ForeverSniperScanTipTextRight" .. i]
    local lt = fsL and CleanTooltipText(fsL:GetText() or "") or ""
    local rt = fsR and CleanTooltipText(fsR:GetText() or "") or ""
    if not ShouldSkipTooltipLine(lt) then
      local r, g, b = 1, 1, 1
      if fsL and fsL.GetTextColor then
        r, g, b = fsL:GetTextColor()
      end
      local c = ClassifyTooltipColor(r, g, b)
      local entry = (rt ~= "") and (c .. ":" .. lt .. "^" .. rt) or (c .. ":" .. lt)
      out[#out + 1] = entry
      if #out >= 14 then break end
    end
  end
  return (#out > 0) and out or nil
end

local function PruneTooltipsDB(tdb)
  local count = 0
  for _ in pairs(tdb) do count = count + 1 end
  if count <= MAX_CAPTURED_TOOLTIPS then return end
  local arr = {}
  for id, rec in pairs(tdb) do
    arr[#arr + 1] = { id = id, ts = (type(rec) == "table" and rec.ts) or 0 }
  end
  table.sort(arr, function(a, b) return a.ts < b.ts end)
  local toRemove = count - MAX_CAPTURED_TOOLTIPS
  for i = 1, toRemove do
    tdb[arr[i].id] = nil
  end
end

NS.CaptureItemTooltip = function(itemID)
  itemID = tonumber(itemID)
  if not itemID or itemID <= 0 or not ForeverSniperDB then return end
  local tdb = EnsureTooltipsDB()
  local nowSys = time and time() or 0
  local prev = tdb[itemID]
  if prev and type(prev) == "table" and prev.txt and prev.txt ~= "" and (nowSys - (prev.ts or 0)) < TOOLTIP_REFRESH_SEC then
    return
  end
  local lines = CaptureTooltipLines(itemID)
  if not lines or #lines == 0 then return end
  local joined = table.concat(lines, "||")
  if #joined > 1200 then
    joined = joined:sub(1, 1200)
  end
  tdb[itemID] = { ts = nowSys, txt = joined }
  PruneTooltipsDB(tdb)
end

-- Passive hover capture: hovering any item in-game (AH, bags, chat) captures its real WoW: Forever tooltip
do
  local function OnTooltipItemHover(tooltip, data)
    if tooltip ~= GameTooltip then return end
    local iid = nil
    if data and data.id then
      iid = tonumber(data.id)
    elseif tooltip.GetItem then
      local _, link = tooltip:GetItem()
      if link then
        iid = tonumber(link:match("item:(%d+)"))
      end
    end
    if iid and iid > 0 then
      NS.CaptureItemTooltip(iid)
    end
  end
  if TooltipDataProcessor and TooltipDataProcessor.AddTooltipPostCall and Enum and Enum.TooltipDataType and Enum.TooltipDataType.Item then
    TooltipDataProcessor.AddTooltipPostCall(Enum.TooltipDataType.Item, OnTooltipItemHover)
  elseif GameTooltip and GameTooltip.HookScript then
    GameTooltip:HookScript("OnTooltipSetItem", function(tt) OnTooltipItemHover(tt, nil) end)
  end
end

-- Exponential adaptive scan quota based on GOLD market volume (p2 * depth), tiers & live drain:
-- Filters out 1-copper arrows/bullets (volG < 25g) into Tier 0 so real gold markets get priority!
-- Tier 0 (passive/junk: <5 qty, 1 tier, or <25g total AH value): 1 scan  (covered by FullScan)
-- Tier 1 (niche: 25-149g value):                                 2 scans (confirm movement)
-- Tier 2 (active: 150-599g value & 3+ tiers):                    5 scans (measure vDrain)
-- Tier 3 (major: 600-2499g value & 4+ tiers or vDrain>=25):     12 scans (accurate vDrain & CLS)
-- Tier 4 (top-tier: 2500g+ & 5+ tiers or vDrain>=80):           25 scans (deep tick telemetry)
local function ComputeTargetScans(rec)
  if not rec then return 1, 0 end
  local depth = rec.totalDepth or rec.depth or 0
  local tiers = rec.tiers or 1
  local drain = rec.vDrain or 0
  local price = rec.p2 or rec.p1 or 0
  local volG = (price * depth) / 10000

  if drain >= 80 or (volG >= 2500 and tiers >= 5 and depth >= 20) then
    return 25, 4
  elseif drain >= 25 or (volG >= 600 and tiers >= 4 and depth >= 15) then
    return 12, 3
  elseif volG >= 150 and tiers >= 3 and depth >= 10 then
    return 5, 2
  elseif volG >= 25 and tiers >= 2 and depth >= 5 then
    return 2, 1
  end
  return 1, 0
end
NS.ComputeTargetScans = ComputeTargetScans

-- Record UTC hour bucket (00..23) with exact timestamp for 24h day-cycle coverage
local function RecordHourlyCoverage(nowSys, itemsCount, isFullScan)
  if not nowSys or nowSys <= 0 then return end
  local hrKey = (date and date("!%H", nowSys)) or "00"
  local cov = EnsureCoverageDB()
  local slot = cov[hrKey]
  if not slot or type(slot) ~= "table" then
    slot = { ts = nowSys, items = itemsCount or 0, fullScan = isFullScan and true or false }
    cov[hrKey] = slot
  else
    slot.ts = nowSys
    slot.items = math.max(slot.items or 0, itemsCount or 0)
    if isFullScan then slot.fullScan = true end
  end
end
NS.RecordHourlyCoverage = RecordHourlyCoverage

-- Count how many unique hours of the 24h day have fresh scans (within last 24h / 7d)
local function GetCoverage24h(nowSys)
  local cov = EnsureCoverageDB()
  local c24, c7d = 0, 0
  local refNow = nowSys or (time and time() or 0)
  for _, slot in pairs(cov) do
    if type(slot) == "table" and (slot.ts or 0) > 0 then
      local age = math.max(0, refNow - slot.ts)
      if age <= 86400 then c24 = c24 + 1 end
      if age <= 604800 then c7d = c7d + 1 end
    end
  end
  return math.min(24, c24), math.min(24, c7d)
end
NS.GetCoverage24h = GetCoverage24h

-- Adaptive Tiered Priority Scheduler:
-- 1) Never wastes repeat queries on Tier 0 passive items (1 fresh scan is enough)
-- 2) Prioritizes items below their adaptive targetScans quota (respecting >= 8s vDrain spacing)
-- 3) Once quotas are met, cycles active Tier 1/2/3 markets for deeper vDrain/CLS & 24h hourly buckets
NS.PickNextScannerItem = function(pool)
  if not pool or #pool == 0 then return nil, 0 end
  local db = EnsureMarketDB()
  local lastID = state.scanningItemID
  local nowSys = time and time() or 0
  local bestIdx, bestID, bestScore = nil, nil, nil

  for i, id in ipairs(pool) do
    if #pool == 1 or id ~= lastID then
      local rec = db[id]
      local ts = (rec and rec.updatedAt) or 0
      local age = (ts > 0 and nowSys > 0) and math.max(0, nowSys - ts) or 999999
      local scans = (rec and rec.scans) or 0
      local targetScans, tier = ComputeTargetScans(rec)

      -- Priority score (lower = picked sooner):
      -- Band 0 (-1e9): unscanned or stale (>15m) -> Stage 1 base coverage
      -- Band 1 (-1e6): below adaptive targetScans (and age >= 8s for clean vDrain dt) -> Stage 2
      -- Band 2 (0):    active Tier 1/2/3 polish & hourly updates -> Stage 3/4
      -- Band 3 (+1e6): Tier 0 passive already fresh -> deprioritized strongly
      local prio
      if scans == 0 or age >= FRESH_OK_SEC then
        prio = -1000000000 + ts
      elseif scans < targetScans and age >= DRAIN_MIN_DT then
        -- Proportional completion ratio so higher exponential tiers naturally get more scans without starving Tier 1/2
        local ratio = scans / math.max(1, targetScans)
        prio = -1000000 + math.floor(ratio * 100000) - (tier * 3000) - math.min(2500, age)
      elseif tier >= 1 and age >= DRAIN_MIN_DT then
        prio = -(tier * 2000) + ts
      else
        prio = 1000000 + ts
      end

      if not bestScore or prio < bestScore then
        bestScore = prio
        bestIdx = i
        bestID = id
      end
    end
  end

  if not bestID then
    bestIdx = 1
    bestID = pool[1]
  end
  return bestID, bestIdx
end

local function ComputeConfidence(rec, nowSys)
  local scans = rec.scans or 0
  local scanPts = math.min(40, scans * 8)
  local spanSec = (rec.firstSeenAt and rec.firstSeenAt > 0 and nowSys and nowSys > rec.firstSeenAt)
    and (nowSys - rec.firstSeenAt) or 0
  local spanPts = math.min(30, math.floor((spanSec / 60) * 5))
  local ageSec = (rec.updatedAt and rec.updatedAt > 0 and nowSys and nowSys > 0)
    and math.max(0, nowSys - rec.updatedAt) or 999999
  local freshPts = 0
  if ageSec < 300 then freshPts = 30
  elseif ageSec < 900 then freshPts = 22
  elseif ageSec < 3600 then freshPts = 12
  else freshPts = 0 end
  return math.min(100, scanPts + spanPts + freshPts)
end

local function FormatAgeBadge(updatedAt, nowSys)
  if not updatedAt or updatedAt <= 0 or not nowSys or nowSys <= 0 then
    return "|cff64748bнет данных|r", "Нет данных", 999999
  end
  local age = math.max(0, nowSys - updatedAt)
  if age < FRESH_LIVE_SEC then
    return string.format("|cff10b981%dс назад (LIVE)|r", age), string.format("%dс", age), age
  elseif age < FRESH_OK_SEC then
    local m = math.floor(age / 60)
    return string.format("|cff38bdf8%dм назад (Свежие)|r", m), string.format("%dм", m), age
  elseif age < STALE_SECONDS then
    local m = math.floor(age / 60)
    return string.format("|cfff59e0b%dм назад (Устаревают)|r", m), string.format("%dм", m), age
  else
    local h = math.floor(age / 3600)
    if h >= 24 then
      local d = math.floor(h / 24)
      return string.format("|cfff43f5e%dд назад (Старые)|r", d), string.format("%dд", d), age
    end
    return string.format("|cfff43f5e%dч назад (Старые)|r", h), string.format("%dч", h), age
  end
end

local function PruneMarketDB()
  local db = EnsureMarketDB()
  local cnt = 0
  local oldestID, oldestTs = nil, nil
  for id, rec in pairs(db) do
    cnt = cnt + 1
    local ts = rec.updatedAt or 0
    if not oldestTs or ts < oldestTs then
      oldestTs = ts
      oldestID = id
    end
  end
  if cnt > MAX_MARKET_ITEMS and oldestID then
    db[oldestID] = nil
  end
end

local function ComputeCLS(vDrainHour, tiers, spreadPct, cri, wallQty)
  -- 1. Confirmed Drain (0-35)
  local drainScore = 35 * math.min(1, math.log(1 + math.max(0, vDrainHour)) / math.log(1 + 60))
  -- 2. Book Depth & Tightness (0-25)
  local tierScore = 15 * math.min(1, (tiers or 0) / 8)
  local tightScore = 10 * math.max(0, math.min(1, 1 - math.max(0, (spreadPct or 0) - 5) / 45))
  -- 3. Organic Stability (0-20): penalize bot churn when drain is low
  local effectiveCri = (vDrainHour >= 10) and ((cri or 0) * 0.5) or (cri or 0)
  local stabScore = 20 * math.max(0, 1 - effectiveCri)
  -- 4. Wall Clearability (0-20)
  local hoursToClear = (vDrainHour > 0.5) and ((wallQty or 0) / vDrainHour) or 99
  local wallScore = 20 * math.max(0, math.min(1, 1 - hoursToClear / 6))
  return math.floor(drainScore + tierScore + tightScore + stabScore + wallScore + 0.5)
end

local function ComputeSniperScore(rec)
  local dips = rec.dipCount or 0
  local depth = rec.dipDepthAvg or 0
  local dur = rec.dipDurAvg or 0
  local reb = rec.reboundRatio or 0.95
  local cls = rec.cls or 0
  local floorP = rec.emaFloor or rec.p2 or rec.p1 or 0
  -- 1. Dip Frequency (0-30)
  local freqScore = 30 * math.min(1, dips / 6)
  -- 2. Expected Copper Profit per Dip (0-25; 1g+ = full marks)
  local expProfit = floorP * (math.max(0, depth) / 100)
  local profitScore = 25 * math.min(1, expProfit / 10000)
  -- 3. Reaction Window / Anti-Bot Score (0-20)
  local winScore = 10
  if dur > 0 then
    if dur < 0.8 then winScore = 2
    elseif dur < 2.0 then winScore = 10
    elseif dur <= 45.0 then winScore = 20
    else winScore = 14 end
  end
  -- 4. Rebound Safety (0-15; avoids falling knives)
  local rebScore = 15 * math.max(0, math.min(1, (reb - 0.80) / 0.18))
  -- 5. Base Liquidity CLS (0-10)
  local clsScore = 0.10 * cls
  return math.floor(freqScore + profitScore + winScore + rebScore + clsScore + 0.5)
end

local function UpdateMarketMetrics(itemID, p1, q1, p2, totalDepth, tiers, wallQty, spreadPct, wall10Qty, wall15Qty, resetCost15)
  if not itemID or not p1 or p1 <= 0 then return end
  local db = EnsureMarketDB()
  local nowSys = time and time() or 0
  local nowMono = GetTime and GetTime() or 0

  local live = state.marketLive and state.marketLive[itemID]
  if not state.marketLive then state.marketLive = {}; live = nil end
  local rec = db[itemID]
  if not rec then
    rec = {
      p1 = p1, q1 = q1 or 0, p2 = p2 or p1, emaFloor = p2 or p1,
      totalDepth = totalDepth or 0, tiers = tiers or 1,
      wallQty = wallQty or 0, wall10Qty = wall10Qty or 0, wall15Qty = wall15Qty or 0,
      resetCost15 = resetCost15 or 0,
      spreadPct = spreadPct or 0,
      vDrain = 0, cri = 0, cls = 0, sniperScore = 0,
      dipCount = 0, dipDepthAvg = 0, dipDurAvg = 0, reboundRatio = 0.96,
      scans = 0, firstSeenAt = nowSys, updatedAt = nowSys,
    }
    db[itemID] = rec
    PruneMarketDB()
  end

  local anchor = p2 or p1
  local prevEma = rec.emaFloor or anchor
  if not live then
    live = {}
    state.marketLive[itemID] = live
  end

  -- Robust Drain & Churn Estimator:
  -- Requires dt >= DRAIN_MIN_DT (8s) so micro-ticks don't explode vDrain,
  -- and cross-checks BOTH wallQty AND totalDepth drop to filter cancel-repost noise!
  if live.drainMonoAt and (nowMono - live.drainMonoAt) >= DRAIN_MIN_DT and (nowMono - live.drainMonoAt) <= 600 then
    local dt = nowMono - live.drainMonoAt
    local prevAnchor = live.drainAnchor or anchor
    local prevWall = live.drainWallQty or 0
    local prevTotal = live.drainTotalDepth or 0

    local wallDrop = math.max(0, prevWall - (wallQty or 0))
    local totalDrop = math.max(0, prevTotal - (totalDepth or 0))
    -- Real sale reduces BOTH wall and total market depth; pure repost keeps totalDepth flat
    local absorbed = 0
    if anchor >= (prevAnchor * 0.99) and wallDrop > 0 then
      absorbed = (totalDrop > 0) and math.min(wallDrop, totalDrop) or math.floor(wallDrop * 0.25)
    end
    local rawDrainHour = (absorbed / dt) * 3600
    -- Winsorize single-tick spikes (e.g., giant stack cancellation) to keep vDrain trustworthy
    local prevDrain = rec.vDrain or 0
    local maxReasonable = math.max(120, prevDrain * 4 + 45)
    local instDrainHour = math.min(rawDrainHour, maxReasonable)
    local tau = (absorbed > 0) and 150 or 300
    local alpha = 1 - math.exp(-dt / tau)
    rec.vDrain = math.floor((prevDrain * (1 - alpha) + instDrainHour * alpha) * 10 + 0.5) / 10

    -- Cancel-Repost / Churn Index (CRI): micro price flips without real depth drain
    local priceDiffPct = (prevAnchor > 0) and math.abs(anchor - prevAnchor) / prevAnchor or 0
    local depthDiffPct = (prevTotal > 0) and math.abs((totalDepth or 0) - prevTotal) / prevTotal or 0
    local isChurn = (priceDiffPct > 0 and priceDiffPct <= 0.03 and depthDiffPct < 0.05) and 1 or 0
    rec.cri = math.floor(((rec.cri or 0) * 0.85 + isChurn * 0.15) * 100 + 0.5) / 100

    live.drainMonoAt = nowMono
    live.drainAnchor = anchor
    live.drainWallQty = wallQty or 0
    live.drainTotalDepth = totalDepth or 0
  elseif not live.drainMonoAt or (nowMono - live.drainMonoAt) > 600 then
    live.drainMonoAt = nowMono
    live.drainAnchor = anchor
    live.drainWallQty = wallQty or 0
    live.drainTotalDepth = totalDepth or 0
  end

  -- Snipe Telemetry: track dip frequency, depth %, lifetime (sec), hour heatmap & rebound ratio
  if (rec.scans or 0) >= 2 and prevEma and prevEma > 0 then
    if p1 <= prevEma * 0.88 then
      local depthPct = ((prevEma - p1) / prevEma) * 100
      if not live.dipActiveAt then
        live.dipActiveAt = nowMono
        live.dipRefFloor = prevEma
        rec.dipCount = (rec.dipCount or 0) + 1
        rec.dipDepthAvg = ((rec.dipDepthAvg or 0) > 0)
          and (rec.dipDepthAvg * 0.7 + depthPct * 0.3)
          or depthPct
        rec.dipDepthAvg = math.floor(rec.dipDepthAvg * 10 + 0.5) / 10
        local hr = (date and date("%H")) or "00"
        rec.dipsByHour = rec.dipsByHour or {}
        rec.dipsByHour[hr] = (rec.dipsByHour[hr] or 0) + 1
      end
    elseif live.dipActiveAt and p1 > (live.dipRefFloor or prevEma) * 0.92 then
      local dur = math.max(0.5, math.min(600, nowMono - live.dipActiveAt))
      rec.dipDurAvg = ((rec.dipDurAvg or 0) > 0)
        and (rec.dipDurAvg * 0.7 + dur * 0.3)
        or dur
      rec.dipDurAvg = math.floor(rec.dipDurAvg * 10 + 0.5) / 10
      local refF = live.dipRefFloor or prevEma
      local reb = math.max(0.5, math.min(1.5, p1 / refF))
      rec.reboundRatio = math.floor((((rec.reboundRatio or 0.96) * 0.75 + reb * 0.25) * 100) + 0.5) / 100
      live.dipActiveAt = nil
      live.dipRefFloor = nil
    end
  end

  live.p1 = p1
  live.p2 = anchor
  live.totalDepth = totalDepth or 0
  live.wallQty = wallQty or 0
  live.monoAt = nowMono

  rec.p1 = p1
  rec.q1 = q1 or 0
  rec.p2 = anchor
  -- Clamp single-tick EMA jump to +/-25% so temporary AH glitches never corrupt baseline floor
  local clampedAnchor = anchor
  if prevEma and prevEma > 0 and (rec.scans or 0) >= 2 then
    clampedAnchor = math.max(math.floor(prevEma * 0.75), math.min(math.ceil(prevEma * 1.25), anchor))
  end
  rec.emaFloor = math.floor(((rec.emaFloor or clampedAnchor) * 0.8 + clampedAnchor * 0.2) + 0.5)
  rec.totalDepth = totalDepth or 0
  rec.tiers = tiers or 1
  rec.wallQty = wallQty or 0
  rec.wall10Qty = wall10Qty or 0
  rec.wall15Qty = wall15Qty or 0
  rec.resetCost15 = resetCost15 or 0
  rec.spreadPct = math.floor((spreadPct or 0) * 10 + 0.5) / 10
  rec.scans = (rec.scans or 0) + 1
  if not rec.firstSeenAt or rec.firstSeenAt == 0 then rec.firstSeenAt = nowSys end
  rec.updatedAt = nowSys
  rec.cls = ComputeCLS(rec.vDrain or 0, rec.tiers, rec.spreadPct, rec.cri or 0, rec.wallQty)
  rec.sniperScore = ComputeSniperScore(rec)
  rec.confidence = ComputeConfidence(rec, nowSys)
  local targetScans, tier = ComputeTargetScans(rec)
  rec.targetScans = targetScans
  rec.tier = tier
  if nowSys and nowSys > 0 then
    local hrKey = (date and date("!%H", nowSys)) or "00"
    rec.byHour = rec.byHour or {}
    rec.byHour[hrKey] = { p1 = p1, d = totalDepth or 0, v = rec.vDrain or 0, ts = nowSys }
    RecordHourlyCoverage(nowSys, 1, false)
  end
end

-- Called from COMMODITY_SEARCH_RESULTS_UPDATED
NS.OnScannerCommodity = function(itemID)
  if not itemID or not C_AuctionHouse then return end
  local totalDepth = (C_AuctionHouse.GetCommoditySearchResultsQuantity and C_AuctionHouse.GetCommoditySearchResultsQuantity(itemID)) or 0
  local numTiers = C_AuctionHouse.GetNumCommoditySearchResults(itemID) or 0
  if numTiers == 0 then
    local db = EnsureMarketDB()
    local nowSys = time and time() or 0
    local rec = db[itemID]
    if not rec then
      rec = { p1 = 0, p2 = 0, scans = 0, firstSeenAt = nowSys }
      db[itemID] = rec
    end
    rec.totalDepth = 0
    rec.tiers = 0
    rec.wallQty = 0
    rec.wall10Qty = 0
    rec.wall15Qty = 0
    rec.resetCost15 = 0
    rec.scans = (rec.scans or 0) + 1
    rec.updatedAt = nowSys
    return
  end

  -- Pass 1: collect valid tiers & compute Cumulative-Qty Robust Floor (immune to 1-3 pc bait stacks)
  local readMax = math.min(numTiers, TOP_K_TIERS)
  local tiersData = {}
  local p1, q1, p2Raw = nil, 0, nil
  for i = 1, readMax do
    local res = C_AuctionHouse.GetCommoditySearchResultInfo(itemID, i)
    if res and res.unitPrice and res.unitPrice > 0 and (res.quantity or 0) > 0 then
      local up, q = res.unitPrice, res.quantity
      if not p1 then p1 = up; q1 = q
      elseif not p2Raw then p2Raw = up end
      table.insert(tiersData, { p = up, q = q })
    end
  end
  -- Incomplete Snapshot Guard: skip corrupted/unloaded AH ticks
  if #tiersData == 0 or not p1 or p1 <= 0 then return end

  local minAnchorQty = (totalDepth <= 5) and 1 or math.min(10, math.max(3, math.floor(totalDepth * 0.03)))
  local cumQ = 0
  local robustFloor = p2Raw or p1
  for _, t in ipairs(tiersData) do
    cumQ = cumQ + t.q
    if cumQ >= minAnchorQty then
      robustFloor = t.p
      break
    end
  end

  -- Pass 2: compute clean walls (+5% / +10% / +15%) & reset cost relative to robustFloor
  local wallQty, wall10Qty, wall15Qty, resetCost15 = 0, 0, 0, 0
  for _, t in ipairs(tiersData) do
    if t.p <= robustFloor * 1.05 then wallQty = wallQty + t.q end
    if t.p <= robustFloor * 1.10 then wall10Qty = wall10Qty + t.q end
    if t.p <= robustFloor * 1.15 then
      wall15Qty = wall15Qty + t.q
      resetCost15 = resetCost15 + (t.p * t.q)
    end
  end
  local spreadPct = (p1 > 0 and robustFloor > p1) and (((robustFloor - p1) / p1) * 100) or 0
  UpdateMarketMetrics(itemID, p1, q1, robustFloor, totalDepth, numTiers, wallQty, spreadPct, wall10Qty, wall15Qty, resetCost15)
  if NS.CaptureItemTooltip then NS.CaptureItemTooltip(itemID) end
end

-- Called from ITEM_SEARCH_RESULTS_UPDATED
NS.OnScannerItem = function(itemKey, itemID)
  if not itemID or not itemKey or not C_AuctionHouse then return end
  local num = C_AuctionHouse.GetNumItemSearchResults(itemKey) or 0
  if num == 0 then
    local db = EnsureMarketDB()
    local nowSys = time and time() or 0
    local rec = db[itemID]
    if not rec then
      rec = { p1 = 0, p2 = 0, scans = 0, firstSeenAt = nowSys }
      db[itemID] = rec
    end
    rec.totalDepth = 0
    rec.tiers = 0
    rec.wallQty = 0
    rec.scans = (rec.scans or 0) + 1
    rec.updatedAt = nowSys
    return
  end
  local p1, p2 = nil, nil
  local wallQty, wall10Qty, wall15Qty, resetCost15 = 0, 0, 0, 0
  local readMax = math.min(num, 12)
  for i = 1, readMax do
    local res = C_AuctionHouse.GetItemSearchResultInfo(itemKey, i)
    if res and res.buyoutAmount and res.buyoutAmount > 0 then
      if not p1 then p1 = res.buyoutAmount
      elseif not p2 then p2 = res.buyoutAmount end
      local anchor = p2 or p1
      if res.buyoutAmount <= anchor * 1.05 then
        wallQty = wallQty + 1
      end
      if res.buyoutAmount <= anchor * 1.10 then
        wall10Qty = wall10Qty + 1
      end
      if res.buyoutAmount <= anchor * 1.15 then
        wall15Qty = wall15Qty + 1
        resetCost15 = resetCost15 + res.buyoutAmount
      end
    end
  end
  if not p1 or p1 <= 0 then
    local db = EnsureMarketDB()
    local nowSys = time and time() or 0
    local rec = db[itemID]
    if not rec then
      rec = { p1 = 0, p2 = 0, scans = 0, firstSeenAt = nowSys }
      db[itemID] = rec
    end
    rec.totalDepth = num
    rec.tiers = num
    rec.wallQty = 0
    rec.scans = (rec.scans or 0) + 1
    rec.updatedAt = nowSys
    return
  end
  if not p2 then p2 = p1 end
  local spreadPct = (p1 and p1 > 0 and p2) and (((p2 - p1) / p1) * 100) or 0
  UpdateMarketMetrics(itemID, p1, 1, p2, num, num, wallQty, spreadPct, wall10Qty, wall15Qty, resetCost15)
  if NS.CaptureItemTooltip then NS.CaptureItemTooltip(itemID) end
end

-- Mark timed-out / non-existent / unresponsive itemIDs so Stage 1/2 never stalls at N-1/N
NS.MarkScannerItemAttempted = function(itemID)
  if not itemID then return end
  local db = EnsureMarketDB()
  local nowSys = time and time() or 0
  local rec = db[itemID]
  if not rec then
    rec = { p1 = 0, p2 = 0, totalDepth = 0, tiers = 0, wallQty = 0, scans = 0, firstSeenAt = nowSys }
    db[itemID] = rec
  end
  rec.scans = (rec.scans or 0) + 1
  rec.updatedAt = nowSys
  rec.confidence = ComputeConfidence(rec, nowSys)
end

-- Passive sampling during normal Sniper mode (at most once per 15s per item)
NS.OnPassiveSample = function(itemID, isCommodity, itemKey)
  if not itemID then return end
  state.lastPassiveSampleAt = state.lastPassiveSampleAt or {}
  local now = GetTime()
  if (now - (state.lastPassiveSampleAt[itemID] or 0)) < 15 then return end
  state.lastPassiveSampleAt[itemID] = now
  if isCommodity then
    NS.OnScannerCommodity(itemID)
  else
    NS.OnScannerItem(itemKey, itemID)
  end
end

-- Mode Switcher now lives in the Top Header Bar (ForeverSniper.lua: NS.SetScanMode / NS.RefreshModeUI)

-- ============================================================================
-- Dedicated Full-Height Scanner Workspace (v2.6.0)
-- Designed specifically for bulk market reconnaissance (up to 100+ items):
--   Filter Bar (Active List default!) -> Full-Height Table with Live Row Highlight
--   -> Live "Currently Scanning" Card + Progress Bar
--   -> Hero CTA [Radar Icon + СКАНИРОВАТЬ ВЕСЬ СПИСОК] + [Экспорт]
-- ============================================================================
if NS.presetBar and NS.CreateFlatButton and NS.FLAT_BACKDROP then
  local RADAR_ICON_PATH = "Interface\\AddOns\\ForeverSniper\\radar_scan.tga"

  local scannerView = CreateFrame("Frame", nil, f)
  scannerView:SetPoint("TOPLEFT", NS.presetBar, "BOTTOMLEFT", 0, -6)
  scannerView:SetPoint("BOTTOMRIGHT", f, "BOTTOMRIGHT", -12, 14)
  scannerView:Hide()
  f._scannerView = scannerView

  -- Table Card (Modern Obsidian rounded surface)
  local radarBox = CreateFrame("Frame", nil, scannerView, "BackdropTemplate")
  radarBox:SetPoint("TOPLEFT", 0, 0)
  radarBox:SetPoint("BOTTOMRIGHT", 0, 114)
  radarBox:SetBackdrop(NS.FLAT_BACKDROP)
  if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(radarBox, "panel") end
  radarBox:SetBackdropColor(0.072, 0.082, 0.114, 1)
  radarBox:SetBackdropBorderColor(1, 1, 1, 0.06)
  f._radarBox = radarBox

  -- Top-level 2-Tab Navigation (GLOBAL FIRST): [Весь рынок] | [Мой список] + [Сброс]
  local filterBar = CreateFrame("Frame", nil, radarBox)
  filterBar:SetPoint("TOPLEFT", 6, -5)
  filterBar:SetPoint("TOPRIGHT", -6, -5)
  filterBar:SetHeight(24)

  -- Local Context Row (STRICTLY BELOW global tabs):
  -- On [Весь рынок]: unified live readout (no sub-tabs to pick!)
  -- On [Мой список]: local preset dropdown button [Список: Утро ▼]
  local subBar = CreateFrame("Frame", nil, radarBox)
  subBar:SetPoint("TOPLEFT", 6, -32)
  subBar:SetPoint("TOPRIGHT", -6, -32)
  subBar:SetHeight(22)

  local activeFilter = "whole"
  local mainTabMarket = NS.CreateFlatButton(nil, filterBar, 226, 22, "Весь рынок")
  mainTabMarket:SetPoint("LEFT", 0, 0)
  local mainTabList = NS.CreateFlatButton(nil, filterBar, 226, 22, "Мой список")
  mainTabList:SetPoint("LEFT", 232, 0)

  local marketInfoText = subBar:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  marketInfoText:SetPoint("LEFT", 2, 0)
  marketInfoText:SetPoint("RIGHT", -2, 0)
  marketInfoText:SetJustifyH("LEFT")

  local localPresetBtn = NS.CreateFlatButton(nil, subBar, 210, 20, "Список: Утро")
  localPresetBtn:SetPoint("LEFT", 0, 0)
  localPresetBtn.label:SetJustifyH("LEFT")
  localPresetBtn.label:SetWordWrap(false)
  localPresetBtn.label:ClearAllPoints()
  localPresetBtn.label:SetPoint("LEFT", 10, 0)
  localPresetBtn.label:SetPoint("RIGHT", -20, 0)
  localPresetBtn.arrow = localPresetBtn:CreateTexture(nil, "OVERLAY")
  localPresetBtn.arrow:SetSize(9, 9)
  localPresetBtn.arrow:SetPoint("RIGHT", -7, 0)
  localPresetBtn.arrow:SetTexture("Interface\\Buttons\\UI-SortArrow")
  localPresetBtn.arrow:SetVertexColor(0.75, 0.82, 0.92, 0.9)
  localPresetBtn:SetColors({ 0.06, 0.09, 0.16, 1 }, { 0.10, 0.15, 0.25, 1 }, { 0.20, 0.28, 0.40, 0.85 }, { 0.96, 0.85, 0.45 })
  localPresetBtn:SetScript("OnClick", function(self)
    if NS.TogglePresetMenu then NS.TogglePresetMenu(self) end
  end)
  localPresetBtn:Hide()

  local listHintText = subBar:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  listHintText:SetPoint("LEFT", localPresetBtn, "RIGHT", 10, 0)
  listHintText:SetPoint("RIGHT", -2, 0)
  listHintText:SetJustifyH("LEFT")
  listHintText:Hide()

  local function EnsureAdaptivePoolRestored()
    if state.adaptivePool and #state.adaptivePool > 0 then return state.adaptivePool end
    local fs = NS.lastFullScan or ForeverSniperDB.fullScan
    if fs and type(fs.activePool) == "table" and #fs.activePool > 0 then
      state.adaptivePool = fs.activePool
      return state.adaptivePool
    end
    if fs and type(fs.items) == "table" then
      local cands = {}
      for id, a in pairs(fs.items) do
        if type(a) == "table" then
          local _, tier = ComputeTargetScans(a)
          local volG = ((a.p2 or a.p1 or 0) * (a.depth or 0)) / 10000
          if tier >= 1 then
            cands[#cands + 1] = { id = id, prio = tier * 500000 + math.min(400000, volG * 10) }
          end
        end
      end
      table.sort(cands, function(x, y) return x.prio > y.prio end)
      local restored = {}
      for i = 1, math.min(#cands, 80) do restored[#restored + 1] = cands[i].id end
      state.adaptivePool = restored
      return restored
    end
    return {}
  end

  local function RefreshFilterButtons()
    local isMarket = (activeFilter ~= "list")
    if isMarket then
      mainTabMarket:SetColors({ 0.22, 0.12, 0.34, 1 }, { 0.30, 0.17, 0.45, 1 }, { 0.66, 0.33, 0.97, 0.95 }, { 0.96, 0.90, 1 })
      mainTabList:SetColors({ 0.05, 0.08, 0.14, 1 }, { 0.09, 0.14, 0.22, 1 }, { 0.16, 0.23, 0.34, 0.85 }, { 0.65, 0.74, 0.85 })
      localPresetBtn:Hide()
      listHintText:Hide()
      marketInfoText:Show()
    else
      mainTabList:SetColors({ 0.04, 0.24, 0.34, 1 }, { 0.06, 0.32, 0.44, 1 }, { 0.02, 0.71, 0.83, 0.95 }, { 0.90, 0.98, 1 })
      mainTabMarket:SetColors({ 0.05, 0.08, 0.14, 1 }, { 0.09, 0.14, 0.22, 1 }, { 0.16, 0.23, 0.34, 0.85 }, { 0.65, 0.74, 0.85 })
      marketInfoText:Hide()
      local pName = ForeverSniperDB.activePreset or "Утро"
      localPresetBtn:SetLabel("Список: " .. pName)
      localPresetBtn:Show()
      listHintText:SetText(string.format("|cff64748b%d поз. · без покупок|r", #(state.allItems or {})))
      listHintText:Show()
    end
  end

  local function SetScannerFilter(key)
    activeFilter = (key == "list") and "list" or "whole"
    if activeFilter == "whole" then
      local ap = EnsureAdaptivePoolRestored()
      state.adaptiveActive = (#ap > 0)
    else
      state.adaptiveActive = false
    end
    RefreshFilterButtons()
    if NS.RenderInlineRadar then NS.RenderInlineRadar() end
    if NS.RefreshScannerFooter then NS.RefreshScannerFooter() end
  end
  NS.SetScannerFilter = SetScannerFilter

  mainTabMarket:SetScript("OnClick", function() SetScannerFilter("whole") end)
  mainTabList:SetScript("OnClick", function() SetScannerFilter("list") end)
  RefreshFilterButtons()

  local clearBtn = NS.CreateFlatButton(nil, filterBar, 46, 18, "Сброс")
  clearBtn:SetPoint("RIGHT", 0, 0)
  clearBtn:SetColors({ 0.20, 0.08, 0.11, 1 }, { 0.42, 0.12, 0.16, 1 }, { 0.55, 0.18, 0.24, 0.8 }, { 0.95, 0.72, 0.75 })
  clearBtn:SetScript("OnClick", function(self)
    local now = GetTime and GetTime() or 0
    if self._armedAt and (now - self._armedAt) <= 3.0 then
      self._armedAt = nil
      self:SetLabel("Сброс")
      ForeverSniperDB.market = {}
      state.marketLive = {}
      if NS.RenderInlineRadar then NS.RenderInlineRadar() end
      if NS.RefreshScannerFooter then NS.RefreshScannerFooter() end
      print("|cff38bdf8Goblin Broker:|r данные Сканера ликвидности очищены.")
    else
      self._armedAt = now
      self:SetLabel("Точно?")
    end
  end)

  local hdr = CreateFrame("Frame", nil, radarBox)
  hdr:SetPoint("TOPLEFT", 6, -55)
  hdr:SetPoint("TOPRIGHT", -6, -55)
  hdr:SetHeight(20)
  local hdrLine = hdr:CreateTexture(nil, "ARTWORK")
  hdrLine:SetHeight(1)
  hdrLine:SetPoint("BOTTOMLEFT", 0, 0)
  hdrLine:SetPoint("BOTTOMRIGHT", 0, 0)
  hdrLine:SetColorTexture(1, 1, 1, 0.06)

  local radarSortCol, radarSortAsc = 2, false
  local hdrLabels = {}

  local function MakeHdrCol(colIdx, text, xOff, w, justify, tipTitle, tipBody)
    local btn = CreateFrame("Button", nil, hdr)
    btn:SetPoint("LEFT", xOff, 0)
    btn:SetSize(w, 18)
    local fs = btn:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    fs:SetAllPoints()
    fs:SetJustifyH(justify or "RIGHT")
    fs:SetText("|cff94a3b8" .. text .. "|r")
    hdrLabels[colIdx] = { fs = fs, base = text }
    if colIdx >= 2 and colIdx <= 4 then
      btn:SetScript("OnClick", function()
        if radarSortCol == colIdx then
          radarSortAsc = not radarSortAsc
        else
          radarSortCol = colIdx
          radarSortAsc = false
        end
        if NS.RenderInlineRadar then NS.RenderInlineRadar() end
      end)
    end
    btn:SetScript("OnEnter", function(self)
      if colIdx ~= radarSortCol then fs:SetText("|cffe2e8f0" .. text .. "|r") end
      if GameTooltip then
        GameTooltip:SetOwner(self, "ANCHOR_TOP")
        GameTooltip:AddLine(tipTitle or text, 0.22, 0.74, 0.97)
        if tipBody then GameTooltip:AddLine(tipBody, 0.85, 0.90, 0.96, true) end
        if colIdx >= 2 and colIdx <= 4 then
          GameTooltip:AddLine("Клик: сортировать по этому столбцу", 0.58, 0.66, 0.76)
        end
        GameTooltip:Show()
      end
    end)
    btn:SetScript("OnLeave", function()
      if colIdx ~= radarSortCol then fs:SetText("|cff94a3b8" .. text .. "|r") end
      if GameTooltip then GameTooltip:Hide() end
    end)
  end

  MakeHdrCol(1, "Товар",      6,   178, "LEFT",   "Товар из списка разведки", "ЛКМ: открыть «Детали рынка» · ПКМ: добавить в Снайпер (-12%) и переключиться.")
  MakeHdrCol(2, "Статус",     188, 86,  "CENTER", "Статус сбора данных по товару", "Готово — спрос и цена замерены точно; Замер X/Y — идёт сбор; Устарело — данные старше 30 мин. Во вкладке «Находки» — разрыв цены.")
  MakeHdrCol(3, "Цена",       278, 76,  "RIGHT",  "Реальная рыночная цена (пол)", "Минимальная устойчивая цена на АХ с защитой от 1–3 шт наживок.")
  MakeHdrCol(4, "Продаж/ч",   358, 60,  "RIGHT",  "Скорость выкупа (шт./ч) или свежесть", "Сколько штук в час реально выкупается с аукциона, иначе возраст замера (или глубина во вкладке «Находки»).")
  MakeHdrCol(5, "Снайпер",    426, 80,  "CENTER", "Быстрый перенос в Снайпер", "1 клик добавляет товар в список Снайпера с авто-лимитом -12% от живого пола, не выходя из Сканера.")

  local rScroll = CreateFrame("ScrollFrame", "ForeverSniperRadarScroll", radarBox, "UIPanelScrollFrameTemplate")
  rScroll:SetPoint("TOPLEFT", 4, -77)
  rScroll:SetPoint("BOTTOMRIGHT", -14, 4)
  local rScrollBar = _G["ForeverSniperRadarScrollScrollBar"]
  if rScrollBar then
    rScrollBar:ClearAllPoints()
    rScrollBar:SetPoint("TOPRIGHT", radarBox, "TOPRIGHT", -3, -50)
    rScrollBar:SetPoint("BOTTOMRIGHT", radarBox, "BOTTOMRIGHT", -3, 4)
    rScrollBar:SetWidth(4)
    local up = _G["ForeverSniperRadarScrollScrollBarScrollUpButton"]
    local dn = _G["ForeverSniperRadarScrollScrollBarScrollDownButton"]
    if up then up:SetAlpha(0); up:EnableMouse(false); up:SetHeight(1) end
    if dn then dn:SetAlpha(0); dn:EnableMouse(false); dn:SetHeight(1) end
    local thumb = rScrollBar:GetThumbTexture()
    if thumb then thumb:SetColorTexture(0.02, 0.71, 0.83, 0.75); thumb:SetWidth(4) end
  end

  local rContent = CreateFrame("Frame", nil, rScroll)
  rContent:SetSize(516, 240)
  rScroll:SetScrollChild(rContent)

  local rEmptyWrap = CreateFrame("Frame", nil, radarBox)
  rEmptyWrap:SetPoint("TOPLEFT", 16, -64)
  rEmptyWrap:SetPoint("BOTTOMRIGHT", -16, 12)
  rEmptyWrap:Hide()
  local rEmptyTitle = rEmptyWrap:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  rEmptyTitle:SetPoint("CENTER", 0, 12)
  rEmptyTitle:SetText("|cff38bdf8Список для сканирования пуст|r")
  local rEmpty = rEmptyWrap:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  rEmpty:SetPoint("TOP", rEmptyTitle, "BOTTOM", 0, -6)
  rEmpty:SetWidth(420)
  rEmpty:SetJustifyH("CENTER")
  rEmpty:SetText("|cff94a3b8Выберите шаблон сверху или загрузите список через Импорт на левой панели|r")

  -- Live "Currently Scanning" Feedback Card + Progress Bar (54px)
  local progBox = CreateFrame("Frame", nil, scannerView, "BackdropTemplate")
  progBox:SetPoint("TOPLEFT", radarBox, "BOTTOMLEFT", 0, -8)
  progBox:SetPoint("TOPRIGHT", radarBox, "BOTTOMRIGHT", 0, -8)
  progBox:SetHeight(54)
  progBox:SetBackdrop(NS.FLAT_BACKDROP)
  if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(progBox, "panel") end
  progBox:SetBackdropColor(0.078, 0.088, 0.122, 1)
  progBox:SetBackdropBorderColor(1, 1, 1, 0.07)

  local scanIcoBox = CreateFrame("Frame", nil, progBox, "BackdropTemplate")
  scanIcoBox:SetSize(30, 30)
  scanIcoBox:SetPoint("TOPLEFT", 8, -7)
  scanIcoBox:SetBackdrop(NS.FLAT_BACKDROP)
  if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(scanIcoBox, "pill") end
  scanIcoBox:SetBackdropColor(0.043, 0.050, 0.072, 1)
  scanIcoBox:SetBackdropBorderColor(1, 1, 1, 0.08)

  local scanItemIco = scanIcoBox:CreateTexture(nil, "ARTWORK")
  scanItemIco:SetSize(24, 24)
  scanItemIco:SetPoint("CENTER")
  scanItemIco:SetTexture(RADAR_ICON_PATH)

  local progTitle = progBox:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  progTitle:SetPoint("TOPLEFT", scanIcoBox, "TOPRIGHT", 8, -1)
  progTitle:SetPoint("RIGHT", progBox, "RIGHT", -96, 0)
  progTitle:SetJustifyH("LEFT")
  progTitle:SetWordWrap(false)
  progTitle:SetText("|cfff8fafcГотов к разведке рынка|r")

  local progRight = progBox:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  progRight:SetPoint("TOPRIGHT", -10, -9)
  progRight:SetJustifyH("RIGHT")
  progRight:SetText("|cff38bdf8В базе: 0 поз.|r")

  local scannerToast = progBox:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  scannerToast:SetPoint("TOPLEFT", progTitle, "BOTTOMLEFT", 0, -2)
  scannerToast:SetPoint("RIGHT", progBox, "RIGHT", -160, 0)
  scannerToast:SetJustifyH("LEFT")
  scannerToast:SetWordWrap(false)
  scannerToast:SetText("|cff64748bПокупки отключены · Клик [+ Снайп] добавляет с лимитом -12%|r")
  local lastToastAt = 0

  -- Visual 24-Hour Day-Cycle Coverage Strip (24 mini-blocks: 00..23 UTC)
  local covStrip = CreateFrame("Frame", nil, progBox)
  covStrip:SetSize(144, 10)
  covStrip:SetPoint("RIGHT", progBox, "RIGHT", -10, -2)
  local covCells = {}
  for h = 0, 23 do
    local cell = covStrip:CreateTexture(nil, "ARTWORK")
    cell:SetSize(5, 6)
    cell:SetPoint("LEFT", covStrip, "LEFT", h * 6, 0)
    cell:SetColorTexture(0.14, 0.18, 0.28, 0.85)
    covCells[h] = cell
  end
  covStrip:EnableMouse(true)
  covStrip:SetScript("OnEnter", function(self)
    if not GameTooltip then return end
    local cov = EnsureCoverageDB()
    local nowSys = time and time() or 0
    local hrs24, hrs7d = {}, {}
    for h = 0, 23 do
      local k = string.format("%02d", h)
      local slot = cov[k]
      if type(slot) == "table" and (slot.ts or 0) > 0 then
        local age = math.max(0, nowSys - slot.ts)
        if age <= 86400 then hrs24[#hrs24 + 1] = k .. "ч"
        elseif age <= 604800 then hrs7d[#hrs7d + 1] = k .. "ч" end
      end
    end
    GameTooltip:SetOwner(self, "ANCHOR_TOP")
    GameTooltip:AddLine(string.format("Суточный профиль (24ч UTC): %d / 24 ч", #hrs24), 0.75, 0.52, 0.99)
    GameTooltip:AddLine("Каждая ячейка = 1 час суток (00..23 UTC). Фиолетовый: закрыто за последние 24ч · Голубой: за 7 дней · Серый: нет замера.", 0.85, 0.90, 0.96, true)
    if #hrs24 > 0 then GameTooltip:AddLine("За 24ч: " .. table.concat(hrs24, ", "), 0.65, 0.95, 0.78, true) end
    if #hrs7d > 0 then GameTooltip:AddLine("За 7д: " .. table.concat(hrs7d, ", "), 0.55, 0.78, 0.95, true) end
    GameTooltip:Show()
  end)
  covStrip:SetScript("OnLeave", function() if GameTooltip then GameTooltip:Hide() end end)

  local progBarBg = CreateFrame("Frame", nil, progBox, "BackdropTemplate")
  progBarBg:SetPoint("BOTTOMLEFT", 8, 6)
  progBarBg:SetPoint("BOTTOMRIGHT", -8, 6)
  progBarBg:SetHeight(5)
  progBarBg:SetBackdrop(NS.FLAT_BACKDROP)
  progBarBg:SetBackdropColor(0.02, 0.035, 0.07, 1)
  progBarBg:SetBackdropBorderColor(0.12, 0.18, 0.28, 0.9)

  local progFill = progBarBg:CreateTexture(nil, "ARTWORK")
  progFill:SetPoint("TOPLEFT", 1, -1)
  progFill:SetPoint("BOTTOMLEFT", 1, 1)
  progFill:SetWidth(1)
  progFill:SetColorTexture(0.02, 0.71, 0.83, 0.95)
  progFill:Hide()

  -- Stage milestone markers on progress bar: 20% (Base), 55% (Adaptive Liquidity), 75% (Model -> 100% at 24h)
  local progTick1 = progBarBg:CreateTexture(nil, "OVERLAY")
  progTick1:SetSize(1, 5)
  progTick1:SetColorTexture(1, 1, 1, 0.28)
  local progTick2 = progBarBg:CreateTexture(nil, "OVERLAY")
  progTick2:SetSize(1, 5)
  progTick2:SetColorTexture(1, 1, 1, 0.28)
  local progTick3 = progBarBg:CreateTexture(nil, "OVERLAY")
  progTick3:SetSize(1, 5)
  progTick3:SetColorTexture(1, 1, 1, 0.28)

  local function FormatEta(sec)
    sec = math.max(0, math.floor((sec or 0) + 0.5))
    if sec < 5 then return "<5с"
    elseif sec < 60 then return string.format("~%dс", sec)
    else
      local m = math.floor(sec / 60)
      local s = sec % 60
      if s >= 10 then return string.format("~%dм %dс", m, s) end
      return string.format("~%dм", m)
    end
  end

  -- Bottom Hero Action Row: [HERO: Radar Icon + СКАНИРОВАТЬ ВЕСЬ СПИСОК] + [Экспорт]
  local footerRow = CreateFrame("Frame", nil, scannerView)
  footerRow:SetPoint("TOPLEFT", progBox, "BOTTOMLEFT", 0, -8)
  footerRow:SetPoint("TOPRIGHT", progBox, "BOTTOMRIGHT", 0, -8)
  footerRow:SetHeight(44)

  local scannerStartBtn = NS.CreateFlatButton(nil, footerRow, 396, 44, "СКАНИРОВАТЬ ВЕСЬ СПИСОК")
  scannerStartBtn:SetPoint("LEFT", 0, 0)
  scannerStartBtn.label:SetFontObject("GameFontNormalLarge")
  scannerStartBtn.label:ClearAllPoints()
  scannerStartBtn.label:SetPoint("CENTER", 14, 0)

  local heroRadarIco = scannerStartBtn:CreateTexture(nil, "OVERLAY")
  heroRadarIco:SetSize(24, 24)
  heroRadarIco:SetPoint("RIGHT", scannerStartBtn.label, "LEFT", -8, 0)
  heroRadarIco:SetTexture(RADAR_ICON_PATH)

  -- Subtle radar icon rotation while actively scanning or running full-AH snapshot (zero cost when idle)
  local rotAngle = 0
  scannerView:SetScript("OnUpdate", function(_, elapsed)
    local isBusy = state.fullScanBusy or (ForeverSniperDB.autoScan and state.scanMode == "scanner")
    if isBusy then
      rotAngle = (rotAngle - elapsed * 2.4) % (math.pi * 2)
      if heroRadarIco.SetRotation then heroRadarIco:SetRotation(rotAngle) end
      if scanItemIco.SetRotation then
        scanItemIco:SetRotation(state.fullScanBusy and rotAngle or 0)
      end
    elseif rotAngle ~= 0 then
      rotAngle = 0
      if heroRadarIco.SetRotation then heroRadarIco:SetRotation(0) end
      if scanItemIco.SetRotation then scanItemIco:SetRotation(0) end
    end
  end)

  -- Instant Ctrl+C Sync Popup (zero /reload, zero AH close; caught by GoblinBrokerDesktop.exe)
  local syncPop = CreateFrame("Frame", "ForeverSniperInstantSyncPop", UIParent, "BackdropTemplate")
  syncPop:SetSize(390, 96)
  syncPop:SetPoint("CENTER", 0, 80)
  syncPop:SetFrameStrata("DIALOG")
  syncPop:SetBackdrop(NS.FLAT_BACKDROP)
  if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(syncPop, "panel") end
  syncPop:SetBackdropColor(0.06, 0.075, 0.11, 0.98)
  syncPop:SetBackdropBorderColor(0.06, 0.74, 0.92, 0.85)
  syncPop:Hide()

  local syncTitle = syncPop:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  syncTitle:SetPoint("TOPLEFT", 14, -10)
  syncTitle:SetText("|cff38bdf8Отправить на сайт без /reload|r")

  local syncHint = syncPop:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  syncHint:SetPoint("TOPLEFT", 14, -28)
  syncHint:SetText("|cff94a3b8Нажмите |cfff8fafcCtrl+C|r — Desktop App сразу отправит данные (ESC закрыть)|r")

  local syncEdit = CreateFrame("EditBox", nil, syncPop, "BackdropTemplate")
  syncEdit:SetSize(362, 26)
  syncEdit:SetPoint("BOTTOMLEFT", 14, 14)
  syncEdit:SetBackdrop(NS.FLAT_BACKDROP)
  syncEdit:SetBackdropColor(0.03, 0.04, 0.07, 1)
  syncEdit:SetBackdropBorderColor(0.06, 0.74, 0.92, 0.50)
  syncEdit:SetFontObject("GameFontHighlightSmall")
  syncEdit:SetTextInsets(8, 8, 0, 0)
  syncEdit:SetAutoFocus(false)
  syncEdit:SetScript("OnEscapePressed", function() syncPop:Hide() end)
  syncEdit:SetScript("OnKeyDown", function(self, key)
    if key == "C" and IsControlKeyDown and IsControlKeyDown() then
      if C_Timer and C_Timer.After then
        C_Timer.After(0.12, function()
          syncPop:Hide()
          if NS.ShowScannerToast then NS.ShowScannerToast("|cff10b981Пакет скопирован — Desktop App отправляет на сайт!|r", 4) end
        end)
      else
        syncPop:Hide()
      end
    end
  end)

  local function BuildInstantSyncPayload()
    local db = EnsureMarketDB()
    local nowSys = time and time() or 0
    local parts = {}
    local cnt = 0
    for id, r in pairs(db) do
      if type(r) == "table" and (tonumber(r.p1) or 0) > 0 then
        cnt = cnt + 1
        local fields = {}
        local function addNum(k, v, rnd)
          local n = tonumber(v)
          if n and n == n and n ~= math.huge and n ~= -math.huge then
            if rnd then table.insert(fields, string.format('"%s":%.1f', k, n))
            else table.insert(fields, string.format('"%s":%.0f', k, math.floor(n))) end
          end
        end
        addNum("p1", r.p1); addNum("q1", r.q1); addNum("p2", r.p2)
        addNum("wallQty", r.wallQty); addNum("wall10Qty", r.wall10Qty); addNum("wall15Qty", r.wall15Qty)
        addNum("resetCost15", r.resetCost15); addNum("totalDepth", r.totalDepth)
        addNum("spreadPct", r.spreadPct, true); addNum("vDrain", r.vDrain, true)
        addNum("cls", r.cls); addNum("sniperScore", r.sniperScore); addNum("confidence", r.confidence)
        if (tonumber(r.dipCount) or 0) > 0 then addNum("dipCount", r.dipCount) end
        addNum("scans", r.scans); addNum("updatedAt", r.updatedAt)
        table.insert(parts, string.format('"%d":{%s}', tonumber(id) or 0, table.concat(fields, ",")))
      end
    end
    if cnt == 0 then return nil, 0 end
    local json = string.format(
      'GB_LIVE_V2:{"version":2,"source":"ForeverSniper","updated_ts":%d,"items_count":%d,"items":{%s},"salesByName":{}}',
      nowSys, cnt, table.concat(parts, ",")
    )
    return json, cnt
  end

  NS.OpenInstantSyncPopup = function()
    local payload, cnt = BuildInstantSyncPayload()
    if not payload or cnt == 0 then return end
    syncTitle:SetText(string.format("|cff38bdf8Отправить %d поз. на сайт (без /reload)|r", cnt))
    syncEdit:SetText(payload)
    syncPop:Show()
    syncEdit:SetFocus()
    syncEdit:HighlightText()
  end

  scannerStartBtn:SetScript("OnClick", function()
    if state.fullScanBusy then
      if NS.AbortFullScan then NS.AbortFullScan() end
      return
    end
    local wasRunning = ForeverSniperDB and ForeverSniperDB.autoScan and (state.scanMode == "scanner")
    if wasRunning then
      if NS.ToggleScan then NS.ToggleScan() end
      if NS.OpenInstantSyncPopup then NS.OpenInstantSyncPopup() end
      return
    end
    -- Context-aware single Hero CTA:
    -- On "Весь рынок" (whole / gaps / all) -> run Full AH Snapshot (if off CD) and chain into Top-80 liquidity check!
    -- On "Мой список" -> scan the user's selected preset!
    if activeFilter ~= "list" then
      local cd = NS.GetFullScanCooldown and NS.GetFullScanCooldown() or 0
      if cd <= 0 and NS.StartFullScan then
        NS.StartFullScan(true)
        return
      end
      local ap = EnsureAdaptivePoolRestored()
      state.adaptiveActive = (#ap > 0)
      if #ap > 0 and NS.ToggleScan then
        NS.ToggleScan()
      elseif NS.StartFullScan then
        NS.StartFullScan(true)
      end
    else
      state.adaptiveActive = false
      if NS.ToggleScan then NS.ToggleScan() end
    end
  end)

  NS.scannerFooterRow = footerRow
  NS.scannerStartBtn = scannerStartBtn
  NS.UpdateMarketMetrics = UpdateMarketMetrics

  local scannerDetailsBtn = NS.CreateFlatButton(nil, footerRow, 136, 44, "Детали рынка")
  scannerDetailsBtn:SetPoint("RIGHT", 0, 0)
  scannerDetailsBtn:SetColors({ 0.10, 0.115, 0.16, 1 }, { 0.15, 0.175, 0.24, 1 }, { 1, 1, 1, 0.10 }, { 0.90, 0.94, 0.98 })

  NS.SetScannerMiniMode = function(isMini)
    if isMini then
      radarBox:Hide()
      progBox:ClearAllPoints()
      progBox:SetPoint("TOPLEFT", scannerView, "TOPLEFT", 0, 0)
      progBox:SetPoint("TOPRIGHT", scannerView, "TOPRIGHT", 0, 0)
    else
      radarBox:Show()
      progBox:ClearAllPoints()
      progBox:SetPoint("TOPLEFT", radarBox, "BOTTOMLEFT", 0, -8)
      progBox:SetPoint("TOPRIGHT", radarBox, "BOTTOMRIGHT", 0, -8)
    end
  end
  scannerDetailsBtn:SetScript("OnClick", function()
    if NS.ToggleMarketDetailsFrame then NS.ToggleMarketDetailsFrame() end
  end)
  scannerDetailsBtn:HookScript("OnEnter", function(self)
    if GameTooltip then
      GameTooltip:SetOwner(self, "ANCHOR_TOP")
      GameTooltip:AddLine("Детальный просмотр рынка", 0.96, 0.70, 0.03)
      GameTooltip:AddLine("Открывает широкую таблицу со всеми метриками: CLS, Sniper Score, стены +5/+10/+15%, цена ресета, выкуп/ч, просадки и экспорт.", 0.85, 0.90, 0.96, true)
      GameTooltip:Show()
    end
  end)
  scannerDetailsBtn:HookScript("OnLeave", function() if GameTooltip then GameTooltip:Hide() end end)

  NS.RefreshScannerFooter = function()
    if not scannerView then return end
    local ap = EnsureAdaptivePoolRestored()
    local isAdaptive = state.adaptiveActive and (#ap > 0)
    local listPool = state.allItems or {}
    local pool = isAdaptive and ap or listPool
    local poolN = #pool
    local db = EnsureMarketDB()
    local nowSys = time and time() or 0
    local collected = 0
    for _, r in pairs(db) do if type(r) == "table" then collected = collected + 1 end end

    -- Count current full-scan spread gaps for the "Разрывы" tab badge
    local gapsCount = 0
    local fsObj = NS.lastFullScan or ForeverSniperDB.fullScan
    if fsObj and type(fsObj.items) == "table" then
      for _, a in pairs(fsObj.items) do
        if type(a) == "table" and (a.depth or 0) >= 5 and (a.tiers or 0) >= 3 and (a.p2 or 0) > (a.p1 or 0) and (a.p1 or 0) * (a.q1 or 0) >= 5000 then
          gapsCount = gapsCount + 1
        end
      end
    end

    mainTabMarket:SetLabel("Весь рынок")
    mainTabList:SetLabel("Мой список (" .. #listPool .. ")")
    marketInfoText:SetText(string.format("|cffc084fcАвто-разведка АХ|r |cff64748b· Топ: %d · Находок: %d · В базе: %d · без покупок|r", #ap, math.min(99, gapsCount), collected))
    RefreshFilterButtons()

    -- Refresh visual 24-hour coverage cells (00..23 UTC)
    local covDb = EnsureCoverageDB()
    for h = 0, 23 do
      local cell = covCells[h]
      if cell then
        local slot = covDb[string.format("%02d", h)]
        local age = (type(slot) == "table" and (slot.ts or 0) > 0 and nowSys > 0) and math.max(0, nowSys - slot.ts) or 9999999
        if age <= 86400 then
          cell:SetColorTexture(0.66, 0.33, 0.97, 0.95)
        elseif age <= 604800 then
          cell:SetColorTexture(0.02, 0.71, 0.83, 0.65)
        else
          cell:SetColorTexture(0.14, 0.18, 0.28, 0.75)
        end
      end
    end

    -- 4-Stage Adaptive Market Model (100% = full 24h day-cycle recorded, interruptible anytime)
    local secPerQuery = math.max(0.58, ((state.avgRttMs or 160) / 1000) + 0.50)
    local freshCnt, remBaseCnt = 0, 0
    local doneQuota, totalQuota, remQuotaQueries = 0, 0, 0
    local activeTotal, activeConfReady, activeConfSum = 0, 0, 0

    for _, pid in ipairs(pool) do
      local pr = db[pid]
      local uTs = (pr and pr.updatedAt) or 0
      local age = (uTs > 0 and nowSys > 0) and math.max(0, nowSys - uTs) or 999999
      local isFresh = (age < FRESH_OK_SEC)
      local scans = (pr and pr.scans) or 0
      local conf = pr and ComputeConfidence(pr, nowSys) or 0
      local tScans, tier = ComputeTargetScans(pr)

      if isFresh and scans >= 1 then
        freshCnt = freshCnt + 1
      else
        remBaseCnt = remBaseCnt + 1
      end

      totalQuota = totalQuota + tScans
      local effScans = isFresh and math.min(tScans, scans) or 0
      doneQuota = doneQuota + effScans
      if effScans < tScans then
        remQuotaQueries = remQuotaQueries + (tScans - effScans)
      end

      if tier >= 1 then
        activeTotal = activeTotal + 1
        activeConfSum = activeConfSum + conf
        if isFresh and conf >= 75 and scans >= tScans then
          activeConfReady = activeConfReady + 1
        end
      end
    end

    local cov24, cov7d = GetCoverage24h(nowSys)
    local etaStage1 = remBaseCnt * secPerQuery
    local etaStage2 = remQuotaQueries * secPerQuery
    local fullStage2Est = math.max(totalQuota * secPerQuery, 45)

    local stageNum = 1
    local modelFrac = 0
    if poolN > 0 then
      if freshCnt < poolN then
        stageNum = 1
        modelFrac = 0.20 * (freshCnt / poolN)
      elseif doneQuota < totalQuota then
        stageNum = 2
        modelFrac = 0.20 + 0.35 * (doneQuota / math.max(1, totalQuota))
      elseif activeTotal > 0 and activeConfReady < activeTotal then
        stageNum = 3
        local avgConf = (activeConfSum / activeTotal) / 100
        modelFrac = 0.55 + 0.20 * math.max(activeConfReady / activeTotal, math.min(1, avgConf))
      else
        stageNum = 4
        modelFrac = 0.75 + 0.25 * (cov24 / 24)
      end
    end

    local barW = math.max(120, (progBarBg:GetWidth() or 516) - 2)
    progTick1:ClearAllPoints(); progTick1:SetPoint("LEFT", progBarBg, "LEFT", math.floor(barW * 0.20), 0)
    progTick2:ClearAllPoints(); progTick2:SetPoint("LEFT", progBarBg, "LEFT", math.floor(barW * 0.55), 0)
    progTick3:ClearAllPoints(); progTick3:SetPoint("LEFT", progBarBg, "LEFT", math.floor(barW * 0.75), 0)

    if poolN > 0 then
      progBarBg:Show()
      progFill:SetWidth(math.max(4, math.floor(barW * math.min(1, modelFrac))))
      if stageNum == 1 then
        progFill:SetColorTexture(0.02, 0.71, 0.83, 0.95)
      elseif stageNum == 2 then
        progFill:SetColorTexture(0.06, 0.78, 0.72, 0.95)
      elseif stageNum == 3 then
        progFill:SetColorTexture(0.06, 0.73, 0.51, 0.95)
      else
        progFill:SetColorTexture(0.66, 0.33, 0.97, 0.95)
      end
      progFill:Show()
    else
      progBarBg:Hide()
      progFill:Hide()
    end

    local isWholeTab = (activeFilter ~= "list")
    local fullCd = NS.GetFullScanCooldown and NS.GetFullScanCooldown() or 0
    local isScanning = ForeverSniperDB.autoScan and state.scanMode == "scanner"
    local now = GetTime and GetTime() or 0
    local showToast = (lastToastAt > 0 and (now - lastToastAt) <= 6)
    local modelPct = math.floor(modelFrac * 100 + 0.5)

    if state.fullScanBusy then
      scanItemIco:SetTexture(RADAR_ICON_PATH)
      scanItemIco:SetTexCoord(0, 1, 0, 1)
      scanIcoBox:SetBackdropBorderColor(0.66, 0.33, 0.97, 0.95)
      progBox:SetBackdropBorderColor(0.66, 0.33, 0.97, 0.65)
      progTitle:SetText("|cffc084fcШаг 1 из 2 · Срез всего аукциона...|r")
      if not showToast then
        scannerToast:SetText("|cff94a3b8Читаем все лоты АХ → затем замерим спрос Топ-80|r")
      end
      scannerStartBtn:SetFlatEnabled(true)
      scannerStartBtn:SetLabel("СТОП · ИДЁТ СРЕЗ АХ...")
      scannerStartBtn:SetColors({ 0.24, 0.16, 0.04, 1 }, { 0.34, 0.22, 0.06, 1 }, { 0.95, 0.65, 0.05, 0.85 }, { 1, 0.93, 0.65 })
      heroRadarIco:SetDesaturated(false)
      heroRadarIco:SetAlpha(1)
    elseif isScanning then
      local curID = state.scanningItemID
      local icon, nm
      if curID then icon, nm = NS.GetItemVisuals(curID) end
      local scopeLabel = isAdaptive and "|cffc084fcВесь рынок|r" or ("|cff38bdf8" .. (ForeverSniperDB.activePreset or "Список") .. "|r")
      local quotaPct = (totalQuota > 0) and math.min(100, math.floor((doneQuota / totalQuota) * 100 + 0.5)) or 0
      scanItemIco:SetTexture(icon or RADAR_ICON_PATH)
      scanItemIco:SetTexCoord(icon and 0.08 or 0, icon and 0.92 or 1, icon and 0.08 or 0, icon and 0.92 or 1)
      scanIcoBox:SetBackdropBorderColor(0.02, 0.78, 0.92, 0.85)
      progBox:SetBackdropBorderColor(0.02, 0.71, 0.83, 0.55)

      progTitle:SetText(string.format("%s |cff64748b·|r |cfff8fafc%s|r", scopeLabel, nm or "загрузка..."))
      if not showToast then
        if stageNum == 1 then
          scannerToast:SetText(string.format("|cff94a3b8Цены: %d из %d товаров (%s) · Стоп в любой момент|r", freshCnt, poolN, FormatEta(etaStage1)))
        elseif stageNum <= 3 then
          scannerToast:SetText(string.format("|cff94a3b8Готово %d из %d товаров · %d/%d замеров · Данные сохраняются|r", liqReady, poolN, doneQuota, totalQuota))
        else
          scannerToast:SetText(string.format("|cff10b981Спрос собран (%d/%d) · Сутки: %d/24ч · Можно остановить|r", liqReady, poolN, cov24))
        end
      end

      scannerStartBtn:SetFlatEnabled(true)
      if stageNum <= 3 then
        scannerStartBtn:SetLabel(string.format("СТОП · ГОТОВО %d/%d (%d%% · %s)", liqReady, poolN, quotaPct, FormatEta(stageNum == 1 and etaStage1 or etaStage2)))
      else
        scannerStartBtn:SetLabel(string.format("СТОП · ВСЕ %d ГОТОВО (%d/24ч)", poolN, cov24))
      end
      scannerStartBtn:SetColors({ 0.24, 0.16, 0.04, 1 }, { 0.34, 0.22, 0.06, 1 }, { 0.95, 0.65, 0.05, 0.85 }, { 1, 0.93, 0.65 })
      heroRadarIco:SetDesaturated(false)
      heroRadarIco:SetAlpha(1)
    else
      scanItemIco:SetTexture(RADAR_ICON_PATH)
      scanItemIco:SetTexCoord(0, 1, 0, 1)
      scanIcoBox:SetBackdropBorderColor(0.18, 0.28, 0.42, 0.9)
      progBox:SetBackdropBorderColor(1, 1, 1, 0.07)

      local presetName = isWholeTab and "Весь рынок (Топ-80 по обороту)" or ("Мой список «" .. (ForeverSniperDB.activePreset or "Утро") .. "»")
      if not state.ahOpen then
        progTitle:SetText("|cff94a3b8Откройте окно аукциона для сканирования|r")
        scannerStartBtn:SetFlatEnabled(false)
        scannerStartBtn:SetLabel("ОТКРОЙТЕ ОКНО АУКЦИОНА")
        scannerStartBtn:SetColors({ 0.08, 0.11, 0.17, 1 }, { 0.08, 0.11, 0.17, 1 }, { 1, 1, 1, 0.06 }, { 0.45, 0.52, 0.62 })
        heroRadarIco:SetDesaturated(true)
        heroRadarIco:SetAlpha(0.45)
      elseif isWholeTab then
        progTitle:SetText(string.format("|cfff8fafc%s|r", presetName))
        scannerStartBtn:SetFlatEnabled(true)
        if fullCd <= 0 then
          scannerStartBtn:SetLabel("СКАНИРОВАТЬ ВЕСЬ РЫНОК")
          scannerStartBtn:SetColors({ 0.16, 0.10, 0.24, 1 }, { 0.24, 0.15, 0.36, 1 }, { 0.66, 0.33, 0.97, 0.92 }, { 0.96, 0.90, 1 })
        else
          scannerStartBtn:SetLabel(string.format("ЗАМЕРИТЬ СПРОС · ВЕСЬ РЫНОК (%d)", #ap))
          scannerStartBtn:SetColors({ 0.04, 0.15, 0.22, 1 }, { 0.06, 0.22, 0.32, 1 }, { 0.06, 0.74, 0.92, 0.88 }, { 0.88, 0.97, 1 })
        end
        heroRadarIco:SetDesaturated(false)
        heroRadarIco:SetAlpha(1)
      elseif poolN > 0 then
        progTitle:SetText(string.format("|cfff8fafc%s|r |cff38bdf8(%d поз.)|r", presetName, poolN))
        scannerStartBtn:SetFlatEnabled(true)
        scannerStartBtn:SetLabel(string.format("ЗАМЕРИТЬ СПРОС · СПИСОК (%d)", poolN))
        scannerStartBtn:SetColors({ 0.04, 0.15, 0.22, 1 }, { 0.06, 0.22, 0.32, 1 }, { 0.06, 0.74, 0.92, 0.88 }, { 0.88, 0.97, 1 })
        heroRadarIco:SetDesaturated(false)
        heroRadarIco:SetAlpha(1)
      else
        progTitle:SetText("|cfff59e0bСписок пуст — выберите пресет или «Весь рынок»|r")
        scannerStartBtn:SetFlatEnabled(false)
        scannerStartBtn:SetLabel("ВЫБЕРИТЕ СПИСОК ИЛИ «ВЕСЬ РЫНОК»")
        scannerStartBtn:SetColors({ 0.08, 0.11, 0.17, 1 }, { 0.08, 0.11, 0.17, 1 }, { 1, 1, 1, 0.06 }, { 0.45, 0.52, 0.62 })
        heroRadarIco:SetDesaturated(true)
        heroRadarIco:SetAlpha(0.45)
      end
      if not showToast then
        if isWholeTab and fullCd > 0 then
          scannerToast:SetText(string.format("|cff94a3b8Срез свежий (новый через %dм) · Замер спроса: %s · Стоп в любой момент|r", math.ceil(fullCd / 60), FormatEta(fullStage2Est)))
        elseif isWholeTab then
          scannerToast:SetText("|cff94a3b81 клик: срез всех лотов (10с) → замер спроса Топ-80|r")
        elseif poolN > 0 and stageNum >= 4 then
          scannerToast:SetText(string.format("|cff10b981Всё собрано · Покрытие суток: %d/24ч|r", cov24))
        elseif poolN > 0 then
          scannerToast:SetText(string.format("|cff64748bЗамер спроса займёт %s · Можно остановить в любой момент|r", FormatEta(fullStage2Est)))
        else
          scannerToast:SetText("|cff64748bБез покупок · Переключитесь на «Весь рынок» для общего скана|r")
        end
      end
    end

    if poolN == 0 then
      progRight:SetText("|cff64748bНет списка|r")
    elseif state.fullScanBusy then
      progRight:SetText("|cffc084fcСрез ~10с|r")
    elseif stageNum == 1 then
      progRight:SetText(string.format("|cff38bdf8Цены: %d/%d|r", freshCnt, poolN))
    elseif stageNum <= 3 then
      local qPct = (totalQuota > 0) and math.min(100, math.floor((doneQuota / totalQuota) * 100 + 0.5)) or 0
      progRight:SetText(string.format("|cff2dd4bfСпрос: %d%% (%s)|r", qPct, FormatEta(etaStage2)))
    else
      progRight:SetText(string.format("|cff10b981Готово · %d/24ч|r", cov24))
    end
  end

  local function AddToSniperFromScanner(id, switchToSniper)
    local rec = ForeverSniperDB.market and ForeverSniperDB.market[id]
    local floorP = rec and (rec.p2 or rec.p1) or 0
    if floorP <= 0 then
      local fsObj = NS.lastFullScan or ForeverSniperDB.fullScan
      local fsRec = fsObj and fsObj.items and fsObj.items[id]
      floorP = fsRec and (fsRec.p2 or fsRec.p1) or 0
    end
    if floorP <= 0 then
      lastToastAt = GetTime and GetTime() or 1
      scannerToast:SetText("|cfff59e0bСначала просканируйте товар, чтобы узнать живую цену пола|r")
      return
    end
    local targetP = math.max(1, math.floor(floorP * 0.88))
    ForeverSniperDB.watchlist = ForeverSniperDB.watchlist or {}
    ForeverSniperDB.watchlist[id] = targetP
    ForeverSniperDB.tracked = ForeverSniperDB.tracked or {}
    ForeverSniperDB.tracked[id] = true
    ForeverSniperDB.selectedID = id
    if NS.SyncActivePresetSnapshot then NS.SyncActivePresetSnapshot() end
    local _, nm = NS.GetItemVisuals(id)
    lastToastAt = GetTime and GetTime() or 1
    scannerToast:SetText(string.format("|cff10b981Добавлено в Снайпер:|r %s |cff94a3b8(лимит %s, -12%%)|r", nm or tostring(id), NS.FormatCoinsPlain(targetP)))
    print(string.format("|cff10b981Goblin Broker:|r добавлено в Снайпер: %s <= %s (-12%% от пола %s).", nm or id, NS.FormatCoinsPlain(targetP), NS.FormatCoinsPlain(floorP)))
    if switchToSniper and NS.SetScanMode then
      NS.SetScanMode("sniper")
    end
    if NS.UpdateStatus then NS.UpdateStatus() end
    if NS.SyncInputsFromSelected then NS.SyncInputsFromSelected() end
    if NS.RenderInlineRadar then NS.RenderInlineRadar() end
  end

  local radarRows = {}
  local function GetRadarRow(i)
    local row = radarRows[i]
    if not row then
      row = CreateFrame("Button", nil, rContent, "BackdropTemplate")
      row:SetSize(516, 26)
      row:SetBackdrop(NS.FLAT_BACKDROP)
      if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(row, "pill") end
      row:RegisterForClicks("LeftButtonUp", "RightButtonUp")
      row.barFill = row:CreateTexture(nil, "BACKGROUND", nil, 2)
      row.barFill:SetPoint("TOPLEFT", 1, -1)
      row.barFill:SetPoint("BOTTOMLEFT", 1, 1)
      row.barFill:Hide()
      row.activeStripe = row:CreateTexture(nil, "ARTWORK")
      row.activeStripe:SetWidth(3)
      row.activeStripe:SetPoint("TOPLEFT", 2, -5)
      row.activeStripe:SetPoint("BOTTOMLEFT", 2, 5)
      row.activeStripe:SetColorTexture(0.02, 0.82, 0.96, 1)
      row.activeStripe:Hide()
      row.ico = row:CreateTexture(nil, "ARTWORK")
      row.ico:SetSize(18, 18); row.ico:SetPoint("LEFT", 6, 0); row.ico:SetTexCoord(0.08, 0.92, 0.08, 0.92)
      row.name = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.name:SetPoint("LEFT", row.ico, "RIGHT", 6, 0); row.name:SetWidth(154); row.name:SetJustifyH("LEFT"); row.name:SetWordWrap(false)
      row.status = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.status:SetPoint("LEFT", 188, 0); row.status:SetWidth(86); row.status:SetJustifyH("CENTER"); row.status:SetWordWrap(false)
      row.floor = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.floor:SetPoint("LEFT", 278, 0); row.floor:SetWidth(76); row.floor:SetJustifyH("RIGHT"); row.floor:SetWordWrap(false)
      row.fresh = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.fresh:SetPoint("LEFT", 358, 0); row.fresh:SetWidth(60); row.fresh:SetJustifyH("RIGHT"); row.fresh:SetWordWrap(false)

      local addBtn = NS.CreateFlatButton(nil, row, 76, 20, "+ Снайп")
      addBtn:SetPoint("RIGHT", -6, 0)
      addBtn:SetScript("OnClick", function()
        if row.itemID then AddToSniperFromScanner(row.itemID, false) end
      end)
      addBtn:HookScript("OnEnter", function(self)
        if GameTooltip and row.itemID then
          local rec = ForeverSniperDB.market and ForeverSniperDB.market[row.itemID]
          local floorP = rec and (rec.p2 or rec.p1) or 0
          local targetP = floorP > 0 and math.max(1, math.floor(floorP * 0.88)) or 0
          GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
          GameTooltip:AddLine("Добавить в Снайпер (1 клик)", 0.06, 0.85, 0.55)
          if targetP > 0 then
            GameTooltip:AddLine("Авто-лимит: " .. NS.FormatCoinsPlain(targetP) .. " (-12% от пола)", 0.85, 0.90, 0.96)
          else
            GameTooltip:AddLine("Сначала просканируйте товар для расчёта цены.", 0.95, 0.72, 0.25)
          end
          GameTooltip:AddLine("Остаётся в Сканере — можно накликать сразу несколько товаров.", 0.60, 0.68, 0.78, true)
          GameTooltip:Show()
        end
      end)
      addBtn:HookScript("OnLeave", function() if GameTooltip then GameTooltip:Hide() end end)
      row.addBtn = addBtn

      row:SetScript("OnEnter", function(self)
        if self._baseBg then
          self:SetBackdropColor(self._baseBg[1] + 0.035, self._baseBg[2] + 0.038, self._baseBg[3] + 0.048, math.min(1, (self._baseBg[4] or 1) + 0.25))
        end
        if not GameTooltip or not self.itemID then return end
        GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
        if GameTooltip.SetItemByID then GameTooltip:SetItemByID(self.itemID) end
        local rec = ForeverSniperDB.market and ForeverSniperDB.market[self.itemID]
        if rec then
          local nowS = time and time() or 0
          local ageRich = FormatAgeBadge(rec.updatedAt, nowS)
          local conf = ComputeConfidence(rec, nowS)
          local confTxt = conf >= 75 and string.format("|cff10b981%d%% (Высокая)|r", conf)
            or (conf >= 45 and string.format("|cfff59e0b%d%% (Средняя)|r", conf) or string.format("|cff94a3b8%d%% (Мало данных)|r", conf))
          GameTooltip:AddLine(" ")
          GameTooltip:AddDoubleLine("Свежесть / Надёжность:", ageRich .. "  ·  " .. confTxt, 0.85, 0.90, 0.96, 1, 1, 1)
          GameTooltip:AddDoubleLine("Liquidity (CLS) / Sniper:", string.format("%d  /  %d", rec.cls or 0, rec.sniperScore or 0), 0.85, 0.90, 0.96, 0.06, 0.85, 0.55)
          GameTooltip:AddDoubleLine("Пол АХ (якорь) / 1-й тир:", string.format("%s (%d шт)", NS.FormatCoinsPlain(rec.p2 or rec.p1 or 0), rec.q1 or 0), 0.85, 0.90, 0.96, 0.98, 0.92, 0.70)
          GameTooltip:AddDoubleLine("Стены +5% / +10% / +15%:", string.format("%d / %d / %d шт", rec.wallQty or 0, rec.wall10Qty or 0, rec.wall15Qty or 0), 0.85, 0.90, 0.96, 0.85, 0.90, 0.96)
          if (rec.resetCost15 or 0) > 0 then
            GameTooltip:AddDoubleLine("Цена ресета (+15%):", NS.FormatCoinsPlain(rec.resetCost15), 0.85, 0.90, 0.96, 0.96, 0.70, 0.03)
          end
          GameTooltip:AddDoubleLine("Скорость выкупа / Объём:", string.format("%.0f шт/ч  ·  %d шт", rec.vDrain or 0, rec.totalDepth or 0), 0.85, 0.90, 0.96, 0.06, 0.85, 0.55)
          if (rec.dipCount or 0) > 0 then
            GameTooltip:AddDoubleLine("Просадки (снайп):", string.format("%d шт · -%.0f%% · окно %.1fс · отск. %.0f%%", rec.dipCount, rec.dipDepthAvg or 0, rec.dipDurAvg or 0, (rec.reboundRatio or 0.96) * 100), 0.85, 0.90, 0.96, 0.22, 0.74, 0.97)
          end
          GameTooltip:AddLine(" ")
          GameTooltip:AddLine("Кнопка [+ Снайп]: добавить (-12%)  |  ПКМ: добавить и открыть Снайпер", 0.22, 0.74, 0.97)
        else
          GameTooltip:AddLine(" ")
          GameTooltip:AddLine("Ожидает сканирования — нажмите «СКАНИРОВАТЬ СПИСОК»", 0.22, 0.74, 0.97)
        end
        GameTooltip:Show()
      end)
      row:SetScript("OnLeave", function(self)
        if self._baseBg then self:SetBackdropColor(unpack(self._baseBg)) end
        if GameTooltip then GameTooltip:Hide() end
      end)
      row:SetScript("OnClick", function(self, btn)
        local id = self.itemID
        if not id then return end
        if btn == "RightButton" then
          AddToSniperFromScanner(id, true)
        else
          ForeverSniperDB.selectedID = id
          if NS.SyncInputsFromSelected then NS.SyncInputsFromSelected() end
          if NS.OpenMarketDetailsFrame then NS.OpenMarketDetailsFrame() end
        end
      end)
      radarRows[i] = row
      if NS.ApplyModernFonts then NS.ApplyModernFonts(row) end
    end
    return row
  end

  NS.RenderInlineRadar = function()
    if not scannerView:IsShown() then return end
    for idx, info in pairs(hdrLabels) do
      if idx == radarSortCol then
        info.fs:SetText("|cff38bdf8" .. info.base .. (radarSortAsc and " ▲" or " ▼") .. "|r")
      else
        info.fs:SetText("|cff94a3b8" .. info.base .. "|r")
      end
    end

    local db = EnsureMarketDB()
    local listPool = state.allItems or {}
    local wholePool = EnsureAdaptivePoolRestored()
    local nowSys = time and time() or 0
    local totalDbCount = 0
    for _, rec in pairs(db) do if type(rec) == "table" then totalDbCount = totalDbCount + 1 end end

    local keys = {}
    local gapMap = nil
    if activeFilter == "list" then
      for _, id in ipairs(listPool) do
        table.insert(keys, id)
      end
    elseif activeFilter == "whole" then
      for _, id in ipairs(wholePool) do
        table.insert(keys, id)
      end
    elseif activeFilter == "gaps" then
      gapMap = {}
      local fsObj = NS.lastFullScan or ForeverSniperDB.fullScan
      if fsObj and type(fsObj.items) == "table" then
        local rows = {}
        for id, a in pairs(fsObj.items) do
          if type(a) == "table" and (a.depth or 0) >= 5 and (a.tiers or 0) >= 3 and (a.p2 or 0) > (a.p1 or 0) and (a.p1 or 0) * (a.q1 or 0) >= 5000 then
            local gapPct = ((a.p2 - a.p1) / a.p1) * 100
            rows[#rows + 1] = { id = id, gapPct = gapPct, a = a }
          end
        end
        table.sort(rows, function(x, y) return x.gapPct > y.gapPct end)
        for i = 1, math.min(50, #rows) do
          local r = rows[i]
          keys[#keys + 1] = r.id
          gapMap[r.id] = r
        end
      end
    else
      for id, rec in pairs(db) do
        if type(rec) == "table" then
          table.insert(keys, id)
        end
      end
    end

    if activeFilter ~= "gaps" then
      table.sort(keys, function(a, b)
        local ra, rb = db[a], db[b]
        local va, vb = 0, 0
        if radarSortCol == 3 then
          va = ra and (ra.p2 or ra.p1) or 0
          vb = rb and (rb.p2 or rb.p1) or 0
        elseif radarSortCol == 4 then
          va = ra and (ra.updatedAt or 0) or 0
          vb = rb and (rb.updatedAt or 0) or 0
        else
          if activeFilter == "whole" then
            local _, ta = ComputeTargetScans(ra)
            local _, tb = ComputeTargetScans(rb)
            va = ta * 100000 + ((ra and ra.vDrain) or 0) * 100 + (ra and ComputeConfidence(ra, nowSys) or -1)
            vb = tb * 100000 + ((rb and rb.vDrain) or 0) * 100 + (rb and ComputeConfidence(rb, nowSys) or -1)
          else
            va = ra and ComputeConfidence(ra, nowSys) or -1
            vb = rb and ComputeConfidence(rb, nowSys) or -1
          end
        end
        if va ~= vb then return radarSortAsc and (va < vb) or (va > vb) end
        return a < b
      end)
    end

    for _, r in ipairs(radarRows) do r:Hide() end
    local wl = ForeverSniperDB.watchlist or {}
    local isScanning = ForeverSniperDB.autoScan and state.scanMode == "scanner"
    local activeScanID = isScanning and state.scanningItemID or nil
    local y = 0

    local rowW = (#keys <= 9) and 526 or 516
    rContent:SetWidth(rowW)
    for i, id in ipairs(keys) do
      local rec = db[id]
      local row = GetRadarRow(i)
      row.itemID = id
      row:SetWidth(rowW)
      row:ClearAllPoints(); row:SetPoint("TOPLEFT", 0, -y)

      local isActiveRow = (activeScanID == id)
      if isActiveRow then
        row._baseBg = { 0.04, 0.16, 0.24, 1 }
        row:SetBackdropColor(unpack(row._baseBg))
        row:SetBackdropBorderColor(0.02, 0.78, 0.92, 0.95)
        row.activeStripe:Show()
      else
        row._baseBg = { i % 2 == 1 and 0.092 or 0.075, i % 2 == 1 and 0.104 or 0.084, i % 2 == 1 and 0.142 or 0.118, i % 2 == 1 and 0.55 or 0.35 }
        row:SetBackdropColor(unpack(row._baseBg))
        row:SetBackdropBorderColor(0, 0, 0, 0)
        row.activeStripe:Hide()
      end

      local icon, nm, r, g, b = NS.GetItemVisuals(id)
      row.ico:SetTexture(icon or 134400)
      local displayName = nm or ("Item #" .. tostring(id))
      row.name:SetText(isActiveRow and ("|cff38bdf8>|r " .. displayName) or displayName)
      row.name:SetTextColor(r or 0.9, g or 0.9, b or 0.9)

      if activeFilter == "gaps" and gapMap and gapMap[id] then
        local gRec = gapMap[id]
        local a = gRec.a
        row.barFill:Hide()
        row.status:SetText(string.format("|cffc084fc+%d%%|r |cff94a3b8×%d|r", math.floor(gRec.gapPct + 0.5), a.q1 or 1))
        row.floor:SetText(a.p1 and a.p1 > 0 and NS.FormatCoins(a.p1) or "|cff475569—|r")
        row.fresh:SetText(string.format("|cff38bdf8%d шт|r", a.depth or 0))
      elseif rec then
        local conf = ComputeConfidence(rec, nowSys)
        local scans = rec.scans or 0
        local tScans, tier = ComputeTargetScans(rec)
        local _, ageShort, ageSec = FormatAgeBadge(rec.updatedAt, nowSys)
        local isStale = (ageSec >= FRESH_OK_SEC)
        local isReliable = (not isStale and scans >= tScans and (tier == 0 or conf >= 70))

        if conf > 0 then
          row.barFill:ClearAllPoints()
          row.barFill:SetPoint("TOPLEFT", 2, -2)
          row.barFill:SetPoint("BOTTOMLEFT", 2, 2)
          row.barFill:SetWidth(math.max(4, math.floor((rowW - 4) * (conf / 100))))
          if isReliable then
            row.barFill:SetColorTexture(0.06, 0.73, 0.51, 0.12)
          elseif isStale then
            row.barFill:SetColorTexture(0.96, 0.62, 0.04, 0.09)
          else
            row.barFill:SetColorTexture(0.02, 0.71, 0.83, 0.10)
          end
          row.barFill:Show()
        else
          row.barFill:Hide()
        end

        if isActiveRow then
          row.status:SetText("|cff38bdf8Сканирую...|r")
        elseif isStale then
          row.status:SetText("|cfff59e0bУстарело|r")
        elseif isReliable then
          row.status:SetText(string.format("|cff10b981Готово (%d%%)|r", conf))
        else
          row.status:SetText(string.format("|cff38bdf8Замер %d/%d|r", math.min(tScans, scans), tScans))
        end

        local floorP = rec.p2 or rec.p1 or 0
        row.floor:SetText(floorP > 0 and NS.FormatCoins(floorP) or "|cff475569—|r")

        if (rec.vDrain or 0) >= 1 and not isStale then
          row.fresh:SetText(string.format("|cff10b981%d/ч|r", math.floor(rec.vDrain + 0.5)))
        else
          local ageCol = ageSec < FRESH_LIVE_SEC and "|cff10b981" or (ageSec < FRESH_OK_SEC and "|cff38bdf8" or (ageSec < STALE_SECONDS and "|cfff59e0b" or "|cfff43f5e"))
          row.fresh:SetText(ageCol .. ageShort .. "|r")
        end
      else
        row.barFill:Hide()
        row.status:SetText(isActiveRow and "|cff38bdf8Сканирую...|r" or "|cff475569Ожидает|r")
        row.floor:SetText("|cff475569—|r")
        row.fresh:SetText("|cff475569—|r")
      end

      if wl[id] then
        row.addBtn:SetLabel("В снайпере")
        row.addBtn:SetColors({ 0.095, 0.108, 0.145, 0.85 }, { 0.14, 0.16, 0.22, 0.95 }, { 1, 1, 1, 0.07 }, { 0.58, 0.66, 0.76 })
      else
        row.addBtn:SetLabel("+ Снайп")
        row.addBtn:SetColors({ 0.04, 0.22, 0.32, 1 }, { 0.06, 0.32, 0.44, 1 }, { 0.02, 0.71, 0.83, 0.70 }, { 0.90, 0.98, 1 })
      end

      row:Show()
      y = y + 28
    end

    rContent:SetHeight(math.max(240, y))
    if #keys == 0 then
      if activeFilter == "whole" or activeFilter == "gaps" then
        rEmptyTitle:SetText("|cffc084fcСрез всего аукциона ещё не выполнен|r")
        rEmpty:SetText("|cff94a3b8Нажмите фиолетовую кнопку «СРЕЗ ВСЕГО АХ» внизу (~15 сек), чтобы увидеть Топ-80 рынков и разрывы цен|r")
      elseif activeFilter == "list" then
        rEmptyTitle:SetText("|cff38bdf8Список для сканирования пуст|r")
        rEmpty:SetText("|cff94a3b8Выберите шаблон сверху или нажмите «СРЕЗ ВСЕГО АХ» внизу|r")
      elseif totalDbCount > 0 then
        rEmptyTitle:SetText("|cff38bdf8Нет совпадений по фильтру|r")
        rEmpty:SetText("|cff94a3b8Переключите вкладку выше на «Весь АХ» или «База»|r")
      else
        rEmptyTitle:SetText("|cff38bdf8База разведки пока пуста|r")
        rEmpty:SetText("|cff94a3b8Нажмите «СРЕЗ ВСЕГО АХ» или «СКАН СПИСКА» внизу|r")
      end
      rEmptyWrap:Show()
    else
      rEmptyWrap:Hide()
    end
    if rScrollBar then
      if #keys <= 9 then rScrollBar:Hide() else rScrollBar:Show() end
    end
    if NS.RefreshScannerFooter then NS.RefreshScannerFooter() end
    if NS.RenderMarketDetailsFrame then NS.RenderMarketDetailsFrame() end
  end

  -- ==========================================================================
  -- Detailed Market Analytics Modal (Airy 920px Wide View with Compact Numbers)
  -- ==========================================================================
  local function FormatCoinsCompact(copper)
    if not copper or copper <= 0 then return "|cff475569—|r" end
    local g = copper / 10000
    if g >= 100 then
      return string.format("|cffffffff%d|r%s", math.floor(g + 0.5), NS.ICON_GOLD or "g")
    elseif g >= 10 then
      return string.format("|cffffffff%.1f|r%s", g, NS.ICON_GOLD or "g")
    elseif g >= 1 then
      local gi = math.floor(copper / 10000)
      local si = math.floor((copper % 10000) / 100)
      return string.format("|cffffffff%d|r%s |cffffffff%d|r%s", gi, NS.ICON_GOLD or "g", si, NS.ICON_SILVER or "s")
    end
    return NS.FormatCoins(copper)
  end

  local function FormatQtyCompact(n)
    n = n or 0
    if n >= 10000 then return string.format("%.0fk", n / 1000)
    elseif n >= 1000 then return string.format("%.1fk", n / 1000)
    else return tostring(n) end
  end

  local detFrame = CreateFrame("Frame", "ForeverSniperMarketDetailsFrame", UIParent, "BackdropTemplate")
  detFrame:SetSize(920, 520)
  detFrame:SetPoint("CENTER", 20, 10)
  detFrame:SetBackdrop(NS.FLAT_BACKDROP)
  if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(detFrame, "panel") end
  detFrame:SetBackdropColor(0.055, 0.062, 0.086, 0.98)
  detFrame:SetBackdropBorderColor(1, 1, 1, 0.08)
  detFrame:SetFrameStrata("DIALOG")
  detFrame:EnableMouse(true)
  detFrame:SetMovable(true)
  detFrame:RegisterForDrag("LeftButton")
  detFrame:SetScript("OnDragStart", detFrame.StartMoving)
  detFrame:SetScript("OnDragStop", function(self) self:StopMovingOrSizing() end)
  if NS.AttachDropShadow then NS.AttachDropShadow(detFrame, 10, 0.45) end
  detFrame:Hide()
  if UISpecialFrames then table.insert(UISpecialFrames, "ForeverSniperMarketDetailsFrame") end

  local detAccent = detFrame:CreateTexture(nil, "ARTWORK")
  detAccent:SetHeight(2)
  detAccent:SetPoint("TOPLEFT", 12, -1)
  detAccent:SetPoint("TOPRIGHT", -12, -1)
  detAccent:SetColorTexture(1, 1, 1, 1)
  detAccent:SetGradient("HORIZONTAL", CreateColor(0.95, 0.65, 0.05, 0.9), CreateColor(0.06, 0.73, 0.51, 0.85))

  local detTitle = detFrame:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
  detTitle:SetPoint("TOPLEFT", 20, -14)
  detTitle:SetText("|cfff59e0bGoblin Broker:|r |cfff8fafcДетальный просмотр рынка|r")

  local detSub = detFrame:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  detSub:SetPoint("LEFT", detTitle, "RIGHT", 12, -1)
  detSub:SetText("|cff38bdf8Полная таблица метрик Сканера|r")

  local detCloseX = NS.CreateFlatButton(nil, detFrame, 26, 26, "X")
  detCloseX:SetPoint("TOPRIGHT", -14, -12)
  detCloseX:SetColors({ 0.10, 0.115, 0.155, 0.75 }, { 0.55, 0.16, 0.20, 0.95 }, { 1, 1, 1, 0.06 }, { 0.78, 0.82, 0.90 })
  detCloseX:SetScript("OnClick", function() detFrame:Hide() end)

  -- 3 Airy KPI Summary Cards
  local function MakeDetKpi(xOff, w, label, accentR, accentG, accentB)
    local card = CreateFrame("Frame", nil, detFrame, "BackdropTemplate")
    card:SetSize(w, 52)
    card:SetPoint("TOPLEFT", xOff, -48)
    card:SetBackdrop(NS.FLAT_BACKDROP)
    if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(card, "panel") end
    card:SetBackdropColor(0.078, 0.088, 0.122, 1)
    card:SetBackdropBorderColor(accentR, accentG, accentB, 0.28)
    local lbl = card:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    lbl:SetPoint("TOPLEFT", 14, -9)
    lbl:SetText("|cff94a3b8" .. label .. "|r")
    local val = card:CreateFontString(nil, "OVERLAY", "GameFontNormal")
    val:SetPoint("BOTTOMLEFT", 14, 9)
    val:SetPoint("BOTTOMRIGHT", -12, 9)
    val:SetJustifyH("LEFT")
    val:SetWordWrap(false)
    val:SetText("—")
    card.val = val
    return card
  end

  local kpiReady = MakeDetKpi(20,  286, "ДОСТОВЕРНОСТЬ СПИСКА", 0.06, 0.73, 0.51)
  local kpiSnipe = MakeDetKpi(316, 288, "ЛУЧШАЯ ЦЕЛЬ СНАЙПА", 0.02, 0.71, 0.83)
  local kpiLiq   = MakeDetKpi(614, 286, "ТОП ЛИКВИДНОСТИ / РЕСЕТА", 0.95, 0.65, 0.05)

  -- Filter Bar inside Details Modal
  local detFilter = "list"
  local detSortCol, detSortAsc = 4, false
  local detFilterBtns = {}
  local DET_FILTERS = {
    { key = "list",  label = "Текущий список", w = 118 },
    { key = "all",   label = "Вся база",       w = 88 },
    { key = "ready", label = "Достоверные",    w = 102 },
    { key = "snipe", label = "Sniper 50+",     w = 90 },
    { key = "thin",  label = "Тонкий ресет",   w = 102 },
  }
  local function RefreshDetFilterBtns()
    for _, def in ipairs(DET_FILTERS) do
      local b = detFilterBtns[def.key]
      if b then
        if detFilter == def.key then
          b:SetColors({ 0.04, 0.28, 0.38, 1 }, { 0.06, 0.36, 0.48, 1 }, { 0.02, 0.71, 0.83, 0.70 }, { 0.94, 0.99, 1 })
        else
          b:SetColors({ 0.085, 0.098, 0.135, 1 }, { 0.13, 0.15, 0.21, 1 }, { 1, 1, 1, 0.06 }, { 0.68, 0.74, 0.84 })
        end
      end
    end
  end
  local dfx = 20
  for _, def in ipairs(DET_FILTERS) do
    local b = NS.CreateFlatButton(nil, detFrame, def.w, 24, def.label)
    b:SetPoint("TOPLEFT", dfx, -110)
    b:SetScript("OnClick", function()
      detFilter = def.key
      RefreshDetFilterBtns()
      if NS.RenderMarketDetailsFrame then NS.RenderMarketDetailsFrame() end
    end)
    detFilterBtns[def.key] = b
    dfx = dfx + def.w + 8
  end
  RefreshDetFilterBtns()

  -- Quick Search Box inside Market Details
  local detSearchQuery = ""
  local detSearch = CreateFrame("EditBox", nil, detFrame, "BackdropTemplate")
  if NS.StyleFlatBox then NS.StyleFlatBox(detSearch, 190, 24) end
  detSearch:SetPoint("TOPRIGHT", -20, -110)
  local detSearchPH = detSearch:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  detSearchPH:SetPoint("LEFT", 10, 0)
  detSearchPH:SetText("|cff64748bПоиск по названию...|r")
  detSearch:SetScript("OnTextChanged", function(self)
    local t = self:GetText() or ""
    detSearchQuery = t:lower()
    if t == "" then detSearchPH:Show() else detSearchPH:Hide() end
    if NS.RenderMarketDetailsFrame then NS.RenderMarketDetailsFrame() end
  end)

  -- Wide Table Container (clean borderless header + generous column gutters)
  local detBox = CreateFrame("Frame", nil, detFrame, "BackdropTemplate")
  detBox:SetPoint("TOPLEFT", 20, -144)
  detBox:SetPoint("BOTTOMRIGHT", -20, 54)
  detBox:SetBackdrop(NS.FLAT_BACKDROP)
  if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(detBox, "panel") end
  detBox:SetBackdropColor(0.072, 0.082, 0.114, 1)
  detBox:SetBackdropBorderColor(1, 1, 1, 0.06)

  local detHdr = CreateFrame("Frame", nil, detBox)
  detHdr:SetPoint("TOPLEFT", 8, -6)
  detHdr:SetPoint("TOPRIGHT", -8, -6)
  detHdr:SetHeight(24)

  local detHdrLine = detHdr:CreateTexture(nil, "ARTWORK")
  detHdrLine:SetHeight(1)
  detHdrLine:SetPoint("BOTTOMLEFT", 0, 0)
  detHdrLine:SetPoint("BOTTOMRIGHT", 0, 0)
  detHdrLine:SetColorTexture(1, 1, 1, 0.06)

  local detHdrLabels = {}
  local function MakeDetCol(idx, text, xOff, w, just, tipTitle, tipBody)
    local b = CreateFrame("Button", nil, detHdr)
    b:SetPoint("LEFT", xOff, 1)
    b:SetSize(w, 20)
    local fs = b:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    fs:SetAllPoints()
    fs:SetJustifyH(just or "RIGHT")
    fs:SetText("|cff94a3b8" .. text .. "|r")
    detHdrLabels[idx] = { fs = fs, base = text }
    if idx >= 2 then
      b:SetScript("OnClick", function()
        if detSortCol == idx then detSortAsc = not detSortAsc
        else detSortCol = idx; detSortAsc = false end
        if NS.RenderMarketDetailsFrame then NS.RenderMarketDetailsFrame() end
      end)
    end
    b:SetScript("OnEnter", function(self)
      if idx ~= detSortCol then fs:SetText("|cffe2e8f0" .. text .. "|r") end
      if GameTooltip then
        GameTooltip:SetOwner(self, "ANCHOR_TOP")
        GameTooltip:AddLine(tipTitle or text, 0.22, 0.74, 0.97)
        if tipBody then GameTooltip:AddLine(tipBody, 0.85, 0.90, 0.96, true) end
        if idx >= 2 then GameTooltip:AddLine("Клик: сортировать", 0.58, 0.66, 0.76) end
        GameTooltip:Show()
      end
    end)
    b:SetScript("OnLeave", function()
      if idx ~= detSortCol then fs:SetText("|cff94a3b8" .. text .. "|r") end
      if GameTooltip then GameTooltip:Hide() end
    end)
  end

  -- Spacious 860px column layout with generous breathing room & rich hover tooltips
  MakeDetCol(1,  "Товар",         6,   168, "LEFT",  "Товар", "Название предмета. ПКМ по строке добавляет в Снайпер (-12%).")
  MakeDetCol(2,  "Надёжн.",       184, 62,  "RIGHT", "Индекс достоверности (0–100%)", "Учитывает число замеров (40%), длительность наблюдения (30%) и свежесть данных (30%). ≥70% = надёжно.")
  MakeDetCol(3,  "Свеж.",         256, 48,  "RIGHT", "Свежесть замера", "Сколько времени прошло с последнего обновления стакана этого товара.")
  MakeDetCol(4,  "CLS",           314, 44,  "RIGHT", "Composite Liquidity Score (0–100)", "Комплексная ликвидность: скорость выкупа, глубина стакана, узкий спред, отсутствие бот-перевыставлений и проходимость стен.")
  MakeDetCol(5,  "Sniper",        368, 50,  "RIGHT", "Sniper Opportunity Score (0–100)", "Рейтинг цели для снайпинга: частота просадок, ожидаемый профит, окно жизни лота (анти-бот) и скорость отскока.")
  MakeDetCol(6,  "Пол (p1)",      430, 82,  "RIGHT", "Устойчивый рыночный пол", "Базовая цена стакана с защитой от 1–3 шт наживок.")
  MakeDetCol(7,  "Стены 5/10/15", 524, 106, "RIGHT", "Объём стен (+5% / +10% / +15%)", "Сколько штук лежит на АХ в пределах +5%, +10% и +15% от пола. Тонкие стены легко выкупать и ресетить.")
  MakeDetCol(8,  "Ресет +15%",    642, 74,  "RIGHT", "Цена ресета рынка (+15%)", "Сколько золота нужно, чтобы скупить все лоты до +15% от текущего пола.")
  MakeDetCol(9,  "Выкуп/ч",       726, 56,  "RIGHT", "Реальная скорость выкупа (шт/ч)", "Подтверждённый выкуп со стакана (с фильтрацией отмен и перевыставлений).")
  MakeDetCol(10, "Просадки",      790, 68,  "RIGHT", "Зафиксированные просадки (≤ -12%)", "Количество резких падений цены ниже -12% от базового пола за время наблюдения.")

  local detScroll = CreateFrame("ScrollFrame", "ForeverSniperMarketDetScroll", detBox, "UIPanelScrollFrameTemplate")
  detScroll:SetPoint("TOPLEFT", 8, -34)
  detScroll:SetPoint("BOTTOMRIGHT", -16, 8)
  local detSB = _G["ForeverSniperMarketDetScrollScrollBar"]
  if detSB then
    detSB:ClearAllPoints()
    detSB:SetPoint("TOPRIGHT", detBox, "TOPRIGHT", -5, -34)
    detSB:SetPoint("BOTTOMRIGHT", detBox, "BOTTOMRIGHT", -5, 8)
    detSB:SetWidth(4)
    local up = _G["ForeverSniperMarketDetScrollScrollBarScrollUpButton"]
    local dn = _G["ForeverSniperMarketDetScrollScrollBarScrollDownButton"]
    if up then up:SetAlpha(0); up:EnableMouse(false); up:SetHeight(1) end
    if dn then dn:SetAlpha(0); dn:EnableMouse(false); dn:SetHeight(1) end
    local th = detSB:GetThumbTexture()
    if th then th:SetColorTexture(0.02, 0.71, 0.83, 0.70); th:SetWidth(4) end
  end

  local detContent = CreateFrame("Frame", nil, detScroll)
  detContent:SetSize(860, 270)
  detScroll:SetScrollChild(detContent)

  local detEmpty = detBox:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  detEmpty:SetPoint("CENTER", 0, -10)
  detEmpty:SetText("|cff64748bНет данных для отображения|r")
  detEmpty:Hide()

  local detRows = {}
  local function GetDetRow(i)
    local row = detRows[i]
    if not row then
      row = CreateFrame("Button", nil, detContent, "BackdropTemplate")
      row:SetSize(860, 28)
      row:SetBackdrop(NS.FLAT_BACKDROP)
      if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(row, "pill") end
      row:RegisterForClicks("LeftButtonUp", "RightButtonUp")
      row.ico = row:CreateTexture(nil, "ARTWORK")
      row.ico:SetSize(18, 18); row.ico:SetPoint("LEFT", 6, 0); row.ico:SetTexCoord(0.08, 0.92, 0.08, 0.92)
      local function MkCell(xOff, w, just)
        local fs = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        fs:SetPoint("LEFT", xOff, 0); fs:SetWidth(w); fs:SetJustifyH(just or "RIGHT"); fs:SetWordWrap(false)
        return fs
      end
      row.name   = MkCell(30,  146, "LEFT")
      row.conf   = MkCell(184, 62,  "RIGHT")
      row.fresh  = MkCell(256, 48,  "RIGHT")
      row.cls    = MkCell(314, 44,  "RIGHT")
      row.sniper = MkCell(368, 50,  "RIGHT")
      row.floor  = MkCell(430, 82,  "RIGHT")
      row.walls  = MkCell(524, 106, "RIGHT")
      row.reset  = MkCell(642, 74,  "RIGHT")
      row.drain  = MkCell(726, 56,  "RIGHT")
      row.dips   = MkCell(790, 68,  "RIGHT")

      row:SetScript("OnClick", function(self, btn)
        if btn == "RightButton" and self.itemID then
          AddToSniperFromScanner(self.itemID, false)
        end
      end)
      row:SetScript("OnEnter", function(self)
        if self._baseBg then
          self:SetBackdropColor(self._baseBg[1] + 0.035, self._baseBg[2] + 0.038, self._baseBg[3] + 0.048, math.min(1, (self._baseBg[4] or 1) + 0.25))
        end
        if not GameTooltip or not self.itemID then return end
        GameTooltip:SetOwner(self, "ANCHOR_RIGHT")
        if GameTooltip.SetItemByID then GameTooltip:SetItemByID(self.itemID) end
        GameTooltip:AddLine(" ")
        GameTooltip:AddLine("ПКМ: добавить в Снайпер (-12% от пола)", 0.06, 0.85, 0.55)
        GameTooltip:Show()
      end)
      row:SetScript("OnLeave", function(self)
        if self._baseBg then self:SetBackdropColor(unpack(self._baseBg)) end
        if GameTooltip then GameTooltip:Hide() end
      end)
      detRows[i] = row
      if NS.ApplyModernFonts then NS.ApplyModernFonts(row) end
    end
    return row
  end

  local detHint = detFrame:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  detHint:SetPoint("BOTTOMLEFT", 16, 17)
  detHint:SetText("|cff64748bКлик по заголовку — сортировка · ПКМ по строке — добавить в Снайпер (-12%)|r")

  local detCloseBtn = NS.CreateFlatButton(nil, detFrame, 96, 26, "Закрыть")
  detCloseBtn:SetPoint("BOTTOMRIGHT", -16, 12)
  detCloseBtn:SetColors({ 0.08, 0.11, 0.17, 1 }, { 0.14, 0.19, 0.29, 1 }, { 0.20, 0.27, 0.38, 1 }, { 0.85, 0.90, 0.96 })
  detCloseBtn:SetScript("OnClick", function() detFrame:Hide() end)

  local detExportBtn = NS.CreateFlatButton(nil, detFrame, 146, 26, "Экспорт (Ctrl+C)")
  detExportBtn:SetPoint("RIGHT", detCloseBtn, "LEFT", -8, 0)
  detExportBtn:SetColors({ 0.04, 0.24, 0.34, 1 }, { 0.06, 0.34, 0.46, 1 }, { 0.02, 0.71, 0.83, 0.9 }, { 0.92, 0.99, 1 })
  detExportBtn:SetScript("OnClick", function()
    if NS.ExportLiquidityModal then NS.ExportLiquidityModal() end
  end)

  NS.RenderMarketDetailsFrame = function()
    if not detFrame:IsShown() then return end
    for idx, info in pairs(detHdrLabels) do
      if idx == detSortCol then
        info.fs:SetText("|cff38bdf8" .. info.base .. (detSortAsc and " ▲" or " ▼") .. "|r")
      else
        info.fs:SetText("|cff94a3b8" .. info.base .. "|r")
      end
    end

    local db = EnsureMarketDB()
    local pool = state.allItems or {}
    local nowSys = time and time() or 0

    -- Compute KPI cards over active pool / db
    local readyN, ageSum, ageCnt = 0, 0, 0
    local bestSnipeID, bestSnipeVal = nil, -1
    local bestLiqID, bestLiqVal = nil, -1
    for _, pid in ipairs(pool) do
      local pr = db[pid]
      if pr and type(pr) == "table" then
        local age = (pr.updatedAt and nowSys > 0) and math.max(0, nowSys - pr.updatedAt) or 999999
        if age < FRESH_OK_SEC then
          ageSum = ageSum + age
          ageCnt = ageCnt + 1
          if ComputeConfidence(pr, nowSys) >= 70 and (pr.scans or 0) >= 5 then readyN = readyN + 1 end
        end
      end
    end
    for id, r in pairs(db) do
      if type(r) == "table" then
        if (r.sniperScore or 0) > bestSnipeVal then bestSnipeVal = r.sniperScore or 0; bestSnipeID = id end
        if (r.cls or 0) > bestLiqVal then bestLiqVal = r.cls or 0; bestLiqID = id end
      end
    end
    local avgAgeTxt = ageCnt > 0 and (ageSum / ageCnt < 120 and string.format("%dс", math.floor(ageSum / ageCnt)) or string.format("%dм", math.floor(ageSum / ageCnt / 60))) or "—"
    kpiReady.val:SetText(string.format("|cff10b981%d/%d готово|r |cff64748b· ср. %s|r", readyN, #pool, avgAgeTxt))
    if bestSnipeID and bestSnipeVal > 0 then
      local _, snm = NS.GetItemVisuals(bestSnipeID)
      kpiSnipe.val:SetText(string.format("|cff38bdf8%d|r · %s", bestSnipeVal, snm or bestSnipeID))
    else
      kpiSnipe.val:SetText("|cff64748bСоберите данные...|r")
    end
    if bestLiqID and bestLiqVal > 0 then
      local _, lnm = NS.GetItemVisuals(bestLiqID)
      kpiLiq.val:SetText(string.format("|cfff59e0bCLS %d|r · %s", bestLiqVal, lnm or bestLiqID))
    else
      kpiLiq.val:SetText("|cff64748bСоберите данные...|r")
    end

    local keys = {}
    local function MatchesSearch(id)
      if not detSearchQuery or detSearchQuery == "" then return true end
      local _, nm = NS.GetItemVisuals(id)
      return (nm and nm:lower():find(detSearchQuery, 1, true) ~= nil) or tostring(id):find(detSearchQuery, 1, true) ~= nil
    end
    if detFilter == "list" then
      for _, id in ipairs(pool) do
        if MatchesSearch(id) then table.insert(keys, id) end
      end
    else
      for id, rec in pairs(db) do
        if type(rec) == "table" and MatchesSearch(id) then
          local keep = true
          if detFilter == "ready" then
            local age = (rec.updatedAt and nowSys > 0) and math.max(0, nowSys - rec.updatedAt) or 999999
            keep = (age < FRESH_OK_SEC and ComputeConfidence(rec, nowSys) >= 70 and (rec.scans or 0) >= 5)
          elseif detFilter == "snipe" then
            keep = (rec.sniperScore or 0) >= 50
          elseif detFilter == "thin" then
            keep = (rec.resetCost15 or 0) > 0 and (rec.wall15Qty or 0) <= 40
          end
          if keep then table.insert(keys, id) end
        end
      end
    end

    table.sort(keys, function(a, b)
      local ra, rb = db[a], db[b]
      local va, vb = 0, 0
      if detSortCol == 2 then va = ra and ComputeConfidence(ra, nowSys) or -1; vb = rb and ComputeConfidence(rb, nowSys) or -1
      elseif detSortCol == 3 then va = ra and (ra.updatedAt or 0) or 0; vb = rb and (rb.updatedAt or 0) or 0
      elseif detSortCol == 4 then va = ra and (ra.cls or 0) or -1; vb = rb and (rb.cls or 0) or -1
      elseif detSortCol == 5 then va = ra and (ra.sniperScore or 0) or -1; vb = rb and (rb.sniperScore or 0) or -1
      elseif detSortCol == 6 then va = ra and (ra.p2 or ra.p1) or 0; vb = rb and (rb.p2 or rb.p1) or 0
      elseif detSortCol == 7 then va = ra and (ra.wallQty or 0) or 0; vb = rb and (rb.wallQty or 0) or 0
      elseif detSortCol == 8 then va = ra and (ra.resetCost15 or 0) or 0; vb = rb and (rb.resetCost15 or 0) or 0
      elseif detSortCol == 9 then va = ra and (ra.vDrain or 0) or 0; vb = rb and (rb.vDrain or 0) or 0
      elseif detSortCol == 10 then va = ra and (ra.dipCount or 0) or 0; vb = rb and (rb.dipCount or 0) or 0
      end
      if va ~= vb then return detSortAsc and (va < vb) or (va > vb) end
      return a < b
    end)

    for _, r in ipairs(detRows) do r:Hide() end
    local y = 0
    for i, id in ipairs(keys) do
      local rec = db[id]
      local row = GetDetRow(i)
      row.itemID = id
      row:ClearAllPoints(); row:SetPoint("TOPLEFT", 0, -y)
      row._baseBg = { i % 2 == 1 and 0.092 or 0.075, i % 2 == 1 and 0.104 or 0.084, i % 2 == 1 and 0.142 or 0.118, i % 2 == 1 and 0.55 or 0.30 }
      row:SetBackdropColor(unpack(row._baseBg))
      row:SetBackdropBorderColor(0, 0, 0, 0)

      local icon, nm, r, g, b = NS.GetItemVisuals(id)
      row.ico:SetTexture(icon or 134400)
      row.name:SetText(nm or ("Item #" .. tostring(id)))
      row.name:SetTextColor(r or 0.9, g or 0.9, b or 0.9)

      if rec then
        local conf = ComputeConfidence(rec, nowSys)
        local _, ageShort, ageSec = FormatAgeBadge(rec.updatedAt, nowSys)
        local cCol = (conf >= 70 and ageSec < FRESH_OK_SEC) and "|cff10b981" or (conf >= 40 and "|cff38bdf8" or "|cff94a3b8")
        row.conf:SetText(string.format("%s%d%%|r", cCol, conf))
        local aCol = ageSec < FRESH_LIVE_SEC and "|cff10b981" or (ageSec < FRESH_OK_SEC and "|cff38bdf8" or (ageSec < STALE_SECONDS and "|cfff59e0b" or "|cfff43f5e"))
        row.fresh:SetText(aCol .. ageShort .. "|r")
        local cls = rec.cls or 0
        row.cls:SetText(string.format("%s%d|r", cls >= 70 and "|cff10b981" or (cls >= 45 and "|cfff59e0b" or "|cff94a3b8"), cls))
        local sn = rec.sniperScore or 0
        row.sniper:SetText(string.format("%s%d|r", sn >= 60 and "|cff38bdf8" or "|cff94a3b8", sn))
        local fp = rec.p2 or rec.p1 or 0
        row.floor:SetText(FormatCoinsCompact(fp))
        row.walls:SetText(string.format("|cffcbd5e1%s|r / |cff94a3b8%s|r / |cff64748b%s|r", FormatQtyCompact(rec.wallQty), FormatQtyCompact(rec.wall10Qty), FormatQtyCompact(rec.wall15Qty)))
        row.reset:SetText(FormatCoinsCompact(rec.resetCost15))
        row.drain:SetText((rec.vDrain or 0) > 0.5 and string.format("|cff10b981%.0f/ч|r", rec.vDrain) or "|cff64748b0/ч|r")
        if (rec.dipCount or 0) > 0 then
          row.dips:SetText(string.format("|cfffbbf24%d|r", rec.dipCount))
        else
          row.dips:SetText("|cff475569—|r")
        end
      else
        row.conf:SetText("|cff475569Сбор|r")
        row.fresh:SetText("|cff475569—|r")
        row.cls:SetText("|cff475569—|r")
        row.sniper:SetText("|cff475569—|r")
        row.floor:SetText("|cff475569—|r")
        row.walls:SetText("|cff475569—|r")
        row.reset:SetText("|cff475569—|r")
        row.drain:SetText("|cff475569—|r")
        row.dips:SetText("|cff475569—|r")
      end
      row:Show()
      y = y + 32
    end
    detContent:SetHeight(math.max(270, y))
    if #keys == 0 then detEmpty:Show() else detEmpty:Hide() end
    if detSB then if #keys <= 10 then detSB:Hide() else detSB:Show() end end
  end

  NS.OpenMarketDetailsFrame = function()
    detFrame:Show()
    NS.RenderMarketDetailsFrame()
  end
  NS.ToggleMarketDetailsFrame = function()
    if detFrame:IsShown() then detFrame:Hide() else NS.OpenMarketDetailsFrame() end
  end
  if NS.ApplyModernFonts then
    NS.ApplyModernFonts(scannerView)
    NS.ApplyModernFonts(detFrame)
  end

  NS.ExportLiquidityModal = function()
    local db = EnsureMarketDB()
    local nowSys = time and time() or 0
    local keys = {}
    for id, r in pairs(db) do if type(r) == "table" then table.insert(keys, id) end end
    table.sort(keys, function(a, b) return (db[a].cls or 0) > (db[b].cls or 0) end)
    local lines = { "LIQ;id;name;cls;sniperScore;floor;q1;spreadPct;wall5;wall10;wall15;resetCost15;drainPerHour;totalDepth;dipCount;dipDepthPct;dipDurSec;rebound;ageSec" }
    for _, id in ipairs(keys) do
      local rec = db[id]
      local _, nm = NS.GetItemVisuals(id)
      local ageSec = (rec.updatedAt and nowSys > 0) and math.max(0, nowSys - rec.updatedAt) or -1
      table.insert(lines, string.format("LIQ;%d;%s;%d;%d;%d;%d;%.1f;%d;%d;%d;%d;%.0f;%d;%d;%.1f;%.1f;%.2f;%d",
        id, (nm or tostring(id)):gsub(";", ","), rec.cls or 0, rec.sniperScore or 0,
        rec.p2 or rec.p1 or 0, rec.q1 or 0, rec.spreadPct or 0,
        rec.wallQty or 0, rec.wall10Qty or 0, rec.wall15Qty or 0, rec.resetCost15 or 0,
        rec.vDrain or 0, rec.totalDepth or 0,
        rec.dipCount or 0, rec.dipDepthAvg or 0, rec.dipDurAvg or 0, rec.reboundRatio or 0.96, ageSec))
    end
    if NS.OpenExportModal then
      NS.OpenExportModal("Экспорт Ликвидности АХ (Ctrl+C)", table.concat(lines, "\n"))
    end
  end
end
