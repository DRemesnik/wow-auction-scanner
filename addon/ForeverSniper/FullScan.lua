local ADDON_NAME, NS = ...
if not NS or not NS.f then return end

-- ============================================================================
-- FullScan: one-shot snapshot of the WHOLE auction house (not just the list).
-- Uses Blizzard's built-in bulk call C_AuctionHouse.ReplicateItems() (same one
-- the stock UI / Auctionator use). One call, read-only, no purchases, no
-- automation: 0% ban risk. Server-side cooldown is ~15 min.
-- Full session result -> NS.lastFullScan
-- Compact persistent snapshot -> ForeverSniperDB.fullScan
-- Items from the active list / watchlist are also fed into the live market DB.
-- ============================================================================
local state = NS.state
local TOP_K_TIERS = 20
local COOLDOWN_SEC = 900
local READ_CHUNK = 1500       -- lots read per frame (keeps FPS smooth)
local ANALYZE_CHUNK = 350     -- unique items analyzed/sorted per frame (zero end-freeze)
local SETTLE_SEC = 1.5        -- wait for the last REPLICATE_ITEM_LIST_UPDATE
local TIMEOUT_SEC = 15
local CALIB_MAX_AGE_SEC = 86400 -- ignore stale market entries (>24h) during auto-calibration
local MAX_SAVED_ITEMS = 2500  -- keep SavedVariables light for fast /reload & Desktop App

local run = nil               -- active scan context
local evFrame = CreateFrame("Frame")
local worker = CreateFrame("Frame")
worker:Hide()

local function SafeGetItemInfo(itemID)
  if C_Item and C_Item.GetItemInfo then return C_Item.GetItemInfo(itemID) end
  if GetItemInfo then return GetItemInfo(itemID) end
  return nil
end

local function Say(msg)
  if NS.ShowScannerToast then pcall(NS.ShowScannerToast, msg, 6) end
  if DEFAULT_CHAT_FRAME then DEFAULT_CHAT_FRAME:AddMessage("|cff38bdf8[Полный скан]|r " .. msg) end
end

local function Fmt(n)
  n = math.floor((tonumber(n) or 0) + 0.5)
  local g, s = math.floor(n / 10000), math.floor((n % 10000) / 100)
  return string.format("%dg %ds", g, s)
end

-- Same robust-floor / wall logic as MarketScanner.OnScannerCommodity
local function Analyze(tiers, depth)
  table.sort(tiers, function(a, b) return a.p < b.p end)
  local tiersData, p1, q1, p2Raw = {}, nil, 0, nil
  for i = 1, math.min(#tiers, TOP_K_TIERS) do
    local t = tiers[i]
    if not p1 then
      p1 = t.p
      q1 = t.q
    elseif not p2Raw and t.p > p1 then
      p2Raw = t.p
    end
    tiersData[#tiersData + 1] = t
  end
  if not p1 then return nil end
  local minAnchorQty = (depth <= 5) and 1 or math.min(10, math.max(3, math.floor(depth * 0.03)))
  local cumQ, robust = 0, p2Raw or p1
  for _, t in ipairs(tiersData) do
    cumQ = cumQ + t.q
    if cumQ >= minAnchorQty then robust = t.p; break end
  end
  local w5, w10, w15, reset15 = 0, 0, 0, 0
  for _, t in ipairs(tiersData) do
    if t.p <= robust * 1.05 then w5 = w5 + t.q end
    if t.p <= robust * 1.10 then w10 = w10 + t.q end
    if t.p <= robust * 1.15 then
      w15 = w15 + t.q
      reset15 = reset15 + t.p * t.q
    end
  end
  local spread = (robust > p1) and ((robust - p1) / p1 * 100) or 0
  return {
    p1 = p1, q1 = q1, p2 = robust, depth = depth, tiers = #tiers,
    w5 = w5, w10 = w10, w15 = w15, reset15 = reset15, spread = spread,
  }
end

local function Abort(reason, restoreCooldown)
  worker:Hide()
  worker:SetScript("OnUpdate", nil)
  evFrame:UnregisterAllEvents()
  local r = run
  run = nil
  if restoreCooldown and r then
    ForeverSniperDB.fullScanLastAt = r.prevLastAt or 0
  end
  state.fullScanBusy = false
  Say("|cfff43f5e" .. (reason or "Ошибка") .. "|r")
  if NS.UpdateStatus then pcall(NS.UpdateStatus) end
  if NS.RefreshScannerFooter then pcall(NS.RefreshScannerFooter) end
end

local function FinalizeResults(r)
  worker:Hide()
  worker:SetScript("OnUpdate", nil)
  evFrame:UnregisterAllEvents()
  run = nil

  local now = time and time() or 0
  local fullItems = r.itemsOut
  local nItems = r.nItemsOut

  -- Keep complete full scan in RAM for the session (/gbfull top & UI)
  NS.lastFullScan = {
    ts = now,
    lots = r.lots,
    incompleteLots = r.incompleteLots or 0,
    items = fullItems,
    itemsCount = nItems,
    mode = r.resolvedMode,
    calibrated = r.calibrated,
  }

  -- Classify whole AH into adaptive tiers by GOLD volume (p2 * depth) so arrows/junk stay Tier 0
  local wanted = {}
  for _, id in ipairs(state.allItems or {}) do wanted[id] = true end
  for id in pairs(ForeverSniperDB.watchlist or {}) do wanted[id] = true end

  local passiveCnt, activeCands = 0, {}
  local computeTier = NS.ComputeTargetScans
  for id, a in pairs(fullItems) do
    local tScans, tier = 1, 0
    if computeTier then
      tScans, tier = computeTier(a)
    end
    local volG = ((a.p2 or a.p1 or 0) * (a.depth or 0)) / 10000
    if tier == 0 and not wanted[id] then
      passiveCnt = passiveCnt + 1
    else
      activeCands[#activeCands + 1] = {
        id = id,
        prio = (wanted[id] and 10000000 or 0) + (tier * 500000) + math.min(400000, volG * 10),
        tier = tier,
        tScans = tScans,
      }
    end
  end
  table.sort(activeCands, function(x, y) return x.prio > y.prio end)

  -- Build Top-80 highest gold-volume active markets across the whole AH (~10-12 min full liquidity check)
  local adaptivePool, adaptiveSet = {}, {}
  local maxPool = math.min(#activeCands, 80)
  for i = 1, maxPool do
    local cid = activeCands[i].id
    adaptivePool[#adaptivePool + 1] = cid
    adaptiveSet[cid] = true
  end
  state.adaptivePool = adaptivePool
  state.adaptiveActive = (#adaptivePool > 0)

  -- Feed list/watchlist + adaptive active pool into the live market DB (Stage 1 instantly done)
  local fed = 0
  if NS.UpdateMarketMetrics then
    for _, id in ipairs(adaptivePool) do
      local a = fullItems[id]
      if a then
        fed = fed + 1
        NS.UpdateMarketMetrics(id, a.p1, a.q1, a.p2, a.depth, a.tiers, a.w5, a.spread, a.w10, a.w15, a.reset15)
      end
    end
  end

  if NS.RecordHourlyCoverage then
    NS.RecordHourlyCoverage(now, nItems, true)
  end
  local cov24 = NS.GetCoverage24h and select(1, NS.GetCoverage24h(now)) or 1

  -- Persist a compact snapshot to SavedVariables (keeps /reload & Desktop App fast)
  local savedItems, savedCount = {}, 0
  for id in pairs(adaptiveSet) do
    if fullItems[id] then
      savedItems[id] = fullItems[id]
      savedCount = savedCount + 1
    end
  end
  if savedCount < MAX_SAVED_ITEMS then
    local extra = {}
    for id, a in pairs(fullItems) do
      if not savedItems[id] and (a.depth or 0) >= 2 then
        extra[#extra + 1] = { id = id, depth = a.depth or 0 }
      end
    end
    table.sort(extra, function(x, y) return x.depth > y.depth end)
    local limit = math.min(#extra, MAX_SAVED_ITEMS - savedCount)
    for i = 1, limit do
      local id = extra[i].id
      savedItems[id] = fullItems[id]
      savedCount = savedCount + 1
    end
  end

  ForeverSniperDB.fullScan = {
    ts = now,
    lots = r.lots,
    items = savedItems,
    itemsCount = nItems,
    savedCount = savedCount,
    passiveCount = passiveCnt,
    activePoolCount = #adaptivePool,
    activePool = adaptivePool,
    mode = r.resolvedMode,
    calibrated = r.calibrated,
  }
  ForeverSniperDB.fullScanLastAt = now
  state.fullScanBusy = false
  if NS.UpdateStatus then pcall(NS.UpdateStatus) end

  local incNote = (r.incompleteLots or 0) > 0 and string.format(" (неполн.: %d)", r.incompleteLots) or ""
  Say(string.format(
    "|cff10b981Срез АХ готов:|r %d лотов%s, %d предм. (пассив/мусор: %d · Топ-актив по золоту: %d · сутки: %d/24ч).",
    r.lots, incNote, nItems, passiveCnt, #adaptivePool, cov24
  ))
  if NS.SetScannerFilter then
    pcall(NS.SetScannerFilter, "whole")
  else
    if NS.RefreshScannerFooter then pcall(NS.RefreshScannerFooter) end
    if NS.RenderInlineRadar then pcall(NS.RenderInlineRadar) end
  end

  -- Seamless 1-click flow: automatically continue into Stage 2 (Top-80 liquidity check)
  if r.chainStage2 and state.ahOpen and #adaptivePool > 0 and not ForeverSniperDB.autoScan and NS.ToggleScan then
    pcall(NS.ToggleScan)
  end
end

local function BeginAnalyzePhase(r)
  local now = time and time() or 0
  local mode = r.requestedMode
  local calibrated = 0
  if mode == "auto" then
    local votesTotal, votesUnit = 0, 0
    local live = ForeverSniperDB.market or {}
    for id, m in pairs(r.multi) do
      local rec = live[id]
      local age = (rec and (rec.updatedAt or 0) > 0 and now > 0) and (now - rec.updatedAt) or 999999
      if rec and (rec.p1 or 0) > 0 and age <= CALIB_MAX_AGE_SEC and m.minTotal ~= m.minUnit then
        local dT = math.abs(math.log(m.minTotal / rec.p1))
        local dU = math.abs(math.log(m.minUnit / rec.p1))
        if dT < dU then votesTotal = votesTotal + 1 elseif dU < dT then votesUnit = votesUnit + 1 end
      end
    end
    calibrated = votesTotal + votesUnit
    -- Verified on WoW: Forever EU: GetReplicateItemInfo reports buyoutPrice per full stack ("total")
    mode = (votesUnit > votesTotal) and "unit" or "total"
  end

  r.resolvedMode = mode
  r.calibrated = calibrated
  r.phase = "analyze"
  r.aggIds = {}
  for id in pairs(r.agg) do r.aggIds[#r.aggIds + 1] = id end
  r.aggIdx = 0
  r.itemsOut = {}
  r.nItemsOut = 0
end

local function StartProcessing()
  if not run or run.processing then return end
  if not state.ahOpen then
    Abort("Окно аукциона закрыто", true)
    return
  end
  local n = C_AuctionHouse.GetNumReplicateItems and C_AuctionHouse.GetNumReplicateItems() or 0
  if n <= 0 then return end

  run.processing = true
  run.phase = "read"
  run.total = n
  run.idx = 0
  run.lots = 0
  run.incompleteLots = 0
  run.requestedMode = ForeverSniperDB.fullScanPriceMode or "auto"
  run.dualAgg = (run.requestedMode == "auto")
  run.agg = {}   -- [itemID] = dualAgg ? { byTotal={}, byUnit={} } : { byPrice={} }
  run.multi = {} -- [itemID] = { minTotal, minUnit } for count > 1 lots (auto-calibration)

  Say(string.format("Получено %d лотов, обработка...", n))
  worker:Show()
  worker:SetScript("OnUpdate", function()
    if not run then
      worker:Hide()
      worker:SetScript("OnUpdate", nil)
      return
    end
    if not state.ahOpen then
      Abort("Окно аукциона закрыто во время обработки", false)
      return
    end

    if run.phase == "read" then
      local last = math.min(run.total, run.idx + READ_CHUNK)
      -- IMPORTANT: C_AuctionHouse.GetReplicateItemInfo uses 0-based indices [0 .. total-1]
      for i = run.idx, last - 1 do
        local _, _, count, _, _, _, _, _, _, buyout, _, _, _, _, _, _, itemID, hasAllInfo =
          C_AuctionHouse.GetReplicateItemInfo(i)
        if hasAllInfo == false then
          run.incompleteLots = run.incompleteLots + 1
        end
        if itemID and count and count > 0 and buyout and buyout > 0 then
          run.lots = run.lots + 1
          local uT = math.max(1, math.floor(buyout / count + 0.5))
          if run.dualAgg then
            local it = run.agg[itemID]
            if not it then it = { byTotal = {}, byUnit = {} }; run.agg[itemID] = it end
            it.byTotal[uT] = (it.byTotal[uT] or 0) + count
            it.byUnit[buyout] = (it.byUnit[buyout] or 0) + count
            if count > 1 then
              local m = run.multi[itemID]
              if not m then
                run.multi[itemID] = { minTotal = uT, minUnit = buyout }
              else
                if uT < m.minTotal then m.minTotal = uT end
                if buyout < m.minUnit then m.minUnit = buyout end
              end
            end
          else
            local it = run.agg[itemID]
            if not it then it = {}; run.agg[itemID] = it end
            local price = (run.requestedMode == "total") and uT or buyout
            it[price] = (it[price] or 0) + count
          end
        end
      end
      run.idx = last
      if last >= run.total then
        BeginAnalyzePhase(run)
      end
    elseif run.phase == "analyze" then
      local totalIds = #run.aggIds
      local last = math.min(totalIds, run.aggIdx + ANALYZE_CHUNK)
      for k = run.aggIdx + 1, last do
        local id = run.aggIds[k]
        local it = run.agg[id]
        local priceMap = run.dualAgg and ((run.resolvedMode == "unit") and it.byUnit or it.byTotal) or it
        local tiers, depth = {}, 0
        for price, q in pairs(priceMap) do
          tiers[#tiers + 1] = { p = price, q = q }
          depth = depth + q
        end
        local a = Analyze(tiers, depth)
        if a then
          run.nItemsOut = run.nItemsOut + 1
          run.itemsOut[id] = a
        end
        run.agg[id] = nil -- release memory progressively
      end
      run.aggIdx = last
      if last >= totalIds then
        FinalizeResults(run)
      end
    end
  end)
end

local function OnEvent(_, event)
  if event == "AUCTION_HOUSE_CLOSED" then
    if run then
      Abort("Окно аукциона закрыто — полный скан отменён", not run.processing)
    end
    return
  end
  if event ~= "REPLICATE_ITEM_LIST_UPDATE" or not run or run.processing then return end
  -- The event can fire several times while the list streams in; wait for it to settle
  run.settleToken = (run.settleToken or 0) + 1
  local token = run.settleToken
  if C_Timer and C_Timer.After then
    C_Timer.After(SETTLE_SEC, function()
      if run and run.settleToken == token then StartProcessing() end
    end)
  else
    StartProcessing()
  end
end
evFrame:SetScript("OnEvent", OnEvent)

NS.GetFullScanCooldown = function()
  local now = time and time() or 0
  local wait = COOLDOWN_SEC - (now - (ForeverSniperDB.fullScanLastAt or 0))
  return wait > 0 and wait or 0
end

NS.AbortFullScan = function()
  if run then
    Abort("Полный скан остановлен пользователем", not run.processing)
  end
end

NS.StartFullScan = function(chainStage2)
  if run then Say("Полный скан уже выполняется"); return end
  if not state.ahOpen then Say("Откройте окно аукциона"); return end
  if not (C_AuctionHouse and C_AuctionHouse.ReplicateItems) then
    Say("|cfff43f5eAPI ReplicateItems недоступен в этом клиенте|r"); return
  end
  local now = time and time() or 0
  local wait = COOLDOWN_SEC - (now - (ForeverSniperDB.fullScanLastAt or 0))
  if wait > 0 then
    Say(string.format("Сервер разрешает полный скан раз в 15 мин. Подождите ещё %dм %dс",
      math.floor(wait / 60), wait % 60))
    return
  end
  if C_AuctionHouse.IsThrottledMessageSystemReady and not C_AuctionHouse.IsThrottledMessageSystemReady() then
    Say("Аукцион занят (throttle) — повторите через пару секунд"); return
  end
  -- Stop the per-item scanner so queries don't collide with the bulk request
  if ForeverSniperDB.autoScan and NS.ToggleScan then pcall(NS.ToggleScan) end

  local prevLastAt = ForeverSniperDB.fullScanLastAt or 0
  run = { startedAt = GetTime and GetTime() or 0, prevLastAt = prevLastAt, chainStage2 = chainStage2 and true or false }
  state.fullScanBusy = true
  evFrame:RegisterEvent("REPLICATE_ITEM_LIST_UPDATE")
  evFrame:RegisterEvent("AUCTION_HOUSE_CLOSED")
  ForeverSniperDB.fullScanLastAt = now
  C_AuctionHouse.ReplicateItems()
  Say("Запрошен весь аукцион, ожидание данных сервера...")
  if C_Timer and C_Timer.After then
    local myRun = run
    C_Timer.After(TIMEOUT_SEC, function()
      if run == myRun and not run.processing then
        local cachedN = C_AuctionHouse.GetNumReplicateItems and C_AuctionHouse.GetNumReplicateItems() or 0
        if cachedN > 0 then
          StartProcessing()
          return
        end
        local wantChain = myRun.chainStage2
        local ap = state.adaptivePool
        if (not ap or #ap == 0) and ForeverSniperDB.fullScan and type(ForeverSniperDB.fullScan.activePool) == "table" then
          ap = ForeverSniperDB.fullScan.activePool
          state.adaptivePool = ap
        end
        if wantChain and state.ahOpen and ap and #ap > 0 then
          state.adaptiveActive = true
          Abort("Серверный КД на срез АХ (15 мин) — переходим сразу к замеру спроса Топ-" .. #ap, true)
          if not ForeverSniperDB.autoScan and NS.ToggleScan then
            pcall(NS.ToggleScan)
          end
        else
          Abort("Сервер не ответил за " .. TIMEOUT_SEC .. "с (возможен 15-мин КД среза АХ)", true)
        end
      end
    end)
  end
  if NS.UpdateStatus then pcall(NS.UpdateStatus) end
  if NS.RefreshScannerFooter then pcall(NS.RefreshScannerFooter) end
end

-- /gbfull [top|mode auto|unit|total]
SLASH_FOREVERFULLSCAN1 = "/gbfull"
SlashCmdList["FOREVERFULLSCAN"] = function(msg)
  msg = (msg or ""):lower()
  local cmd, arg = msg:match("^(%S*)%s*(%S*)")
  if cmd == "mode" and (arg == "auto" or arg == "unit" or arg == "total") then
    ForeverSniperDB.fullScanPriceMode = arg
    Say("Режим цен: " .. arg)
  elseif cmd == "list" then
    state.adaptiveActive = false
    Say("Переключено обратно на ваш обычный список шаблона.")
    if NS.RefreshScannerFooter then pcall(NS.RefreshScannerFooter) end
  elseif cmd == "top" then
    local fs = NS.lastFullScan or ForeverSniperDB.fullScan
    if not fs or not fs.items then Say("Нет данных — сначала выполните полный скан"); return end
    local rows = {}
    for id, a in pairs(fs.items) do
      if a.depth >= 5 and a.tiers >= 3 and a.p2 > a.p1 and a.p1 * a.q1 >= 1000 then
        rows[#rows + 1] = { id = id, gap = (a.p2 - a.p1) / a.p1, a = a }
      end
    end
    table.sort(rows, function(x, y) return x.gap > y.gap end)
    Say(string.format("Топ-15 по разрыву пол→2-й уровень (скан от %s):", date and date("%H:%M", fs.ts) or "?"))
    for i = 1, math.min(15, #rows) do
      local r = rows[i]
      local link = select(2, SafeGetItemInfo(r.id)) or ("item:" .. r.id)
      DEFAULT_CHAT_FRAME:AddMessage(string.format("  %s  %s → %s (+%d%%), q1=%d, глубина %d",
        link, Fmt(r.a.p1), Fmt(r.a.p2), math.floor(r.gap * 100 + 0.5), r.a.q1, r.a.depth))
    end
  else
    NS.StartFullScan(true)
  end
end

-- Single Hero CTA now lives natively in MarketScanner.lua (no extra 3rd button clutter).
if NS.RefreshScannerFooter then pcall(NS.RefreshScannerFooter) end
