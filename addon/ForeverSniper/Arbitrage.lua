local ADDON_NAME, NS = ...
local f = NS.f
local state = NS.state
if not f or not state then return end

-- ============================================================================
-- GOBLIN BROKER: VENDOR & DISENCHANT ARBITRAGE SCANNER (v3.1.0)
-- 100% Blizzard ToS Compliant: strictly read-only Browse scan + manual 1-click search
-- ============================================================================

-- Enchanting reagent IDs for live price lookup (NO inflated hardcoded fallbacks!)
local REAGENT_IDS = {
  [10940] = true, [11083] = true, [11137] = true, [11176] = true, [16204] = true,
  [10938] = true, [10939] = true, [10998] = true, [11082] = true, [11134] = true,
  [11135] = true, [11174] = true, [11175] = true, [16202] = true, [16203] = true,
  [10978] = true, [11084] = true, [11138] = true, [11139] = true, [11177] = true,
  [11178] = true, [14343] = true, [14344] = true, [20725] = true,
}

local liveReagentPrices = {} -- populated from Step 1 live AH Enchanting browse

local function GetReagentPrice(itemID)
  -- Priority 1: Live price just fetched from AH Enchanting category during this scan
  local lp = liveReagentPrices[itemID]
  if lp and lp > 0 then return lp end
  -- Priority 2: Live Auctionator DB price if installed (exact server price)
  if Auctionator and Auctionator.API and Auctionator.API.v1 and Auctionator.API.v1.GetAuctionPriceByItemID then
    local ok, ap = pcall(Auctionator.API.v1.GetAuctionPriceByItemID, "GoblinBroker", itemID)
    if ok and tonumber(ap) and tonumber(ap) > 0 then return tonumber(ap) end
  end
  -- Priority 3: ForeverSniperDB.market scanned price
  local db = ForeverSniperDB and ForeverSniperDB.market
  local rec = db and db[itemID]
  if rec then
    if (tonumber(rec.p1) or 0) > 0 then return tonumber(rec.p1) end
    if (tonumber(rec.p2) or 0) > 0 then return tonumber(rec.p2) end
  end
  -- Never invent fake inflated prices
  return 0
end

local SafeGetItemInfo = (C_Item and C_Item.GetItemInfo) or GetItemInfo

-- Returns net expected Disenchant value (after 5% AH fee) for Classic/Forever Uncommon/Rare Armor & Weapons
local function ComputeExpectedDE(itemID, itemLink)
  if not SafeGetItemInfo then return 0, 0 end
  local _, _, quality, ilvl, _, _, _, _, equipLoc, _, sellPrice, classID = SafeGetItemInfo(itemLink or itemID)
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
arbFrame:SetSize(760, 536)
arbFrame:SetPoint("CENTER", 0, 10)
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
arbSub:SetText("|cff94a3b8Броня, Оружие и Бижутерия 10–60 (зелёная++) · 100% легально (ручная покупка)|r")

local arbClose = NS.CreateFlatButton(nil, arbFrame, 26, 26, "X")
arbClose:SetPoint("TOPRIGHT", -12, -12)
arbClose:SetScript("OnClick", function() arbFrame:Hide() end)

-- Separate state tables for Vendor and Disenchant
local arbVendorResults = {}
local arbDeResults = {}
local arbScanning = false
local arbQueue = {}
local vendorRows = {}
local deRows = {}

-- Top Summary & Scan CTA Row
local topCtrl = CreateFrame("Frame", nil, arbFrame)
topCtrl:SetPoint("TOPLEFT", 18, -56)
topCtrl:SetPoint("TOPRIGHT", -18, -56)
topCtrl:SetHeight(28)

local arbPriceSrcLbl = topCtrl:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
arbPriceSrcLbl:SetPoint("LEFT", 2, 0)
arbPriceSrcLbl:SetWidth(300)
arbPriceSrcLbl:SetJustifyH("LEFT")
arbPriceSrcLbl:SetWordWrap(false)
arbPriceSrcLbl:SetText("|cff94a3b8Цены реагентов:|r |cff38bdf8живой скан АХ|r")

local arbStatus = topCtrl:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
arbStatus:SetPoint("RIGHT", -206, 0)
arbStatus:SetWidth(210)
arbStatus:SetJustifyH("RIGHT")
arbStatus:SetWordWrap(false)
arbStatus:SetText("|cff64748bГотов к скану|r")

local arbScanBtn = NS.CreateFlatButton(nil, topCtrl, 196, 26, "СКАНИРОВАТЬ ВЕНДОР / РАСПЫЛ")
arbScanBtn:SetPoint("RIGHT", 0, 0)
arbScanBtn:SetColors({ 0.04, 0.15, 0.22, 1 }, { 0.06, 0.22, 0.32, 1 }, { 0.06, 0.74, 0.92, 0.88 }, { 0.88, 0.97, 1 })

-- Progress Bar
local progWrap = CreateFrame("Frame", nil, arbFrame, "BackdropTemplate")
progWrap:SetPoint("TOPLEFT", 18, -88)
progWrap:SetPoint("TOPRIGHT", -18, -88)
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

-- Helper to build a clean standalone Arbitrage section (Vendor OR Disenchant)
local function BuildArbSection(topY, heightPx, titleHex, titleText, targetColTitle, emptyText, accentR, accentG, accentB)
  local box = CreateFrame("Frame", nil, arbFrame, "BackdropTemplate")
  box:SetPoint("TOPLEFT", 18, topY)
  box:SetPoint("TOPRIGHT", -18, topY)
  box:SetHeight(heightPx)
  box:SetBackdrop(NS.FLAT_BACKDROP)
  if NS.ApplyRoundedSurface then NS.ApplyRoundedSurface(box, "panel") end
  box:SetBackdropColor(0.072, 0.082, 0.114, 1)
  box:SetBackdropBorderColor(accentR, accentG, accentB, 0.28)

  local secTitle = box:CreateFontString(nil, "OVERLAY", "GameFontNormal")
  secTitle:SetPoint("TOPLEFT", 12, -8)
  secTitle:SetText(titleHex .. titleText .. "|r")

  local secProfit = box:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  secProfit:SetPoint("TOPRIGHT", -12, -9)
  secProfit:SetJustifyH("RIGHT")
  secProfit:SetText("|cff64748b0 поз.|r")

  local div = box:CreateTexture(nil, "ARTWORK")
  div:SetHeight(1)
  div:SetPoint("TOPLEFT", 8, -26)
  div:SetPoint("TOPRIGHT", -8, -26)
  div:SetColorTexture(accentR, accentG, accentB, 0.22)

  local function MakeHdr(x, w, txt, align)
    local fs = box:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    fs:SetPoint("TOPLEFT", x, -31)
    fs:SetWidth(w)
    fs:SetJustifyH(align or "LEFT")
    fs:SetText("|cff94a3b8" .. txt .. "|r")
  end
  MakeHdr(12,  295, "Предмет", "LEFT")
  MakeHdr(314, 108, "Цена АХ", "RIGHT")
  MakeHdr(428, 114, targetColTitle, "RIGHT")
  MakeHdr(548, 104, "Профит", "RIGHT")
  MakeHdr(658, 56,  "АХ", "CENTER")

  local scroll = CreateFrame("ScrollFrame", nil, box, "UIPanelScrollFrameTemplate")
  scroll:SetPoint("TOPLEFT", 6, -48)
  scroll:SetPoint("BOTTOMRIGHT", -24, 6)
  local content = CreateFrame("Frame", nil, scroll)
  content:SetSize(690, 10)
  scroll:SetScrollChild(content)

  local empty = box:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
  empty:SetPoint("CENTER", 0, -14)
  empty:SetText("|cff64748b" .. emptyText .. "|r")

  return { box = box, secProfit = secProfit, content = content, empty = empty }
end

-- Two dedicated stacked tables: TOP = Vendor (0% risk), BOTTOM = Disenchant (DE net)
local vendorSec = BuildArbSection(-118, 186, "|cff10b981", "ВЕНДОР (0% риск — сдать торговцу)", "Вендор", "Лотов дешевле вендора пока не найдено", 0.06, 0.76, 0.52)
local deSec     = BuildArbSection(-312, 208, "|cff38bdf8", "РАСПЫЛ (DE · нетто -5% комиссия АХ)", "Ожид. распыл", "Лотов дешевле распыления пока не найдено", 0.06, 0.74, 0.92)

local function RenderSectionList(sec, rowsPool, list, isVendor)
  local fmt = NS.FormatCoins or function(c) return tostring(c) .. "c" end
  table.sort(list, function(a, b) return (a.profit or 0) > (b.profit or 0) end)

  local sumProfit = 0
  for _, rec in ipairs(list) do sumProfit = sumProfit + (rec.profit or 0) end

  if #list > 0 then
    local colHex = isVendor and "|cff10b981" or "|cff38bdf8"
    sec.secProfit:SetText(string.format("|cfff8fafc%d поз.|r · Сумм. профит: %s+%s|r", #list, colHex, fmt(sumProfit)))
  else
    sec.secProfit:SetText("|cff64748b0 поз.|r")
  end

  for _, r in ipairs(rowsPool) do r:Hide() end
  if #list == 0 then
    sec.empty:Show()
    sec.content:SetHeight(10)
    return sumProfit
  end
  sec.empty:Hide()

  local rowH = 25
  for i, rec in ipairs(list) do
    if i > 50 then break end
    local row = rowsPool[i]
    if not row then
      row = CreateFrame("Frame", nil, sec.content, "BackdropTemplate")
      row:SetSize(688, rowH - 2)
      row:SetBackdrop(NS.FLAT_BACKDROP)
      row:SetBackdropColor(0.055, 0.068, 0.105, 0.95)
      row:SetBackdropBorderColor(1, 1, 1, 0.04)

      row.ico = row:CreateTexture(nil, "ARTWORK")
      row.ico:SetSize(17, 17); row.ico:SetPoint("LEFT", 6, 0)
      row.ico:SetTexCoord(0.08, 0.92, 0.08, 0.92)

      row.nm = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.nm:SetPoint("LEFT", 28, 0); row.nm:SetWidth(276); row.nm:SetJustifyH("LEFT"); row.nm:SetWordWrap(false)

      row.ah = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.ah:SetPoint("LEFT", 308, 0); row.ah:SetWidth(108); row.ah:SetJustifyH("RIGHT")

      row.val = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.val:SetPoint("LEFT", 422, 0); row.val:SetWidth(114); row.val:SetJustifyH("RIGHT")

      row.prof = row:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
      row.prof:SetPoint("LEFT", 542, 0); row.prof:SetWidth(104); row.prof:SetJustifyH("RIGHT")

      row.goBtn = NS.CreateFlatButton(nil, row, 52, 19, "Найти")
      row.goBtn:SetPoint("RIGHT", -4, 0)
      if isVendor then
        row.goBtn:SetColors({ 0.04, 0.17, 0.13, 1 }, { 0.06, 0.25, 0.18, 1 }, { 0.06, 0.76, 0.52, 0.85 }, { 0.88, 1, 0.94 })
      else
        row.goBtn:SetColors({ 0.04, 0.15, 0.22, 1 }, { 0.06, 0.22, 0.32, 1 }, { 0.06, 0.74, 0.92, 0.85 }, { 0.88, 0.97, 1 })
      end
      rowsPool[i] = row
    end

    row:SetPoint("TOPLEFT", 0, -((i - 1) * rowH))
    row.ico:SetTexture(rec.icon or 134400)
    row.nm:SetText(rec.name or ("#" .. tostring(rec.itemID)))
    row.ah:SetText(fmt(rec.minPrice))
    row.val:SetText(fmt(rec.targetVal))
    row.prof:SetText((isVendor and "|cff10b981+" or "|cff38bdf8+") .. fmt(rec.profit) .. "|r")

    local capturedKey = rec.itemKey
    local capturedName = rec.name or ("#" .. tostring(rec.itemID))
    row.goBtn:SetScript("OnClick", function()
      if not state.ahOpen or not capturedKey then
        arbStatus:SetText("|cfff43f5eОткройте окно аукциона!|r")
        return
      end
      if arbScanning then
        arbScanning = false
        arbQueue = {}
        arbScanBtn:SetLabel("СКАНИРОВАТЬ ВЕНДОР / РАСПЫЛ")
      end
      if C_AuctionHouse and C_AuctionHouse.IsThrottledMessageSystemReady and not C_AuctionHouse.IsThrottledMessageSystemReady() then
        arbStatus:SetText("|cfff59e0bАХ занят — нажмите ещё раз|r")
        return
      end
      local opened = false
      if AuctionHouseFrame and AuctionHouseFrame.SelectBrowseResult then
        opened = pcall(AuctionHouseFrame.SelectBrowseResult, AuctionHouseFrame, { itemKey = capturedKey })
      end
      if not opened and AuctionHouseFrame and AuctionHouseFrame.ItemBuyFrame and AuctionHouseFrame.SetDisplayMode and AuctionHouseFrameDisplayMode then
        pcall(AuctionHouseFrame.SetDisplayMode, AuctionHouseFrame, AuctionHouseFrameDisplayMode.ItemBuy)
        if AuctionHouseFrame.ItemBuyFrame.SetItemKey then
          opened = pcall(AuctionHouseFrame.ItemBuyFrame.SetItemKey, AuctionHouseFrame.ItemBuyFrame, capturedKey)
        end
      end
      if not opened and C_AuctionHouse and C_AuctionHouse.SendSearchQuery then
        pcall(C_AuctionHouse.SendSearchQuery, capturedKey, { { sortOrder = 0, reverseSort = false } }, false)
      end
      arbStatus:SetText("|cff10b981Открыто в АХ:|r |cfff8fafc" .. capturedName .. "|r")
    end)
    row:Show()
  end
  sec.content:SetHeight(math.min(50, #list) * rowH + 6)
  return sumProfit
end

local function RenderArbRows()
  RenderSectionList(vendorSec, vendorRows, arbVendorResults, true)
  RenderSectionList(deSec, deRows, arbDeResults, false)
end

-- Browse Scanner Engine (Armor + Weapons + Jewelry, 10-60, Green++)
local arbScannedMap = {}
local arbScannedTotal = 0
local arbCurStep = nil

local function ProcessBrowseResults()
  if not C_AuctionHouse then return 0, 0 end
  local results = nil
  if C_AuctionHouse.GetBrowseResults then
    results = C_AuctionHouse.GetBrowseResults()
  end
  if type(results) ~= "table" then return 0, 0 end

  local seenVendor, seenDe = {}, {}
  for _, existing in ipairs(arbVendorResults) do seenVendor[existing.keyStr] = true end
  for _, existing in ipairs(arbDeResults) do seenDe[existing.keyStr] = true end

  local uncached = 0
  local batchCnt = #results
  local isReagentStep = arbCurStep and arbCurStep.isReagents
  local loadedReagents = 0
  for i = 1, batchCnt do
    local r = results[i]
    local ik = r and r.itemKey
    local minP = r and tonumber(r.minPrice) or 0
    if ik and ik.itemID and minP > 0 then
      if isReagentStep then
        if REAGENT_IDS[ik.itemID] then
          liveReagentPrices[ik.itemID] = minP
          loadedReagents = loadedReagents + 1
        end
      else
        local keyStr = tostring(ik.itemID) .. ":" .. tostring(ik.itemSuffix or 0) .. ":" .. tostring(ik.itemLevel or 0)
        if not arbScannedMap[keyStr] then
          arbScannedMap[keyStr] = true
          arbScannedTotal = arbScannedTotal + 1
        end
        if (not seenVendor[keyStr] or not seenDe[keyStr]) and SafeGetItemInfo then
          local name, link, quality, _, _, _, _, _, _, icon = SafeGetItemInfo(ik.itemID)
          if not name then
            uncached = uncached + 1
            if C_Item and C_Item.RequestLoadItemDataByID then
              pcall(C_Item.RequestLoadItemDataByID, ik.itemID)
            end
          else
            local deNet, vendor = ComputeExpectedDE(ik.itemID, link or ik.itemID)
            local vendorProfit = vendor - minP
            local deProfit = deNet - minP
            if not seenVendor[keyStr] and vendor > 0 and vendorProfit >= 100 then
              seenVendor[keyStr] = true
              table.insert(arbVendorResults, {
                keyStr = keyStr, itemID = ik.itemID, itemKey = ik,
                name = name, icon = icon,
                minPrice = minP, targetVal = vendor, profit = vendorProfit,
              })
            end
            if not seenDe[keyStr] and deNet > 0 and deProfit >= 2500 and minP <= deNet * 0.90 then
              seenDe[keyStr] = true
              table.insert(arbDeResults, {
                keyStr = keyStr, itemID = ik.itemID, itemKey = ik,
                name = name, icon = icon,
                minPrice = minP, targetVal = deNet, profit = deProfit,
              })
            end
          end
        end
      end
    end
  end
  if isReagentStep then
    local liveCnt = 0
    for _ in pairs(liveReagentPrices) do liveCnt = liveCnt + 1 end
    arbPriceSrcLbl:SetText(string.format("|cff94a3b8Реагенты распыла:|r |cff10b981%d живых цен АХ|r", liveCnt))
  else
    RenderArbRows()
  end
  return batchCnt, uncached
end

local arbTotalSteps = 0
local arbDoneSteps = 0
local arbCurPage = 0
local arbPhase = "idle" -- "idle" | "wait_results" | "wait_next"
local arbPhaseAt = 0
local arbGotEvent = false
local arbRetryCacheAt = 0
local MAX_PAGES_PER_STEP = 3

local function FormatArbSummary(prefix)
  return string.format(
    "%s |cff94a3b8· Отсканировано:|r |cfff8fafc%d|r |cff94a3b8· Вендор:|r |cff10b981%d|r |cff94a3b8· Распыл:|r |cff38bdf8%d|r",
    prefix, arbScannedTotal, #arbVendorResults, #arbDeResults
  )
end

local function StopArbScan(statusMsg, isDone)
  arbScanning = false
  arbPhase = "idle"
  arbQueue = {}
  arbCurStep = nil
  arbRetryCacheAt = 0
  arbScanBtn:SetLabel("СКАНИРОВАТЬ ВЕНДОР / РАСПЫЛ")
  if statusMsg then arbStatus:SetText(statusMsg) end
  if isDone then
    SetArbProgress(100, FormatArbSummary("|cff10b981Готово!|r"), true)
  end
end

local function UpdateArbRunningProgress()
  if not arbCurStep then return end
  local stepBase = (arbTotalSteps > 0) and ((arbDoneSteps - 1) / arbTotalSteps) or 0
  local pageFrac = arbCurPage / (MAX_PAGES_PER_STEP * math.max(1, arbTotalSteps))
  local pct = math.min(99, (stepBase + pageFrac) * 100)
  arbStatus:SetText(string.format("|cff38bdf8Шаг %d/%d · %d шт.|r", arbDoneSteps, arbTotalSteps, arbScannedTotal))
  SetArbProgress(pct, FormatArbSummary(string.format("|cff38bdf8Шаг %d/%d:|r |cfff8fafc%s|r (стр.%d)", arbDoneSteps, arbTotalSteps, arbCurStep.label, arbCurPage)), false)
end

local function SendNextStep()
  if not arbScanning or not state.ahOpen or not C_AuctionHouse then
    StopArbScan("|cff64748bОстановлено|r", false)
    return
  end
  local step = table.remove(arbQueue, 1)
  if not step then
    StopArbScan(string.format("|cff10b981В:%d · Р:%d|r", #arbVendorResults, #arbDeResults), true)
    return
  end
  arbCurStep = step
  arbCurPage = 1
  arbDoneSteps = arbDoneSteps + 1
  arbGotEvent = false
  arbPhase = "wait_results"
  arbPhaseAt = GetTime()
  UpdateArbRunningProgress()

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
  local ok, err = pcall(C_AuctionHouse.SendBrowseQuery, query)
  if not ok then
    SetArbProgress(0, "|cfff43f5eОшибка BrowseQuery: " .. tostring(err) .. "|r", false)
  end
end

local function AdvancePageOrStep()
  if not arbScanning or not state.ahOpen or not C_AuctionHouse then
    StopArbScan("|cff64748bОстановлено|r", false)
    return
  end
  local hasMore = C_AuctionHouse.HasFullBrowseResults and (not C_AuctionHouse.HasFullBrowseResults())
  if hasMore and arbCurStep and arbCurPage < MAX_PAGES_PER_STEP and C_AuctionHouse.RequestMoreBrowseResults then
    arbCurPage = arbCurPage + 1
    arbGotEvent = false
    arbPhase = "wait_results"
    arbPhaseAt = GetTime()
    UpdateArbRunningProgress()
    pcall(C_AuctionHouse.RequestMoreBrowseResults)
  else
    SendNextStep()
  end
end

local function ConsumeCurrentBrowsePage()
  local ok, cnt, uncached = pcall(ProcessBrowseResults)
  if not ok then
    SetArbProgress(0, "|cfff43f5eОшибка обработки: " .. tostring(cnt) .. "|r", false)
    StopArbScan("|cfff43f5eОшибка|r", false)
    return
  end
  if (uncached or 0) > 0 then
    arbRetryCacheAt = GetTime() + 0.40
  end
  UpdateArbRunningProgress()
  arbPhase = "wait_next"
  arbPhaseAt = GetTime()
end

-- Dedicated OnUpdate driver (immune to dropped events or C_Timer quirks)
local arbDriver = CreateFrame("Frame")
arbDriver:SetScript("OnUpdate", function()
  if not arbScanning then return end
  if not state.ahOpen then
    StopArbScan("|cff64748bАукцион закрыт|r", false)
    return
  end
  local now = GetTime()
  if arbRetryCacheAt > 0 and now >= arbRetryCacheAt then
    arbRetryCacheAt = 0
    pcall(ProcessBrowseResults)
    UpdateArbRunningProgress()
  end
  if arbPhase == "wait_results" then
    if arbGotEvent or (now - arbPhaseAt) >= 1.4 then
      ConsumeCurrentBrowsePage()
    end
  elseif arbPhase == "wait_next" then
    if (now - arbPhaseAt) >= 0.85 then
      if (not C_AuctionHouse.IsThrottledMessageSystemReady) or C_AuctionHouse.IsThrottledMessageSystemReady() then
        AdvancePageOrStep()
      end
    end
  end
end)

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
    arbPhase = "wait_next"
    arbPhaseAt = GetTime() + 0.5
    return
  end
  if arbPhase == "wait_results" then
    arbGotEvent = true
  end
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
  arbVendorResults = {}
  arbDeResults = {}
  arbScannedMap = {}
  liveReagentPrices = {}
  arbScannedTotal = 0
  arbDoneSteps = 0
  arbRetryCacheAt = 0
  RenderArbRows()
  local fUncommon = (Enum and Enum.AuctionHouseFilter and Enum.AuctionHouseFilter.UncommonQuality) or 5
  local fRare = (Enum and Enum.AuctionHouseFilter and Enum.AuctionHouseFilter.RareQuality) or 6
  local fEpic = (Enum and Enum.AuctionHouseFilter and Enum.AuctionHouseFilter.EpicQuality) or 7
  local qGreenPlus = { fUncommon, fRare, fEpic }
  arbQueue = {
    { label = "Цены реагентов распыла (АХ)",  classID = 7, subClassID = 12, isReagents = true },
    { label = "Броня 45–60 (зелёная++)",      classID = 4,                  filters = qGreenPlus, minLevel = 45, maxLevel = 60 },
    { label = "Оружие 45–60 (зелёная++)",     classID = 2,                  filters = qGreenPlus, minLevel = 45, maxLevel = 60 },
    { label = "Бижутерия 10–60 (зелёная++)",  classID = 4, subClassID = 0,  filters = qGreenPlus, minLevel = 10, maxLevel = 60 },
    { label = "Броня 10–44 (зелёная++)",      classID = 4,                  filters = qGreenPlus, minLevel = 10, maxLevel = 44 },
    { label = "Оружие 10–44 (зелёная++)",     classID = 2,                  filters = qGreenPlus, minLevel = 10, maxLevel = 44 },
  }
  arbTotalSteps = #arbQueue
  arbScanning = true
  arbScanBtn:SetLabel("СТОП СКАН")
  SetArbProgress(2, FormatArbSummary("|cff38bdf8Старт скана|r"), false)
  SendNextStep()
end)

NS.ToggleArbitrageFrame = function()
  if arbFrame:IsShown() then arbFrame:Hide()
  else
    if NS.ApplyModernFonts then NS.ApplyModernFonts(arbFrame) end
    arbFrame:Show()
    RenderArbRows()
  end
end
