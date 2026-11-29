local ADDON_NAME, NS = ...
local f = NS.f
local state = NS.state
if not f or not state then return end

-- ============================================================================
-- GOBLIN BROKER: VENDOR & DISENCHANT ARBITRAGE SCANNER (v3.1.0)
-- 100% Blizzard ToS Compliant: strictly read-only Browse scan + manual 1-click search
-- ============================================================================

-- Classic Era / Forever Enchanting reagent fallback prices (copper) used only if not yet scanned in ForeverSniperDB.market
local REAGENT_FALLBACK = {
  [10940] = 600,    -- Strange Dust
  [11083] = 1800,   -- Soul Dust
  [11137] = 2200,   -- Vision Dust
  [11176] = 3500,   -- Dream Dust
  [16204] = 8500,   -- Illusion Dust
  [10938] = 2500,   -- Lesser Magic Essence
  [10939] = 7500,   -- Greater Magic Essence
  [10998] = 4500,   -- Lesser Astral Essence
  [11082] = 13500,  -- Greater Astral Essence
  [11134] = 6000,   -- Lesser Mystic Essence
  [11135] = 18000,  -- Greater Mystic Essence
  [11174] = 9000,   -- Lesser Nether Essence
  [11175] = 27000,  -- Greater Nether Essence
  [16202] = 16000,  -- Lesser Eternal Essence
  [16203] = 48000,  -- Greater Eternal Essence
  [10978] = 4000,   -- Small Glimmering Shard
  [11084] = 12000,  -- Large Glimmering Shard
  [11138] = 9000,   -- Small Glowing Shard
  [11139] = 18000,  -- Large Glowing Shard
  [11177] = 12000,  -- Small Radiant Shard
  [11178] = 32000,  -- Large Radiant Shard
  [14343] = 15000,  -- Small Brilliant Shard
  [14344] = 45000,  -- Large Brilliant Shard
  [20725] = 35000,  -- Nexus Crystal (Epic DE)
}

local function GetReagentPrice(itemID)
  local db = ForeverSniperDB and ForeverSniperDB.market
  local rec = db and db[itemID]
  if rec then
    if (tonumber(rec.p1) or 0) > 0 then return tonumber(rec.p1) end
    if (tonumber(rec.p2) or 0) > 0 then return tonumber(rec.p2) end
  end
  return REAGENT_FALLBACK[itemID] or 0
end

-- Returns net expected Disenchant value (after 5% AH fee) for Classic/Forever Uncommon/Rare Armor & Weapons
local function ComputeExpectedDE(itemID, itemLink)
  local _, _, quality, ilvl, _, _, _, _, equipLoc, _, sellPrice, classID = GetItemInfo(itemLink or itemID)
  if not quality or not ilvl or not classID then return 0, tonumber(sellPrice) or 0 end
  sellPrice = tonumber(sellPrice) or 0
  if classID ~= 2 and classID ~= 4 then return 0, sellPrice end -- Only Weapons (2) & Armor (4)
  if equipLoc == "INVTYPE_BODY" or equipLoc == "INVTYPE_TABARD" then return 0, sellPrice end

  local isWeapon = (classID == 2)
  local gross = 0

  if quality == 2 then -- Uncommon (Green)
    local pDust = isWeapon and 0.20 or 0.75
    local pEss  = isWeapon and 0.75 or 0.20
    local pShd  = 0.05
    if ilvl <= 15 then
      gross = pDust * 1.5 * GetReagentPrice(10940) + pEss * 1.5 * GetReagentPrice(10938)
    elseif ilvl <= 20 then
      gross = pDust * 2.5 * GetReagentPrice(10940) + pEss * 1.5 * GetReagentPrice(10939) + pShd * GetReagentPrice(10978)
    elseif ilvl <= 25 then
      gross = pDust * 4.5 * GetReagentPrice(10940) + pEss * 1.5 * GetReagentPrice(10998) + pShd * GetReagentPrice(10978)
    elseif ilvl <= 30 then
      gross = pDust * 1.5 * GetReagentPrice(11083) + pEss * 1.5 * GetReagentPrice(11082) + pShd * GetReagentPrice(11084)
    elseif ilvl <= 35 then
      gross = pDust * 3.5 * GetReagentPrice(11083) + pEss * 1.5 * GetReagentPrice(11134) + pShd * GetReagentPrice(11138)
    elseif ilvl <= 40 then
      gross = pDust * 1.5 * GetReagentPrice(11137) + pEss * 1.5 * GetReagentPrice(11135) + pShd * GetReagentPrice(11139)
    elseif ilvl <= 45 then
      gross = pDust * 3.5 * GetReagentPrice(11137) + pEss * 1.5 * GetReagentPrice(11174) + pShd * GetReagentPrice(11177)
    elseif ilvl <= 50 then
      gross = pDust * 1.5 * GetReagentPrice(11176) + pEss * 1.5 * GetReagentPrice(11175) + pShd * GetReagentPrice(11178)
    elseif ilvl <= 55 then
      gross = pDust * 3.5 * GetReagentPrice(11176) + pEss * 1.5 * GetReagentPrice(16202) + pShd * GetReagentPrice(14343)
    else
      gross = pDust * 3.5 * GetReagentPrice(16204) + pEss * 1.5 * GetReagentPrice(16203) + pShd * GetReagentPrice(14344)
    end
  elseif quality == 3 then -- Rare (Blue)
    if ilvl <= 25 then gross = GetReagentPrice(10978)
    elseif ilvl <= 30 then gross = GetReagentPrice(11084)
    elseif ilvl <= 35 then gross = GetReagentPrice(11138)
    elseif ilvl <= 40 then gross = GetReagentPrice(11139)
    elseif ilvl <= 45 then gross = GetReagentPrice(11177)
    elseif ilvl <= 50 then gross = GetReagentPrice(11178)
    elseif ilvl <= 55 then gross = GetReagentPrice(14343)
    else gross = GetReagentPrice(14344) end
  elseif quality == 4 then -- Epic (Classic/Forever: Nexus Crystal or Large Brilliant Shard)
    if ilvl >= 56 then gross = GetReagentPrice(20725)
    elseif ilvl >= 46 then gross = GetReagentPrice(14344)
    else gross = GetReagentPrice(11178) end
  end

  return math.floor(gross * 0.95), sellPrice
end
NS.ComputeExpectedDE = ComputeExpectedDE

-- Tooltip enhancement: show Vendor + Net Disenchant Value on Uncommon/Rare gear
if GameTooltip and GameTooltip.HasScript and GameTooltip:HasScript("OnTooltipSetItem") and GameTooltip.HookScript then
  GameTooltip:HookScript("OnTooltipSetItem", function(tt)
    local _, link = tt:GetItem()
    if not link then return end
    local itemID = tonumber(link:match("item:(%d+)"))
    if not itemID then return end
    local deNet, vendor = ComputeExpectedDE(itemID, link)
    if deNet > 0 then
      local fmt = NS.FormatCoins or function(c) return tostring(c) .. "c" end
      tt:AddDoubleLine("|cfff59e0bGoblin Broker · Распыл (нетто):|r", "|cff38bdf8" .. fmt(deNet) .. "|r")
      if vendor > 0 and vendor > deNet then
        tt:AddDoubleLine("|cff94a3b8Выгоднее вендору:|r", "|cff10b981" .. fmt(vendor) .. "|r")
      end
    end
  end)
end

-- ============================================================================
-- MODERN OBSIDIAN MODAL: VENDOR & DISENCHANT ARBITRAGE SCANNER
-- ============================================================================
if not NS.CreateFlatButton or not NS.FLAT_BACKDROP then return end

local arbFrame = CreateFrame("Frame", "ForeverSniperArbitrageFrame", UIParent, "BackdropTemplate")
arbFrame:SetSize(760, 448)
arbFrame:SetPoint("CENTER", 0, 20)
arbFrame:SetFrameStrata("DIALOG")
arbFrame:SetMovable(true)
arbFrame:EnableMouse(true)
arbFrame:RegisterForDrag("LeftButton")
arbFrame:SetScript("OnDragStart", arbFrame.StartMoving)
arbFrame:SetScript("OnDragStop", arbFrame.StopMovingOrSizing)
arbFrame:SetBackdrop(NS.FLAT_BACKDROP)
if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(arbFrame, "panel") end
arbFrame:SetBackdropColor(0.055, 0.064, 0.090, 0.98)
arbFrame:SetBackdropBorderColor(0.06, 0.74, 0.92, 0.55)
arbFrame:Hide()
if UISpecialFrames then table.insert(UISpecialFrames, "ForeverSniperArbitrageFrame") end

local arbTitle = arbFrame:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
arbTitle:SetPoint("TOPLEFT", 18, -14)
arbTitle:SetText("|cfff59e0bАрбитраж:|r |cfff8fafcДешевле вендора и распыления|r")

local arbSub = arbFrame:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
arbSub:SetPoint("TOPLEFT", 18, -34)
arbSub:SetText("|cff94a3b8Быстрый скан Брони и Оружия (без 15-мин КД) · 100% легально (ручная покупка)|r")

local arbClose = NS.CreateFlatButton(nil, arbFrame, 26, 26, "X")
arbClose:SetPoint("TOPRIGHT", -12, -12)
arbClose:SetScript("OnClick", function() arbFrame:Hide() end)

-- Filter Row + Scan CTA
local arbFilter = "all"
local arbResults = {}
local arbScanning = false
local arbQueue = {}
local arbRows = {}

local filterWrap = CreateFrame("Frame", nil, arbFrame)
filterWrap:SetPoint("TOPLEFT", 18, -58)
filterWrap:SetPoint("TOPRIGHT", -18, -58)
filterWrap:SetHeight(28)

local fBtns = {}
local F_DEFS = {
  { key = "all",    label = "Все находки", w = 104 },
  { key = "vendor", label = "Вендор (0% риск)", w = 128 },
  { key = "de",     label = "Распыл (DE)", w = 108 },
}

local RenderArbRows
local function RefreshArbFilters()
  for _, d in ipairs(F_DEFS) do
    local b = fBtns[d.key]
    if b then
      if arbFilter == d.key then
        b:SetColors({ 0.04, 0.22, 0.32, 1 }, { 0.06, 0.30, 0.42, 1 }, { 0.06, 0.74, 0.92, 0.95 }, { 0.92, 0.98, 1 })
      else
        b:SetColors({ 0.07, 0.09, 0.14, 1 }, { 0.11, 0.14, 0.20, 1 }, { 1, 1, 1, 0.08 }, { 0.65, 0.74, 0.85 })
      end
    end
  end
end

local fx = 0
for _, d in ipairs(F_DEFS) do
  local b = NS.CreateFlatButton(nil, filterWrap, d.w, 24, d.label)
  b:SetPoint("LEFT", fx, 0)
  b:SetScript("OnClick", function()
    arbFilter = d.key
    RefreshArbFilters()
    if RenderArbRows then RenderArbRows() end
  end)
  fBtns[d.key] = b
  fx = fx + d.w + 6
end
RefreshArbFilters()

local arbStatus = filterWrap:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
arbStatus:SetPoint("RIGHT", -206, 0)
arbStatus:SetJustifyH("RIGHT")
arbStatus:SetText("|cff64748bГотов к скану|r")

local arbScanBtn = NS.CreateFlatButton(nil, filterWrap, 196, 26, "СКАНИРОВАТЬ ВЕНДОР / РАСПЫЛ")
arbScanBtn:SetPoint("RIGHT", 0, 0)
arbScanBtn:SetColors({ 0.04, 0.15, 0.22, 1 }, { 0.06, 0.22, 0.32, 1 }, { 0.06, 0.74, 0.92, 0.88 }, { 0.88, 0.97, 1 })

-- Table Header (shifted slightly down to make room for sleek progress bar)
local progWrap = CreateFrame("Frame", nil, arbFrame, "BackdropTemplate")
progWrap:SetPoint("TOPLEFT", 18, -90)
progWrap:SetPoint("TOPRIGHT", -18, -90)
progWrap:SetHeight(24)
progWrap:SetBackdrop(NS.FLAT_BACKDROP)
progWrap:SetBackdropColor(0.06, 0.075, 0.11, 1)
progWrap:SetBackdropBorderColor(1, 1, 1, 0.06)

local progTrack = progWrap:CreateTexture(nil, "ARTWORK")
progTrack:SetPoint("BOTTOMLEFT", 6, 4)
progTrack:SetPoint("BOTTOMRIGHT", -6, 4)
progTrack:SetHeight(4)
progTrack:SetColorTexture(0.11, 0.15, 0.22, 1)

local progFill = progWrap:CreateTexture(nil, "OVERLAY")
progFill:SetPoint("BOTTOMLEFT", 6, 4)
progFill:SetHeight(4)
progFill:SetWidth(1)
progFill:SetColorTexture(0.06, 0.74, 0.92, 0.95)
progFill:Hide()

local progLabel = progWrap:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
progLabel:SetPoint("TOPLEFT", 8, -3)
progLabel:SetJustifyH("LEFT")
progLabel:SetText("|cff64748bНажмите «СКАНИРОВАТЬ ВЕНДОР / РАСПЫЛ» для поиска выгодных лотов|r")

local progPct = progWrap:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
progPct:SetPoint("TOPRIGHT", -8, -3)
progPct:SetJustifyH("RIGHT")
progPct:SetText("|cff64748b0%|r")

local function SetArbProgress(pct, leftText, isDone)
  local p = math.max(0, math.min(100, math.floor((tonumber(pct) or 0) + 0.5)))
  local fullW = math.max(10, (progWrap:GetWidth() or 724) - 12)
  if p > 0 then
    progFill:Show()
    progFill:SetWidth(math.max(2, fullW * (p / 100)))
    if isDone then
      progFill:SetColorTexture(0.06, 0.76, 0.52, 0.95)
    else
      progFill:SetColorTexture(0.06, 0.74, 0.92, 0.95)
    end
  else
    progFill:Hide()
  end
  if leftText then progLabel:SetText(leftText) end
  progPct:SetText((isDone and "|cff10b981" or "|cff38bdf8") .. p .. "%|r")
end

local tblBox = CreateFrame("Frame", nil, arbFrame, "BackdropTemplate")
tblBox:SetPoint("TOPLEFT", 18, -120)
tblBox:SetPoint("BOTTOMRIGHT", -18, 16)
tblBox:SetBackdrop(NS.FLAT_BACKDROP)
if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(tblBox, "panel") end
tblBox:SetBackdropColor(0.072, 0.082, 0.114, 1)
tblBox:SetBackdropBorderColor(1, 1, 1, 0.06)

local function MakeHdr(x, w, txt, align)
  local fs = tblBox:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  fs:SetPoint("TOPLEFT", x, -8)
  fs:SetWidth(w)
  fs:SetJustifyH(align or "LEFT")
  fs:SetText("|cff94a3b8" .. txt .. "|r")
end
MakeHdr(12,  250, "Предмет", "LEFT")
MakeHdr(268, 76,  "Тип", "CENTER")
MakeHdr(350, 100, "Цена АХ", "RIGHT")
MakeHdr(456, 105, "Вендор / Распыл", "RIGHT")
MakeHdr(566, 86,  "Профит", "RIGHT")
MakeHdr(658, 56,  "АХ", "CENTER")

local arbScroll = CreateFrame("ScrollFrame", nil, tblBox, "UIPanelScrollFrameTemplate")
arbScroll:SetPoint("TOPLEFT", 6, -26)
arbScroll:SetPoint("BOTTOMRIGHT", -24, 8)
local arbContent = CreateFrame("Frame", nil, arbScroll)
arbContent:SetSize(690, 10)
arbScroll:SetScrollChild(arbContent)

local arbEmpty = tblBox:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
arbEmpty:SetPoint("CENTER", 0, -6)
arbEmpty:SetText("|cff64748bОткройте аукцион и нажмите «СКАНИРОВАТЬ ВЕНДОР / РАСПЫЛ»|r")

RenderArbRows = function()
  local fmt = NS.FormatCoins or function(c) return tostring(c) .. "c" end
  local list = {}
  for _, rec in ipairs(arbResults) do
    if arbFilter == "all" or rec.kind == arbFilter then
      table.insert(list, rec)
    end
  end
  table.sort(list, function(a, b) return (a.profit or 0) > (b.profit or 0) end)

  for _, r in ipairs(arbRows) do r:Hide() end
  if #list == 0 then
    arbEmpty:Show()
    arbContent:SetHeight(10)
    return
  end
  arbEmpty:Hide()

  local rowH = 26
  for i, rec in ipairs(list) do
    if i > 60 then break end
    local row = arbRows[i]
    if not row then
      row = CreateFrame("Frame", nil, arbContent, "BackdropTemplate")
      row:SetSize(688, rowH - 2)
      row:SetBackdrop(NS.FLAT_BACKDROP)
      row:SetBackdropColor(0.055, 0.068, 0.105, 0.95)
      row:SetBackdropBorderColor(1, 1, 1, 0.04)

      row.ico = row:CreateTexture(nil, "ARTWORK")
      row.ico:SetSize(18, 18); row.ico:SetPoint("LEFT", 6, 0)
      row.ico:SetTexCoord(0.08, 0.92, 0.08, 0.92)

      row.nm = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.nm:SetPoint("LEFT", 28, 0); row.nm:SetWidth(232); row.nm:SetJustifyH("LEFT"); row.nm:SetWordWrap(false)

      row.kind = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.kind:SetPoint("LEFT", 262, 0); row.kind:SetWidth(76); row.kind:SetJustifyH("CENTER")

      row.ah = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.ah:SetPoint("LEFT", 344, 0); row.ah:SetWidth(100); row.ah:SetJustifyH("RIGHT")

      row.val = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.val:SetPoint("LEFT", 450, 0); row.val:SetWidth(105); row.val:SetJustifyH("RIGHT")

      row.prof = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.prof:SetPoint("LEFT", 560, 0); row.prof:SetWidth(86); row.prof:SetJustifyH("RIGHT")

      row.goBtn = NS.CreateFlatButton(nil, row, 52, 20, "Найти")
      row.goBtn:SetPoint("RIGHT", -4, 0)
      row.goBtn:SetColors({ 0.04, 0.17, 0.13, 1 }, { 0.06, 0.25, 0.18, 1 }, { 0.06, 0.76, 0.52, 0.85 }, { 0.88, 1, 0.94 })

      arbRows[i] = row
    end

    row:SetPoint("TOPLEFT", 0, -((i - 1) * rowH))
    row.ico:SetTexture(rec.icon or 134400)
    row.nm:SetText(rec.name or ("#" .. tostring(rec.itemID)))
    if rec.kind == "vendor" then
      row.kind:SetText("|cff10b981ВЕНДОР|r")
    else
      row.kind:SetText("|cff38bdf8РАСПЫЛ|r")
    end
    row.ah:SetText(fmt(rec.minPrice))
    row.val:SetText(fmt(rec.targetVal))
    row.prof:SetText("|cff10b981+" .. fmt(rec.profit) .. "|r")

    local capturedKey = rec.itemKey
    row.goBtn:SetScript("OnClick", function()
      if state.ahOpen and capturedKey and C_AuctionHouse and C_AuctionHouse.SendSearchQuery then
        if C_AuctionHouse.IsThrottledMessageSystemReady and not C_AuctionHouse.IsThrottledMessageSystemReady() then
          arbStatus:SetText("|cfff59e0bАХ занят — нажмите ещё раз|r")
          return
        end
        C_AuctionHouse.SendSearchQuery(capturedKey, { { sortOrder = 0, reverseSort = false } }, false)
      end
    end)
    row:Show()
  end
  arbContent:SetHeight(math.min(60, #list) * rowH + 6)
end

-- Browse Scanner Engine (Armor + Weapons + Jewelry, 10-60, Green++)
local function ProcessBrowseResults()
  if not C_AuctionHouse or not C_AuctionHouse.GetBrowseResults then return 0 end
  local results = C_AuctionHouse.GetBrowseResults()
  if not results then return 0 end
  local seen = {}
  for _, existing in ipairs(arbResults) do seen[existing.keyStr] = true end

  local uncached = 0
  for _, r in ipairs(results) do
    local ik = r.itemKey
    local minP = tonumber(r.minPrice) or 0
    if ik and ik.itemID and minP > 0 then
      local keyStr = tostring(ik.itemID) .. ":" .. tostring(ik.itemSuffix or 0)
      if not seen[keyStr] then
        local name, link, quality, _, _, _, _, _, _, icon = GetItemInfo(ik.itemID)
        if not name then
          uncached = uncached + 1
          if C_Item and C_Item.RequestLoadItemDataByID then
            pcall(C_Item.RequestLoadItemDataByID, ik.itemID)
          end
        else
          local deNet, vendor = ComputeExpectedDE(ik.itemID, link or ik.itemID)
          local vendorProfit = vendor - minP
          local deProfit = deNet - minP
          if vendor > 0 and vendorProfit >= 100 then
            seen[keyStr] = true
            table.insert(arbResults, {
              keyStr = keyStr, itemID = ik.itemID, itemKey = ik,
              name = name, icon = icon, kind = "vendor",
              minPrice = minP, targetVal = vendor, profit = vendorProfit,
            })
          elseif deNet > 0 and deProfit >= 2500 and minP <= deNet * 0.90 then
            seen[keyStr] = true
            table.insert(arbResults, {
              keyStr = keyStr, itemID = ik.itemID, itemKey = ik,
              name = name, icon = icon, kind = "de",
              minPrice = minP, targetVal = deNet, profit = deProfit,
            })
          end
        end
      end
    end
  end
  RenderArbRows()
  return #results, uncached
end

local arbNextScheduled = false
local arbTotalSteps = 0
local arbDoneSteps = 0
local arbCurStep = nil
local arbCurPage = 0
local arbScannedLots = 0
local arbStepSeq = 0
local arbPageProcessedSeq = 0
local MAX_PAGES_PER_STEP = 3

local function StopArbScan(statusMsg, isDone)
  arbScanning = false
  arbNextScheduled = false
  arbQueue = {}
  arbCurStep = nil
  arbStepSeq = arbStepSeq + 1
  arbScanBtn:SetLabel("СКАНИРОВАТЬ ВЕНДОР / РАСПЫЛ")
  if statusMsg then arbStatus:SetText(statusMsg) end
  if isDone then
    SetArbProgress(100, string.format("|cff10b981Скан завершён · Проверено %d лотов · Найдено: %d|r", arbScannedLots, #arbResults), true)
  end
end

local RequestNextPageOrStep

local function HandleBrowsePageArrived(seqExpected)
  if not arbScanning then return end
  if seqExpected and seqExpected ~= arbStepSeq then return end
  if arbPageProcessedSeq == arbStepSeq then return end

  local cnt, uncached = ProcessBrowseResults()
  -- If items are still loading into client cache on first hit, retry once after 0.45s
  if (uncached or 0) > 0 and C_Timer and C_Timer.After then
    local retrySeq = arbStepSeq
    C_Timer.After(0.45, function()
      if arbScanning and retrySeq == arbStepSeq then
        ProcessBrowseResults()
      end
    end)
  end

  arbPageProcessedSeq = arbStepSeq
  if cnt > 0 then arbScannedLots = arbScannedLots + cnt end
  if arbCurStep then
    local stepBase = (arbTotalSteps > 0) and ((arbDoneSteps - 1) / arbTotalSteps) or 0
    local pageFrac = arbCurPage / (MAX_PAGES_PER_STEP * math.max(1, arbTotalSteps))
    SetArbProgress((stepBase + pageFrac) * 100, string.format("|cff38bdf8Шаг %d/%d:|r |cfff8fafc%s|r |cff94a3b8(стр. %d/%d · проверено %d · найдено %d)|r",
      arbDoneSteps, arbTotalSteps, arbCurStep.label, arbCurPage, MAX_PAGES_PER_STEP, arbScannedLots, #arbResults), false)
  end
  if C_Timer and C_Timer.After then
    if not arbNextScheduled then
      arbNextScheduled = true
      C_Timer.After(0.95, RequestNextPageOrStep)
    end
  else
    RequestNextPageOrStep()
  end
end

local function ArmBrowseWatchdog(seq)
  if C_Timer and C_Timer.After then
    C_Timer.After(1.6, function()
      if arbScanning and seq == arbStepSeq and arbPageProcessedSeq ~= seq then
        HandleBrowsePageArrived(seq)
      end
    end)
  end
end

local function NextBrowseStep()
  arbNextScheduled = false
  if not arbScanning or not state.ahOpen or not C_AuctionHouse then
    StopArbScan("|cff64748bОстановлено|r", false)
    return
  end
  if C_AuctionHouse.IsThrottledMessageSystemReady and not C_AuctionHouse.IsThrottledMessageSystemReady() then
    if C_Timer and C_Timer.After and not arbNextScheduled then
      arbNextScheduled = true
      C_Timer.After(0.6, NextBrowseStep)
    end
    return
  end
  local step = table.remove(arbQueue, 1)
  if not step then
    StopArbScan(string.format("|cff10b981Готово: %d находок|r", #arbResults), true)
    return
  end
  arbCurStep = step
  arbCurPage = 1
  arbDoneSteps = arbDoneSteps + 1
  arbStepSeq = arbStepSeq + 1
  local pct = (arbTotalSteps > 0) and (((arbDoneSteps - 1) / arbTotalSteps) * 100) or 0
  arbStatus:SetText(string.format("|cff38bdf8Шаг %d/%d|r", arbDoneSteps, arbTotalSteps))
  SetArbProgress(pct, string.format("|cff38bdf8Шаг %d/%d:|r |cfff8fafc%s|r |cff94a3b8(стр. 1/%d · проверено %d · найдено %d)|r",
    arbDoneSteps, arbTotalSteps, step.label, MAX_PAGES_PER_STEP, arbScannedLots, #arbResults), false)
  local clsFilter = { classID = step.classID }
  if step.subClassID ~= nil then clsFilter.subClassID = step.subClassID end
  local sortPrice = (Enum and Enum.AuctionHouseSortOrder and (Enum.AuctionHouseSortOrder.Price or Enum.AuctionHouseSortOrder.Buyout)) or 0
  local query = {
    searchString = "",
    sorts = { { sortOrder = sortPrice, reverseSort = false } },
    filters = step.filters or {},
    itemClassFilters = { clsFilter },
    minLevel = step.minLevel,
    maxLevel = step.maxLevel,
  }
  pcall(C_AuctionHouse.SendBrowseQuery, query)
  ArmBrowseWatchdog(arbStepSeq)
end

RequestNextPageOrStep = function()
  arbNextScheduled = false
  if not arbScanning or not state.ahOpen or not C_AuctionHouse then
    StopArbScan("|cff64748bОстановлено|r", false)
    return
  end
  local hasMore = C_AuctionHouse.HasFullBrowseResults and (not C_AuctionHouse.HasFullBrowseResults())
  if hasMore and arbCurStep and arbCurPage < MAX_PAGES_PER_STEP and C_AuctionHouse.RequestMoreBrowseResults then
    if C_AuctionHouse.IsThrottledMessageSystemReady and not C_AuctionHouse.IsThrottledMessageSystemReady() then
      if C_Timer and C_Timer.After and not arbNextScheduled then
        arbNextScheduled = true
        C_Timer.After(0.6, RequestNextPageOrStep)
      end
      return
    end
    arbCurPage = arbCurPage + 1
    arbStepSeq = arbStepSeq + 1
    local stepBase = (arbTotalSteps > 0) and ((arbDoneSteps - 1) / arbTotalSteps) or 0
    local pageFrac = (arbCurPage - 1) / (MAX_PAGES_PER_STEP * math.max(1, arbTotalSteps))
    SetArbProgress((stepBase + pageFrac) * 100, string.format("|cff38bdf8Шаг %d/%d:|r |cfff8fafc%s|r |cff94a3b8(стр. %d/%d · проверено %d · найдено %d)|r",
      arbDoneSteps, arbTotalSteps, arbCurStep.label, arbCurPage, MAX_PAGES_PER_STEP, arbScannedLots, #arbResults), false)
    pcall(C_AuctionHouse.RequestMoreBrowseResults)
    ArmBrowseWatchdog(arbStepSeq)
  else
    NextBrowseStep()
  end
end

local arbEvt = CreateFrame("Frame")
pcall(arbEvt.RegisterEvent, arbEvt, "AUCTION_HOUSE_BROWSE_RESULTS_UPDATED")
pcall(arbEvt.RegisterEvent, arbEvt, "AUCTION_HOUSE_BROWSE_RESULTS_ADDED")
pcall(arbEvt.RegisterEvent, arbEvt, "AUCTION_HOUSE_CLOSED")
pcall(arbEvt.RegisterEvent, arbEvt, "AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED")
arbEvt:SetScript("OnEvent", function(_, event)
  if event == "AUCTION_HOUSE_CLOSED" then
    if arbScanning then StopArbScan("|cff64748bАукцион закрыт|r", false) end
    return
  end
  if not arbScanning then return end
  if event == "AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED" then
    if C_Timer and C_Timer.After and not arbNextScheduled then
      arbNextScheduled = true
      C_Timer.After(1.2, RequestNextPageOrStep)
    end
    return
  end
  HandleBrowsePageArrived(arbStepSeq)
end)

arbScanBtn:SetScript("OnClick", function()
  if not state.ahOpen then
    arbStatus:SetText("|cfff43f5eОткройте окно аукциона!|r")
    return
  end
  if arbScanning then
    StopArbScan("|cfff59e0bОстановлено|r", false)
    return
  end
  arbResults = {}
  arbScannedLots = 0
  arbDoneSteps = 0
  RenderArbRows()
  local fUncommon = (Enum and Enum.AuctionHouseFilter and Enum.AuctionHouseFilter.UncommonQuality) or 5
  local fRare = (Enum and Enum.AuctionHouseFilter and Enum.AuctionHouseFilter.RareQuality) or 6
  local fEpic = (Enum and Enum.AuctionHouseFilter and Enum.AuctionHouseFilter.EpicQuality) or 7
  local qGreenPlus = { fUncommon, fRare, fEpic }
  arbQueue = {
    { label = "Броня 45–60 (зелёная++)",      classID = 4,                  filters = qGreenPlus, minLevel = 45, maxLevel = 60 },
    { label = "Оружие 45–60 (зелёная++)",     classID = 2,                  filters = qGreenPlus, minLevel = 45, maxLevel = 60 },
    { label = "Бижутерия 10–60 (зелёная++)",  classID = 4, subClassID = 0,  filters = qGreenPlus, minLevel = 10, maxLevel = 60 },
    { label = "Броня 10–44 (зелёная++)",      classID = 4,                  filters = qGreenPlus, minLevel = 10, maxLevel = 44 },
    { label = "Оружие 10–44 (зелёная++)",     classID = 2,                  filters = qGreenPlus, minLevel = 10, maxLevel = 44 },
  }
  arbTotalSteps = #arbQueue
  arbScanning = true
  arbScanBtn:SetLabel("СТОП СКАН")
  SetArbProgress(2, "|cff38bdf8Запуск скана: Броня, Оружие и Бижутерия 10–60 (зелёная++)...|r", false)
  NextBrowseStep()
end)

NS.ToggleArbitrageFrame = function()
  if arbFrame:IsShown() then arbFrame:Hide()
  else
    if NS.ApplyModernFonts then NS.ApplyModernFonts(arbFrame) end
    arbFrame:Show()
    RenderArbRows()
  end
end
