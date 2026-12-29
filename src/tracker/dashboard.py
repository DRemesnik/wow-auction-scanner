"""Interactive HTML dashboard generator for current AH prices and craft costs."""

from __future__ import annotations

import html
import json
import math
import re
import sqlite3
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from . import __version__
from .analytics import build_transmute_report
from .config import DEFAULT_AH_FEE_RATE, format_copper
from .db import SEED_ITEMS

_FOREVER_CATALOG_CACHE: dict[int, tuple[str, str]] | None = None


def _is_placeholder_name(name: str | None) -> bool:
    if not name:
        return True
    s = name.strip()
    return not s or s.startswith("Item ") or s.startswith("Item #") or s.startswith("Предмет #")


def _load_forever_items_catalog() -> dict[int, tuple[str, str]]:
    """Load bundled WoW: Forever Russian item catalog (item_id -> (name_ru, quality))."""
    global _FOREVER_CATALOG_CACHE
    if _FOREVER_CATALOG_CACHE is not None:
        return _FOREVER_CATALOG_CACHE
    cat_path = Path(__file__).resolve().parents[2] / "data" / "forever_items_catalog.json"
    out: dict[int, tuple[str, str]] = {}
    if cat_path.is_file():
        try:
            raw = json.loads(cat_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(v, list) and len(v) >= 1 and v[0]:
                        out[int(k)] = (str(v[0]), str(v[1]) if len(v) >= 2 and v[1] else "COMMON")
        except Exception:
            out = {}
    _FOREVER_CATALOG_CACHE = out
    return out

# Offline fallback recipes when SQLite `craft_recipes` (synced from `static-forever-eu`) is empty.
# Live `craft_recipes` rows ALWAYS take priority over this fallback.
CRAFT_RECIPES: dict[int, tuple[tuple[int, int], ...]] = {
    # Transmutes
    7076: ((12803, 1),),                   # Субстанция Земли <- Субстанция Жизни
    7080: ((12808, 1),),                   # Субстанция Воды <- Субстанция Нежити
    12360: ((12363, 1), (12359, 1)),       # Арканитовый слиток <- Чародейный кристалл + Ториевый слиток
    251290: ((248819, 1), (251291, 1)),    # Слиток легионита <- Кристалл Скверны + Тяжелый ториевый слиток
    3577: ((3575, 1),),                    # Золотой слиток <- Железный слиток
    6037: ((3860, 1),),                    # Слиток истинного серебра <- Мифриловый слиток
    # Tailoring
    14048: ((14047, 5),),                  # Рулон рунной ткани <- 5x Рунная ткань
    14342: ((14256, 2),),                  # Луноткань <- 2x Ткань Скверны
    14046: ((14048, 5), (8170, 2), (14341, 1), (249409, 2), (249430, 4)),  # Сумка из рунной ткани
    14155: ((14048, 4), (14342, 1), (14341, 1), (249409, 4), (249430, 2), (249431, 10)),  # Сумка из луноткани
    14156: ((14048, 8), (14342, 12), (14344, 2), (249428, 5), (249429, 5), (249431, 8), (14341, 2)),  # Бездонная сумка
    4238:  ((2996, 3), (2320, 3)),                 # Льняная сумка
    4240:  ((2997, 3), (2321, 1)),                 # Шерстяная сумка
    4241:  ((2997, 5), (2321, 1), (2605, 1)),      # Зеленая шерстяная сумка
    4245:  ((4305, 3), (4234, 2), (2321, 3)),      # Маленькая шелковая сумка
    10050: ((4339, 4), (4291, 2)),                 # Сумка из магической ткани
    10051: ((4339, 5), (8343, 2), (2604, 2)),      # Красная сумка из магической ткани
    21340: ((14048, 6), (8170, 4), (7972, 2), (14341, 1)),    # Сума душ
    21341: ((14256, 12), (12810, 6), (14227, 4), (20520, 2)), # Сумка из ткани Скверны
    21342: ((14256, 20), (17012, 16), (19726, 8), (7078, 4), (14227, 4)), # Сумка из сердцевинной ткани Скверны
    22246: ((4339, 4), (11137, 4), (8343, 2)),     # Зачарованный мешочек из магической ткани
    22248: ((14048, 5), (16203, 2), (14341, 2)),   # Зачарованная сумка из рунной ткани
    22249: ((14048, 6), (12810, 4), (14227, 4), (14344, 4)),  # Большая сумка зачаровывателя
    22250: ((4339, 4), (8153, 2), (8343, 2)),      # Мешочек для трав
    22251: ((14048, 5), (8831, 10), (11040, 8), (14341, 2)),  # Кенарийская сумка для трав
    22252: ((14048, 6), (14342, 2), (14227, 4), (13468, 1)),  # Кенарийская сумка
    # WoW Forever Reagent Bags (Сумки с реагентами)
    253664: ((2996, 6), (2320, 6)),                # Льняная сумка с реагентами
    253667: ((2997, 3), (2321, 1), (249409, 1)),   # Шерстяная сумка с реагентами
    253973: ((4305, 3), (4234, 2), (2321, 3), (249409, 3)),  # Шелковая сумка с реагентами
    254035: ((4339, 4), (8343, 2), (249430, 1), (249409, 1)),  # Сумка с реагентами из магической ткани
    254079: ((14048, 5), (8170, 2), (14341, 1), (249431, 1)),  # Сумка с реагентами из рунной ткани
    254133: ((14048, 4), (14342, 1), (14341, 1), (249431, 10), (249430, 1), (249409, 1)),  # Сумка с реагентами из луноткани
    254139: ((14048, 8), (14342, 12), (14344, 2), (249427, 5), (14341, 2), (249428, 5), (249429, 5)),  # Бездонная сумка с реагентами
    277715: ((2318, 8), (4231, 1), (2320, 3)),     # Сумка с реагентами из легкой кожи
    19682: ((14048, 4), (19726, 5), (14342, 3), (12804, 4), (14227, 2)),  # Жилет Кровавой Лозы
    19683: ((14048, 4), (19726, 4), (14342, 4), (12804, 4), (14227, 2)),  # Поножи Кровавой Лозы
    19684: ((14048, 4), (19726, 3), (14342, 3), (12810, 4), (14227, 4)),  # Сапоги Кровавой Лозы
    # Alchemy (Flasks, Potions, Elixirs 30+) — verified against WoW: Forever static-forever-eu & in-game tooltips
    13510: ((13468, 1), (8846, 30), (13423, 10), (8925, 1)),   # Настой титанов
    13512: ((13468, 1), (13463, 30), (13465, 10), (8925, 1)),  # Настой великой силы
    13511: ((13468, 1), (13463, 30), (13467, 10), (8925, 1)),  # Настой Концентрированной мудрости
    13457: ((7068, 1), (13463, 1), (8925, 1)),                 # Сильное зелье защиты от огня
    13459: ((3824, 1), (13463, 1), (8925, 1)),                 # Сильное зелье защиты от темной магии
    13458: ((7067, 1), (13463, 1), (8925, 1)),                 # Сильное зелье защиты от природы
    13461: ((11176, 1), (13463, 1), (8925, 1)),                # Сильное зелье защиты от тайной магии
    13456: ((7070, 1), (13463, 1), (8925, 1)),                 # Сильное зелье защиты от магии льда
    13460: ((7069, 1), (13463, 1), (8925, 1)),                 # Сильное зелье священной защиты
    13452: ((13465, 2), (13466, 2), (8925, 1)),                # Эликсир мангуста
    13454: ((13463, 3), (13465, 1), (8925, 1)),                # Сильный эликсир тайной магии
    5634:  ((6370, 2), (3820, 1), (3372, 1)),                  # Зелье свободы действий
    13444: ((13463, 2), (13467, 1), (8925, 1)),                # Сильнейшее зелье маны (WoW: Forever hotfix)
    250937: ((13463, 2), (13465, 1), (8925, 1)),               # Большое зелье взрывных чар (WoW: Forever hotfix)
    13455: ((13423, 3), (10620, 1), (8925, 1)),                # Сильное зелье каменного щита
    6149:  ((3358, 1), (3821, 1), (3372, 1)),                  # Сильное зелье маны
    13443: ((8838, 2), (8839, 2), (8925, 1)),                  # Высшее зелье маны
    9030:  ((7067, 1), (3821, 1), (8925, 1)),                  # Приводящее в сознание зелье
    9036:  ((3358, 1), (8831, 1), (8925, 1)),                  # Зелье защиты от магии
    9144:  ((8153, 1), (8831, 1), (8925, 1)),                  # Зелье из дикой лозы
    9172:  ((8845, 1), (8838, 1), (8925, 1)),                  # Зелье невидимости
    12190: ((8831, 3), (8925, 1)),                             # Зелье спокойного сна
    20002: ((13463, 2), (13464, 1), (8925, 1)),                # Сильное зелье спокойного сна
    3387:  ((8839, 2), (8845, 1), (8925, 1)),                  # Зелье ограниченной неуязвимости
    13442: ((8846, 3), (8925, 1)),                             # Мощное зелье ярости
    18253: ((10286, 1), (13464, 4), (13463, 4), (18256, 1)),   # Сильнейшее зелье омоложения
    20008: ((13467, 2), (13465, 2), (10286, 2), (8925, 1)),    # Зелье неудержимости
    20004: ((8846, 1), (13466, 2), (8925, 1)),                 # Мощное зелье тролльей крови
    20007: ((13463, 1), (13466, 2), (8925, 1)),                # Эликсир крови мага
    13462: ((13467, 2), (13466, 2), (8925, 1)),                # Зелье очищения
    8951:  ((3355, 1), (3821, 1), (3372, 1)),                  # Эликсир защиты
    9155:  ((8839, 1), (3821, 1), (8925, 1)),                  # Чародейский эликсир
    9179:  ((8839, 1), (3358, 1), (8925, 1)),                  # Сильный эликсир интеллекта
    9187:  ((8838, 1), (3821, 1), (8925, 1)),                  # Сильный эликсир ловкости
    9206:  ((8838, 1), (8846, 1), (8925, 1)),                  # Действенный эликсир силы
    9224:  ((8846, 1), (8845, 1), (8925, 1)),                  # Зелье истребления демонов
    9264:  ((8845, 2), (8925, 1)),                             # Эликсир силы тьмы (WoW: Forever hotfix)
    21546: ((4625, 3), (6371, 3), (8925, 1)),                  # Эликсир энергии Света
    9088:  ((8836, 1), (8839, 1), (8925, 1)),                  # Эликсир "Дар Артаса"
    13445: ((13423, 2), (8838, 1), (8925, 1)),                 # Сильный эликсир защиты
    13447: ((13463, 1), (13466, 2), (8925, 1)),                # Эликсир мудрецов
    13453: ((8846, 2), (13466, 2), (8925, 1)),                 # Эликсир грубой силы
}

# Verified in-game WoW: Forever hotfix overrides where Blizzard's `static-forever-eu`
# API still returns pre-nerf reagent quantities/vials. Takes priority over `craft_recipes`.
FOREVER_RECIPE_OVERRIDES: dict[int, tuple[tuple[tuple[int, int], ...], int, str]] = {
    13444:  (((13463, 2), (13467, 1), (8925, 1)), 1, "Алхимия"),  # Сильнейшее зелье маны
    250937: (((13463, 2), (13465, 1), (8925, 1)), 1, "Алхимия"),  # Большое зелье взрывных чар
    9264:   (((8845, 2), (8925, 1)), 1, "Алхимия"),               # Эликсир силы тьмы
}


@dataclass(frozen=True, slots=True)
class DashboardItemRow:
    """Current snapshot price and live craft cost for a single tracked item."""

    item_id: int
    name_ru: str
    group_label: str
    is_craftable: bool
    profession_ru: str | None
    current_min_copper: int | None
    p25_copper: int | None
    current_median_copper: int | None
    craft_cost_copper: int | None
    craft_profit_copper: int | None
    roi_pct: float | None
    trade_signal: str
    signal_score: int
    signal_reason: str
    liquidity_label: str
    sample_size: int
    reagents_text: str
    total_available: int
    icon_url: str | None = None
    description_ru: str | None = None
    quality: str | None = None
    reagents_list: tuple[tuple[int, int], ...] | None = None
    output_qty: int = 1
    trend_pct: float | None = None
    trend_dir: str = "—"


def _compute_price_trend(history_pts: list[list] | None) -> tuple[float | None, str]:
    """Compute robust multi-day price trend (recent 24h median vs prior baseline median)."""
    if not history_pts or len(history_pts) < 4:
        return None, "—"
    valid = [(str(p[0]), int(p[1])) for p in history_pts if int(p[1]) > 0]
    if len(valid) < 4:
        return None, "—"
    try:
        t_end = datetime.strptime(valid[-1][0][:16], "%Y-%m-%d %H:%M")
        recent_vals: list[int] = []
        prior_vals: list[int] = []
        for ts_s, val in valid:
            dt_h = (t_end - datetime.strptime(ts_s[:16], "%Y-%m-%d %H:%M")).total_seconds() / 3600.0
            if dt_h <= 24.0:
                recent_vals.append(val)
            else:
                prior_vals.append(val)
        if len(prior_vals) < 2 or len(recent_vals) < 2:
            cut = max(2, (len(valid) * 2) // 3)
            prior_vals = [v for _, v in valid[:cut]]
            recent_vals = [v for _, v in valid[cut:]]
    except Exception:
        cut = max(2, (len(valid) * 2) // 3)
        prior_vals = [v for _, v in valid[:cut]]
        recent_vals = [v for _, v in valid[cut:]]

    if not prior_vals or not recent_vals:
        return None, "—"
    s_pri = sorted(prior_vals)
    s_rec = sorted(recent_vals)
    med_pri = s_pri[len(s_pri) // 2]
    med_rec = s_rec[len(s_rec) // 2]
    if med_pri <= 0:
        return None, "—"
    pct = round(((med_rec - med_pri) / med_pri) * 100.0, 1)
    if pct >= 2.5:
        return pct, "РАСТЁТ"
    if pct <= -2.5:
        return pct, "ПАДАЕТ"
    return pct, "ФЛЭТ"


def _classify_liquidity(avail: int, sample_size: int, current_min: int | None) -> str:
    if avail >= 20 and sample_size >= 8:
        return "Высокая"
    if avail >= 10 and sample_size >= 4 and not (current_min is not None and current_min >= 500_000 and avail < 12):
        return "Средняя"
    if avail >= 5 and sample_size >= 3 and (current_min is None or current_min < 500_000):
        return "Огранич."
    return "Низкая"


def _evaluate_trade_decision(
    *,
    current_min: int | None,
    p25: int | None,
    median: int | None,
    craft_cost: int | None,
    craft_profit: int | None,
    roi_pct: float | None,
    avail: int,
    sample_size: int,
    history_pts: list[list] | None = None,
    reagent_batches: int | None = None,
) -> tuple[str, int, str]:
    """Compute `(signal, score_0_100, reason)` using liquidity, margin, book stability, velocity, and risk guards."""
    liq = _classify_liquidity(avail, sample_size, current_min)
    reasons: list[str] = []

    # 1. Liquidity & Depth (0..35)
    if sample_size >= 15 and avail >= 40:
        liq_score = 35
        reasons.append(f"глубокий рынок ({sample_size} лотов, {avail} шт.)")
    elif sample_size >= 8 and avail >= 20:
        liq_score = 28
        reasons.append(f"высокая ликвидность ({sample_size} лотов)")
    elif sample_size >= 4 and avail >= 10:
        liq_score = 18
        reasons.append(f"средняя ликвидность ({sample_size} лотов)")
    else:
        liq_score = 5 if avail >= 5 else 0

    # 2. Order-book stability: median / p25 (0..15)
    stab_score = 0
    spread_ratio = (median / p25) if (p25 and median and p25 > 0) else None
    if spread_ratio is not None:
        if spread_ratio <= 1.4:
            stab_score = 15
            reasons.append("плотный стакан")
        elif spread_ratio <= 2.0:
            stab_score = 8
        else:
            reasons.append("широкий разброс цен")

    # 3. Cross-snapshot demand velocity, dumping & 24h spike guard (-20..+15)
    vel_score = 0
    is_dumping = False
    is_price_spike = False
    hist_med_min: int | None = None
    if history_pts and len(history_pts) >= 2:
        first_min, first_avail = history_pts[0][1], history_pts[0][4]
        prev_min, prev_avail = history_pts[-2][1], history_pts[-2][4]
        cur_min_h, cur_avail_h = history_pts[-1][1], history_pts[-1][4]
        sorted_mins = sorted(int(pt[1]) for pt in history_pts)
        hist_med_min = sorted_mins[len(sorted_mins) // 2]

        # Price dumping check: >=8% drop from earliest snapshot with high supply
        if first_min > 0 and cur_min_h < first_min * 0.92 and cur_avail_h >= 20:
            is_dumping = True
            vel_score -= 20
            reasons.append("демпинг: цена падает")
        elif cur_avail_h < prev_avail and cur_min_h >= prev_min * 0.98:
            vel_score += 15
            reasons.append("спрос: остатки уходят")
        elif len(history_pts) >= 3 and cur_avail_h >= first_avail and cur_min_h <= first_min:
            vel_score -= 10
            reasons.append("затоваривание: остатки стоят")
        elif cur_avail_h != prev_avail:
            vel_score += 5

        if (
            len(history_pts) >= 4
            and current_min is not None
            and hist_med_min > 0
            and current_min > hist_med_min * 1.40
        ):
            is_price_spike = True
            vel_score -= 15
            reasons.append("пик цены vs 24ч медианы")

    # 3b. Non-stackable 1-unit-per-lot competition vs stackable commodity velocity
    is_crowded_singles = sample_size >= 30 and avail == sample_size
    is_single_unit_gear = sample_size >= 10 and avail == sample_size
    if is_crowded_singles:
        vel_score -= 15
        reasons.append(f"конкуренция {sample_size} лотов по 1 шт.")
    elif is_single_unit_gear:
        vel_score -= 8
        reasons.append(f"единичные лоты ({sample_size} шт.)")
    elif sample_size >= 8 and avail >= sample_size * 3:
        vel_score += 5
        reasons.append("высокая оборачиваемость")

    # Low liquidity guard: never recommend heavy crafting on thin books
    if liq == "Низкая":
        if craft_profit is not None and craft_profit > 0:
            return "НЕЛИКВИД", min(30, liq_score + stab_score), f"риск зависания: {avail} шт., {sample_size} лот."
        if craft_profit is not None and craft_profit <= 0:
            return "УБЫТОЧНО", 0, "отрицательная маржа и низкая ликвидность"
        return "—", 0, "нет крафта"

    # 4. Snipe / Arbitrage check (deep tight book, non-gear, validated against 24h median)
    if (
        current_min is not None
        and current_min > 0
        and p25 is not None
        and p25 > 0
        and avail >= 20
        and sample_size >= 8
        and not is_single_unit_gear
        and (spread_ratio is None or spread_ratio <= 1.5)
    ):
        flip_profit = int(p25 * 0.95) - current_min
        disc_vs_p25 = (p25 - current_min) / p25
        flip_roi = (flip_profit / current_min) * 100.0
        not_overpriced_hist = (
            hist_med_min is None
            or len(history_pts or []) < 3
            or current_min <= int(hist_med_min * 1.02)
        )
        if disc_vs_p25 >= 0.20 and flip_profit >= 5_000 and not_overpriced_hist:
            flip_pts = min(20, int(flip_profit / 2_500)) + min(15, int(flip_roi / 4))
            score = max(0, min(100, liq_score + stab_score + max(0, vel_score) + flip_pts))
            return "СКУПКА", score, f"дисконт {int(disc_vs_p25 * 100)}% к P25 (+{format_copper(flip_profit)}/шт.); " + ", ".join(reasons)

    # 5. Margin & Absolute Profit (0..35)
    if craft_profit is not None and craft_cost is not None and craft_cost > 0:
        if craft_profit <= 0:
            return "УБЫТОЧНО", 0, "крафт дороже продажи (-5% АХ)"

        # Penalize micro-profits (< 20s = 2_000c) even if ROI% looks high
        if craft_profit < 2_000:
            score = min(44, 10 + liq_score // 2 + stab_score // 2)
            return "ОСТОРОЖНО", score, f"микро-профит ({format_copper(craft_profit)}); " + ", ".join(reasons)

        abs_pts = min(20, int(craft_profit / 2_500))  # 50s -> 20 pts
        roi_pts = min(15, int((roi_pct or 0) / 4))     # 60% ROI -> 15 pts
        total_score = max(0, min(100, liq_score + stab_score + vel_score + abs_pts + roi_pts))

        if reagent_batches is not None and reagent_batches < 2:
            return "ОСТОРОЖНО", min(52, total_score), f"мало реагентов на АХ (хватит на {reagent_batches} шт.); " + ", ".join(reasons)
        if is_price_spike and hist_med_min is not None and int(hist_med_min * 0.95) <= craft_cost:
            return "ОСТОРОЖНО", min(55, total_score), "; ".join(reasons)
        if is_dumping or is_crowded_singles:
            return "ОСТОРОЖНО", min(59, total_score), "; ".join(reasons)
        if liq == "Огранич.":
            return "ОСТОРОЖНО", min(55, total_score), f"огранич. ликвидность ({avail} шт.); " + ", ".join(reasons)
        if total_score >= 65:
            return "КРАФТИТЬ", total_score, "; ".join(reasons) or "высокая маржа и ликвидность"
        if total_score >= 45:
            return "ВЫГОДНО", total_score, "; ".join(reasons) or "положительная маржа"
        return "ОСТОРОЖНО", total_score, "; ".join(reasons) or "умеренная оценка"

    return "—", liq_score + stab_score, ", ".join(reasons) or "рыночный товар"


REAGENT_NAMES_RU: dict[int, str] = {
    2318: "Тонкая кожа",
    2320: "Грубая нить",
    2321: "Тонкая нить",
    2604: "Красная краска",
    2605: "Зеленая краска",
    2996: "Рулон льняной ткани",
    2997: "Рулон шерсти",
    3356: "Королевская кровь",
    3358: "Кадгаров ус",
    3372: "Освинцованная колба",
    3575: "Железный слиток",
    3820: "Удавник",
    3821: "Златошип",
    3860: "Мифриловый слиток",
    4231: "Обработанная легкая шкура",
    4234: "Толстая кожа",
    4291: "Шелковая нить",
    4305: "Рулон шелка",
    4339: "Рулон магической ткани",
    4625: "Огнецвет",
    6358: "Масляный черноротик",
    7067: "Первородная земля",
    7068: "Первородный огонь",
    7070: "Первородная вода",
    7078: "Субстанция Огня",
    8153: "Дикая лоза",
    8170: "Грубая кожа",
    8343: "Толстая шелковая нить",
    8831: "Лиловый лотос",
    8838: "Солнечник",
    8839: "Пастушья сумка",
    8845: "Призрачная поганка",
    8846: "Кровь Грома",
    8925: "Хрустальная колба",
    9262: "Черный купорос",
    11137: "Пыль провидения",
    11176: "Сонная пыль",
    11177: "Малый светозарный осколок",
    12359: "Ториевый слиток",
    12363: "Чародейный кристалл",
    12655: "Зачарованный ториевый слиток",
    12803: "Субстанция Жизни",
    12808: "Субстанция Нежити",
    13423: "Масло каменного угря",
    13463: "Снолист",
    13464: "Золотой сансам",
    13465: "Горный серебряный шалфей",
    13466: "Чумоцвет",
    13467: "Ледяной зев",
    13468: "Черный лотос",
    14047: "Рунная ткань",
    14048: "Рулон рунной ткани",
    14256: "Ткань Скверны",
    14341: "Руническая нить",
    14342: "Луноткань",
    14344: "Большой сверкающий осколок",
    16204: "Пыль иллюзий",
    17012: "Сердцевинная кожа",
    18256: "Укрепленная колба",
    19726: "Кровавая лоза",
    248819: "Кристалл Скверны",
    249409: "Небесно-голубая краска",
    249427: "Нетронутая кожа",
    249428: "Нетронутая шкура",
    249429: "Нетронутая чешуя",
    249430: "Малиновая краска",
    249431: "Изумрудная краска",
}


def _format_reagents_text(
    recipe: tuple[tuple[int, int], ...] | None,
    names_map: dict[int, str],
) -> str:
    if not recipe:
        return "—"
    parts = [
        f"{qty}× {names_map.get(rid) or REAGENT_NAMES_RU.get(rid, f'#{rid}')}"
        for rid, qty in recipe
    ]
    return ", ".join(parts)


TAILORING_ITEM_IDS = {
    14156, 14155, 14046, 19682, 19683, 19684, 18407,
    4238, 4240, 4241, 4245, 10050, 10051,
    21340, 21341, 21342, 22246, 22248, 22249, 22250, 22251, 22252,
    253664, 253667, 253973, 254035, 254079, 254133, 254139, 277715,
}

# In WoW: Forever, healing potions & discolored healing potions belong to First Aid (Первая помощь)
FOREVER_FIRST_AID_ITEMS = {118, 858, 1710, 3928, 4596, 13446, 241650, 247239, 247240, 247241, 247242}


def _classify_item_group(item_id: int, category: str) -> str:
    if category == "cloth" or item_id in TAILORING_ITEM_IDS:
        return "Портняжное дело"
    if category in {"essence", "bar", "recipe"} or item_id in {12363, 248819}:
        return "Трансмутации и реагенты"
    return "Алхимия"


def _compute_craft_cost(
    recipe: tuple[tuple[int, int], ...] | None,
    price_map: dict[int, int],
    output_qty: int = 1,
) -> int | None:
    if not recipe:
        return None
    total = 0
    for reagent_id, qty in recipe:
        unit_p = price_map.get(reagent_id)
        if unit_p is None:
            return None
        total += unit_p * qty
    return total // max(1, output_qty)


def build_dashboard_data(
    conn: sqlite3.Connection,
    *,
    house_id: int | None = 113,
    ah_fee_rate: float = DEFAULT_AH_FEE_RATE,
    now: datetime | None = None,
    hours_back: int = 24,  # kept for signature compatibility
) -> dict:
    """Collect current snapshot prices and live craft costs (no historical lookback)."""
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)

    if house_id is not None:
        latest_snap = conn.execute(
            "SELECT snapshot_id, captured_at, house_id, window_tag FROM snapshots WHERE house_id = ? ORDER BY captured_at DESC, snapshot_id DESC LIMIT 1",
            (house_id,),
        ).fetchone()
    else:
        latest_snap = conn.execute(
            "SELECT snapshot_id, captured_at, house_id, window_tag FROM snapshots ORDER BY captured_at DESC, snapshot_id DESC LIMIT 1"
        ).fetchone()

    items_out: list[DashboardItemRow] = []
    history_map: dict[str, list[list[Any]]] = {}
    if latest_snap is not None:
        snap_id = int(latest_snap["snapshot_id"])
        all_obs = conn.execute(
            "SELECT item_id, min_unit_price_copper, total_available FROM auction_observations WHERE snapshot_id = ?",
            (snap_id,),
        ).fetchall()
        price_map = {int(r["item_id"]): int(r["min_unit_price_copper"]) for r in all_obs}
        avail_map = {int(r["item_id"]): int(r["total_available"]) for r in all_obs}

        seed_ids = [item.item_id for item in SEED_ITEMS]
        seed_set = set(seed_ids)
        rows = conn.execute(
            """
            SELECT i.item_id, i.name_ru, i.category, i.icon_url, i.description_ru, i.quality,
                   o.min_unit_price_copper, o.p25_unit_price_copper,
                   o.median_unit_price_copper, o.total_available, o.sample_size
            FROM items i
            LEFT JOIN auction_observations o
              ON o.item_id = i.item_id AND o.snapshot_id = ?
            WHERE o.snapshot_id IS NOT NULL
               OR i.item_id IN ({})
               OR i.item_id IN (
                   SELECT output_item_id FROM craft_recipes
               )
            ORDER BY i.item_id ASC
            """.format(",".join("?" for _ in seed_ids)),
            [snap_id, *seed_ids],
        ).fetchall()

        # Load synced Blizzard craft recipes from SQLite (authoritative WoW: Forever data)
        db_recipes: dict[int, tuple[tuple[tuple[int, int], ...], int, str]] = {}
        for cr in conn.execute(
            "SELECT recipe_id, output_item_id, profession_ru, output_qty, reagents_json "
            "FROM craft_recipes ORDER BY recipe_id ASC"
        ).fetchall():
            oid = int(cr["output_item_id"])
            if oid not in db_recipes:
                parsed_reags = tuple((int(x[0]), int(x[1])) for x in json.loads(cr["reagents_json"]))
                # Skip self-referencing recharge recipes (e.g. Goblin Mortar recharge)
                if any(rid == oid for rid, _ in parsed_reags):
                    continue
                raw_prof = str(cr["profession_ru"])
                if raw_prof == "Profession 2933":
                    raw_prof = "Горное дело"
                db_recipes[oid] = (parsed_reags, int(cr["output_qty"]), raw_prof)

        forever_catalog = _load_forever_items_catalog()
        all_item_names = {
            int(r["item_id"]): str(r["name_ru"])
            for r in conn.execute("SELECT item_id, name_ru FROM items").fetchall()
        }
        for fid, (fname, _) in forever_catalog.items():
            if fid not in all_item_names or _is_placeholder_name(all_item_names.get(fid)):
                all_item_names[fid] = fname

        history_map: dict[int, list[list]] = {}
        # Cap embedded chart history to the most recent 10 days (240h) so index.html stays compact forever
        from datetime import timedelta as _td
        try:
            _latest_dt = datetime.fromisoformat(str(latest_snap["captured_at"]).replace("Z", "+00:00"))
        except Exception:
            _latest_dt = ref_now
        # With tiered exponential compaction (1h/4h/6h/1d), 90 days of history stays super compact!
        _hist_cutoff = (_latest_dt - _td(days=90)).isoformat()
        _hist_where = "WHERE s.captured_at >= ?" + (" AND s.house_id = ?" if house_id is not None else "")
        _hist_params = (_hist_cutoff, house_id) if house_id is not None else (_hist_cutoff,)
        hist_sql = f"""
            SELECT o.item_id, s.captured_at, o.min_unit_price_copper,
                   o.p25_unit_price_copper, o.median_unit_price_copper, o.total_available
            FROM auction_observations o
            JOIN snapshots s ON s.snapshot_id = o.snapshot_id
            {_hist_where}
            ORDER BY s.captured_at ASC, s.snapshot_id ASC
        """
        hist_rows = conn.execute(hist_sql, _hist_params).fetchall()
        for hr in hist_rows:
            history_map.setdefault(int(hr["item_id"]), []).append(
                [
                    str(hr["captured_at"])[:16].replace("T", " "),
                    int(hr["min_unit_price_copper"]),
                    int(hr["p25_unit_price_copper"]),
                    int(hr["median_unit_price_copper"]),
                    int(hr["total_available"]),
                ]
            )

        fee_mult = Decimal("1") - Decimal(str(ah_fee_rate))
        for r in rows:
            iid = int(r["item_id"])
            cur_min = int(r["min_unit_price_copper"]) if r["min_unit_price_copper"] is not None else None
            p25_val = int(r["p25_unit_price_copper"]) if r["p25_unit_price_copper"] is not None else None
            med_val = int(r["median_unit_price_copper"]) if r["median_unit_price_copper"] is not None else None
            avail_val = int(r["total_available"]) if r["total_available"] is not None else 0
            sample_val = int(r["sample_size"]) if r["sample_size"] is not None else 0

            override_rec = FOREVER_RECIPE_OVERRIDES.get(iid)
            curated_reags = CRAFT_RECIPES.get(iid)
            db_rec = db_recipes.get(iid)
            if override_rec is not None:
                active_reags, out_qty, prof_ru = override_rec
            elif db_rec is not None:
                active_reags, out_qty, prof_ru = db_rec
            elif curated_reags is not None:
                active_reags = curated_reags
                out_qty = 1
                prof_ru = _classify_item_group(iid, str(r["category"]))
            else:
                active_reags, out_qty, prof_ru = None, 1, None

            if iid in FOREVER_FIRST_AID_ITEMS or prof_ru == "Первая помощь":
                prof_ru = "Первая помощь"

            is_craftable = active_reags is not None
            craft_cost = _compute_craft_cost(active_reags, price_map, out_qty) if is_craftable else None
            reagent_batches: int | None = None
            if is_craftable and active_reags:
                reagent_batches = min(avail_map.get(rid, 0) // max(1, rqty) for rid, rqty in active_reags)
            craft_profit: int | None = None
            roi_pct: float | None = None
            if craft_cost is not None and cur_min is not None:
                after_fee = int((Decimal(cur_min) * fee_mult).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                craft_profit = after_fee - craft_cost
                if craft_cost > 0:
                    roi_pct = round((craft_profit / craft_cost) * 100.0, 1)

            h_pts = history_map.get(iid)
            signal, sig_score, sig_reason = _evaluate_trade_decision(
                current_min=cur_min,
                p25=p25_val,
                median=med_val,
                craft_cost=craft_cost,
                craft_profit=craft_profit,
                roi_pct=roi_pct,
                avail=avail_val,
                sample_size=sample_val,
                history_pts=h_pts,
                reagent_batches=reagent_batches,
            )
            liq_label = _classify_liquidity(avail_val, sample_val, cur_min)
            trend_pct, trend_dir = _compute_price_trend(h_pts)

            # Skip curated items that have neither AH listings nor a craft recipe
            if cur_min is None and not is_craftable:
                continue

            if prof_ru == "Первая помощь":
                group_label = "Первая помощь"
            elif prof_ru and prof_ru != "other":
                group_label = prof_ru
            elif iid in seed_set:
                group_label = _classify_item_group(iid, str(r["category"]))
            else:
                group_label = "Весь рынок"

            raw_name = str(r["name_ru"]) if r["name_ru"] is not None else ""
            raw_qual = str(r["quality"]) if r["quality"] else None
            if iid in forever_catalog:
                if _is_placeholder_name(raw_name):
                    raw_name = forever_catalog[iid][0]
                if not raw_qual:
                    raw_qual = forever_catalog[iid][1]

            items_out.append(
                DashboardItemRow(
                    item_id=iid,
                    name_ru=raw_name,
                    group_label=group_label,
                    is_craftable=is_craftable,
                    profession_ru=prof_ru,
                    current_min_copper=cur_min,
                    p25_copper=p25_val,
                    current_median_copper=med_val,
                    craft_cost_copper=craft_cost,
                    craft_profit_copper=craft_profit,
                    roi_pct=roi_pct,
                    trade_signal=signal,
                    signal_score=sig_score,
                    signal_reason=sig_reason,
                    liquidity_label=liq_label,
                    sample_size=sample_val,
                    reagents_text=_format_reagents_text(active_reags, all_item_names),
                    total_available=avail_val,
                    icon_url=str(r["icon_url"]) if r["icon_url"] else None,
                    description_ru=str(r["description_ru"]) if r["description_ru"] else None,
                    quality=raw_qual,
                    reagents_list=active_reags,
                    output_qty=out_qty,
                    trend_pct=trend_pct,
                    trend_dir=trend_dir,
                )
            )

    items_out.sort(key=lambda x: (x.group_label, x.name_ru))
    included_ids = {it.item_id for it in items_out}
    forever_catalog = _load_forever_items_catalog()
    extra_catalog: dict[str, list[str]] = {}
    for cr in conn.execute("SELECT item_id, name_ru, icon_url, quality, category FROM items").fetchall():
        cid = int(cr["item_id"])
        if cid not in included_ids:
            cname = str(cr["name_ru"]) if cr["name_ru"] is not None else ""
            cqual = str(cr["quality"]) if cr["quality"] else ""
            if cid in forever_catalog:
                if _is_placeholder_name(cname):
                    cname = forever_catalog[cid][0]
                if not cqual:
                    cqual = forever_catalog[cid][1]
            extra_catalog[str(cid)] = [
                cname,
                str(cr["icon_url"]) if cr["icon_url"] else "",
                cqual or "COMMON",
                _classify_item_group(cid, str(cr["category"] or "other")),
            ]
    for cid, (cname, cqual) in forever_catalog.items():
        if cid not in included_ids and str(cid) not in extra_catalog:
            extra_catalog[str(cid)] = [cname, "", cqual or "COMMON", "Весь рынок"]
    transmutes = build_transmute_report(conn, ah_fee_rate=ah_fee_rate, history_days=7, now=ref_now)
    p25_lookup = {it.item_id: (it.p25_copper or it.current_min_copper or 0) for it in items_out if (it.p25_copper or it.current_min_copper)}
    live_items_map: dict[int, dict] = {}
    for cand in (Path("data/live_telemetry.json"), Path(__file__).resolve().parents[2] / "data" / "live_telemetry.json"):
        if cand.is_file():
            try:
                raw_lt = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(raw_lt, dict) and isinstance(raw_lt.get("items"), dict):
                    for lk, lv in raw_lt["items"].items():
                        if isinstance(lv, dict):
                            live_items_map[int(lk)] = lv
                    break
            except Exception:
                pass
    intel_data = _compute_intel_analytics(items_out, history_map, p25_lookup, live_items_map)

    return {
        "generated_at": ref_now.isoformat(),
        "snapshot": dict(latest_snap) if latest_snap else None,
        "house_id": house_id,
        "items": items_out,
        "extra_catalog": extra_catalog,
        "history": history_map,
        "transmutes": transmutes,
        "intel": intel_data,
    }


_DE_UNCOMMON_TABLE = (
    (20, 10940, 2.0, 10938, 1.5, 10978),
    (25, 10940, 3.5, 10939, 1.5, 10978),
    (30, 11083, 2.0, 10998, 1.5, 11084),
    (35, 11083, 3.5, 11082, 1.5, 11138),
    (40, 11137, 2.0, 11134, 1.5, 11139),
    (45, 11137, 3.5, 11135, 1.5, 11177),
    (50, 11176, 2.0, 11174, 1.5, 11178),
    (55, 11176, 3.5, 11175, 1.5, 14343),
    (60, 16204, 2.0, 16202, 1.5, 14344),
    (999, 16204, 3.5, 16203, 1.5, 14344),
)
_DE_RARE_SHARD = (
    (25, 10978), (30, 11084), (35, 11138), (40, 11139),
    (45, 11177), (50, 11178), (55, 14343), (999, 14344),
)
_DE_WEAPON_SLOTS = {"Одноручное", "Двуручное", "Правая рука", "Дальний бой", "Оружие"}
_DE_EQUIP_SLOTS = _DE_WEAPON_SLOTS | {
    "Голова", "Шея", "Плечо", "Спина", "Грудь", "Запястья",
    "Кисти рук", "Пояс", "Ноги", "Ступни", "Палец", "Левая рука", "Щит",
}
_DE_MAT_SHORT = {
    10940: "Странная пыль", 11083: "Пыль духа", 11137: "Пыль провидения",
    11176: "Сонная пыль", 16204: "Пыль иллюзий",
    10938: "Мал. маг. субст.", 10939: "Бол. маг. субст.",
    10998: "Мал. астр. субст.", 11082: "Вел. астр. субст.",
    11134: "Мал. таин. субст.", 11135: "Вел. таин. субст.",
    11174: "Мал. субст. Пустоты", 11175: "Вел. субст. Пустоты",
    16202: "Мал. вечн. субст.", 16203: "Вел. вечн. субст.",
    10978: "Мал. мерц. осколок", 11084: "Бол. мерц. осколок",
    11138: "Мал. свет. осколок", 11139: "Бол. свет. осколок",
    11177: "Мал. светоз. осколок", 11178: "Бол. светоз. осколок",
    14343: "Мал. сверк. осколок", 14344: "Бол. сверк. осколок",
    20725: "Кристалл-источник",
}
_REQ_LVL_RE = re.compile(r"Требуется\s+(\d+)-й\s+уровень")


def _parse_equip_meta(desc: str | None) -> tuple[bool, int | None, int, bool]:
    """Return (is_weapon, ilvl_est, vendor_sp_copper, is_equip)."""
    if not desc or not desc.startswith("{"):
        return False, None, 0, False
    try:
        d = json.loads(desc)
    except Exception:
        return False, None, 0, False
    sp = int(d.get("sp") or 0)
    sl = str(d.get("sl") or "")
    is_eq = sl in _DE_EQUIP_SLOTS
    req_lvl: int | None = None
    if is_eq:
        for ln in d.get("l") or ():
            m = _REQ_LVL_RE.search(str(ln.get("t") or ""))
            if m:
                req_lvl = int(m.group(1))
                break
    ilvl = (req_lvl + 5) if req_lvl is not None else None
    return (sl in _DE_WEAPON_SLOTS), ilvl, sp, is_eq


def _calc_de_ev(quality: str | None, is_weapon: bool, ilvl: int | None, p25_map: dict[int, int]) -> tuple[int, str]:
    """Compute Classic WoW Disenchanting Expected Value in copper using live P25 mat prices."""
    if not ilvl or quality not in ("UNCOMMON", "RARE"):
        return 0, ""
    if quality == "UNCOMMON":
        row = next(r for r in _DE_UNCOMMON_TABLE if ilvl <= r[0])
        _, d_id, d_avg, e_id, e_avg, s_id = row
        w_d, w_e, w_s = (0.20, 0.75, 0.05) if is_weapon else (0.75, 0.20, 0.05)
        ev = w_d * d_avg * p25_map.get(d_id, 0) + w_e * e_avg * p25_map.get(e_id, 0) + w_s * p25_map.get(s_id, 0)
        lbl = _DE_MAT_SHORT.get(e_id if is_weapon else d_id, "Пыль/Субст.")
        return int(round(ev)), lbl
    s_id = next(r[1] for r in _DE_RARE_SHARD if ilvl <= r[0])
    ev = p25_map.get(s_id, 0)
    return int(round(ev)), _DE_MAT_SHORT.get(s_id, "Осколок")


def _calc_velocity_and_sellability(it: DashboardItemRow, lv: dict | None, pts: list[list]) -> dict:
    """Compute real Deals/Min (units/min), Market Size (gold/hr), Time-to-Sell (TTS), and LIVE Dip metrics."""
    cur = it.current_min_copper or 0
    p25 = it.p25_copper or cur
    v_drain = float(lv.get("vDrain") or 0) if lv else 0.0
    scans = int(lv.get("scans") or 0) if lv else 0
    wall_qty = int(lv.get("wallQty") or 0) if lv else 0
    p2_live = int(lv.get("p2") or lv.get("p1") or p25) if lv else p25
    dips = max(int(lv.get("dips") or 0), int(lv.get("dipCount") or 0)) if lv else 0
    dip_depth = float(lv.get("dipDepthAvg") or 0) if lv else 0.0
    dip_dur = float(lv.get("dipDurAvg") or 0) if lv else 0.0
    win_rate = lv.get("winRate") if (lv and lv.get("winRate") is not None) else None
    cls_score = int(lv.get("cls") or 0) if lv else 0

    is_live_vel = v_drain > 0
    if is_live_vel:
        vel_hr = v_drain
        eff_wall = max(1, wall_qty if wall_qty > 0 else max(1, it.total_available // 3))
        tts_min = round((eff_wall / max(0.1, vel_hr)) * 60.0, 1)
    else:
        # Estimate hourly turnover from negative Δ avail across snapshots
        neg_drops: list[float] = []
        if len(pts) >= 4:
            for i in range(1, len(pts)):
                da = pts[i - 1][4] - pts[i][4]
                if da > 0:
                    neg_drops.append(float(da))
        if neg_drops:
            vel_hr = round(sum(neg_drops) / max(1.0, len(pts) * 0.9), 2)
        else:
            vel_hr = round(max(0.05, it.total_available * (0.04 if it.liquidity_label == "Высокая" else 0.015)), 2)
        tts_min = round((max(1, it.total_available * 0.35) / max(0.05, vel_hr)) * 60.0, 1)

    units_per_min = round(vel_hr / 60.0, 2)
    market_gold_hr = round((vel_hr * p2_live) / 10000.0, 1) if p2_live > 0 else 0.0

    # Sellability 0..100 & human-readable TTS label
    if tts_min <= 15:
        sell_ease, tts_lbl, tts_tier = 96, f"~{max(1, int(round(tts_min)))}м", "instant"
    elif tts_min <= 60:
        sell_ease, tts_lbl, tts_tier = 80, f"~{int(round(tts_min))}м", "fast"
    elif tts_min <= 240:
        sell_ease, tts_lbl, tts_tier = 54, f"~{round(tts_min / 60.0, 1)}ч", "med"
    else:
        hrs = min(48, round(tts_min / 60.0, 1))
        sell_ease, tts_lbl, tts_tier = 22, f">{int(round(hrs))}ч" if hrs >= 12 else f"~{hrs}ч", "slow"

    if not is_live_vel:
        sell_ease = min(sell_ease, 72 if it.liquidity_label == "Высокая" else 48 if it.liquidity_label == "Средняя" else 18)

    dip_rate_pct = round(min(100.0, (dips / max(1, scans)) * 100.0), 1) if (dips > 0 and scans > 0) else 0.0
    return {
        "vel_hr": round(vel_hr, 1),
        "units_per_min": units_per_min,
        "market_gold_hr": market_gold_hr,
        "is_live_vel": is_live_vel,
        "tts_min": tts_min,
        "tts_lbl": tts_lbl,
        "tts_tier": tts_tier,
        "sell_ease": sell_ease,
        "dips": dips,
        "dip_rate_pct": dip_rate_pct,
        "dip_depth": round(dip_depth, 1),
        "dip_dur": round(dip_dur, 1),
        "win_rate": round(float(win_rate), 1) if win_rate is not None else None,
        "scans": scans,
        "cls": cls_score,
        "p1_live": int(lv.get("p1") or 0) if lv else 0,
        "p2_live": int(lv.get("p2") or 0) if lv else 0,
    }


def _compute_intel_analytics(
    items_out: list[DashboardItemRow],
    history_map: dict[int, list[list]],
    p25_map: dict[int, int],
    live_items_map: dict[int, dict] | None = None,
) -> dict:
    """Compute McKinsey-grade quant analytics for all 3 Pillars: Macro, Sniper (LIVE Dips + Deals/Min), Professions & DE."""
    live_items_map = live_items_map or {}
    liquid_items = [it for it in items_out if (it.current_min_copper or 0) > 0 and it.liquidity_label != "Низкая"]
    # 1. MACRO MARKET PULSE
    weighted_trends: list[tuple[float, float]] = []
    breadth_up = breadth_down = breadth_flat = 0
    at_floor_cnt = at_peak_cnt = 0
    sector_acc: dict[str, dict] = {}
    hour_buckets: list[list[float]] = [[] for _ in range(24)]

    item_hist_stats: dict[int, dict] = {}

    for it in items_out:
        pts = history_map.get(it.item_id) or []
        cur = it.current_min_copper or 0
        if len(pts) >= 6 and cur > 0:
            mins = sorted(p[1] for p in pts if p[1] > 0)
            if len(mins) >= 6:
                n = len(mins)
                p10 = mins[max(0, int(n * 0.10))]
                p20 = mins[max(0, int(n * 0.20))]
                p50 = mins[n // 2]
                p80 = mins[min(n - 1, int(n * 0.80))]
                p90 = mins[min(n - 1, int(n * 0.90))]
                vol_pct = round(((p90 - p10) / p10) * 100.0, 1) if p10 > 0 else 0.0
                # Per-item hourly averages (UTC)
                h_vals: dict[int, list[int]] = {}
                for p in pts:
                    try:
                        hh = int(str(p[0])[11:13])
                        if 0 <= hh < 24 and p[1] > 0:
                            h_vals.setdefault(hh, []).append(p[1])
                    except Exception:
                        pass
                h_avgs = {h: statistics.median(vs) for h, vs in h_vals.items() if vs}
                best_buy_h = min(h_avgs, key=h_avgs.get) if h_avgs else None
                best_sell_h = max(h_avgs, key=h_avgs.get) if h_avgs else None
                item_hist_stats[it.item_id] = {
                    "p10": p10, "p20": p20, "p50": p50, "p80": p80, "p90": p90,
                    "vol_pct": vol_pct, "buy_h": best_buy_h, "sell_h": best_sell_h,
                }
                if it.liquidity_label != "Низкая":
                    if cur <= p20:
                        at_floor_cnt += 1
                    elif cur >= p80:
                        at_peak_cnt += 1
                    if p50 > 0 and len(h_avgs) >= 8:
                        for hh, mv in h_avgs.items():
                            rel = ((mv - p50) / p50) * 100.0
                            if -40.0 <= rel <= 40.0:
                                hour_buckets[hh].append(rel)

    for it in liquid_items:
        tr = it.trend_pct
        if tr is not None:
            w = math.sqrt(max(1.0, ((it.current_min_copper or 0) * max(1, it.total_available)) / 10000.0))
            weighted_trends.append((tr, w))
            if tr >= 2.0:
                breadth_up += 1
            elif tr <= -2.0:
                breadth_down += 1
            else:
                breadth_flat += 1
        sec = it.profession_ru if (it.profession_ru and it.profession_ru != "—") else (it.group_label or "Весь рынок")
        b = sector_acc.setdefault(sec, {"w_sum": 0.0, "tw_sum": 0.0, "up": 0, "cnt": 0, "floor": 0, "top_name": "", "top_tr": -999.0, "top_id": 0})
        b["cnt"] += 1
        st = item_hist_stats.get(it.item_id)
        if st and (it.current_min_copper or 0) <= st["p20"]:
            b["floor"] += 1
        if tr is not None:
            w = math.sqrt(max(1.0, ((it.current_min_copper or 0) * max(1, it.total_available)) / 10000.0))
            b["w_sum"] += w
            b["tw_sum"] += tr * w
            if tr >= 2.0:
                b["up"] += 1
            if tr > b["top_tr"]:
                b["top_tr"] = tr
                b["top_name"] = it.name_ru
                b["top_id"] = it.item_id

    # Winsorized weighted median for Server Price Index (immune to +800% micro-item outliers)
    price_index_7d = 0.0
    if weighted_trends:
        clipped = sorted((max(-40.0, min(40.0, t)), w) for t, w in weighted_trends)
        tot_w = sum(w for _, w in clipped)
        if tot_w > 0:
            half_w = tot_w / 2.0
            acc_w = 0.0
            for t_val, w_val in clipped:
                acc_w += w_val
                if acc_w >= half_w:
                    price_index_7d = round(t_val, 1)
                    break
    if price_index_7d >= 2.5:
        regime = "ИНФЛЯЦИЯ · Держать товар"
        regime_tone = "pos"
    elif price_index_7d <= -2.5:
        regime = "ДЕФЛЯЦИЯ · Ловить дно"
        regime_tone = "neg"
    else:
        regime = "РАВНОВЕСИЕ · Точечный выбор"
        regime_tone = "flat"

    total_b = max(1, breadth_up + breadth_down + breadth_flat)
    sectors_out = []
    for sname, d in sector_acc.items():
        if d["cnt"] < 3:
            continue
        avg_tr = round(d["tw_sum"] / d["w_sum"], 1) if d["w_sum"] > 0 else 0.0
        sectors_out.append({
            "name": sname,
            "avg_trend": avg_tr,
            "up_pct": round((d["up"] / max(1, d["cnt"])) * 100),
            "cnt": d["cnt"],
            "floor_cnt": d["floor"],
            "top_name": d["top_name"],
            "top_tr": round(d["top_tr"], 1) if d["top_tr"] > -900 else 0.0,
            "top_id": d["top_id"],
        })
    sectors_out.sort(key=lambda x: x["avg_trend"], reverse=True)

    hourly_global = [
        round(statistics.median(b), 2) if len(b) >= 5 else 0.0
        for b in hour_buckets
    ]

    # 2. SNIPER INTELLIGENCE & 5 TACTICS + 3. DISENCHANTING EV
    # Pre-build Craft Reagent Link Map (reagent_id -> best profitable liquid craft using it)
    craft_reagent_map: dict[int, tuple[str, int]] = {}
    for it_c in items_out:
        if it_c.is_craftable and (it_c.craft_profit_copper or 0) >= 2000 and it_c.liquidity_label != "Низкая" and it_c.reagents_list:
            for rid, _rqty in it_c.reagents_list:
                prev = craft_reagent_map.get(rid)
                if prev is None or int(it_c.craft_profit_copper) > prev[1]:
                    craft_reagent_map[rid] = (it_c.name_ru, int(it_c.craft_profit_copper))

    sniper_rows: list[dict] = []
    de_craft_rows: list[dict] = []
    de_ah_rows: list[dict] = []

    for it in items_out:
        is_wep, ilvl, vendor_sp, is_eq = _parse_equip_meta(it.description_ru)
        de_ev, de_lbl = _calc_de_ev(it.quality, is_wep, ilvl, p25_map) if is_eq else (0, "")
        cur = it.current_min_copper or 0
        p25 = it.p25_copper or cur
        st = item_hist_stats.get(it.item_id)

        # Craft -> Disenchant Shuffle
        if is_eq and it.is_craftable and (it.craft_cost_copper or 0) > 0 and de_ev > 0:
            de_net = int(round(de_ev * 0.95)) - int(it.craft_cost_copper)
            if de_net >= 500:  # >= 5s net profit per craft->DE
                de_roi = round((de_net / it.craft_cost_copper) * 100.0, 1)
                de_craft_rows.append({
                    "item_id": it.item_id,
                    "name_ru": it.name_ru,
                    "icon": it.icon_url or "",
                    "quality": it.quality or "UNCOMMON",
                    "profession": it.profession_ru or "—",
                    "ilvl": ilvl or 0,
                    "is_weapon": is_wep,
                    "craft_cost": int(it.craft_cost_copper),
                    "de_ev": de_ev,
                    "net_profit": de_net,
                    "roi": de_roi,
                    "yield_lbl": de_lbl,
                })

        # AH -> Disenchant Arbitrage
        if is_eq and cur > 0 and de_ev > 0:
            de_net_ah = int(round(de_ev * 0.95)) - cur
            if de_net_ah >= 500:
                de_roi_ah = round((de_net_ah / cur) * 100.0, 1)
                de_ah_rows.append({
                    "item_id": it.item_id,
                    "name_ru": it.name_ru,
                    "icon": it.icon_url or "",
                    "quality": it.quality or "UNCOMMON",
                    "ilvl": ilvl or 0,
                    "ah_min": cur,
                    "de_ev": de_ev,
                    "net_profit": de_net_ah,
                    "roi": de_roi_ah,
                    "avail": it.total_available,
                    "yield_lbl": de_lbl,
                })

        # Sniper Tactics Classification (Fused with LIVE Addon Microstructure: Deals/Min, TTS, Dips, WinRate!)
        if cur <= 0:
            continue
        lv = live_items_map.get(it.item_id)
        pts = history_map.get(it.item_id) or []
        vel = _calc_velocity_and_sellability(it, lv, pts)
        floor_safe = max(vendor_sp, int(round(de_ev * 0.92)))
        tactic: str | None = None
        smart_cap = int(round(p25 * 0.85))
        target_sell = p25
        why = ""
        ev_score = 0

        # Priority 1: Real LIVE Addon Dip & Velocity Radar (proven deals/min + recorded dips!)
        if vel["is_live_vel"] and (vel["dips"] >= 1 or vel["market_gold_hr"] >= 50.0):
            live_floor = vel["p2_live"] if vel["p2_live"] > 0 else p25
            depth_disc = max(0.12, min(0.30, (vel["dip_depth"] / 100.0) if vel["dip_depth"] >= 10 else 0.15))
            smart_cap = max(1, int(round(live_floor * (1.0 - depth_disc))))
            target_sell = live_floor
            net_m = int(round(target_sell * 0.95)) - smart_cap
            if net_m >= 50 or vel["dips"] >= 2:
                tactic = "live_dips"
                # Market Size (gold/hr) + Dip Frequency + Ease of Sale (TTS) + WinRate
                size_pts = min(30, int(math.log10(max(1.0, vel["market_gold_hr"] + 1.0)) * 10))
                dip_pts = min(30, int(math.log10(max(1.0, vel["dips"] + 1.0)) * 12) + int(min(10, vel["dip_rate_pct"] * 0.5)))
                ease_pts = int(vel["sell_ease"] * 0.25)
                wr_pts = int((vel["win_rate"] / 100.0) * 15) if vel["win_rate"] is not None else 7
                ev_score = min(99, max(45, size_pts + dip_pts + ease_pts + wr_pts))
                dur_part = f" · живёт {vel['dip_dur']:.0f}с" if vel["dip_dur"] > 0 else ""
                wr_part = f" · WR {vel['win_rate']:.0f}%" if vel["win_rate"] is not None else ""
                why = f"LIVE {vel['vel_hr']:.0f} шт/ч ({vel['market_gold_hr']:.0f} з/ч) · {vel['dips']} прос.{dur_part}{wr_part}"
        elif floor_safe > 0 and cur < floor_safe and (floor_safe - cur) >= 500:
            tactic = "floor_zero_risk"
            smart_cap = floor_safe
            target_sell = floor_safe
            net_m = floor_safe - cur
            ev_score = min(88, 68 + int(min(20, net_m / 1200)))
            why = f"Ниже {'вендора' if vendor_sp >= de_ev * 0.92 else 'распыла (' + de_lbl + ')'} — 0% риска убытка"
        elif it.liquidity_label != "Низкая":
            p10 = st["p10"] if st else int(p25 * 0.85)
            p20 = st["p20"] if st else int(p25 * 0.90)
            p80 = st["p80"] if st else int(p25 * 1.10)
            vol = st["vol_pct"] if st else 0.0
            disc_p25 = ((p25 - cur) / p25) * 100.0 if p25 > 0 else 0.0
            smart_cap = min(int(round(p25 * 0.85)), p10) if p10 > 0 else int(round(p25 * 0.85))
            smart_cap = max(1, smart_cap)
            net_m = int(round(p25 * 0.95)) - smart_cap

            if disc_p25 >= 18.0 and (int(round(p25 * 0.95)) - cur) >= 2000 and it.total_available <= 80:
                tactic = "wall_reset"
                smart_cap = cur
                target_sell = p25
                net_m = int(round(p25 * 0.95)) - cur
                ev_score = min(96, int(58 + min(22, disc_p25 * 0.8) + min(16, net_m / 2500)))
                why = f"Спред к P25 -{disc_p25:.0f}% (выкуп стенки и релист на P25)"
            elif it.liquidity_label == "Высокая" and it.total_available >= 20 and vol >= 10.0 and net_m >= 800:
                tactic = "micro_flip"
                target_sell = p25
                ev_score = min(95, int(56 + min(22, vol * 0.65) + min(17, it.signal_score * 0.22)))
                why = f"Высокий оборот ({it.total_available} шт.), амплитуда {vol:.0f}% — быстрый флип"
            elif st and cur <= p20 and p80 > cur * 1.10 and (int(round(p80 * 0.95)) - cur) >= 1000:
                tactic = "swing_dip"
                smart_cap = cur
                target_sell = p80
                net_m = int(round(p80 * 0.95)) - cur
                ev_score = min(93, int(52 + min(24, ((p80 - cur) / cur) * 55) + min(17, it.signal_score * 0.22)))
                why = f"На 7д дне (P20), возврат к P80 даёт +{((p80 - cur) / cur) * 100:.0f}%"

        if tactic:
            # 1) Falling Knife Guard (24h trend <= -5% deepens smart_cap & flags risk)
            tr_chk = float(it.trend_pct) if it.trend_pct is not None else 0.0
            falling_knife = False
            if tr_chk <= -5.0 and tactic != "floor_zero_risk":
                falling_knife = True
                extra_cut = min(0.15, abs(tr_chk) / 100.0)
                smart_cap = max(1, int(round(smart_cap * (1.0 - extra_cut))))

            net_margin = int(round(target_sell * 0.95)) - smart_cap if tactic != "floor_zero_risk" else (target_sell - cur)
            margin_pct = round((net_margin / max(1, smart_cap)) * 100.0, 1)

            # 2) Realized Sniper EV (Gold/hr per slot) & Profit per 1 Click
            est_lot_qty = max(1, min(20, int(lv.get("q1") or 1))) if lv else max(1, min(5, it.total_available // 15))
            if target_sell >= 100_000:  # >= 10g/unit items usually trade in 1-2 unit lots
                est_lot_qty = min(est_lot_qty, 2)
            deal_profit = max(0, net_margin * est_lot_qty)
            if vel["is_live_vel"]:
                dips_per_hr = min(12.0, max(0.35, (vel["dips"] / max(1, vel["scans"])) * 30.0)) if vel["dips"] > 0 else 0.45
            else:
                dips_per_hr = 0.40 if tactic in ("wall_reset", "floor_zero_risk") else 0.30
            wr_eff = (vel["win_rate"] / 100.0) if vel["win_rate"] is not None else 0.55
            tts_mult = 1.0 if vel["tts_min"] <= 30 else 0.85 if vel["tts_min"] <= 90 else 0.60 if vel["tts_min"] <= 240 else 0.30
            knife_mult = 0.55 if falling_knife else 1.0
            ev_gold_hr = round((dips_per_hr * deal_profit * wr_eff * tts_mult * knife_mult) / 10000.0, 1)

            # 3) Competition Index (Low / Med / Bots)
            if vel["win_rate"] is not None:
                if vel["win_rate"] >= 65.0 or (vel["dip_dur"] >= 25.0 and vel["win_rate"] >= 50.0):
                    comp_tier = "low"
                elif vel["win_rate"] < 30.0 or (0 < vel["dip_dur"] < 8.0):
                    comp_tier = "bots"
                else:
                    comp_tier = "med"
            elif 0 < vel["dip_dur"] < 10.0:
                comp_tier = "bots"
            else:
                comp_tier = "med"

            # 4) Reagent -> Craft Link & Explicit Exit Strategy
            craft_link = craft_reagent_map.get(it.item_id)
            craft_target = craft_link[0] if craft_link else ""
            if craft_target:
                exit_kind = "craft"
                exit_lbl = f"⚒ В крафт: {craft_target[:20]}"
            elif vel["tts_tier"] in ("instant", "fast"):
                exit_kind = "fast_p2"
                exit_lbl = "⚡ Слить по p2-1c"
            elif st and st["sell_h"] is not None and (st["vol_pct"] or 0) >= 12.0:
                exit_kind = "hold_peak"
                exit_lbl = "⏳ До пика"
            elif it.total_available >= 60:
                exit_kind = "stacks"
                exit_lbl = "📦 Стаками ×20"
            else:
                exit_kind = "p25"
                exit_lbl = "📌 Релист на P25"

            sniper_rows.append({
                "item_id": it.item_id,
                "name_ru": it.name_ru,
                "icon": it.icon_url or "",
                "quality": it.quality or "COMMON",
                "tactic": tactic,
                "cur_min": vel["p1_live"] if vel["p1_live"] > 0 else cur,
                "smart_cap": smart_cap,
                "target_sell": target_sell,
                "net_margin": net_margin,
                "margin_pct": margin_pct,
                "deal_profit": deal_profit,
                "est_lot_qty": est_lot_qty,
                "ev_gold_hr": ev_gold_hr,
                "dips_per_hr": round(dips_per_hr, 2),
                "wr_eff_pct": round(wr_eff * 100),
                "tts_mult": tts_mult,
                "knife_mult": knife_mult,
                "falling_knife": falling_knife,
                "trend_pct": round(tr_chk, 1),
                "comp_tier": comp_tier,
                "craft_target": craft_target,
                "exit_kind": exit_kind,
                "exit_lbl": exit_lbl,
                "vol_pct": st["vol_pct"] if st else 0.0,
                "buy_h": st["buy_h"] if st else None,
                "sell_h": st["sell_h"] if st else None,
                "avail": it.total_available,
                "liquidity": it.liquidity_label,
                "ev_score": ev_score,
                "why": why,
                "units_per_min": vel["units_per_min"],
                "market_gold_hr": vel["market_gold_hr"],
                "is_live_vel": vel["is_live_vel"],
                "tts_lbl": vel["tts_lbl"],
                "tts_tier": vel["tts_tier"],
                "sell_ease": vel["sell_ease"],
                "dips": vel["dips"],
                "dip_rate_pct": vel["dip_rate_pct"],
                "dip_depth": vel["dip_depth"],
                "dip_dur": vel["dip_dur"],
                "win_rate": vel["win_rate"],
            })

    # Balance tactical buckets ranked by Velocity (units/min = шт/м) first!
    sniper_by_tactic: dict[str, list[dict]] = {}
    for sr in sniper_rows:
        sniper_by_tactic.setdefault(sr["tactic"], []).append(sr)
    balanced_sniper: list[dict] = []
    for tk, lim in (("live_dips", 45), ("micro_flip", 30), ("wall_reset", 30), ("swing_dip", 30), ("floor_zero_risk", 25)):
        lst = sorted(sniper_by_tactic.get(tk, []), key=lambda x: (x["units_per_min"], x["dips"], x["ev_gold_hr"]), reverse=True)[:lim]
        balanced_sniper.extend(lst)
    balanced_sniper.sort(key=lambda x: (1 if x["tactic"] == "live_dips" else 0, x["units_per_min"], x["ev_gold_hr"]), reverse=True)
    sniper_rows = balanced_sniper
    de_craft_rows.sort(key=lambda x: (x["net_profit"], x["roi"]), reverse=True)
    de_ah_rows.sort(key=lambda x: (x["net_profit"], x["roi"]), reverse=True)

    # 3. PROFESSION REALISTIC P&L (Est. Gold / Day — strictly respects WoW Cooldowns!)
    COOLDOWN_DAILY_CAP = {
        14342: 0.25,   # Луноткань (4d CD)
        12360: 0.50,   # Арканитовый слиток (47h CD)
        251290: 0.50, 287011: 0.50, 900002: 0.50,  # Слиток легионита (47h CD)
        15407: 0.33,   # Очищенная глубокоскальная соль (3d CD)
        7076: 1.0, 7078: 1.0, 7080: 1.0, 7082: 1.0, 12803: 1.0, 12808: 1.0,  # Elemental transmutes (23h CD)
    }
    prof_acc: dict[str, list[dict]] = {}
    top_crafts_all: list[dict] = []
    for it in items_out:
        if not it.is_craftable or not it.profession_ru or it.profession_ru == "—":
            continue
        prof_p = it.craft_profit_copper or 0
        cost_p = it.craft_cost_copper or 0
        if prof_p < 1500 or cost_p <= 0 or it.liquidity_label == "Низкая":
            continue
        _, _, _, is_eq = _parse_equip_meta(it.description_ru)
        lv_c = live_items_map.get(it.item_id)
        vel_c = _calc_velocity_and_sellability(it, lv_c, history_map.get(it.item_id) or [])
        cd_cap = COOLDOWN_DAILY_CAP.get(it.item_id)
        if cd_cap is not None:
            est_daily = cd_cap
            is_cd = True
        elif vel_c["is_live_vel"]:
            # Real addon vDrain: assume you capture 12% of hourly market flow over 4 active hours
            est_daily = max(1, min(30, round(vel_c["vel_hr"] * 0.12 * 4.0)))
            is_cd = False
        elif is_eq:
            est_daily = max(1, min(3, round(it.total_available * 0.08)))
            is_cd = False
        else:
            est_daily = max(2, min(18, round(it.total_available * 0.10)))
            is_cd = False
        daily_gold = int(round(prof_p * est_daily))
        rec = {
            "item_id": it.item_id,
            "name_ru": it.name_ru,
            "icon": it.icon_url or "",
            "quality": it.quality or "COMMON",
            "profession": it.profession_ru,
            "profit": prof_p,
            "cost": cost_p,
            "roi": it.roi_pct or 0.0,
            "est_daily": est_daily,
            "is_cd": is_cd,
            "daily_gold": daily_gold,
            "capital_day": int(round(cost_p * est_daily)),
            "avail": it.total_available,
            "liquidity": it.liquidity_label,
            "score": it.signal_score,
            "units_per_min": vel_c["units_per_min"],
            "is_live_vel": vel_c["is_live_vel"],
            "tts_lbl": vel_c["tts_lbl"],
            "tts_tier": vel_c["tts_tier"],
            "sell_ease": vel_c["sell_ease"],
        }
        prof_acc.setdefault(it.profession_ru, []).append(rec)
        top_crafts_all.append(rec)

    prof_ranking = []
    for pname, recs in prof_acc.items():
        recs.sort(key=lambda x: x["daily_gold"], reverse=True)
        top5 = recs[:5]
        daily_cap = sum(r["daily_gold"] for r in top5)
        med_roi = round(statistics.median(r["roi"] for r in recs), 1)
        best = top5[0]
        if daily_cap >= 1_500_000:
            verdict = "🔥 Топ-ферма"
        elif daily_cap >= 450_000:
            verdict = "✅ Стабильный доход"
        elif daily_cap >= 120_000:
            verdict = "⚠ Узкая ниша"
        else:
            verdict = "❄ Низкий оборот"
        prof_ranking.append({
            "profession": pname,
            "profitable_cnt": len(recs),
            "daily_gold": daily_cap,
            "median_roi": med_roi,
            "best_name": best["name_ru"],
            "best_id": best["item_id"],
            "best_profit": best["profit"],
            "best_daily": best["daily_gold"],
            "verdict": verdict,
        })
    prof_ranking.sort(key=lambda x: x["daily_gold"], reverse=True)
    top_crafts_all.sort(key=lambda x: x["daily_gold"], reverse=True)

    return {
        "macro": {
            "price_index_7d": price_index_7d,
            "regime": regime,
            "regime_tone": regime_tone,
            "breadth_up": breadth_up,
            "breadth_down": breadth_down,
            "breadth_flat": breadth_flat,
            "breadth_up_pct": round((breadth_up / total_b) * 100),
            "breadth_down_pct": round((breadth_down / total_b) * 100),
            "at_floor_cnt": at_floor_cnt,
            "at_peak_cnt": at_peak_cnt,
            "sectors": sectors_out[:12],
            "hourly_global": hourly_global,
        },
        "sniper": {
            "rows": sniper_rows,
            "counts": {
                "all": len(sniper_rows),
                "live_dips": sum(1 for x in sniper_rows if x["tactic"] == "live_dips"),
                "micro_flip": sum(1 for x in sniper_rows if x["tactic"] == "micro_flip"),
                "wall_reset": sum(1 for x in sniper_rows if x["tactic"] == "wall_reset"),
                "swing_dip": sum(1 for x in sniper_rows if x["tactic"] == "swing_dip"),
                "floor_zero_risk": sum(1 for x in sniper_rows if x["tactic"] == "floor_zero_risk"),
            },
        },
        "professions": {
            "ranking": prof_ranking,
            "top_crafts": top_crafts_all[:50],
            "de_craft": de_craft_rows[:35],
            "de_ah": de_ah_rows[:35],
        },
    }


def _format_copper_html(copper: int | None) -> str:
    """Format integer copper as inline HTML with WoW gold/silver/copper coin icons."""
    if copper is None:
        return "—"
    sign = "-" if copper < 0 else ""
    a = abs(int(copper))
    g, rem = divmod(a, 10_000)
    s, c = divmod(rem, 100)
    parts: list[str] = []
    if g > 0:
        parts.append(f'{g}<span class="wt-coin wt-coin-g" title="з"></span>')
    if s > 0 or g > 0:
        parts.append(f'{s}<span class="wt-coin wt-coin-s" title="с"></span>')
    parts.append(f'{c}<span class="wt-coin wt-coin-c" title="м"></span>')
    return f'<span class="coin-price">{sign}{"".join(parts)}</span>'


def render_dashboard_html(data: dict) -> str:
    """Render a self-contained dark-mode HTML dashboard with current prices & craft costs."""
    snap = data["snapshot"] or {}
    snap_time = snap.get("captured_at", "—")
    house_id = data.get("house_id") or snap.get("house_id") or "—"

    transmute_rows_html = []
    for t in data["transmutes"]:
        profit_cls = "pos" if (t.net_profit_copper or 0) > 0 else "neg"
        transmute_rows_html.append(
            f"<tr>"
            f"<td>{html.escape(t.name_ru)}</td>"
            f"<td>{t.cooldown_hours}h</td>"
            f"<td>{_format_copper_html(t.input_cost_copper)}</td>"
            f"<td>{_format_copper_html(t.output_unit_price_copper)}</td>"
            f"<td class='{profit_cls}'>{_format_copper_html(t.net_profit_copper)}</td>"
            f"<td>{t.output_total_available if t.output_total_available is not None else '—'}</td>"
            f"<td>{html.escape(t.status_note)}</td>"
            f"</tr>"
        )

    def _json_for_script(obj: object) -> str:
        return (
            json.dumps(obj, ensure_ascii=False)
            .replace("&", "\\u0026")
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )

    items_json = _json_for_script(
        [
            {
                "item_id": it.item_id,
                "name_ru": it.name_ru,
                "group": it.group_label,
                "is_craftable": it.is_craftable,
                "profession": it.profession_ru or "—",
                "current_min": it.current_min_copper,
                "current_min_fmt": format_copper(it.current_min_copper),
                "p25": it.p25_copper,
                "p25_fmt": format_copper(it.p25_copper),
                "median": it.current_median_copper,
                "median_fmt": format_copper(it.current_median_copper),
                "craft_cost": it.craft_cost_copper,
                "craft_cost_fmt": format_copper(it.craft_cost_copper),
                "craft_profit": it.craft_profit_copper,
                "craft_profit_fmt": format_copper(it.craft_profit_copper),
                "roi": it.roi_pct,
                "roi_fmt": f"{it.roi_pct:+.1f}%" if it.roi_pct is not None else "—",
                "signal": it.trade_signal,
                "score": it.signal_score,
                "reason": it.signal_reason,
                "liquidity": it.liquidity_label,
                "samples": it.sample_size,
                "reagents": it.reagents_text,
                "avail": it.total_available,
                "icon": it.icon_url,
                "desc": it.description_ru,
                "quality": it.quality,
                "r_list": [[rid, rqty] for rid, rqty in it.reagents_list] if it.reagents_list else None,
                "out_qty": it.output_qty,
                "trend_pct": it.trend_pct,
                "trend_dir": it.trend_dir,
            }
            for it in data["items"]
        ]
    )
    extra_catalog_json = _json_for_script(data.get("extra_catalog", {}))
    initial_live_json = _json_for_script(data.get("initial_live"))
    intel_json = _json_for_script(data.get("intel") or {})
    history_json = _json_for_script(data.get("history", {}))

    profitable_crafts = sum(1 for it in data["items"] if (it.craft_profit_copper or 0) > 0 and it.liquidity_label != "Низкая")
    action_signals = sum(1 for it in data["items"] if it.trade_signal in {"КРАФТИТЬ", "СКУПКА", "ВЫГОДНО"})

    prof_order = [
        "Алхимия",
        "Портняжное дело",
        "Кузнечное дело",
        "Кожевничество",
        "Инженерное дело",
        "Наложение чар",
        "Кулинария",
        "Первая помощь",
        "Горное дело",
        "Травничество",
    ]
    prof_counts: dict[str, int] = {}
    for it in data["items"]:
        if it.group_label not in {"Весь рынок", "Трансмутации и реагенты"}:
            prof_counts[it.group_label] = prof_counts.get(it.group_label, 0) + 1
    ordered_profs = [p for p in prof_order if p in prof_counts or p in {"Алхимия", "Портняжное дело", "Первая помощь"}] + sorted(
        p for p in prof_counts if p not in prof_order
    )
    prof_icons = {
        "Алхимия": '<path d="M9 3h6"/><path d="M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3"/>',
        "Портняжное дело": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/>',
        "Первая помощь": '<path d="M12 5v14"/><path d="M5 12h14"/><rect x="3" y="3" width="18" height="18" rx="3"/>',
        "Кузнечное дело": '<path d="m15 12-8.5 8.5c-.83.83-2.17.83-3 0 0 0 0 0 0 0a2.12 2.12 0 0 1 0-3L12 9"/><path d="M17.64 15 22 10.64"/><path d="m20.91 11.7-1.25-1.25c-.6-.6-.93-1.4-.93-2.25v-.86L16.01 4.6a5.56 5.56 0 0 0-3.94-1.64H9l.92.82A6.18 6.18 0 0 1 12 8.4v1.56l2 2h2.47l2.26 1.91"/>',
        "Кожевничество": '<path d="M12 3c4 0 7 3 7 7 0 5-3 11-7 11S5 15 5 10c0-4 3-7 7-7z"/>',
        "Инженерное дело": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09c-.66 0-1.25.4-1.51 1z"/>',
        "Наложение чар": '<path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"/>',
        "Кулинария": '<path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2v0a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/>',
        "Горное дело": '<path d="m14 13-8.5 8.5a2.12 2.12 0 1 1-3-3L11 10"/><path d="m16 16 6-6"/><path d="m8 8 6-6"/><path d="m9 7 8 8"/>',
        "Травничество": '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/><path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>',
    }
    prof_nav_html = "".join(
        f'<button class="nav-btn" data-view="{html.escape(pname)}">'
        f'<span class="nav-left"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">'
        f'{prof_icons.get(pname, "<circle cx=12 cy=12 r=4/>")}</svg> {html.escape(pname)}</span>'
        f'<span class="nav-count">{prof_counts.get(pname, 0)}</span>'
        f'</button>'
        for pname in ordered_profs
    )
    prof_tabs_html = (
        '<button class="prof-tab active" data-view="overview">Обзор</button>'
        '<button class="prof-tab" data-view="signals">Сигналы</button>'
        '<button class="prof-tab" data-view="live_scan" style="border-color:rgba(52,211,153,0.38);"><span style="color:#34D399;">●</span> Игровой скан <span class="tab-cnt" id="tabLiveScanCount">0</span></button>'
        + "".join(
            f'<button class="prof-tab" data-view="{html.escape(pname)}">{html.escape(pname)} <span class="tab-cnt">{prof_counts.get(pname, 0)}</span></button>'
            for pname in ordered_profs
        )
        + f'<button class="prof-tab" data-view="ALL">Весь рынок <span class="tab-cnt">{len(data["items"])}</span></button>'
    )

    def _top_signals_for_prof(prof_name: str, limit: int = 6) -> list[DashboardItemRow]:
        candidates = [
            it
            for it in data["items"]
            if (it.profession_ru == prof_name or it.group_label == prof_name)
            and it.trade_signal in {"КРАФТИТЬ", "СКУПКА", "ВЫГОДНО"}
            and (it.craft_profit_copper or 0) > 0
        ]
        candidates.sort(key=lambda x: (x.signal_score, x.craft_profit_copper or 0), reverse=True)
        return candidates[:limit]

    def _render_signal_cards(rows: list[DashboardItemRow]) -> str:
        if not rows:
            return '<div class="meta">Нет активных сигналов в текущем снимке</div>'
        out = []
        for it in rows:
            sig_cls = "sig-craft" if it.trade_signal in {"КРАФТИТЬ", "ВЫГОДНО"} else ("sig-snipe" if it.trade_signal == "СКУПКА" else "sig-low")
            roi_txt = f" ({it.roi_pct:+.0f}%)" if it.roi_pct is not None else ""
            out.append(
                f"<div class='sig-row'>"
                f"<div><span class='badge {sig_cls}'>{html.escape(it.trade_signal)}</span> <b>{html.escape(it.name_ru)}</b> <span class='meta'>#{it.item_id} · ост. {it.total_available}</span></div>"
                f"<div class='pos'>+{_format_copper_html(it.craft_profit_copper)}{roi_txt}</div>"
                f"</div>"
                f"<div class='sig-sub'>АХ: {_format_copper_html(it.current_min_copper)} · Крафт: {_format_copper_html(it.craft_cost_copper)} · {html.escape(it.reagents_text)}</div>"
            )
        return "".join(out)

    def _render_prof_health(rows: list[DashboardItemRow], accent_hex: str) -> str:
        total = len(rows)
        if total == 0:
            return '<div class="meta">Нет позиций</div>'
        c_good = sum(1 for x in rows if x.trade_signal in {"КРАФТИТЬ", "ВЫГОДНО"})
        c_snipe = sum(1 for x in rows if x.trade_signal == "СКУПКА")
        c_warn = sum(1 for x in rows if x.trade_signal in {"ОСТОРОЖНО", "НЕЛИКВИД"})
        c_bad = max(0, total - c_good - c_snipe - c_warn)

        p_good = (c_good / total) * 100
        p_snipe = (c_snipe / total) * 100
        p_warn = (c_warn / total) * 100
        p_bad = max(0.0, 100.0 - p_good - p_snipe - p_warn)

        top_roi = sorted(
            [x for x in rows if x.trade_signal in {"КРАФТИТЬ", "СКУПКА", "ВЫГОДНО"} and (x.roi_pct or 0) > 0],
            key=lambda x: x.roi_pct or 0,
            reverse=True,
        )[:3]
        pills = "".join(
            f"<button class='quick-pill' data-id='{it.item_id}' title='Показать на графике'>"
            f"<span>{html.escape(it.name_ru[:22] + ('…' if len(it.name_ru) > 22 else ''))}</span>"
            f"<b class='mono' style='color:{accent_hex};'>+{it.roi_pct:.0f}%</b>"
            f"</button>"
            for it in top_roi
        ) or '<span class="meta">Нет ликвидных сигналов</span>'

        return (
            f"<div style='display:flex; justify-content:space-between; align-items:baseline; margin-bottom:10px;'>"
            f"<div><span class='dt-hex-big'>{c_good + c_snipe}</span> <span class='meta'>/ {total} ликвидных</span></div>"
            f"<span class='mono' style='font-size:12px; color:{accent_hex}; font-weight:600;'>{((c_good + c_snipe) / total) * 100:.0f}% рынка в плюсе</span>"
            f"</div>"
            f"<div class='seg-bar'>"
            f"<div style='width:{p_good:.1f}%; background:#2AB86F;' title='Крафтить/Выгодно: {c_good}'></div>"
            f"<div style='width:{p_snipe:.1f}%; background:#00B4D8;' title='Скупка: {c_snipe}'></div>"
            f"<div style='width:{p_warn:.1f}%; background:#F59E0B;' title='Осторожно/Неликвид: {c_warn}'></div>"
            f"<div style='width:{p_bad:.1f}%; background:#232D42;' title='Убыточно/Без цены: {c_bad}'></div>"
            f"</div>"
            f"<div class='seg-legend'>"
            f"<span><i style='background:#2AB86F'></i>Крафт: <b>{c_good}</b></span>"
            f"<span><i style='background:#00B4D8'></i>Скупка: <b>{c_snipe}</b></span>"
            f"<span><i style='background:#F59E0B'></i>Риск: <b>{c_warn}</b></span>"
            f"<span><i style='background:#334155'></i>Минус: <b>{c_bad}</b></span>"
            f"</div>"
            f"<div class='card-label' style='margin:12px 0 6px;'>Макс. ROI % (клик → график)</div>"
            f"<div style='display:flex; gap:6px; flex-wrap:wrap;'>{pills}</div>"
        )

    def _render_profit_svg(rows: list[DashboardItemRow], pill_bg: str = "#0078A8") -> str:
        if not rows:
            return '<div class="meta">Недостаточно данных для графика</div>'
        max_p = max((it.craft_profit_copper or 1) for it in rows)
        out = []
        for it in rows:
            val = max(0, it.craft_profit_copper or 0)
            pct = max(6, int((val / max_p) * 100))
            val_html = _format_copper_html(val)
            name_txt = html.escape(it.name_ru[:28] + ("…" if len(it.name_ru) > 28 else ""))
            out.append(
                f"<div class='dt-bar-row' data-id='{it.item_id}' style='cursor:pointer;'>"
                f"<span class='dt-bar-val mono'>{val_html}</span>"
                f"<div class='dt-bar-track'><div class='dt-bar-fill' style='width:{pct}%; background:{pill_bg};'>{name_txt}</div></div>"
                f"</div>"
            )
        return "".join(out)

    alch_all = [it for it in data["items"] if (it.profession_ru == "Алхимия" or it.group_label == "Алхимия") and it.is_craftable]
    tailor_all = [it for it in data["items"] if (it.profession_ru == "Портняжное дело" or it.group_label == "Портняжное дело") and it.is_craftable]
    alch_top = _top_signals_for_prof("Алхимия", 5)
    tailor_top = _top_signals_for_prof("Портняжное дело", 5)
    illiquid_count = sum(1 for it in data["items"] if it.trade_signal == "НЕЛИКВИД")
    best_liquid = max(
        (it for it in data["items"] if it.trade_signal in {"КРАФТИТЬ", "СКУПКА", "ВЫГОДНО"} and (it.craft_profit_copper or 0) > 0),
        key=lambda x: x.craft_profit_copper or 0,
        default=None,
    )
    best_liquid_html = f"+{_format_copper_html(best_liquid.craft_profit_copper)}" if best_liquid else "—"
    best_liquid_sub = html.escape(best_liquid.name_ru) if best_liquid else "—"

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate" />
<meta http-equiv="Pragma" content="no-cache" />
<meta http-equiv="Expires" content="0" />
<meta name="app-build" content="{html.escape(__version__)}|{html.escape(str(snap_time))}" />
<title>Goblin Broker: Forever — WoW: Forever EU Орда</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Cdefs%3E%3ClinearGradient id='g1' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%23FEF08A'/%3E%3Cstop offset='55%25' stop-color='%23EAB308'/%3E%3Cstop offset='100%25' stop-color='%23B45309'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='32' height='32' rx='7' fill='%230B0F17'/%3E%3Cpath d='M2 7 L11 11 L10 16 Z M30 7 L21 11 L22 16 Z' fill='url(%23g1)'/%3E%3Cpath d='M9.5 10 L22.5 10 L20.5 22.5 L16 28.5 L11.5 22.5 Z' fill='url(%23g1)'/%3E%3Cpath d='M11.5 14.5 L15 16 L12 17 Z' fill='%230B0F17'/%3E%3Cpath d='M15 21.5 L16 17 L17 21.5 Z' fill='%230B0F17'/%3E%3Ccircle cx='20' cy='15.5' r='4.2' fill='%23064E3B' stroke='%23FEF08A' stroke-width='1.6'/%3E%3Ccircle cx='20' cy='15.5' r='2.2' fill='%2334D399'/%3E%3Cpath d='M23 19 L23 25' stroke='%2334D399' stroke-width='1.5' stroke-linecap='round'/%3E%3C/svg%3E" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet" />
<style>
  :root {{
    --bg: #030508; --rail: #070A11; --card: #0D111A; --card-alt: #151C2B;
    --border: rgba(255, 255, 255, 0.08); --border-strong: rgba(255, 255, 255, 0.17);
    --text: #F5F7FA; --muted: #8B95A7; --accent: #38BDF8; --accent-soft: rgba(56, 189, 248, 0.14);
    --pos: #34D399; --neg: #FB7185; --warn: #F59E0B; --purple: #A78BFA;
  }}
  * {{ box-sizing: border-box; scrollbar-width: thin; scrollbar-color: #263147 #070A11; }}
  ::-webkit-scrollbar {{ width: 7px; height: 7px; }}
  ::-webkit-scrollbar-track {{ background: #070A11; }}
  ::-webkit-scrollbar-thumb {{ background: #263147; border-radius: 999px; border: 2px solid #070A11; }}
  ::-webkit-scrollbar-thumb:hover {{ background: #38BDF8; }}
  ::-webkit-scrollbar-corner {{ background: #070A11; }}
  body {{
    margin: 0;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", sans-serif;
    background:
      radial-gradient(1200px 460px at 52% -140px, rgba(56, 189, 248, 0.11), transparent 68%),
      radial-gradient(700px 380px at 88% 12%, rgba(52, 211, 153, 0.05), transparent 70%),
      var(--bg);
    color: var(--text);
    line-height: 1.45;
    font-variant-numeric: tabular-nums;
    -webkit-font-smoothing: antialiased;
  }}
  .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; }}
  .shell {{ display: grid; grid-template-columns: 232px 1fr; min-height: 100vh; }}
  .rail {{
    background: var(--rail);
    border-right: 1px solid var(--border);
    padding: 18px 14px;
    display: flex;
    flex-direction: column;
    gap: 14px;
    position: sticky;
    top: 0;
    height: 100vh;
    overflow-y: auto;
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; padding: 4px 6px; }}
  .brand-mark {{
    width: 34px; height: 34px; border-radius: 9px; flex-shrink: 0;
    background: #0B0F17; border: 1.5px solid rgba(250, 204, 21, 0.55);
    display: grid; place-items: center;
    box-shadow: 0 2px 10px rgba(250, 204, 21, 0.14);
  }}
  .brand-title {{ font-weight: 700; font-size: 14px; letter-spacing: -0.01em; }}
  .brand-sub {{ font-size: 11px; color: var(--muted); }}
  .nav-group {{ display: flex; flex-direction: column; gap: 3px; }}
  .nav-label {{ font-size: 10.5px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); padding: 6px 10px 4px; font-weight: 600; list-style: none; }}
  summary.nav-label {{ cursor: pointer; display: flex; align-items: center; justify-content: space-between; user-select: none; }}
  summary.nav-label::-webkit-details-marker {{ display: none; }}
  details.nav-group[open] summary.nav-label::after {{ content: "▾"; font-size: 11px; }}
  details.nav-group:not([open]) summary.nav-label::after {{ content: "▸"; font-size: 11px; }}
  .nav-btn {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    width: 100%; background: transparent; border: 1px solid transparent; border-radius: 8px;
    color: var(--muted); padding: 7px 10px; font-size: 13px; font-weight: 500;
    cursor: pointer; font-family: inherit; text-align: left; transition: all .14s ease;
  }}
  .nav-btn:hover {{ background: rgba(255,255,255,0.045); color: var(--text); }}
  .nav-btn.active {{
    background: linear-gradient(90deg, rgba(56,189,248,0.16), rgba(56,189,248,0.05));
    border-color: rgba(56,189,248,0.34); color: #FFFFFF;
    box-shadow: inset 2px 0 0 var(--accent), 0 4px 14px rgba(0,0,0,0.32);
  }}
  .nav-left {{ display: inline-flex; align-items: center; gap: 9px; }}
  .nav-count {{ font-family: "JetBrains Mono", monospace; font-size: 10.5px; color: var(--muted); background: rgba(255,255,255,0.05); padding: 1px 6px; border-radius: 999px; }}
  .rail-footer {{
    margin-top: auto;
    background: linear-gradient(180deg, rgba(18,23,34,0.85), rgba(10,13,20,0.95));
    border: 1px solid var(--border); border-radius: 12px; padding: 12px 13px; font-size: 11.5px; color: var(--muted);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.06);
  }}
  .main {{ display: flex; flex-direction: column; min-width: 0; }}
  .context-bar {{
    position: sticky; top: 0; z-index: 10;
    background: rgba(5, 7, 12, 0.78); backdrop-filter: saturate(180%) blur(20px);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    border-bottom: 1px solid var(--border);
    padding: 11px 24px;
    display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap;
  }}
  .crumb {{ display: flex; align-items: center; gap: 8px; font-size: 13px; }}
  .crumb b {{ color: var(--text); }}
  .crumb span {{ color: var(--muted); }}
  .ctx-right {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .search-wrap {{ position: relative; }}
  .search-wrap svg {{ position: absolute; left: 10px; top: 50%; transform: translateY(-50%); color: var(--muted); pointer-events: none; }}
  input[type=search] {{
    background: var(--card); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 7px 12px 7px 32px; min-width: 270px; font-size: 13px; color-scheme: dark;
  }}
  .btn:focus-visible, .nav-btn:focus-visible, input[type=search]:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
  .live-pill {{ display: inline-flex; align-items: center; gap: 8px; background: var(--card); border: 1px solid var(--border-strong); padding: 6px 12px; border-radius: 999px; font-size: 12px; color: var(--muted); }}
  .live-dot {{ width: 8px; height: 8px; border-radius: 50%; background: var(--pos); box-shadow: 0 0 10px var(--pos); animation: pulse 2.2s infinite; }}
  @keyframes pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: .45; }} }}
  .content {{ padding: 10px 20px 28px; display: flex; flex-direction: column; gap: 10px; max-width: 2100px; width: 100%; margin: 0 auto; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 9px; }}
  .card {{
    background: linear-gradient(180deg, rgba(19, 25, 38, 0.86), rgba(10, 13, 20, 0.94));
    border: 1px solid var(--border); border-radius: 14px; padding: 14px 16px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.08), 0 10px 30px rgba(0,0,0,0.42);
  }}
  .kpi-grid .card {{ padding: 11px 14px; position: relative; overflow: hidden; transition: border-color .2s ease, transform .2s ease, box-shadow .2s ease; }}
  .kpi-grid .card:nth-child(1) {{ background: radial-gradient(240px 120px at 92% 0%, rgba(56,189,248,0.13), transparent 72%), linear-gradient(180deg, rgba(19,25,38,0.88), rgba(10,13,20,0.96)); }}
  .kpi-grid .card:nth-child(2) {{ background: radial-gradient(240px 120px at 92% 0%, rgba(52,211,153,0.12), transparent 72%), linear-gradient(180deg, rgba(19,25,38,0.88), rgba(10,13,20,0.96)); }}
  .kpi-grid .card:nth-child(3) {{ background: radial-gradient(240px 120px at 92% 0%, rgba(245,158,11,0.12), transparent 72%), linear-gradient(180deg, rgba(19,25,38,0.88), rgba(10,13,20,0.96)); }}
  .kpi-grid .card:nth-child(4) {{ background: radial-gradient(240px 120px at 92% 0%, rgba(167,139,250,0.13), transparent 72%), linear-gradient(180deg, rgba(19,25,38,0.88), rgba(10,13,20,0.96)); }}
  .kpi-grid .card .card-val {{ font-size: 21px; margin-top: 4px; letter-spacing: -0.03em; }}
  .kpi-grid .card .card-sub {{ margin-top: 3px; font-size: 11px; }}
  .kpi-grid .card:hover {{ border-color: var(--border-strong); transform: translateY(-2px); box-shadow: inset 0 1px 0 rgba(255,255,255,0.12), 0 14px 36px rgba(0,0,0,0.55); }}
  .dt-bento {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin-bottom: 12px; }}
  .dt-hex-big {{ font-family: "Fira Code", monospace; font-size: 24px; font-weight: 700; color: var(--text); }}
  .seg-bar {{ display: flex; height: 8px; border-radius: 999px; overflow: hidden; background: #1E293B; gap: 2px; margin-bottom: 10px; }}
  .seg-legend {{ display: flex; gap: 12px; flex-wrap: wrap; font-size: 11.5px; color: var(--muted); }}
  .seg-legend i {{ display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 5px; }}
  .quick-pill {{ display: inline-flex; align-items: center; gap: 6px; background: var(--rail); border: 1px solid var(--border); border-radius: 6px; padding: 4px 8px; color: var(--text); font-size: 11.5px; cursor: pointer; font-family: inherit; transition: border-color .14s ease; }}
  .quick-pill:hover {{ border-color: var(--accent); background: var(--card-alt); }}
  .dt-bar-row {{ display: grid; grid-template-columns: 116px 1fr; gap: 8px; align-items: center; margin-bottom: 5px; font-size: 11.5px; }}
  .dt-bar-val {{ text-align: right; color: var(--text); font-weight: 600; display: flex; justify-content: flex-end; }}
  .dt-bar-track {{ background: #0E131D; border-radius: 4px; overflow: hidden; }}
  .dt-bar-fill {{ padding: 3px 8px; color: #FFFFFF; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; border-radius: 4px; }}
  .card-label {{ color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .06em; font-weight: 600; }}
  .card-val {{ font-family: "Fira Code", monospace; font-size: 22px; font-weight: 700; margin-top: 6px; letter-spacing: -0.02em; }}
  .card-sub {{ color: var(--muted); font-size: 12px; margin-top: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .panel-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 14px; }}
  .section-head {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }}
  .section-title {{ font-size: 14px; font-weight: 600; letter-spacing: -0.01em; margin: 0; }}
  .meta {{ color: var(--muted); font-size: 12px; }}
  .sig-row {{ display: flex; justify-content: space-between; align-items: center; padding-top: 9px; border-top: 1px solid var(--border); margin-top: 9px; font-size: 13px; cursor: pointer; }}
  .sig-row:hover {{ color: var(--accent); }}
  .sig-row:first-child {{ border-top: 0; margin-top: 0; padding-top: 0; }}
  .sig-sub {{ color: var(--muted); font-size: 11.5px; margin-top: 3px; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 10.5px; font-weight: 700; letter-spacing: .04em; }}
  .sig-craft {{ background: rgba(42, 184, 111, 0.14); color: #2AB86F; border: 1px solid rgba(42, 184, 111, 0.38); }}
  .sig-snipe {{ background: rgba(0, 180, 216, 0.14); color: #00B4D8; border: 1px solid rgba(0, 180, 216, 0.38); }}
  .sig-low {{ background: rgba(245, 158, 11, 0.14); color: #F59E0B; border: 1px solid rgba(245, 158, 11, 0.38); }}
  .sig-bad {{ background: rgba(239, 68, 68, 0.12); color: #EF4444; border: 1px solid rgba(239, 68, 68, 0.32); }}
  .workspace-split {{ display: flex; flex-direction: column; gap: 10px; }}
  #inspectorSection {{ position: static; }}
  .inspector-grid {{ display: grid; grid-template-columns: minmax(0, 1.24fr) minmax(460px, 560px); gap: 14px; align-items: stretch; }}
  #inspectorSection.dock-collapsed .inspector-grid {{ display: none; }}
  .insp-metrics {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-top: 10px; }}
  .insp-kv {{
    background: rgba(7, 10, 17, 0.85); border: 1px solid var(--border); border-radius: 9px; padding: 7px 10px; min-width: 0;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.04);
  }}
  .insp-k {{ font-size: 9.5px; color: var(--muted); text-transform: uppercase; letter-spacing: .05em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .insp-v {{ font-family: "JetBrains Mono", monospace; font-size: 12.5px; font-weight: 600; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .prof-tabs-wrap {{ position: relative; display: flex; align-items: center; gap: 6px; margin-bottom: 10px; }}
  .prof-tabs {{ display: flex; gap: 6px; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; scroll-behavior: smooth; flex: 1; min-width: 0; padding: 2px 0; }}
  .prof-tabs::-webkit-scrollbar {{ display: none; }}
  .tabs-arrow {{
    flex-shrink: 0; width: 26px; height: 26px; border-radius: 50%;
    background: var(--card); color: var(--text); border: 1px solid var(--border-strong);
    display: grid; place-items: center; cursor: pointer; font-size: 14px; line-height: 1;
    transition: all .14s ease;
  }}
  .tabs-arrow:hover {{ border-color: var(--accent); color: var(--accent); background: var(--card-alt); }}
  .tabs-arrow.hidden {{ display: none; }}
  .prof-tab {{
    background: var(--card); color: var(--muted); border: 1px solid var(--border); white-space: nowrap; flex-shrink: 0;
    border-radius: 999px; padding: 4px 10px; font-size: 12px; font-weight: 500;
    cursor: pointer; font-family: inherit; transition: all .14s ease; display: inline-flex; align-items: center; gap: 6px;
  }}
  .prof-tab:hover {{ color: var(--text); border-color: var(--border-strong); }}
  .prof-tab.active {{ color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }}
  .tab-cnt {{ font-family: "Fira Code", monospace; font-size: 10.5px; opacity: .8; }}
  .controls {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
  .btn {{
    background: rgba(15, 20, 31, 0.88); color: var(--text); border: 1px solid var(--border);
    border-radius: 999px; padding: 6px 13px; cursor: pointer; font-size: 12px; font-weight: 500;
    transition: all .16s ease; font-family: inherit;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.05);
  }}
  .btn:hover {{ border-color: var(--border-strong); background: var(--card-alt); transform: translateY(-1px); }}
  .btn.active {{ border-color: rgba(56,189,248,0.55); color: #FFFFFF; background: rgba(56,189,248,0.16); box-shadow: 0 0 16px rgba(56,189,248,0.14); }}
  .table-wrap {{
    background: linear-gradient(180deg, rgba(16, 21, 32, 0.88), rgba(9, 12, 19, 0.96));
    border: 1px solid var(--border); border-radius: 14px; overflow: auto; max-height: 760px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.07), 0 12px 36px rgba(0,0,0,0.45);
  }}
  .hide-reagents .col-reagents {{ display: none; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid rgba(255,255,255,0.055); text-align: left; font-size: 12.5px; white-space: nowrap; }}
  .item-name-txt {{ max-width: 310px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; display: block; font-weight: 500; line-height: 1.25; }}
  .item-prof-sub {{ font-size: 10.5px; color: var(--muted); line-height: 1.2; margin-top: 1px; }}
  th {{ position: sticky; top: 0; z-index: 2; color: var(--muted); font-weight: 600; background: rgba(8, 11, 18, 0.94); backdrop-filter: blur(12px); font-size: 10.5px; text-transform: uppercase; letter-spacing: .06em; white-space: nowrap; border-bottom: 1px solid var(--border-strong); }}
  th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  td.num .coin-price {{ justify-content: flex-end; }}
  th.sortable {{ cursor: pointer; user-select: none; }}
  th.sortable:hover {{ color: var(--text); }}
  th.sortable.active-sort {{ color: var(--accent); }}
  tbody tr {{ transition: background .12s ease; }}
  tbody tr:hover {{ background: rgba(56, 189, 248, 0.06); }}
  tbody tr.selected-row {{ background: rgba(56, 189, 248, 0.12); box-shadow: inset 3px 0 0 var(--accent); }}
  .roi-chip {{ display: inline-block; margin-left: 5px; padding: 1px 5px; border-radius: 5px; font-size: 10.5px; font-weight: 700; font-family: "JetBrains Mono", monospace; }}
  .roi-pos {{ background: rgba(16, 185, 129, 0.14); color: #34D399; }}
  .roi-neg {{ background: rgba(244, 63, 94, 0.13); color: #FB7185; }}
  .insp-tabs {{ display: inline-flex; background: var(--rail); border: 1px solid var(--border); border-radius: 8px; padding: 2px; gap: 2px; }}
  .insp-tab-btn {{ background: transparent; color: var(--muted); border: 0; border-radius: 6px; padding: 4px 10px; font-size: 11.5px; font-weight: 600; cursor: pointer; font-family: inherit; transition: all .14s ease; }}
  .insp-tab-btn:hover {{ color: var(--text); }}
  .insp-tab-btn.active {{ background: var(--accent-soft); color: var(--accent); box-shadow: inset 0 0 0 1px rgba(56, 189, 248, 0.35); }}
  .fav-btn {{ background: transparent; border: 0; color: #475569; cursor: pointer; font-size: 14px; line-height: 1; padding: 2px 4px; transition: color .12s ease, transform .12s ease; }}
  .fav-btn:hover {{ color: #FACC15; transform: scale(1.12); }}
  .fav-btn.is-fav {{ color: #FACC15; }}
  .pos {{ color: var(--pos); font-weight: 600; font-family: "Fira Code", monospace; }}
  .neg {{ color: var(--neg); font-weight: 600; font-family: "Fira Code", monospace; }}
  .copy-btn {{ background: transparent; border: 0; color: var(--muted); cursor: pointer; padding: 2px 4px; border-radius: 4px; vertical-align: middle; opacity: .7; }}
  .copy-btn:hover {{ color: var(--accent); opacity: 1; }}
  .item-cell {{ display: inline-flex; align-items: center; gap: 8px; }}
  .item-icon {{ width: 22px; height: 22px; border-radius: 4px; border: 1px solid var(--border-strong); background: #0B0F17; object-fit: cover; flex-shrink: 0; }}
  .q-COMMON {{ color: #F1F5F9; }}
  .q-UNCOMMON {{ color: #1EFF00; }}
  .q-RARE {{ color: #38BDF8; }}
  .q-EPIC {{ color: #C084FC; }}
  #itemTooltip {{
    position: fixed; display: none; pointer-events: none; z-index: 60;
    min-width: 260px; max-width: 360px; background: rgba(9, 12, 20, 0.97);
    border: 1px solid #475569; border-radius: 7px; padding: 10px 12px;
    font-size: 12.5px; line-height: 1.38; box-shadow: 0 14px 34px rgba(0,0,0,0.72);
  }}
  .wt-line-w {{ color: #FFFFFF; }}
  .wt-line-g {{ color: #1EFF00; }}
  .wt-line-y {{ color: #FFD100; }}
  .wt-split {{ display: flex; justify-content: space-between; gap: 18px; color: #FFFFFF; }}
  .coin-price {{ white-space: nowrap; display: inline-flex; align-items: center; }}
  .wt-coin {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin: 0 5px 0 2px; vertical-align: -1px; box-shadow: inset 0 -1px 2px rgba(0,0,0,0.55), 0 0 0 1px rgba(0,0,0,0.35); flex-shrink: 0; }}
  .wt-coin-g {{ background: radial-gradient(circle at 35% 30%, #FEF08A, #EAB308 65%, #A16207); }}
  .wt-coin-s {{ background: radial-gradient(circle at 35% 30%, #F8FAFC, #CBD5E1 65%, #64748B); }}
  .wt-coin-c {{ background: radial-gradient(circle at 35% 30%, #FDBA74, #D97706 65%, #7C2D12); }}
  #toast {{ position: fixed; bottom: 20px; right: 24px; background: var(--card); border: 1px solid var(--pos); color: var(--text); padding: 9px 14px; border-radius: 10px; font-size: 12.5px; opacity: 0; pointer-events: none; transition: opacity .2s ease; box-shadow: 0 8px 24px rgba(0,0,0,0.45); z-index: 50; }}
  #toast.show {{ opacity: 1; }}
  .hidden {{ display: none !important; }}
  .chart-toolbar {{
    display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
    margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px solid var(--border);
  }}
  .seg-group {{
    display: inline-flex; background: var(--rail); border: 1px solid var(--border);
    border-radius: 7px; padding: 2px; gap: 2px;
  }}
  .seg-btn {{
    background: transparent; color: var(--muted); border: 0; border-radius: 5px;
    padding: 3px 8px; font-size: 11.5px; font-weight: 600; cursor: pointer; font-family: inherit;
    transition: all .12s ease;
  }}
  .seg-btn:hover {{ color: var(--text); }}
  .seg-btn.active {{ background: var(--accent-soft); color: var(--accent); box-shadow: inset 0 0 0 1px rgba(0,180,216,0.35); }}
  .trend-box {{
    margin-top: 8px; padding: 9px 11px; border-radius: 8px;
    background: var(--rail); border: 1px solid var(--border); font-size: 12px;
  }}
  .trend-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }}
  .trend-kpis {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; margin-top: 8px; }}
  .trend-kv {{ background: rgba(11,15,23,0.65); border: 1px solid rgba(51,65,85,0.5); border-radius: 6px; padding: 5px 8px; }}
  .trend-k {{ font-size: 10px; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }}
  .trend-v {{ font-family: "Fira Code", monospace; font-size: 12px; font-weight: 600; margin-top: 2px; }}
  .day-strip {{ display: flex; gap: 5px; overflow-x: auto; margin-top: 8px; padding-bottom: 2px; scrollbar-width: thin; }}
  .day-chip {{
    flex: 1 0 64px; background: rgba(11,15,23,0.65); border: 1px solid rgba(51,65,85,0.45);
    border-radius: 6px; padding: 4px 6px; text-align: center; font-size: 10.5px;
  }}
  .tr-up {{ color: #34D399; font-weight: 700; }}
  .tr-flat {{ color: #94A3B8; font-weight: 500; }}
  .tr-down {{ color: #FB7185; font-weight: 700; }}
  .live-hero-bar {{
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    background: linear-gradient(90deg, rgba(16,185,129,0.10), rgba(0,180,216,0.06) 55%, rgba(21,28,43,0.95));
    border: 1px solid rgba(52,211,153,0.32); border-radius: 10px; padding: 12px 16px;
  }}
  .live-bento-3 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; }}
  .live-split {{ display: grid; grid-template-columns: minmax(0, 1.62fr) minmax(430px, 520px); gap: 16px; align-items: start; }}
  #liveInspectorWrap {{ position: sticky; top: 68px; }}
  .cls-pill {{
    display: inline-flex; align-items: center; gap: 5px; font-family: "Fira Code", monospace;
    font-size: 11.5px; font-weight: 700; padding: 2px 7px; border-radius: 6px;
  }}
  .age-live {{ color: #34D399; font-weight: 700; }}
  .age-fresh {{ color: #38BDF8; font-weight: 600; }}
  .age-warm {{ color: #F59E0B; }}
  .age-stale {{ color: #94A3B8; }}
  .verdict-box {{
    margin-top: 10px; padding: 10px 12px; border-radius: 8px;
    background: rgba(0, 180, 216, 0.08); border: 1px solid rgba(0, 180, 216, 0.28);
    font-size: 12px; line-height: 1.5;
  }}
  .live-mini-list {{ display: flex; flex-direction: column; gap: 7px; }}
  .live-mini-item {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 8px; border-radius: 6px; background: var(--rail); border: 1px solid var(--border);
    font-size: 12px; cursor: pointer; transition: border-color .14s ease, background .14s ease;
  }}
  .live-mini-item:hover {{ border-color: var(--accent); background: var(--card-alt); }}
  .paste-modal-backdrop {{
    position: fixed; inset: 0; background: rgba(6, 9, 15, 0.78); backdrop-filter: blur(4px);
    display: none; place-items: center; z-index: 80; padding: 16px;
  }}
  .paste-modal-backdrop.open {{ display: grid; }}
  .paste-modal {{
    width: 100%; max-width: 560px; background: var(--card); border: 1px solid var(--border-strong);
    border-radius: 12px; padding: 16px 18px; box-shadow: 0 20px 50px rgba(0,0,0,0.65);
  }}
  .scenario-bar {{
    display: flex; align-items: center; gap: 7px; flex-wrap: wrap; margin-bottom: 10px;
    padding: 8px 10px; border-radius: 9px; background: var(--rail); border: 1px solid var(--border);
  }}
  .scenario-label {{ font-size: 11px; font-weight: 700; color: var(--muted); text-transform: uppercase; letter-spacing: .05em; margin-right: 4px; }}
  .sc-btn {{
    background: rgba(21,28,43,0.9); color: var(--text); border: 1px solid var(--border);
    border-radius: 7px; padding: 5px 10px; font-size: 12px; font-weight: 600; cursor: pointer;
    font-family: inherit; transition: all .14s ease; display: inline-flex; align-items: center; gap: 5px;
  }}
  .sc-btn:hover {{ border-color: var(--accent); color: #E0F2FE; }}
  .sc-btn.active {{ background: var(--accent-soft); border-color: var(--accent); color: var(--accent); box-shadow: 0 0 0 1px rgba(0,180,216,0.25); }}
  .hourly-box, .calc-box {{
    margin-top: 10px; padding: 10px 12px; border-radius: 8px;
    background: var(--rail); border: 1px solid var(--border); font-size: 11.5px; line-height: 1.45;
  }}
  .hourly-bars {{
    display: grid; grid-template-columns: repeat(24, 1fr); gap: 2px; align-items: end;
    height: 44px; margin: 8px 0 4px; padding-top: 4px;
  }}
  .h-bar {{
    border-radius: 2px 2px 0 0; min-height: 4px; background: rgba(148,163,184,0.32);
    transition: opacity .12s ease; cursor: default; position: relative;
  }}
  .h-bar.is-buy {{ background: #10B981; }}
  .h-bar.is-sell {{ background: #F59E0B; }}
  .h-bar.is-now {{ box-shadow: 0 0 0 1.5px #38BDF8; background: #00B4D8; }}
  .hourly-axis {{
    display: flex; justify-content: space-between; font-family: "Fira Code", monospace;
    font-size: 9.5px; color: var(--muted);
  }}
  .calc-row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-top: 7px; }}
  .calc-input {{
    width: 68px; background: var(--bg); color: var(--text); border: 1px solid var(--border-strong);
    border-radius: 6px; padding: 4px 7px; font-family: "Fira Code", monospace; font-size: 12px; font-weight: 600;
  }}
  .extra-cat-box {{
    margin-top: 12px; padding: 10px 12px; border-radius: 9px;
    background: rgba(15,23,42,0.75); border: 1px dashed var(--border-strong);
  }}
  .extra-cat-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 7px; margin-top: 8px; }}
  .extra-cat-item {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 9px; border-radius: 7px; background: var(--card); border: 1px solid var(--border); font-size: 12px;
  }}
  /* Obsidian Glass Market Heatmap (Treemap) */
  .hm-toolbar {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 10px 14px; border-radius: 12px; background: var(--card); border: 1px solid var(--border);
  }}
  .hm-legend {{ display: inline-flex; align-items: center; gap: 4px; font-family: "JetBrains Mono", monospace; font-size: 10.5px; color: var(--muted); }}
  .hm-swatch {{ padding: 2px 7px; border-radius: 5px; font-weight: 600; font-size: 10px; border: 1px solid transparent; }}
  .hm-stage-wrap {{
    position: relative; width: 100%; height: 670px; border-radius: 12px; overflow: hidden;
    background: var(--bg); border: 1px solid var(--border);
  }}
  .hm-sector {{
    position: absolute; box-sizing: border-box;
    background: rgba(12, 17, 28, 0.92); border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 9px; overflow: hidden;
  }}
  .hm-sector-head {{
    height: 24px; line-height: 24px; padding: 0 8px; font-size: 10.5px; font-weight: 600;
    text-transform: uppercase; letter-spacing: .06em; color: #94A3B8;
    background: rgba(15, 22, 36, 0.95); border-bottom: 1px solid rgba(148, 163, 184, 0.10);
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    white-space: nowrap; overflow: hidden; cursor: pointer;
  }}
  .hm-sector-head:hover {{ color: var(--accent); background: rgba(56, 189, 248, 0.08); }}
  .hm-tile {{
    position: absolute; box-sizing: border-box; border-radius: 6px;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    text-align: center; padding: 4px 5px; overflow: hidden; cursor: pointer;
    transition: transform .12s ease, border-color .12s ease, background .12s ease, box-shadow .12s ease;
    user-select: none;
  }}
  .hm-tile:hover {{
    z-index: 6;
    border-color: rgba(56, 189, 248, 0.85) !important;
    box-shadow: 0 0 0 1px rgba(56, 189, 248, 0.45), 0 8px 20px rgba(0,0,0,0.5);
  }}
  .hm-t-icon {{
    width: 18px; height: 18px; border-radius: 4px; border: 1px solid rgba(148,163,184,0.28);
    object-fit: cover; margin-bottom: 3px; flex-shrink: 0;
  }}
  .hm-t-name {{
    font-weight: 600; color: #E2E8F0;
    line-height: 1.18; overflow: hidden; text-overflow: ellipsis; max-width: 100%;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  }}
  .hm-t-val {{
    font-family: "JetBrains Mono", monospace; font-weight: 700;
    margin-top: 2px; white-space: nowrap;
  }}
  .hm-t-sub {{
    font-family: "JetBrains Mono", monospace; font-size: 10px; color: #94A3B8;
    white-space: nowrap; margin-top: 1px;
  }}
  .hm-live-dot {{
    position: absolute; top: 4px; right: 5px; width: 5px; height: 5px; border-radius: 50%;
    background: #34D399; box-shadow: 0 0 6px #34D399;
  }}
  #heatmapTooltip, #metricTooltip {{
    position: fixed; display: none; pointer-events: none; z-index: 75;
    min-width: 245px; max-width: 340px; background: rgba(9, 13, 22, 0.98);
    border: 1px solid var(--border-strong); border-radius: 10px; padding: 10px 13px;
    font-size: 12px; line-height: 1.48; box-shadow: 0 16px 40px rgba(0,0,0,0.78);
    color: var(--text);
  }}
  .has-mtip {{ cursor: help; border-bottom: 1px dashed rgba(148,163,184,0.42); }}
  /* McKinsey 3-Pillar Intelligence Styles */
  .breadth-bar {{ height: 6px; border-radius: 999px; background: rgba(148,163,184,0.16); overflow: hidden; display: flex; margin-top: 8px; }}
  .breadth-up {{ background: #10B981; height: 100%; }}
  .breadth-dn {{ background: #F43F5E; height: 100%; }}
  .sector-strip {{
    display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 8px;
  }}
  .sec-pill {{
    background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 6px 9px;
    cursor: pointer; transition: all .14s ease; display: flex; flex-direction: column; gap: 2px;
  }}
  .sec-pill:hover {{ border-color: var(--accent); transform: translateY(-1px); background: var(--card-alt); }}
  .sec-pill-top {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 11.5px; font-weight: 600; }}
  .sec-pill-sub {{ font-size: 10.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .tactic-grid {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 9px; }}
  .sell-gauge {{ display: inline-flex; align-items: center; gap: 6px; }}
  .sell-track {{ width: 56px; height: 7px; border-radius: 999px; background: rgba(148,163,184,0.22); overflow: hidden; flex-shrink: 0; }}
  .sell-fill {{ height: 100%; border-radius: 999px; }}
  .live-mini-pill {{ display: inline-block; padding: 0px 4px; border-radius: 3px; font-size: 9px; font-weight: 700; background: rgba(16,185,129,0.16); color: #34D399; border: 1px solid rgba(52,211,153,0.35); margin-left: 4px; vertical-align: 1px; }}
  .tactic-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 11px; padding: 12px 14px;
    cursor: pointer; transition: all .15s ease; display: flex; flex-direction: column; gap: 5px;
  }}
  .tactic-card:hover {{ border-color: var(--border-strong); background: var(--card-alt); }}
  .tactic-card.active {{ border-color: var(--accent); background: rgba(56, 189, 248, 0.08); box-shadow: inset 0 0 0 1px rgba(56, 189, 248, 0.28); }}
  .tactic-title {{ font-size: 13px; font-weight: 700; display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .tactic-desc {{ font-size: 11.5px; color: var(--muted); line-height: 1.4; }}
  .g-hour-bars {{ display: grid; grid-template-columns: repeat(24, 1fr); gap: 4px; align-items: end; height: 64px; margin: 10px 0 4px; }}
  .gh-bar {{ border-radius: 3px 3px 0 0; min-height: 6px; transition: opacity .12s ease; cursor: default; }}
  .prof-rank-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(255px, 1fr)); gap: 10px; }}
  .prof-rank-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 11px; padding: 12px 14px;
    display: flex; flex-direction: column; gap: 6px; transition: border-color .14s ease, transform .14s ease;
  }}
  .prof-rank-card:hover {{ border-color: var(--accent); transform: translateY(-1px); }}
  .sub-tab-bar {{ display: inline-flex; background: var(--rail); border: 1px solid var(--border); border-radius: 9px; padding: 3px; gap: 3px; }}
  .sub-tab-btn {{
    background: transparent; color: var(--muted); border: 0; border-radius: 7px; padding: 6px 13px;
    font-size: 12.5px; font-weight: 600; cursor: pointer; font-family: inherit; transition: all .14s ease;
  }}
  .sub-tab-btn:hover {{ color: var(--text); }}
  .sub-tab-btn.active {{ background: var(--accent-soft); color: var(--accent); box-shadow: inset 0 0 0 1px rgba(56,189,248,0.35); }}
  @media (max-width: 1180px) {{ .tactic-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
  @media (prefers-reduced-motion: reduce) {{
    *, *::before, *::after {{ animation: none !important; transition: none !important; }}
  }}
  @media (max-width: 1240px) {{
    .inspector-grid, .live-split {{ grid-template-columns: 1fr; }}
    #liveInspectorWrap {{ position: static; }}
  }}
  @media (max-width: 980px) {{
    .shell {{ grid-template-columns: 1fr; }}
    .rail {{ position: static; height: auto; }}
    .panel-2 {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="shell">
  <aside class="rail">
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg width="28" height="28" viewBox="0 0 32 32" fill="none">
          <defs><linearGradient id="gbHead" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#FEF08A"/><stop offset="55%" stop-color="#EAB308"/><stop offset="100%" stop-color="#B45309"/></linearGradient></defs>
          <path d="M2 7 L11 11 L10 16 Z M30 7 L21 11 L22 16 Z" fill="url(#gbHead)"/>
          <path d="M9.5 10 L22.5 10 L20.5 22.5 L16 28.5 L11.5 22.5 Z" fill="url(#gbHead)"/>
          <path d="M11.5 14.5 L15 16 L12 17 Z" fill="#0B0F17"/>
          <path d="M15 21.5 L16 17 L17 21.5 Z" fill="#0B0F17"/>
          <circle cx="20" cy="15.5" r="4.2" fill="#064E3B" stroke="#FEF08A" stroke-width="1.6"/>
          <circle cx="20" cy="15.5" r="2.2" fill="#34D399"/>
          <path d="M23 19 L23 25" stroke="#34D399" stroke-width="1.5" stroke-linecap="round"/>
        </svg>
      </div>
      <div>
        <div class="brand-title">Goblin Broker: Forever</div>
        <div class="brand-sub">EU Орда · House {html.escape(str(house_id))} · v{html.escape(__version__)}</div>
      </div>
    </div>

    <div class="nav-group">
      <div class="nav-label">Консоль</div>
      <button class="nav-btn active" data-view="overview">
        <span class="nav-left"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg> Обзор рынка</span>
      </button>
      <button class="nav-btn" data-view="heatmap">
        <span class="nav-left"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#38BDF8" stroke-width="2"><rect x="3" y="3" width="8" height="10" rx="1"/><rect x="13" y="3" width="8" height="6" rx="1"/><rect x="13" y="11" width="8" height="10" rx="1"/><rect x="3" y="15" width="8" height="6" rx="1"/></svg> Карта рынка</span>
        <span class="nav-count" style="color:#38BDF8; border:1px solid rgba(56,189,248,0.35);">MAP</span>
      </button>
      <button class="nav-btn" data-view="sniper_hub">
        <span class="nav-left"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#F59E0B" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><line x1="12" y1="2" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="22"/><line x1="2" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="22" y2="12"/></svg> Снайп-Центр</span>
        <span class="nav-count" id="navSniperCount" style="color:#F59E0B; border:1px solid rgba(245,158,11,0.35);">{len((data.get('intel') or {}).get('sniper', {}).get('rows', []))}</span>
      </button>
      <button class="nav-btn" data-view="prof_hub">
        <span class="nav-left"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#C084FC" stroke-width="2"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg> Профессии и P&amp;L</span>
        <span class="nav-count" style="color:#C084FC; border:1px solid rgba(192,132,252,0.35);">P&amp;L</span>
      </button>
      <button class="nav-btn" data-view="live_scan">
        <span class="nav-left"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#34D399" stroke-width="2"><circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49m11.31-2.82a10 10 0 0 1 0 14.14m-14.14 0a10 10 0 0 1 0-14.14"/></svg> Игровой скан (LIVE)</span>
        <span class="nav-count" id="navLiveScanCount" style="color:#34D399; border:1px solid rgba(52,211,153,0.35);">0</span>
      </button>
      <button class="nav-btn" data-view="ALL">
        <span class="nav-left"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/></svg> Весь рынок</span>
        <span class="nav-count">{len(data['items'])}</span>
      </button>
    </div>

    <details class="nav-group" open>
      <summary class="nav-label">Профессии ({len(ordered_profs)})</summary>
      {prof_nav_html}
    </details>

    <div class="rail-footer">
      <div style="color:var(--text); font-weight:600; margin-bottom:4px;">Телеметрия АХ</div>
      <div>Каденс: <span class="mono">1ч → 4ч → 6ч</span></div>
      <div>Комиссия АХ: <span class="mono">5%</span></div>
      <div>Защита: <span style="color:var(--pos);">Анти-неликвид ON</span></div>
      <a href="../" style="display:inline-flex;align-items:center;gap:6px;margin-top:10px;padding:6px 10px;border-radius:8px;background:rgba(56,189,248,0.10);border:1px solid rgba(56,189,248,0.28);color:#38BDF8;text-decoration:none;font-size:11.5px;font-weight:600;transition:background .15s ease;">✨ О продукте →</a>
    </div>
  </aside>

  <div class="main">
    <header class="context-bar">
      <div class="crumb">
        <span>EU Орда</span> <span>/</span> <span>House {html.escape(str(house_id))}</span> <span>/</span> <b id="viewTitle">Обзор</b>
      </div>
      <div class="ctx-right">
        <div class="search-wrap">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
          <input type="search" id="searchBox" placeholder="Поиск по названию или ID (/)" />
        </div>
        <div class="live-pill">
          <span class="live-dot"></span>
          <span class="mono">{html.escape(str(snap_time)[:19].replace('T', ' '))} UTC</span>
        </div>
        <div class="live-pill" id="addonLiveBadge" style="display:none; cursor:pointer; border-color:rgba(52,211,153,.45); background:rgba(16,185,129,.12); color:#34D399;" title="Живая телеметрия из аддона Goblin Broker: Forever — клик для фильтрации LIVE-позиций"></div>
      </div>
    </header>

    <main class="content">
      <section class="kpi-grid" id="hourlyKpiGrid"></section>
      <section id="sectorMomentumWrap">
        <div class="section-head" style="margin-bottom:8px;">
          <h2 class="section-title">Ротация капитала по секторам (7д)</h2>
          <span class="meta">Клик по сектору — фильтр таблицы · <a href="#map" id="openMapLink" style="color:var(--accent); text-decoration:none; font-weight:600;">Открыть Карту рынка →</a></span>
        </div>
        <div class="sector-strip" id="sectorMomentumStrip"></div>
      </section>

      <details id="signalsSection">
        <summary class="section-head" style="cursor:pointer; list-style:none;">
          <h2 class="section-title">Торговые сигналы: Алхимия и Портняжное дело ▾</h2>
          <span class="meta">Развернуть сводку по профессиям</span>
        </summary>
        <div class="dt-bento">
          <div class="card">
            <div class="card-label" style="margin-bottom:8px;">Алхимия — Обзор возможностей</div>
            {_render_prof_health(alch_all, "#00B4D8")}
          </div>
          <div class="card">
            <div class="card-label" style="margin-bottom:8px;">Портняжное дело — Обзор возможностей</div>
            {_render_prof_health(tailor_all, "#8B5CF6")}
          </div>
          <div class="card">
            <div class="card-label" style="margin-bottom:10px;">Алхимия — Топ профит</div>
            {_render_profit_svg(alch_top, "linear-gradient(90deg, #0284C7, #00B4D8)")}
          </div>
          <div class="card">
            <div class="card-label" style="margin-bottom:10px;">Портняжное дело — Топ профит</div>
            {_render_profit_svg(tailor_top, "linear-gradient(90deg, #7C3AED, #8B5CF6)")}
          </div>
        </div>
        <div class="panel-2">
          <div class="card">
            <div class="card-label" style="margin-bottom:8px;">Алхимия — Приоритетные сигналы</div>
            {_render_signal_cards(alch_top[:3])}
          </div>
          <div class="card">
            <div class="card-label" style="margin-bottom:8px;">Портняжное дело — Приоритетные сигналы</div>
            {_render_signal_cards(tailor_top[:3])}
          </div>
        </div>
      </details>

      <div class="workspace-split" id="workspaceSplit">
      <section id="inspectorSection">
        <div class="section-head" style="margin-bottom:6px;">
          <h2 class="section-title">График и торговый док</h2>
          <button class="btn" id="toggleDockBtn" style="padding:3px 9px; font-size:11px; color:var(--muted);">▲ Свернуть панель</button>
        </div>
        <div class="inspector-grid">
          <div class="card" id="inspPaneChart" style="position:relative; padding:14px 16px; display:flex; flex-direction:column;">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:6px;">
              <div id="chartTitle" style="font-weight:700; font-size:14px; letter-spacing:-0.01em;">Выберите предмет</div>
              <div class="chart-toolbar" style="margin:0; padding:0; border:0;">
                <div class="seg-group" id="chartRangeGroup" title="Период отображения">
                  <button class="seg-btn" data-crange="24">24ч</button>
                  <button class="seg-btn" data-crange="72">3д</button>
                  <button class="seg-btn" data-crange="168">7д</button>
                  <button class="seg-btn active" data-crange="0">Все</button>
                </div>
                <div class="seg-group" id="chartModeGroup" title="Детализация графика">
                  <button class="seg-btn active" data-cmode="auto">Линии + Тренд</button>
                  <button class="seg-btn" data-cmode="daily">По дням</button>
                </div>
                <button class="seg-btn active" id="chartClipBtn" style="background:var(--rail); border:1px solid var(--border); padding:3px 8px;" title="Скрывать одиночные ценовые прострелы">✂ Без выбросов</button>
              </div>
            </div>
            <div id="chartLegend" style="display:flex; gap:10px; flex-wrap:wrap; font-size:11px; color:var(--muted); margin-bottom:6px;"></div>
            <svg id="dynSvg" viewBox="0 0 1040 258" style="width:100%; height:220px; display:block; overflow:visible;"></svg>
            <div id="chartTooltip" style="position:absolute; display:none; pointer-events:none; background:rgba(9,12,20,0.96); backdrop-filter:blur(14px); border:1px solid var(--border-strong); border-radius:10px; padding:9px 12px; font-size:11.5px; box-shadow:0 14px 32px rgba(0,0,0,0.65); z-index:20; min-width:195px;"></div>

            <div class="trend-box" id="chartTrendBox" style="display:none; margin-top:auto; padding:8px 10px;">
              <div class="trend-head">
                <div id="trendVerdictBadge">—</div>
                <div id="trendPricePos" class="meta" style="font-size:11px;">—</div>
              </div>
              <div class="trend-kpis" style="margin-top:6px; gap:8px;">
                <div class="trend-kv" style="padding:5px 8px;"><div class="trend-k" id="tkRecentLbl">Ср. 24ч vs База</div><div class="trend-v" id="tvRecentVsPrior" style="font-size:11.5px;">—</div></div>
                <div class="trend-kv" style="padding:5px 8px;"><div class="trend-k">Скорость тренда</div><div class="trend-v" id="tvSlopeDay" style="font-size:11.5px;">—</div></div>
                <div class="trend-kv" style="padding:5px 8px;"><div class="trend-k">Коридор P10–P90</div><div class="trend-v" id="tvCorridor" style="font-size:11.5px;">—</div></div>
              </div>
              <div class="day-strip hidden" id="trendDayStrip"></div>
            </div>
          </div>

          <div class="card" id="inspectorDetail" style="padding:14px 16px; display:flex; flex-direction:column;">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
              <div id="inspName" style="font-size:15.5px; font-weight:700; letter-spacing:-0.015em;">—</div>
              <div class="seg-group" id="dockRightTabs">
                <button class="seg-btn active" data-drtab="calc">🎯 Снайпер · Партия</button>
                <button class="seg-btn" data-drtab="hourly">⏰ 24ч Профиль</button>
              </div>
            </div>
            <div id="inspReason" style="font-size:11.5px; color:var(--accent); margin-top:4px; line-height:1.38;">—</div>
            <div id="inspReagents" class="meta" style="margin-top:3px; font-size:11.5px;">Реагенты: —</div>
            <div class="insp-metrics">
              <div class="insp-kv"><div class="insp-k">Мин. АХ</div><div class="insp-v" id="inspMin">—</div></div>
              <div class="insp-kv"><div class="insp-k">Крафт</div><div class="insp-v" id="inspCost">—</div></div>
              <div class="insp-kv"><div class="insp-k">Профит (-5%)</div><div class="insp-v pos" id="inspProfit">—</div></div>
              <div class="insp-kv"><div class="insp-k">Ликвидность</div><div class="insp-v" id="inspLiq">—</div></div>
            </div>
            <div id="inspLiveBox" style="display:none; margin-top:8px; padding:8px 11px; border-radius:9px; background:rgba(16,185,129,0.08); border:1px solid rgba(52,211,153,0.28); font-size:11.5px; line-height:1.45;"></div>
            <div id="dockPaneCalc" style="margin-top:auto;">
              <div id="inspCalcBox" class="calc-box" style="display:none; margin-top:8px; padding:10px 12px;"></div>
            </div>
            <div id="dockPaneHourly" class="hidden" style="margin-top:auto;">
              <div id="inspHourlyBox" class="hourly-box" style="display:none; margin-top:8px; padding:10px 12px;"></div>
            </div>
          </div>
        </div>
      </section>

      <section id="explorerSection">
        <div class="section-head">
          <h2 class="section-title">Обозреватель рынка и крафта</h2>
          <span id="countInfo" class="meta"></span>
        </div>
        <div class="prof-tabs-wrap hidden" aria-hidden="true">
          <button class="tabs-arrow hidden" id="tabsPrevBtn" title="Листать влево">‹</button>
          <div class="prof-tabs" id="profTabs">{prof_tabs_html}</div>
          <button class="tabs-arrow" id="tabsNextBtn" title="Листать вправо">›</button>
        </div>
        <div class="scenario-bar" id="scenarioBar">
          <span class="scenario-label">Сценарии:</span>
          <button class="sc-btn" data-scenario="sniper" title="Ликвидные позиции с высоким спросом/просадками для ForeverSniper">🎯 Топ Снайпер</button>
          <button class="sc-btn" data-scenario="craft" title="Самые прибыльные ликвидные крафты после 5% АХ">⚒ Топ Крафт</button>
          <button class="sc-btn" data-scenario="dip7d" title="Товары на 7-дневном дне (недооценены перед рейдами/патчем)">📉 Дно 7д (Закуп)</button>
          <button class="sc-btn" data-scenario="pump7d" title="Перегретые товары (+25% и выше за 7д — осторожно с хранением!)">🔥 Перегрето 7д</button>
          <button class="sc-btn hidden" id="clearScenarioBtn" style="margin-left:auto; color:var(--muted);">✕ Сбросить</button>
        </div>
        <div class="controls" style="margin-bottom:12px;">
          <button class="btn" id="onlyFavsBtn">★ Избранное (<span id="favCount">0</span>)</button>
          <button class="btn" id="onlyLiveBtn" style="display:none; border-color:rgba(52,211,153,.45); color:#34D399;">● LIVE (<span id="liveCount">0</span>)</button>
          <button class="btn" id="onlyCraftableBtn">Только крафтовые</button>
          <button class="btn" id="onlySignalsBtn">Только сигналы</button>
          <button class="btn" id="onlyProfitBtn">Только выгодные</button>
          <button class="btn" id="toggleReagentsBtn">Показать реагенты</button>
          <button class="btn" id="exportAddonBtn" title="Скопировать лимиты цен для аддона ForeverSniper">Экспорт в аддон</button>
        </div>
        <div class="table-wrap hide-reagents" id="itemsTableWrap">
        <table>
          <thead>
            <tr>
              <th>★</th>
              <th class="sortable" data-sort="name_ru">Предмет</th>
              <th class="sortable num" data-sort="score">Скор</th>
              <th class="sortable" data-sort="signal">Сигнал</th>
              <th class="sortable num" data-sort="current_min">Мин. АХ</th>
              <th class="sortable num" data-sort="p25" title="25-й перцентиль — опорная рыночная цена без демпинга">P25</th>
              <th class="sortable num" data-sort="trend_pct" title="Средняя динамика цены за последние дни">Тренд 7д</th>
              <th class="sortable num" data-sort="craft_profit" title="Чистая прибыль крафта (-5% АХ) и ROI %">Профит / ROI</th>
              <th class="sortable" data-sort="liquidity">Ликвид.</th>
              <th class="sortable col-reagents" data-sort="reagents">Реагенты</th>
              <th class="sortable num" data-sort="avail">Ост.</th>
            </tr>
          </thead>
          <tbody id="itemsBody"></tbody>
        </table>
        </div>
        <div style="margin-top:10px;">
          <button class="btn" id="loadMoreBtn" style="display:none;">Показать ещё +200</button>
        </div>
        <div id="extraSearchResults" class="extra-cat-box hidden"></div>
      </section>
      </div>

      <section id="sniperHubSection" class="hidden" style="display:flex; flex-direction:column; gap:14px;">
        <div class="card" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; background:linear-gradient(90deg, rgba(245,158,11,0.09), rgba(56,189,248,0.05) 55%, rgba(12,17,28,0.96)); border-color:rgba(245,158,11,0.28);">
          <div>
            <div style="font-size:15.5px; font-weight:700;">🎯 Снайп-Центр · Тактический плейбук ForeverSniper</div>
            <div class="meta" style="margin-top:3px;">Авто-классификация по 4 стратегиям на базе 165 снимков + LIVE-стакана: где реальный EV, когда снайпить по местному времени и какой лимит ставить.</div>
          </div>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button class="btn" id="sniperExportTop20Btn" style="background:rgba(16,185,129,0.14); border-color:rgba(52,211,153,0.5); color:#34D399; font-weight:700;" title="Авто-подборка 20 лучших слотов по EV з/ч без падающих ножей и бот-гонки">⚡ Топ-20 Watchlist (Макс. EV/ч)</button>
            <button class="btn" id="sniperExportActiveBtn" style="border-color:rgba(245,158,11,0.45); color:#FBBF24;">📋 Экспорт текущей тактики</button>
          </div>
        </div>

        <div class="card" id="sniperGlobalClockCard">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
            <div>
              <div class="card-label">⏰ Глобальное расписание АХ (24ч · ваше местное время)</div>
              <div class="meta" id="sniperClockVerdict" style="margin-top:2px;">Расчёт оптимальных окон закупа и продажи по всем ликвидным товарам сервера...</div>
            </div>
            <div class="meta">Зелёный = лучшие часы снайпа/закупа · Янтарный = пик цен для продажи</div>
          </div>
          <div class="g-hour-bars" id="sniperGlobalBars"></div>
          <div class="hourly-axis"><span>00:00</span><span>04:00</span><span>08:00</span><span>12:00</span><span>16:00</span><span>20:00</span><span>23:00</span></div>
        </div>

        <div class="tactic-grid" id="sniperTacticCards"></div>

        <div class="table-wrap" style="max-height:680px;">
          <table id="sniperHubTable">
            <thead>
              <tr>
                <th>Предмет</th>
                <th class="sortable num" data-ssort="ev_gold_hr" data-mtip="<b>EV (з/ч) — Ожидаемый доход снайпера</b><br>Формула: <code>Просадок/ч × (Маржа × Лот) × WinRate × K_TTS × K_Нож</code>.<br>Показывает, сколько чистого золота в час приносит 1 слот в ротации ForeverSniper (наведите на число в строке для расчёта по товару).">EV (з/ч)</th>
                <th class="sortable num active-sort" data-ssort="units_per_min" data-mtip="<b>Оборот (шт/м · з/ч) — Скорость и размер рынка</b><br>• <b>шт/м</b>: реальный выкуп в минуту (<code>vDrain / 60</code> из аддона или оценка по Δ остатков API).<br>• <b>з/ч</b>: общий денежный оборот АХ по товару (<code>vDrain × p2</code>) — показывает размер ниши, не вашу прибыль.">Оборот (шт/м) ▼</th>
                <th class="sortable" data-ssort="dips" data-mtip="<b>Просадки · Конкуренция</b><br>• Кол-во пойманных просадок, средняя глубина (<code>-%</code>) и время жизни лота в стакане (<code>⏱ сек</code>).<br>• <b>WR</b>: ваш % побед в гонке ForeverSniper.<br>• <b>🟢 Свободно</b> (WR ≥ 65% или жизнь ≥ 25с) vs <b>🔴 Боты</b> (WR &lt; 30% или выкуп &lt; 8с).">Просадки · Конкуренция</th>
                <th class="sortable" data-ssort="sell_ease" data-mtip="<b>Сбыт (TTS — Time-to-Sell)</b><br>Формула: <code>Стенка +5% / Скорость выкупа (vDrain)</code>.<br>• <b>⚡ ≤15м</b> — мгновенный сбыт<br>• <b>● ≤60м</b> — быстро<br>• <b>◐ 1–4ч</b> — умеренно<br>• <b>○ &gt;4ч</b> — вязкий стакан, риск зависания.">Сбыт (TTS)</th>
                <th class="sortable num" data-ssort="smart_cap" data-mtip="<b>Умный лимит выкупа (для ForeverSniper)</b><br>Авто-калибруется от опорного пола <code>p2 / P25</code> с учётом глубины просадок. Если тренд ≤ -5% (<b>⚠ Падающий нож</b>), лимит автоматически углубляется ещё на величину падения.">Умный лимит</th>
                <th class="sortable num" data-ssort="deal_profit" data-mtip="<b>За 1 клик / Маржа</b><br>Чистая прибыль после 5% комиссии АХ за 1 типичный лот (<code>Маржа × q1</code>, потолок ×20 или ×2 для товаров ≥10з). Помогает отсекать «медный спам».">За 1 клик / Маржа</th>
                <th data-mtip="<b>Стратегия выхода / Связка с крафтом</b><br>• <b>⚒ В крафт</b> — сырьё входит в прибыльный рецепт (двойная маржа).<br>• <b>⚡ Слить по p2-1c</b> — быстрый оборот.<br>• <b>⏳ До HH:00</b> — держать до пика цен по вашему местному времени.">Выход / Крафт</th>
                <th></th>
              </tr>
            </thead>
            <tbody id="sniperHubBody"></tbody>
          </table>
        </div>
      </section>

      <section id="profHubSection" class="hidden" style="display:flex; flex-direction:column; gap:14px;">
        <div class="card" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; background:linear-gradient(90deg, rgba(192,132,252,0.09), rgba(16,185,129,0.05) 55%, rgba(12,17,28,0.96)); border-color:rgba(192,132,252,0.28);">
          <div>
            <div style="font-size:15.5px; font-weight:700;">⚒ Профессии, Крафт и Распыление · Ежедневный P&amp;L</div>
            <div class="meta" style="margin-top:3px;">Реалистичный потенциал золота в день (с учётом скорости продаж, а не «мёртвых» лотов), арбитраж <b>Крафт → Распыл</b>, <b>АХ → Распыл</b> и КД-трансмутации.</div>
          </div>
          <div class="sub-tab-bar" id="profHubTabs">
            <button class="sub-tab-btn active" data-ptab="ranking">🏆 Рейтинг и Крафт</button>
            <button class="sub-tab-btn" data-ptab="disenchant">✨ Распыление (DE)</button>
            <button class="sub-tab-btn" data-ptab="cooldowns">⏳ КД и Трансмутации</button>
          </div>
        </div>

        <div id="profPaneRanking" style="display:flex; flex-direction:column; gap:14px;">
          <div class="prof-rank-grid" id="profRankGrid"></div>
          <div>
            <div class="section-head" style="margin-bottom:8px;">
              <h2 class="section-title">Топ-50 ликвидных крафтов по дневному потенциалу (Est. Gold / Day)</h2>
              <span class="meta">Клик по строке — открыть график и калькулятор партии</span>
            </div>
            <div class="table-wrap" style="max-height:600px;">
              <table>
                <thead>
                  <tr>
                    <th>Предмет</th>
                    <th>Профессия</th>
                    <th class="num">Себестоимость</th>
                    <th class="num">Профит / шт (-5%)</th>
                    <th class="num" title="Скорость продаж на рынке (шт/мин)">Оборот (шт/м)</th>
                    <th title="Простота продажи: ожидаемое время сбыта (Time-to-Sell)">Сбыт (TTS)</th>
                    <th class="num">Оценка/д</th>
                    <th class="num">Потенциал / день</th>
                  </tr>
                </thead>
                <tbody id="profTopCraftsBody"></tbody>
              </table>
            </div>
          </div>
        </div>

        <div id="profPaneDisenchant" class="hidden" style="display:flex; flex-direction:column; gap:14px;">
          <div class="card">
            <div class="section-head" style="margin-bottom:8px;">
              <div>
                <h2 class="section-title">✨ Крафт → Распыление (Бесконечная ликвидность в пыль/осколки)</h2>
                <div class="meta" style="margin-top:2px;">Точные таблицы распыла Classic WoW (Броня 75% пыль / Оружие 75% субст. / Синька 100% осколок) по живым P25 ценам реагентов после 5% АХ.</div>
              </div>
              <span class="meta mono" id="deCraftCount"></span>
            </div>
            <div class="table-wrap" style="max-height:380px;">
              <table>
                <thead>
                  <tr>
                    <th>Рецепт</th>
                    <th>Профессия</th>
                    <th class="num">ilvl</th>
                    <th>Основной выход</th>
                    <th class="num">Крафт</th>
                    <th class="num">Ожид. распыл (EV)</th>
                    <th class="num">Чист. профит (-5%)</th>
                  </tr>
                </thead>
                <tbody id="deCraftBody"></tbody>
              </table>
            </div>
          </div>
          <div class="card">
            <div class="section-head" style="margin-bottom:8px;">
              <div>
                <h2 class="section-title">⚡ АХ → Распыление (Выкуп вещей дешевле их пыли)</h2>
                <div class="meta" style="margin-top:2px;">Зелёные и синие BoE на АХ прямо сейчас дешевле ожидаемого выхода от распыления.</div>
              </div>
              <span class="meta mono" id="deAhCount"></span>
            </div>
            <div class="table-wrap" style="max-height:360px;">
              <table>
                <thead>
                  <tr>
                    <th>Предмет на АХ</th>
                    <th class="num">ilvl</th>
                    <th>Основной выход</th>
                    <th class="num">Мин. АХ</th>
                    <th class="num">Ожид. распыл (EV)</th>
                    <th class="num">Чист. профит (-5%)</th>
                    <th class="num">Ост.</th>
                  </tr>
                </thead>
                <tbody id="deAhBody"></tbody>
              </table>
            </div>
          </div>
        </div>

        <div id="profPaneCooldowns" class="hidden">
          <div class="card">
            <div class="section-head" style="margin-bottom:8px;">
              <h2 class="section-title">⏳ Матрица КД и Трансмутаций</h2>
              <span class="meta">Сравнение взаимоисключающих КД по чистой прибыли за цикл</span>
            </div>
            <div class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Трансмутация</th>
                    <th>КД</th>
                    <th>Реагенты (1×)</th>
                    <th>Выход</th>
                    <th class="num">Чистая прибыль (-5%)</th>
                    <th class="num">Ост.</th>
                    <th>Статус</th>
                  </tr>
                </thead>
                <tbody>{''.join(transmute_rows_html)}</tbody>
              </table>
            </div>
          </div>
        </div>
      </section>

      <section id="heatmapSection" class="hidden" style="display:flex; flex-direction:column; gap:12px;">
        <div class="hm-toolbar">
          <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
            <span style="font-size:13.5px; font-weight:700;">Тепловая карта рынка</span>
            <div class="seg-group" id="hmColorGroup" title="Метрика цвета плиток">
              <button class="seg-btn active" data-hmcolor="trend">Тренд 7д (%)</button>
              <button class="seg-btn" data-hmcolor="roi">Крафт ROI (%)</button>
              <button class="seg-btn" data-hmcolor="score">Скор сигнала</button>
            </div>
            <div class="seg-group" id="hmSizeGroup" title="Размер плитки">
              <button class="seg-btn active" data-hmsize="cap">Оборот / Капа</button>
              <button class="seg-btn" data-hmsize="score">Скор</button>
            </div>
            <button class="btn active" id="hmLiquidOnlyBtn" style="padding:4px 9px; font-size:11.5px;">Только ликвидные</button>
            <button class="btn" id="hmLiveOnlyBtn" style="padding:4px 9px; font-size:11.5px; color:#34D399; border-color:rgba(52,211,153,0.38);">● Только LIVE</button>
          </div>
          <div class="hm-legend" id="hmLegend"></div>
        </div>
        <div class="hm-stage-wrap" id="heatmapStage"></div>
        <div class="meta" style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px;">
          <span>Клик по плитке — открыть график и снайпер-калькулятор товара · Клик по заголовку сектора — перейти в профессию</span>
          <span id="hmStatsInfo" class="mono"></span>
        </div>
      </section>

      <section id="liveScanSection" class="hidden" style="display:flex; flex-direction:column; gap:14px;">
        <div class="live-hero-bar">
          <div>
            <div style="display:flex; align-items:center; gap:9px; flex-wrap:wrap;">
              <span class="live-dot" style="background:#34D399; box-shadow:0 0 10px #34D399;"></span>
              <h2 class="section-title" style="font-size:15.5px;">Детальная аналитика игрового скана (ForeverSniper · Микроструктура АХ)</h2>
              <span class="badge sig-craft" id="liveSourceBadge">ОЖИДАНИЕ ДАННЫХ</span>
            </div>
            <div class="meta" id="liveHeroSub" style="margin-top:4px;">
              Общая рыночная телеметрия из игры (объединённые анонимные сканы сообщества): живой 1-й лот p1/q1, опорный пол p2, стены +5%/+10%/+15%, цена ресета, реальный выкуп vDrain/ч и общий тренд Win Rate.
            </div>
          </div>
          <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
            <button class="btn" id="liveRefreshCloudBtn" style="border-color:rgba(52,211,153,0.45); color:#34D399;">↻ Обновить с облака</button>
            <button class="btn" id="livePasteBtn" title="Вставить скопированный из игры пакет GB_LIVE_V2:... или JSON">📋 Вставить GB_LIVE_V2</button>
            <label class="btn" style="display:inline-flex; align-items:center; margin:0;" title="Загрузить локальный файл live_telemetry.json">
              📂 Загрузить JSON
              <input type="file" id="liveFileInput" accept=".json,application/json" style="display:none;" />
            </label>
            <button class="btn" id="liveExportSniperBtn" title="Экспортировать топ-позиции игрового скана в лимиты снайпера">Экспорт в снайпер</button>
          </div>
        </div>

        <div class="kpi-grid" id="liveKpiGrid">
          <div class="card"><div class="card-label">Отсканировано в игре</div><div class="card-val" id="lkTotal" style="color:#34D399;">0</div><div class="card-sub" id="lkTotalSub">Ожидание телеметрии</div></div>
          <div class="card"><div class="card-label">Свежесть радара</div><div class="card-val" id="lkFresh" style="color:var(--accent);">0</div><div class="card-sub" id="lkFreshSub">Младше 15 минут</div></div>
          <div class="card"><div class="card-label">Живой оборот ниш</div><div class="card-val pos" id="lkTurnover">—</div><div class="card-sub" id="lkTurnoverSub">По реальному выкупу vDrain/ч</div></div>
          <div class="card"><div class="card-label">Спреды и дискаунт</div><div class="card-val" id="lkSpreads" style="color:#38BDF8;">0</div><div class="card-sub" id="lkSpreadsSub">p1 ниже пола p2 или часового API</div></div>
          <div class="card"><div class="card-label">Снайпер и просадки</div><div class="card-val" id="lkDips" style="color:var(--warn);">0</div><div class="card-sub" id="lkDipsSub">Зафиксировано просадок цены</div></div>
          <div class="card"><div class="card-label">LIVE-крафт сигналы</div><div class="card-val" id="lkSalesCraft" style="color:#C084FC;">—</div><div class="card-sub" id="lkSalesCraftSub">Топ маржа по живым ценам АХ</div></div>
        </div>

        <div class="live-bento-3">
          <div class="card">
            <div class="section-head" style="margin-bottom:8px;">
              <span class="card-label" style="color:#34D399;">🔥 Лидеры реального выкупа (vDrain · з/ч)</span>
              <span class="meta">Анти-репост фильтр</span>
            </div>
            <div id="liveTopDrainBox" class="live-mini-list"><div class="meta">Нет данных</div></div>
          </div>
          <div class="card">
            <div class="section-head" style="margin-bottom:8px;">
              <span class="card-label" style="color:#38BDF8;">🪤 Расхождения с часовым API и приманки (p1 vs p2)</span>
              <span class="meta">Флип / арбитраж</span>
            </div>
            <div id="liveTopAnomaliesBox" class="live-mini-list"><div class="meta">Нет данных</div></div>
          </div>
          <div class="card">
            <div class="section-head" style="margin-bottom:8px;">
              <span class="card-label" style="color:#FBBF24;">📈 Тренд Win Rate сообщества (день-к-дню)</span>
              <span class="meta">Конкуренция на АХ</span>
            </div>
            <div id="liveTopSniperMailBox" class="live-mini-list"><div class="meta">Нет данных</div></div>
          </div>
        </div>

        <div class="live-split">
          <section>
            <div class="section-head">
              <h2 class="section-title">Реестр внутриигровых сканов (Стакан · Выкуп · Стены · Снайпер)</h2>
              <span id="liveCountInfo" class="meta">Показано 0 из 0</span>
            </div>
            <div class="controls" style="margin-bottom:10px;" id="liveFilterBar">
              <button class="btn active" data-lfilter="all">Все сканы</button>
              <button class="btn" data-lfilter="fresh">⚡ Свежие (&lt; 15м)</button>
              <button class="btn" data-lfilter="drain">🔥 Спрос (vDrain ≥ 20/ч)</button>
              <button class="btn" data-lfilter="spread">🪤 Приманки и дисконт к API</button>
              <button class="btn" data-lfilter="sniper">🎯 Просадки / Снайпер</button>
              <button class="btn" data-lfilter="craft">⚒ LIVE Крафт</button>
              <button class="btn" data-lfilter="fav">★ Избранное</button>
            </div>
            <div class="table-wrap" style="max-height:740px;">
              <table id="liveScanTable">
                <thead>
                  <tr>
                    <th>★</th>
                    <th class="live-sortable" data-lsort="name_ru">Предмет</th>
                    <th class="live-sortable num" data-lsort="ageSec">Свежесть</th>
                    <th class="live-sortable num" data-lsort="p1">Мин. p1 (1-й лот)</th>
                    <th class="live-sortable num" data-lsort="spreadPct">Пол p2 / Спред</th>
                    <th class="live-sortable num" data-lsort="apiDeltaPct">Δ к час. API</th>
                    <th class="live-sortable num" data-lsort="vDrain">Выкуп/ч</th>
                    <th class="live-sortable num" data-lsort="turnoverCopper">Оборот/ч</th>
                    <th class="live-sortable num" data-lsort="cls">CLS</th>
                    <th class="live-sortable num" data-lsort="wallQty">Стена +5% / Всего</th>
                    <th class="live-sortable num" data-lsort="resetCost15">Ресет +15%</th>
                    <th class="live-sortable num" data-lsort="dipsTotal">Просадки / WR</th>
                    <th class="live-sortable num" data-lsort="liveCraftProfit">LIVE Крафт</th>
                  </tr>
                </thead>
                <tbody id="liveScanBody"></tbody>
              </table>
            </div>
          </section>

          <aside id="liveInspectorWrap">
            <div class="section-head">
              <h2 class="section-title">Инспектор стакана и микроструктуры</h2>
              <span class="meta" id="liveInspConfidenceBadge">Клик по строке</span>
            </div>
            <div class="card" id="liveInspectorCard">
              <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px;">
                <div id="liveInspTitle" style="font-size:16px; font-weight:700;">Выберите позицию слева</div>
                <button class="btn" id="liveOpenHistoryBtn" style="padding:4px 9px; font-size:11.5px; display:none;">График 24ч →</button>
              </div>
              <div id="liveInspMeta" class="meta" style="margin-top:4px;">—</div>

              <div style="margin-top:12px; background:var(--rail); border:1px solid var(--border); border-radius:8px; padding:10px 12px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
                  <span class="card-label">Эшелоны стакана (Стены предложения и якоря цен)</span>
                  <span class="mono meta" id="liveDepthSummary">—</span>
                </div>
                <svg id="liveDepthSvg" viewBox="0 0 460 182" style="width:100%; height:182px; display:block;"></svg>
              </div>

              <div class="insp-metrics" id="liveInspMetricsGrid">
                <div class="insp-kv"><div class="insp-k">1-й лот (p1 × q1)</div><div class="insp-v" id="liP1">—</div></div>
                <div class="insp-kv"><div class="insp-k">Опорный пол (p2)</div><div class="insp-v" id="liP2">—</div></div>
                <div class="insp-kv"><div class="insp-k">Выкуп (vDrain) и оборот</div><div class="insp-v pos" id="liDrain">—</div></div>
                <div class="insp-kv"><div class="insp-k">Разбор стены +5% (TTC)</div><div class="insp-v" id="liTTC">—</div></div>
                <div class="insp-kv"><div class="insp-k">Бюджет ресета +15%</div><div class="insp-v" id="liReset">—</div></div>
                <div class="insp-kv"><div class="insp-k">Снайпер и просадки</div><div class="insp-v" id="liSniper">—</div></div>
              </div>

              <div id="liveInspCraftMail" style="display:none; margin-top:10px; padding:9px 11px; border-radius:8px; background:var(--rail); border:1px solid var(--border); font-size:12px; line-height:1.55;"></div>
              <div class="verdict-box" id="liveInspVerdict">Кликните по любому отсканированному товару, чтобы увидеть раскладку стакана, время выкупа стены и торговую рекомендацию.</div>
            </div>
          </aside>
        </div>
      </section>

      <section id="transmutesSection">
        <div class="section-head"><h2 class="section-title">Трансмутации Алхимии (КД и окупаемость рецептов)</h2><span class="meta">Комиссия АХ 5%</span></div>
        <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Трансмутация</th><th>КД</th><th>Вход</th><th>Выход</th><th>Чистый профит</th><th>Ост.</th><th>Статус</th></tr>
          </thead>
          <tbody>{"".join(transmute_rows_html)}</tbody>
        </table>
        </div>
      </section>

      <footer style="margin-top:8px; padding-top:14px; border-top:1px solid var(--border); color:var(--muted); font-size:11.5px; line-height:1.5;">
        Неофициальный некоммерческий фан-проект на базе официального Blizzard Game Data API. World of Warcraft and Blizzard Entertainment are trademarks or registered trademarks of Blizzard Entertainment, Inc. in the U.S. and/or other countries.
      </footer>
    </main>
  </div>
</div>

<div id="itemTooltip"></div>
<div id="heatmapTooltip"></div>
<div id="metricTooltip"></div>
<div id="toast"></div>
<div class="paste-modal-backdrop" id="pasteModalBackdrop">
  <div class="paste-modal">
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
      <div style="font-weight:700; font-size:14.5px;">Импорт живой телеметрии из игры</div>
      <button class="btn" id="pasteModalCloseBtn" style="padding:3px 8px;">✕</button>
    </div>
    <div class="meta" style="margin-bottom:8px;">
      Скопируйте телеметрию в аддоне <b>ForeverSniper</b> (<span class="mono">Ctrl+C</span>) и вставьте строку <span class="mono">GB_LIVE_V2:...</span> или содержимое <span class="mono">live_telemetry.json</span> ниже:
    </div>
    <textarea id="pasteModalInput" rows="6" placeholder="GB_LIVE_V2:{{&quot;version&quot;:2,&quot;source&quot;:&quot;ForeverSniper&quot;,...}}" style="width:100%; background:var(--rail); color:var(--text); border:1px solid var(--border-strong); border-radius:8px; padding:10px; font-family:'Fira Code',monospace; font-size:12px; resize:vertical;"></textarea>
    <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:10px;">
      <button class="btn" id="pasteModalCancelBtn">Отмена</button>
      <button class="btn active" id="pasteModalApplyBtn" style="border-color:#34D399; color:#34D399;">Применить телеметрию</button>
    </div>
  </div>
</div>
<script>
const ITEMS = {items_json};
const EXTRA_CATALOG = {extra_catalog_json};
const INITIAL_LIVE_TELEMETRY = {initial_live_json};
const INTEL = {intel_json};
const HISTORY = {history_json};
let currentView = "overview";
let currentQuery = "";
let onlyFavs = false;
let onlyLive = false;
let onlyCraftable = false;
let onlySignals = false;
let onlyProfit = false;
let showReagents = false;
let activeScenario = "";
let calcBatchQty = 20;
let sortKey = "score";
let sortDir = -1;
let renderLimit = 200;
const FAV_KEY = "wow_ah_favorites_v1";
const FAVORITES = new Set((() => {{
  try {{ return JSON.parse(localStorage.getItem(FAV_KEY) || "[]").map(Number); }} catch (_e) {{ return []; }}
}})());
function saveFavorites() {{
  try {{ localStorage.setItem(FAV_KEY, JSON.stringify([...FAVORITES])); }} catch (_e) {{}}
  const fc = document.getElementById("favCount");
  if (fc) fc.textContent = String(FAVORITES.size);
}}

function compareValues(a, b) {{
  const va = a[sortKey];
  const vb = b[sortKey];
  const aNull = va === null || va === undefined;
  const bNull = vb === null || vb === undefined;
  if (aNull && bNull) return 0;
  if (aNull) return 1;
  if (bNull) return -1;
  if (typeof va === "string") return va.localeCompare(vb, "ru") * sortDir;
  return (va - vb) * sortDir;
}}

function updateSortHeaders() {{
  document.querySelectorAll("th.sortable").forEach(th => {{
    const base = th.dataset.label || th.textContent.replace(/ [▲▼]$/, "");
    th.dataset.label = base;
    if (th.dataset.sort === sortKey) {{
      th.classList.add("active-sort");
      th.textContent = base + (sortDir === 1 ? " ▲" : " ▼");
    }} else {{
      th.classList.remove("active-sort");
      th.textContent = base;
    }}
  }});
}}

function fmtCopper(c) {{
  if (c === null || c === undefined) return "—";
  const sign = c < 0 ? "-" : "";
  const a = Math.abs(Math.round(c));
  const g = Math.floor(a / 10000);
  const s = Math.floor((a % 10000) / 100);
  const cp = a % 100;
  return sign + (g ? g + "g " : "") + ((g || s) ? s + "s " : "") + cp + "c";
}}

function fmtCoinsHtml(copper) {{
  if (copper === null || copper === undefined) return "—";
  const sign = copper < 0 ? "-" : "";
  const a = Math.abs(Math.round(copper));
  const g = Math.floor(a / 10000);
  const s = Math.floor((a % 10000) / 100);
  const c = a % 100;
  const parts = [];
  if (g > 0) parts.push(`${{g}}<span class="wt-coin wt-coin-g"></span>`);
  if (s > 0 || g > 0) parts.push(`${{s}}<span class="wt-coin wt-coin-s"></span>`);
  parts.push(`${{c}}<span class="wt-coin wt-coin-c"></span>`);
  return `<span class="coin-price">${{sign}}${{parts.join("")}}</span>`;
}}

function smoothPath(points) {{
  if (points.length === 1) return `M ${{points[0][0]}} ${{points[0][1]}}`;
  let d = `M ${{points[0][0]}} ${{points[0][1]}}`;
  for (let i = 0; i < points.length - 1; i++) {{
    const p0 = points[i], p1 = points[i + 1];
    const cx = (p0[0] + p1[0]) / 2;
    d += ` C ${{cx}} ${{p0[1]}}, ${{cx}} ${{p1[1]}}, ${{p1[0]}} ${{p1[1]}}`;
  }}
  return d;
}}

let chartRangeHours = 0;
let chartDisplayMode = "auto";
let chartClipOutliers = true;

function fmtTrendCell(pct, dir) {{
  if (pct === null || pct === undefined || !Number.isFinite(pct)) return `<span class="meta">—</span>`;
  const sign = pct > 0 ? "+" : "";
  if (pct >= 2.5 || dir === "РАСТЁТ") return `<span class="tr-up" title="Средняя цена растёт за последние дни">▲ ${{sign}}${{pct.toFixed(1)}}%</span>`;
  if (pct <= -2.5 || dir === "ПАДАЕТ") return `<span class="tr-down" title="Средняя цена падает за последние дни">▼ ${{pct.toFixed(1)}}%</span>`;
  return `<span class="tr-flat" title="Цена стоит на месте (флэт)">➖ ${{sign}}${{pct.toFixed(1)}}%</span>`;
}}

function parseSnapMs(tsStr) {{
  if (!tsStr || typeof tsStr !== "string") return 0;
  const iso = tsStr.slice(0, 16).replace(" ", "T") + ":00Z";
  const t = Date.parse(iso);
  return Number.isFinite(t) ? t : 0;
}}

function arrQuantile(sorted, q) {{
  if (!sorted.length) return 0;
  const pos = (sorted.length - 1) * q;
  const base = Math.floor(pos);
  const rest = pos - base;
  if (sorted[base + 1] !== undefined) return Math.round(sorted[base] + rest * (sorted[base + 1] - sorted[base]));
  return sorted[base];
}}

function arrMedian(vals) {{
  if (!vals.length) return 0;
  const s = [...vals].sort((a, b) => a - b);
  return arrQuantile(s, 0.5);
}}

function computeDynamicsStats(pts, livePrice) {{
  if (!pts || pts.length < 2) return null;
  const parsed = pts.map(p => ({{
    ts: p[0],
    ms: parseSnapMs(p[0]),
    min: Number(p[1]) || 0,
    p25: Number(p[2]) || Number(p[1]) || 0,
    med: Number(p[3]) || Number(p[1]) || 0,
    avail: Number(p[4]) || 0
  }})).filter(x => x.min > 0);
  if (parsed.length < 2) return null;

  const sortedMins = parsed.map(x => x.min).sort((a, b) => a - b);
  const rawMin = sortedMins[0];
  const rawMax = sortedMins[sortedMins.length - 1];
  const p05 = arrQuantile(sortedMins, 0.05);
  const p10 = arrQuantile(sortedMins, 0.10);
  const p50 = arrQuantile(sortedMins, 0.50);
  const p90 = arrQuantile(sortedMins, 0.90);
  const p95 = arrQuantile(sortedMins, 0.95);

  const tStart = parsed[0].ms || 0;
  const tEnd = parsed[parsed.length - 1].ms || (tStart + parsed.length * 3600000);
  const spanHours = Math.max(1, (tEnd - tStart) / 3600000);
  const spanDays = Math.max(1 / 24, spanHours / 24);

  // Period comparison: last 24h vs older baseline (or last 1/3 vs first 2/3 on short windows)
  let recentVals = [], priorVals = [], periodLbl = "Ср. 24ч vs База";
  if (spanHours >= 36 && tEnd > 0) {{
    const cutMs = tEnd - 24 * 3600000;
    recentVals = parsed.filter(x => x.ms >= cutMs).map(x => x.min);
    priorVals = parsed.filter(x => x.ms < cutMs).map(x => x.min);
    periodLbl = "Ср. 24ч vs Дни ранее";
  }}
  if (recentVals.length < 2 || priorVals.length < 2) {{
    const cutIdx = Math.max(1, Math.floor((parsed.length * 2) / 3));
    priorVals = parsed.slice(0, cutIdx).map(x => x.min);
    recentVals = parsed.slice(cutIdx).map(x => x.min);
    periodLbl = spanHours <= 30 ? "Конец vs Начало 24ч" : "Свежие vs База";
  }}
  const medPrior = arrMedian(priorVals);
  const medRecent = arrMedian(recentVals);
  const periodPct = medPrior > 0 ? ((medRecent - medPrior) / medPrior) * 100 : 0;

  // OLS Linear Regression on winsorized [p05..p95] min prices over days
  const wVals = parsed.map(x => Math.max(p05, Math.min(p95, x.min)));
  const xs = parsed.map((x, idx) => tEnd > tStart ? (x.ms - tStart) / 86400000 : (idx / Math.max(1, parsed.length - 1)) * spanDays);
  const n = xs.length;
  const meanX = xs.reduce((a, b) => a + b, 0) / n;
  const meanY = wVals.reduce((a, b) => a + b, 0) / n;
  let num = 0, den = 0;
  for (let i = 0; i < n; i++) {{
    const dx = xs[i] - meanX;
    num += dx * (wVals[i] - meanY);
    den += dx * dx;
  }}
  const slopePerDay = den > 1e-9 ? (num / den) : 0;
  const regIntercept = meanY - slopePerDay * meanX;
  const regStart = regIntercept;
  const regEnd = regIntercept + slopePerDay * (xs[n - 1] || spanDays);
  const regPct = meanY > 0 ? ((regEnd - regStart) / meanY) * 100 : 0;

  const effPct = parsed.length >= 6 ? (periodPct * 0.55 + regPct * 0.45) : periodPct;

  let verdict = "СТОИТ НА МЕСТЕ", icon = "➖", col = "#94A3B8", bg = "rgba(148,163,184,0.14)", brd = "rgba(148,163,184,0.32)";
  if (effPct >= 8.0) {{
    verdict = "БЫСТРО РАСТЁТ"; icon = "🚀"; col = "#34D399"; bg = "rgba(16,185,129,0.16)"; brd = "rgba(52,211,153,0.42)";
  }} else if (effPct >= 2.5) {{
    verdict = "РАСТЁТ"; icon = "📈"; col = "#34D399"; bg = "rgba(42,184,111,0.14)"; brd = "rgba(42,184,111,0.38)";
  }} else if (effPct <= -8.0) {{
    verdict = "СИЛЬНО ПАДАЕТ"; icon = "🔻"; col = "#FB7185"; bg = "rgba(244,63,94,0.16)"; brd = "rgba(244,63,94,0.40)";
  }} else if (effPct <= -2.5) {{
    verdict = "ПАДАЕТ"; icon = "📉"; col = "#FBBF24"; bg = "rgba(245,158,11,0.14)"; brd = "rgba(245,158,11,0.38)";
  }}

  const refNowPrice = (livePrice && livePrice > 0) ? livePrice : parsed[parsed.length - 1].min;
  const vsMedPct = p50 > 0 ? ((refNowPrice - p50) / p50) * 100 : 0;

  // Daily aggregation for Daily Strip & Daily Candles mode
  const dayMap = new Map();
  for (const pt of parsed) {{
    const dk = pt.ts.slice(0, 10);
    if (!dayMap.has(dk)) dayMap.set(dk, []);
    dayMap.get(dk).push(pt);
  }}
  const days = [];
  let prevDayMed = null;
  for (const [dk, arr] of dayMap.entries()) {{
    const dMins = arr.map(a => a.min).sort((a, b) => a - b);
    const dP25s = arr.map(a => a.p25).sort((a, b) => a - b);
    const dMeds = arr.map(a => a.med).sort((a, b) => a - b);
    const dMedMin = arrQuantile(dMins, 0.5);
    const dLow = arrQuantile(dMins, 0.1);
    const dHigh = arrQuantile(dMins, 0.9);
    const dRawLow = dMins[0];
    const dRawHigh = dMins[dMins.length - 1];
    const dAvail = Math.round(arr.reduce((s, a) => s + a.avail, 0) / arr.length);
    const dayDelta = prevDayMed && prevDayMed > 0 ? ((dMedMin - prevDayMed) / prevDayMed) * 100 : null;
    prevDayMed = dMedMin;
    days.push({{
      dateKey: dk,
      label: dk.slice(8, 10) + "." + dk.slice(5, 7),
      medMin: dMedMin,
      medP25: arrQuantile(dP25s, 0.5),
      medMed: arrQuantile(dMeds, 0.5),
      low: dLow,
      high: dHigh,
      rawLow: dRawLow,
      rawHigh: dRawHigh,
      avail: dAvail,
      count: arr.length,
      dayDelta
    }});
  }}

  // Supply trend
  const recAvail = Math.round(parsed.slice(-Math.min(24, Math.ceil(parsed.length / 3))).reduce((s, a) => s + a.avail, 0) / Math.min(24, Math.ceil(parsed.length / 3)));
  const avgAvailAll = Math.round(parsed.reduce((s, a) => s + a.avail, 0) / parsed.length);

  return {{
    parsed, rawMin, rawMax, p05, p10, p50, p90, p95,
    spanHours, spanDays, periodLbl, medPrior, medRecent, periodPct,
    slopePerDay, regStart, regEnd, regPct, effPct,
    verdict, icon, col, bg, brd, vsMedPct, refNowPrice,
    days, recAvail, avgAvailAll
  }};
}}

function bucketizeSnapshots(parsedPts, targetBuckets) {{
  if (parsedPts.length <= targetBuckets) {{
    return parsedPts.map(p => ({{
      ts: p.ts,
      ms: p.ms,
      min: p.min,
      p25: p.p25,
      med: p.med,
      avail: p.avail,
      low: p.min,
      high: p.min,
      count: 1
    }}));
  }}
  const out = [];
  const step = parsedPts.length / targetBuckets;
  for (let b = 0; b < targetBuckets; b++) {{
    const sIdx = Math.floor(b * step);
    const eIdx = Math.max(sIdx + 1, Math.floor((b + 1) * step));
    const slice = parsedPts.slice(sIdx, eIdx);
    if (!slice.length) continue;
    const mins = slice.map(x => x.min).sort((a, c) => a - c);
    const p25s = slice.map(x => x.p25).sort((a, c) => a - c);
    const meds = slice.map(x => x.med).sort((a, c) => a - c);
    const mid = slice[Math.floor(slice.length / 2)];
    out.push({{
      ts: slice[slice.length - 1].ts,
      tsRange: slice.length > 1 ? `${{slice[0].ts.slice(8,10)}}.${{slice[0].ts.slice(5,7)}} ${{slice[0].ts.slice(11,16)}} – ${{slice[slice.length - 1].ts.slice(11,16)}}` : mid.ts,
      ms: mid.ms,
      min: arrQuantile(mins, 0.5),
      p25: arrQuantile(p25s, 0.5),
      med: arrQuantile(meds, 0.5),
      avail: Math.round(slice.reduce((acc, x) => acc + x.avail, 0) / slice.length),
      low: mins[0],
      high: mins[mins.length - 1],
      count: slice.length
    }});
  }}
  return out;
}}

function computeCenteredSMA(vals, halfWin) {{
  return vals.map((_, i) => {{
    const a = Math.max(0, i - halfWin);
    const b = Math.min(vals.length - 1, i + halfWin);
    let sum = 0;
    for (let k = a; k <= b; k++) sum += vals[k];
    return sum / (b - a + 1);
  }});
}}

function drawDynamicsChart(item) {{
  const allPts = HISTORY[String(item.item_id)] || [];
  const qCls = item.quality ? `q-${{item.quality}}` : "";
  const iconHtml = item.icon ? `<img src="${{item.icon}}" style="width:24px;height:24px;border-radius:4px;border:1px solid #475569;vertical-align:middle;" />` : "";
  document.getElementById("inspName").innerHTML = `<span style="display:inline-flex;align-items:center;gap:8px;">${{iconHtml}}<span class="${{qCls}}">${{item.name_ru}}</span></span>`;
  document.getElementById("inspReason").textContent = `Оценка: ${{item.score}}/100 · ${{item.reason}}`;
  document.getElementById("inspReagents").textContent = `Реагенты: ${{item.reagents}}`;
  document.getElementById("inspMin").innerHTML = fmtCoinsHtml(item.current_min);
  document.getElementById("inspCost").innerHTML = fmtCoinsHtml(item.craft_cost);
  const pEl = document.getElementById("inspProfit");
  pEl.innerHTML = `${{fmtCoinsHtml(item.craft_profit)}} (${{item.roi_fmt}})`;
  pEl.className = "insp-v " + (item.craft_profit > 0 ? "pos" : item.craft_profit < 0 ? "neg" : "");
  document.getElementById("inspLiq").textContent = `${{item.liquidity}} (${{item.avail}} шт / ${{item.samples}} лот.)`;

  const liveBox = document.getElementById("inspLiveBox");
  if (liveBox) {{
    if (item._live || item._sale) {{
      const rows = [];
      if (item._live) {{
        const lv = item._live;
        let freshBadge = "";
        if (lv.updatedAt > 0) {{
          const ageSec = Math.max(0, Math.floor(Date.now() / 1000) - lv.updatedAt);
          if (ageSec < 120) freshBadge = ` <span class="mono" style="color:#10B981;font-weight:700;">· ${{ageSec}}с назад (LIVE)</span>`;
          else if (ageSec < 900) freshBadge = ` <span class="mono" style="color:#38BDF8;">· ${{Math.floor(ageSec / 60)}}м назад</span>`;
          else if (ageSec < 3600) freshBadge = ` <span class="mono" style="color:#F59E0B;">· ${{Math.floor(ageSec / 60)}}м назад (устаревают)</span>`;
          else freshBadge = ` <span class="mono" style="color:#F43F5E;">· ${{Math.floor(ageSec / 3600)}}ч назад (старые)</span>`;
        }}
        let deltaHtml = "";
        if (lv.p1 > 0 && item._api_min > 0) {{
          const dp = ((lv.p1 - item._api_min) / item._api_min) * 100;
          if (Math.abs(dp) >= 0.5) {{
            const dc = dp < 0 ? "#34D399" : "#F59E0B";
            deltaHtml = ` <span class="mono" style="color:${{dc}};font-weight:700;">(${{dp > 0 ? "+" : ""}}${{dp.toFixed(1)}}% к API)</span>`;
          }}
        }}
        const p2Txt = lv.p2 && lv.p2 !== lv.p1 ? ` · 2-й ур.: <b class="mono">${{fmtCoinsHtml(lv.p2)}}</b>` : "";
        if (lv.p1 > 0) rows.push(`<div><span style="color:#34D399;font-weight:700;">● LIVE АХ:</span> <b class="mono">${{fmtCoinsHtml(lv.p1)}}</b>${{deltaHtml}}${{p2Txt}}${{freshBadge}}</div>`);
        const micro = [];
        if (lv.vDrain > 0) micro.push(`Выкуп/ч: <b class="mono" style="color:#34D399;">${{lv.vDrain}}</b>`);
        if (lv.wallQty > 0) micro.push(`Стена +5%: <b class="mono">${{lv.wallQty}}</b>/${{lv.totalDepth || lv.wallQty}}`);
        if (lv.resetCost15 > 0) micro.push(`Ресет +15%: <b class="mono" style="color:#F59E0B;">${{fmtCoinsHtml(lv.resetCost15)}}</b>`);
        if (lv.sniperScore > 0) micro.push(`Sniper: <b class="mono" style="color:#38BDF8;">${{lv.sniperScore}}/100</b>`);
        if (lv.confidence > 0) micro.push(`Надёжность: <b class="mono" style="color:${{lv.confidence >= 75 ? '#34D399' : '#F59E0B'}};">${{lv.confidence}}%</b>`);
        if (lv.dipCount > 0) micro.push(`Просадки: <b class="mono" style="color:#FBBF24;">${{lv.dipCount}}</b> (-${{lv.dipDepthAvg || 0}}% · ${{lv.dipDurAvg || 0}}с)`);
        else if (lv.dips > 0) micro.push(`Просадки: <b class="mono" style="color:#FBBF24;">${{lv.dips}}</b>`);
        if (lv.winRate != null) micro.push(`WR: <b class="mono" style="color:#38BDF8;">${{lv.winRate}}%</b>`);
        if (lv.scans > 0) micro.push(`Сканов: <b class="mono">${{lv.scans}}</b>`);
        if (micro.length) rows.push(`<div style="color:var(--muted);">${{micro.join(" · ")}}</div>`);
      }}
      if (item._sale && item._sale.avgSellNet > 0) {{
        rows.push(`<div style="color:#C4B5FD;">Почта (подтв. продажи): <b class="mono">${{fmtCoinsHtml(item._sale.avgSellNet)}}</b> чист. · ${{item._sale.qty}} шт (${{item._sale.deals}} сд.)</div>`);
      }}
      liveBox.innerHTML = rows.join("");
      liveBox.style.display = rows.length ? "block" : "none";
    }} else {{
      liveBox.style.display = "none";
    }}
  }}

  window._activeInspectorItem = item;
  renderHourlyProfile(item, allPts);
  renderBatchAndSniperCalc(item);

  // Filter points by selected timeframe (24h / 72h / 168h / All)
  let pts = allPts;
  if (chartRangeHours > 0 && allPts.length > 2) {{
    const endMs = parseSnapMs(allPts[allPts.length - 1][0]);
    if (endMs > 0) {{
      const minMs = endMs - chartRangeHours * 3600000;
      const sliced = allPts.filter(p => parseSnapMs(p[0]) >= minMs);
      if (sliced.length >= 2) pts = sliced;
    }}
  }}

  document.getElementById("chartTitle").textContent =
    `${{item.name_ru}} (#${{item.item_id}}) · Снимков: ${{pts.length}}${{pts.length < allPts.length ? ' / ' + allPts.length : ''}}`;

  const legend = document.getElementById("chartLegend");
  const last = pts[pts.length - 1];
  const liveParts = [];
  if (item._live) {{
    if (item._live.p1 > 0) liveParts.push(`<span style="color:#34D399;">● LIVE: <b class="mono">${{fmtCoinsHtml(item._live.p1)}}</b></span>`);
    if (item._live.vDrain > 0) liveParts.push(`<span style="color:#34D399;">Выкуп/ч: <b class="mono">${{item._live.vDrain}}</b></span>`);
  }}
  if (item._sale && item._sale.avgSellNet > 0) {{
    liveParts.push(`<span style="color:#A78BFA;">Почта: <b class="mono">${{fmtCoinsHtml(item._sale.avgSellNet)}}</b></span>`);
  }}
  const liveHtml = liveParts.length
    ? `<span style="margin-left:6px;padding-left:8px;border-left:1px solid rgba(52,211,153,.35);display:inline-flex;gap:8px;flex-wrap:wrap;">${{liveParts.join("")}}</span>`
    : "";
  legend.innerHTML = (last ? `
    <span><span style="color:#00B4D8;">━</span> Мин: <b class="mono" style="color:var(--text);">${{fmtCoinsHtml(last[1])}}</b></span>
    <span><span style="color:#FBBF24;">╌</span> Тренд/SMA</span>
    <span><span style="color:#2AB86F;">╌</span> P25: <b class="mono" style="color:var(--text);">${{fmtCoinsHtml(last[2])}}</b></span>
    <span><span style="color:#8B5CF6;">━</span> Мед: <b class="mono" style="color:var(--text);">${{fmtCoinsHtml(last[3])}}</b></span>
    <span><span style="color:#38BDF8;">▮</span> Ост: <b class="mono" style="color:var(--text);">${{last[4]}}</b></span>
  ` : "") + liveHtml;

  const svg = document.getElementById("dynSvg");
  const tooltip = document.getElementById("chartTooltip");
  const trendBox = document.getElementById("chartTrendBox");
  tooltip.style.display = "none";

  if (!pts.length) {{
    svg.innerHTML = `<text x="20" y="120" fill="#94A3B8" font-size="13">Нет истории снимков для этого предмета</text>`;
    if (trendBox) trendBox.style.display = "none";
    return;
  }}

  const stats = computeDynamicsStats(pts, item._live && item._live.p1 > 0 ? item._live.p1 : null);

  // Render Multi-Day Trend Statistics Box
  if (trendBox && stats) {{
    trendBox.style.display = "block";
    const signPct = stats.effPct > 0 ? "+" : "";
    document.getElementById("trendVerdictBadge").innerHTML =
      `<span class="badge" style="background:${{stats.bg}};color:${{stats.col}};border:1px solid ${{stats.brd}};font-size:11.5px;padding:3px 9px;">` +
      `${{stats.icon}} ${{stats.verdict}} (${{signPct}}${{stats.effPct.toFixed(1)}}%)</span>`;

    let posHint = "";
    if (stats.vsMedPct <= -5) posHint = `<span style="color:#34D399;font-weight:600;">Ниже средней на ${{Math.abs(stats.vsMedPct).toFixed(1)}}% (выгодно брать)</span>`;
    else if (stats.vsMedPct >= 6) posHint = `<span style="color:#FBBF24;font-weight:600;">Выше средней на +${{stats.vsMedPct.toFixed(1)}}% (пик / к продаже)</span>`;
    else posHint = `Около медианы периода (${{stats.vsMedPct >= 0 ? '+' : ''}}${{stats.vsMedPct.toFixed(1)}}%)`;
    document.getElementById("trendPricePos").innerHTML = posHint;

    document.getElementById("tkRecentLbl").textContent = stats.periodLbl;
    const pSign = stats.periodPct > 0 ? "+" : "";
    const pCol = stats.periodPct >= 2.5 ? "#34D399" : stats.periodPct <= -2.5 ? "#FB7185" : "var(--text)";
    document.getElementById("tvRecentVsPrior").innerHTML =
      `${{fmtCoinsHtml(stats.medRecent)}} <span style="color:${{pCol}};font-size:11px;">(${{pSign}}${{stats.periodPct.toFixed(1)}}%)</span>`;

    const slVal = Math.round(stats.slopePerDay);
    const slCol = slVal > 0 ? "#34D399" : slVal < 0 ? "#FB7185" : "var(--muted)";
    document.getElementById("tvSlopeDay").innerHTML = Math.abs(slVal) >= 5
      ? `<span style="color:${{slCol}};">${{slVal > 0 ? '+' : ''}}${{fmtCoinsHtml(slVal)}}/д</span>`
      : `<span class="meta">~0 / день (флэт)</span>`;

    document.getElementById("tvCorridor").innerHTML =
      `${{fmtCoinsHtml(stats.p10)}} – ${{fmtCoinsHtml(stats.p90)}}`;

    const strip = document.getElementById("trendDayStrip");
    if (stats.days.length >= 2) {{
      strip.style.display = "flex";
      strip.innerHTML = stats.days.slice(-7).map(d => {{
        const dCls = d.dayDelta === null ? "meta" : (d.dayDelta >= 2 ? "tr-up" : d.dayDelta <= -2 ? "tr-down" : "tr-flat");
        const dTxt = d.dayDelta === null ? "база" : `${{d.dayDelta > 0 ? '+' : ''}}${{d.dayDelta.toFixed(0)}}%`;
        return `<div class="day-chip" title="${{d.dateKey}}: медиана ${{fmtCopper(d.medMin)}}, коридор ${{fmtCopper(d.rawLow)}} – ${{fmtCopper(d.rawHigh)}}, ср. ост. ${{d.avail}} шт. (${{d.count}} сн.)">` +
          `<div class="mono" style="color:var(--muted);font-size:10px;">${{d.label}}</div>` +
          `<div class="mono" style="font-weight:700;margin:2px 0;">${{fmtCoinsHtml(d.medMin)}}</div>` +
          `<div class="mono ${{dCls}}" style="font-size:10px;">${{dTxt}}</div>` +
        `</div>`;
      }}).join("");
    }} else {{
      strip.style.display = "none";
    }}
  }} else if (trendBox) {{
    trendBox.style.display = "none";
  }}

  const boxW = Math.round((svg.clientWidth || svg.parentElement?.clientWidth || 920));
  const svgH = 258;
  const cssH = Math.round(svg.clientHeight || 220) || 220;
  const vbW = Math.max(680, Math.round(boxW * (svgH / cssH)));
  svg.setAttribute("viewBox", `0 0 ${{vbW}} ${{svgH}}`);
  const OX = 66, OY = 16, W = vbW - OX - 18, H = 152;
  const fmtAxisCopper = (c, spanRef) => {{
    if (c >= 100000 && spanRef >= 50000) return `${{Math.round(c / 10000)}}g`;
    if (c >= 10000) {{
      const g = Math.floor(c / 10000);
      const s = Math.floor((c % 10000) / 100);
      return s > 0 ? `${{g}}g ${{s}}s` : `${{g}}g`;
    }}
    return fmtCopper(c);
  }};

  const useDailyMode = chartDisplayMode === "daily" && stats && stats.days.length >= 2;
  const plotSeries = useDailyMode
    ? stats.days.map(d => ({{
        ts: d.dateKey,
        label: d.label,
        min: d.medMin,
        p25: d.medP25,
        med: d.medMed,
        avail: d.avail,
        low: d.low,
        high: d.high,
        rawLow: d.rawLow,
        rawHigh: d.rawHigh,
        count: d.count,
        dayDelta: d.dayDelta
      }}))
    : (stats ? bucketizeSnapshots(stats.parsed, 58) : pts.map(p => ({{
        ts: p[0], min: p[1], p25: p[2], med: p[3], avail: p[4], low: p[1], high: p[1], count: 1
      }})));

  // Y-axis scaling with optional outlier spike clipping
  const allBandPrices = plotSeries.flatMap(p => useDailyMode ? [p.low, p.high, p.med] : [p.min, p.p25, p.med]);
  if (item._live && item._live.p1 > 0) allBandPrices.push(item._live.p1);
  const sortedBand = [...allBandPrices].filter(v => v > 0).sort((a, b) => a - b);
  const absMin = sortedBand[0] || 0;
  const absMax = sortedBand[sortedBand.length - 1] || 100;
  const bP04 = arrQuantile(sortedBand, 0.04);
  const bP94 = arrQuantile(sortedBand, 0.94);

  let clippedHigh = false, clippedLow = false;
  let coreMin = absMin, coreMax = absMax;
  if (chartClipOutliers && sortedBand.length >= 10) {{
    if (absMax > bP94 * 1.24) {{ coreMax = Math.round(bP94 * 1.10); clippedHigh = true; }}
    if (absMin < bP04 * 0.76) {{ coreMin = Math.round(bP04 * 0.90); clippedLow = true; }}
  }}
  const padP = Math.max(2, Math.round((coreMax - coreMin) * 0.12));
  const minP = Math.max(0, coreMin - padP);
  const maxP = Math.max(minP + 4, coreMax + padP);
  const spanP = Math.max(1, maxP - minP);
  const maxA = Math.max(1, ...plotSeries.map(p => p.avail || 0));

  const xAt = i => plotSeries.length === 1 ? OX + W / 2 : OX + (i * W) / (plotSeries.length - 1);
  const yAt = v => {{
    const clamped = Math.max(minP, Math.min(maxP, v));
    return OY + H - ((clamped - minP) / spanP) * H;
  }};

  const gridLines = [0, 0.33, 0.66, 1].map(t => {{
    const val = Math.round(minP + t * spanP);
    const y = OY + H - t * H;
    return `<line x1="${{OX}}" y1="${{y.toFixed(1)}}" x2="${{OX + W}}" y2="${{y.toFixed(1)}}" stroke="#1F283D" stroke-dasharray="3,4" />` +
           `<text x="${{OX - 8}}" y="${{(y + 4).toFixed(1)}}" fill="#CBD5E1" font-size="11" font-family="Fira Code, monospace" text-anchor="end">${{fmtAxisCopper(val, spanP)}}</text>`;
  }}).join("");

  // Vertical day separators on multi-day line chart
  let dayDividers = "";
  if (!useDailyMode && stats && stats.spanHours > 30) {{
    let prevD = plotSeries[0]?.ts?.slice(0, 10) || "";
    for (let i = 1; i < plotSeries.length; i++) {{
      const curD = plotSeries[i].ts.slice(0, 10);
      if (curD !== prevD) {{
        prevD = curD;
        const dx = xAt(i);
        dayDividers += `<line x1="${{dx.toFixed(1)}}" y1="${{OY}}" x2="${{dx.toFixed(1)}}" y2="226" stroke="rgba(148,163,184,0.10)" stroke-dasharray="2,3" />`;
      }}
    }}
  }}

  // Clean Supply Sub-Chart (y=184..226)
  const sepLine = `<line x1="${{OX}}" y1="180" x2="${{OX + W}}" y2="180" stroke="#1F283D" />`;
  const stepPx = plotSeries.length > 1 ? W / (plotSeries.length - 1) : 24;
  const barW = Math.max(2.2, Math.min(22, stepPx * 0.68));
  const useBarStroke = plotSeries.length <= 36;
  const availBars = plotSeries.map((p, i) => {{
    const bh = Math.max(3, Math.round(((p.avail || 0) / maxA) * 36));
    const x = xAt(i);
    return `<rect x="${{(x - barW / 2).toFixed(1)}}" y="${{226 - bh}}" width="${{barW.toFixed(1)}}" height="${{bh}}" rx="${{barW > 5 ? 2 : 1}}" fill="rgba(0,180,216,0.28)" ${{useBarStroke ? 'stroke="rgba(0,180,216,0.5)" stroke-width="0.8"' : ''}} />`;
  }}).join("");

  const defs = `<defs>
    <linearGradient id="minGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#00B4D8" stop-opacity="0.26"/>
      <stop offset="100%" stop-color="#00B4D8" stop-opacity="0.0"/>
    </linearGradient>
    <filter id="glow"><feGaussianBlur stdDeviation="2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
  </defs>`;

  let mainBodySvg = "";
  const smaVals = computeCenteredSMA(plotSeries.map(p => p.min), Math.max(1, Math.min(4, Math.floor(plotSeries.length / 8))));

  if (useDailyMode) {{
    // Daily Range + Median Candles
    const colW = Math.max(8, Math.min(28, stepPx * 0.52));
    const candles = plotSeries.map((d, i) => {{
      const x = xAt(i);
      const yLow = yAt(d.low), yHigh = yAt(d.high), yMed = yAt(d.min), yP25 = yAt(d.p25);
      const boxTop = Math.min(yMed, yP25);
      const boxH = Math.max(4, Math.abs(yP25 - yMed));
      const isUp = d.dayDelta === null || d.dayDelta >= 0;
      const cFill = isUp ? "rgba(42,184,111,0.32)" : "rgba(244,63,94,0.28)";
      const cStrk = isUp ? "#34D399" : "#FB7185";
      return `
        <line x1="${{x.toFixed(1)}}" y1="${{yHigh.toFixed(1)}}" x2="${{x.toFixed(1)}}" y2="${{yLow.toFixed(1)}}" stroke="${{cStrk}}" stroke-width="1.6" opacity="0.85" />
        <rect x="${{(x - colW / 2).toFixed(1)}}" y="${{(Math.min(yHigh, boxTop)).toFixed(1)}}" width="${{colW.toFixed(1)}}" height="${{Math.max(boxH, Math.abs(yLow - yHigh)).toFixed(1)}}" rx="3" fill="${{cFill}}" stroke="${{cStrk}}" stroke-width="1.3" />
        <line x1="${{(x - colW / 2).toFixed(1)}}" y1="${{yMed.toFixed(1)}}" x2="${{(x + colW / 2).toFixed(1)}}" y2="${{yMed.toFixed(1)}}" stroke="#FFFFFF" stroke-width="2" />
      `;
    }}).join("");
    const smaPts = smaVals.map((v, i) => [xAt(i), yAt(v)]);
    const smaPath = plotSeries.length > 1 ? `<path d="${{smoothPath(smaPts)}}" fill="none" stroke="#FBBF24" stroke-width="2" stroke-dasharray="5,3" />` : "";
    mainBodySvg = candles + smaPath;
  }} else {{
    const minPts = plotSeries.map((p, i) => [xAt(i), yAt(p.min)]);
    const p25Pts = plotSeries.map((p, i) => [xAt(i), yAt(p.p25)]);
    const medPts = plotSeries.map((p, i) => [xAt(i), yAt(p.med)]);
    const smaPts = smaVals.map((v, i) => [xAt(i), yAt(v)]);
    const linePath = arr => plotSeries.length > 20
      ? "M " + arr.map(pt => `${{pt[0].toFixed(1)}},${{pt[1].toFixed(1)}}`).join(" L ")
      : smoothPath(arr);

    // Intrabucket min..max wick band (when bucketed) + P25..Med spread band
    let bucketBand = "";
    if (plotSeries.some(p => p.high > p.low)) {{
      const hiPts = plotSeries.map((p, i) => `${{xAt(i).toFixed(1)}},${{yAt(p.high).toFixed(1)}}`);
      const loPts = [...plotSeries].reverse().map((p, k) => `${{xAt(plotSeries.length - 1 - k).toFixed(1)}},${{yAt(p.low).toFixed(1)}}`);
      bucketBand = `<polygon points="${{[...hiPts, ...loPts].join(" ")}}" fill="rgba(0,180,216,0.10)" />`;
    }}
    const spreadPoly = [...medPts, ...[...p25Pts].reverse()].map(pt => `${{pt[0].toFixed(1)}},${{pt[1].toFixed(1)}}`).join(" ");
    const spreadBand = `<polygon points="${{spreadPoly}}" fill="rgba(139,92,246,0.08)" />`;
    const areaPath = linePath(minPts) + ` L ${{minPts[minPts.length - 1][0].toFixed(1)}} ${{OY + H}} L ${{minPts[0][0].toFixed(1)}} ${{OY + H}} Z`;

    const medPath = `<path d="${{linePath(medPts)}}" fill="none" stroke="#8B5CF6" stroke-width="1.5" opacity="0.82" stroke-linejoin="round" />`;
    const p25Path = `<path d="${{linePath(p25Pts)}}" fill="none" stroke="#2AB86F" stroke-width="1.5" stroke-dasharray="4,3" opacity="0.85" stroke-linejoin="round" />`;
    const minPath = `<path d="${{linePath(minPts)}}" fill="none" stroke="#00B4D8" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" filter="url(#glow)" />`;
    const smaPath = plotSeries.length >= 4
      ? `<path d="${{smoothPath(smaPts)}}" fill="none" stroke="#FBBF24" stroke-width="1.9" stroke-dasharray="6,3" opacity="0.95" />`
      : "";

    // OLS Regression baseline line
    let regLineSvg = "";
    if (stats && plotSeries.length >= 5) {{
      const ry1 = yAt(stats.regStart), ry2 = yAt(stats.regEnd);
      regLineSvg = `<line x1="${{OX}}" y1="${{ry1.toFixed(1)}}" x2="${{OX + W}}" y2="${{ry2.toFixed(1)}}" stroke="${{stats.col}}" stroke-width="1.2" stroke-dasharray="2,4" opacity="0.65" />`;
    }}

    // Zero caterpillar dots on dense data! Only draw dots when <= 24 points, else only Min/Max/Last pins!
    let sparseMarkers = "";
    if (plotSeries.length <= 24) {{
      sparseMarkers = plotSeries.map((p, i) =>
        `<circle cx="${{xAt(i).toFixed(1)}}" cy="${{yAt(p.min).toFixed(1)}}" r="3.2" fill="#00B4D8" stroke="#080B12" stroke-width="1.3" />`
      ).join("");
    }} else {{
      let minIdx = 0, maxIdx = 0;
      for (let i = 1; i < plotSeries.length; i++) {{
        if (plotSeries[i].min <= plotSeries[minIdx].min) minIdx = i;
        if (plotSeries[i].min >= plotSeries[maxIdx].min) maxIdx = i;
      }}
      const lastIdx = plotSeries.length - 1;
      sparseMarkers =
        `<circle cx="${{xAt(minIdx).toFixed(1)}}" cy="${{yAt(plotSeries[minIdx].min).toFixed(1)}}" r="3.6" fill="#34D399" stroke="#080B12" stroke-width="1.4" />` +
        `<circle cx="${{xAt(maxIdx).toFixed(1)}}" cy="${{yAt(plotSeries[maxIdx].min).toFixed(1)}}" r="3.6" fill="#FBBF24" stroke="#080B12" stroke-width="1.4" />` +
        `<circle cx="${{xAt(lastIdx).toFixed(1)}}" cy="${{yAt(plotSeries[lastIdx].min).toFixed(1)}}" r="3.8" fill="#00B4D8" stroke="#080B12" stroke-width="1.4" />`;
    }}

    mainBodySvg = `<path d="${{areaPath}}" fill="url(#minGrad)" />` + bucketBand + spreadBand + regLineSvg + medPath + p25Path + minPath + smaPath + sparseMarkers;
  }}

  // Clipped spike indicator badge
  let clipNoticeSvg = "";
  if (clippedHigh || clippedLow) {{
    const note = clippedHigh ? `✂ Пик: ${{fmtAxisCopper( stats ? stats.rawMax : absMax, spanP )}}` : `✂ Дно: ${{fmtAxisCopper( stats ? stats.rawMin : absMin, spanP )}}`;
    clipNoticeSvg = `<rect x="${{OX + 6}}" y="${{OY + 2}}" width="${{note.length * 6.8 + 14}}" height="17" rx="4" fill="rgba(15,23,42,0.88)" stroke="rgba(245,158,11,0.4)" />` +
      `<text x="${{OX + 13}}" y="${{OY + 14}}" fill="#FBBF24" font-size="10" font-family="Fira Code, monospace">${{note}}</text>`;
  }}

  // Guaranteed Non-Overlapping X-Axis Labels
  const isMultiDay = !stats || stats.spanHours > 32;
  const formatTickLabel = (p, idx) => {{
    if (useDailyMode) return p.label;
    const ts = p.ts || "";
    const day = ts.slice(8, 10) + "." + ts.slice(5, 7);
    const hm = ts.slice(11, 16);
    if (isMultiDay) return plotSeries.length <= 5 ? `${{day}} ${{hm}}` : day;
    return idx === 0 ? `${{day}} ${{hm}}` : hm;
  }};

  const maxTicks = useDailyMode ? Math.min(10, plotSeries.length) : 8;
  const candIndices = [];
  if (plotSeries.length <= maxTicks) {{
    for (let i = 0; i < plotSeries.length; i++) candIndices.push(i);
  }} else {{
    for (let k = 0; k < maxTicks; k++) {{
      candIndices.push(Math.round((k * (plotSeries.length - 1)) / (maxTicks - 1)));
    }}
  }}

  let labelsSvg = "";
  let lastRightPx = -999;
  const seenLabels = new Set();
  candIndices.forEach((idx, k) => {{
    let txt = formatTickLabel(plotSeries[idx], k);
    if (isMultiDay && !useDailyMode && seenLabels.has(txt) && plotSeries[idx].ts.length >= 16) {{
      txt = `${{txt}} ${{plotSeries[idx].ts.slice(11, 13)}}ч`;
    }}
    const x = xAt(idx);
    const estW = txt.length * 6.8;
    let anchor = "middle";
    let leftPx = x - estW / 2, rightPx = x + estW / 2;
    if (k === 0 && plotSeries.length > 2) {{ anchor = "start"; leftPx = x; rightPx = x + estW; }}
    else if (k === candIndices.length - 1 && plotSeries.length > 2) {{ anchor = "end"; leftPx = x - estW; rightPx = x; }}

    if (leftPx < lastRightPx + 12) return;
    // Also ensure an interior tick won't collide with the rightmost final tick
    if (k < candIndices.length - 1 && plotSeries.length > 2) {{
      const endTxt = formatTickLabel(plotSeries[candIndices[candIndices.length - 1]], candIndices.length - 1);
      const endLeftPx = (OX + W) - endTxt.length * 6.8;
      if (rightPx > endLeftPx - 12) return;
    }}
    lastRightPx = rightPx;
    seenLabels.add(txt);
    labelsSvg += `<line x1="${{x.toFixed(1)}}" y1="227" x2="${{x.toFixed(1)}}" y2="233" stroke="#475569" />` +
      `<text x="${{x.toFixed(1)}}" y="249" fill="#CBD5E1" font-size="11" font-family="Fira Code, monospace" text-anchor="${{anchor}}">${{txt}}</text>`;
  }});

  let liveOverlaySvg = "";
  if (item._live && item._live.p1 > 0) {{
    const ly = yAt(item._live.p1);
    const lx = xAt(plotSeries.length - 1);
    liveOverlaySvg =
      `<line x1="${{OX}}" y1="${{ly.toFixed(1)}}" x2="${{OX + W}}" y2="${{ly.toFixed(1)}}" stroke="#34D399" stroke-width="1.3" stroke-dasharray="4,3" opacity="0.85" />` +
      `<circle cx="${{lx.toFixed(1)}}" cy="${{ly.toFixed(1)}}" r="6.5" fill="rgba(52,211,153,0.22)" />` +
      `<circle cx="${{lx.toFixed(1)}}" cy="${{ly.toFixed(1)}}" r="3.8" fill="#34D399" stroke="#080B12" stroke-width="1.5" />` +
      `<text x="${{OX + W - 4}}" y="${{Math.max(OY + 10, ly - 6).toFixed(1)}}" fill="#34D399" font-size="10" font-weight="700" font-family="Fira Code, monospace" text-anchor="end">LIVE</text>`;
  }}

  const hoverGroup = `
    <g id="hoverGroup" style="display:none; pointer-events:none;">
      <line id="crosshair" x1="0" y1="${{OY}}" x2="0" y2="228" stroke="#00B4D8" stroke-width="1" stroke-dasharray="3,3" />
      <circle id="hDotMed" r="4" fill="#8B5CF6" stroke="#080B12" stroke-width="1.4" />
      <circle id="hDotP25" r="4" fill="#2AB86F" stroke="#080B12" stroke-width="1.4" />
      <circle id="hDotMin" r="4.8" fill="#00B4D8" stroke="#FFFFFF" stroke-width="1.5" />
    </g>
    <rect id="chartHitOverlay" x="${{OX - 6}}" y="0" width="${{W + 12}}" height="255" fill="transparent" style="cursor:crosshair;" />
  `;

  svg.innerHTML = defs + gridLines + dayDividers + sepLine + availBars + mainBodySvg + clipNoticeSvg + liveOverlaySvg + labelsSvg + hoverGroup;

  const hitRect = svg.querySelector("#chartHitOverlay");
  const hGroup = svg.querySelector("#hoverGroup");
  const chLine = svg.querySelector("#crosshair");
  const dMin = svg.querySelector("#hDotMin");
  const dP25 = svg.querySelector("#hDotP25");
  const dMed = svg.querySelector("#hDotMed");

  hitRect?.addEventListener("mousemove", ev => {{
    const bbox = svg.getBoundingClientRect();
    if (!bbox.width) return;
    const svgX = ((ev.clientX - bbox.left) / bbox.width) * vbW;
    const ratio = Math.max(0, Math.min(1, (svgX - OX) / Math.max(1, W)));
    const idx = plotSeries.length === 1 ? 0 : Math.round(ratio * (plotSeries.length - 1));
    const p = plotSeries[idx];
    if (!p) return;
    const cx = xAt(idx);
    if (hGroup) hGroup.style.display = "block";
    if (chLine) {{ chLine.setAttribute("x1", cx); chLine.setAttribute("x2", cx); }}
    if (dMin) {{ dMin.setAttribute("cx", cx); dMin.setAttribute("cy", yAt(p.min)); }}
    if (dP25) {{ dP25.setAttribute("cx", cx); dP25.setAttribute("cy", yAt(p.p25)); }}
    if (dMed) {{ dMed.setAttribute("cx", cx); dMed.setAttribute("cy", yAt(p.med)); }}

    const hdrTxt = useDailyMode
      ? `День ${{p.label}} (${{p.count}} снимков)`
      : (p.count > 1 ? `${{p.tsRange}} (${{p.count}} сн.)` : `${{p.ts}} UTC`);
    const wickLine = (p.high > p.low)
      ? `<div style="color:var(--muted);font-size:11px;">Диапазон: <span class="mono">${{fmtCoinsHtml(p.low)}} – ${{fmtCoinsHtml(p.high)}}</span></div>`
      : "";
    const smaRow = smaVals[idx]
      ? `<div>Тренд (SMA): <b class="mono" style="color:#FBBF24;">${{fmtCoinsHtml(Math.round(smaVals[idx]))}}</b></div>`
      : "";
    tooltip.innerHTML = `
      <div class="mono" style="color:var(--accent); font-weight:600; margin-bottom:4px;">${{hdrTxt}}</div>
      <div>${{useDailyMode ? 'Мед. Мин:' : 'Мин. АХ:'}} <b class="mono">${{fmtCoinsHtml(p.min)}}</b></div>
      ${{smaRow}}
      <div>P25 (1/4): <b class="mono" style="color:#2AB86F;">${{fmtCoinsHtml(p.p25)}}</b></div>
      <div>Медиана: <b class="mono" style="color:#8B5CF6;">${{fmtCoinsHtml(p.med)}}</b></div>
      ${{wickLine}}
      <div style="margin-top:3px; color:var(--muted);">Остаток: <b class="mono" style="color:var(--text);">${{p.avail}} шт.</b></div>
    `;
    tooltip.style.display = "block";
    const pctX = Math.max(0, Math.min(100, (cx / Math.max(1, vbW)) * 100));
    const pxX = (cx / Math.max(1, vbW)) * bbox.width;
    if (pctX > 62) {{
      tooltip.style.left = "auto";
      tooltip.style.right = `${{Math.max(12, Math.round(bbox.width - pxX + 14))}}px`;
    }} else {{
      tooltip.style.right = "auto";
      tooltip.style.left = `${{Math.max(12, Math.round(pxX + 14))}}px`;
    }}
    tooltip.style.top = "56px";
  }});

  hitRect?.addEventListener("mouseleave", () => {{
    if (hGroup) hGroup.style.display = "none";
    tooltip.style.display = "none";
  }});
}}

function signalBadge(sig) {{
  if (!sig || sig === "—") return "—";
  if (sig === "КРАФТИТЬ" || sig === "ВЫГОДНО") return `<span class="badge sig-craft">${{sig}}</span>`;
  if (sig === "СКУПКА") return `<span class="badge sig-snipe">${{sig}}</span>`;
  if (sig === "ОСТОРОЖНО" || sig === "НЕЛИКВИД") return `<span class="badge sig-low">${{sig}}</span>`;
  return `<span class="badge sig-bad">${{sig}}</span>`;
}}

function applyViewVisibility() {{
  const isTrans = currentView === "transmutes";
  const isLive = currentView === "live_scan";
  const isMap = currentView === "heatmap";
  const isSniper = currentView === "sniper_hub";
  const isProfHub = currentView === "prof_hub";
  const isSpecial = isTrans || isLive || isMap || isSniper || isProfHub;
  document.getElementById("hourlyKpiGrid")?.classList.toggle("hidden", isSpecial);
  document.getElementById("sectorMomentumWrap")?.classList.toggle("hidden", currentView !== "overview");
  document.getElementById("signalsSection").classList.toggle("hidden", currentView !== "signals");
  document.getElementById("workspaceSplit").classList.toggle("hidden", isSpecial);
  document.getElementById("transmutesSection").classList.toggle("hidden", !isTrans);
  document.getElementById("liveScanSection")?.classList.toggle("hidden", !isLive);
  document.getElementById("heatmapSection")?.classList.toggle("hidden", !isMap);
  document.getElementById("sniperHubSection")?.classList.toggle("hidden", !isSniper);
  document.getElementById("profHubSection")?.classList.toggle("hidden", !isProfHub);
}}

function showToastMsg(msg, ms = 1800) {{
  const t = document.getElementById("toast");
  if (!t) return;
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(window._gbToastTm);
  window._gbToastTm = setTimeout(() => t.classList.remove("show"), ms);
}}

function renderHourlyProfile(item, allPts) {{
  const box = document.getElementById("inspHourlyBox");
  if (!box) return;
  if (!Array.isArray(allPts) || allPts.length < 12) {{
    box.style.display = "none";
    return;
  }}
  const byHour = Array.from({{ length: 24 }}, () => []);
  for (const p of allPts) {{
    const ms = parseSnapMs(p[0]);
    if (!ms || !(p[1] > 0)) continue;
    const h = new Date(ms).getHours();
    byHour[h].push(p[1]);
  }}
  const medByH = byHour.map(arr => {{
    if (!arr.length) return null;
    const s = arr.slice().sort((a, b) => a - b);
    return s[Math.floor(s.length / 2)];
  }});
  const valid = medByH.map((v, h) => ({{ h, v, n: byHour[h].length }})).filter(x => x.v !== null);
  if (valid.length < 6) {{
    box.style.display = "none";
    return;
  }}
  let minE = valid[0], maxE = valid[0];
  for (const x of valid) {{
    if (x.v < minE.v) minE = x;
    if (x.v > maxE.v) maxE = x;
  }}
  const spreadPct = minE.v > 0 ? ((maxE.v - minE.v) / minE.v) * 100 : 0;
  const nowH = new Date().getHours();
  const nowVal = medByH[nowH];
  const padH = h => String(h).padStart(2, "0") + ":00";

  let nowHint = "";
  if (spreadPct < 3) {{
    nowHint = `<span style="color:var(--muted);">Цена ровная по суткам (разброс всего +${{spreadPct.toFixed(1)}}%) — выставлять можно в любой час.</span>`;
  }} else if (nowVal !== null) {{
    const pos = (nowVal - minE.v) / Math.max(1, maxE.v - minE.v);
    if (pos >= 0.72) {{
      nowHint = `<span style="color:#F59E0B;font-weight:600;">Сейчас (${{padH(nowH)}}) близко к пику — отличное окно для продажи! Ставь на 2ч.</span>`;
    }} else if (pos <= 0.30) {{
      nowHint = `<span style="color:#34D399;font-weight:600;">Сейчас (${{padH(nowH)}}) суточное дно — выгодно закупать, продавать около ${{padH(maxE.h)}}.</span>`;
    }} else {{
      nowHint = `<span style="color:#38BDF8;">Сейчас (${{padH(nowH)}}) середина диапазона · Пик продажи: <b>${{padH(maxE.h)}}</b>.</span>`;
    }}
  }}

  const barsHtml = medByH.map((v, h) => {{
    if (v === null) return `<div class="h-bar" style="height:4px;opacity:0.18;" title="${{padH(h)}}: нет данных"></div>`;
    const pct = maxE.v > minE.v ? Math.round(18 + ((v - minE.v) / (maxE.v - minE.v)) * 82) : 55;
    const cls = ["h-bar"];
    if (h === minE.h) cls.push("is-buy");
    else if (h === maxE.h) cls.push("is-sell");
    if (h === nowH) cls.push("is-now");
    return `<div class="${{cls.join(" ")}}" style="height:${{pct}}%;" title="${{padH(h)}} (местн.) · Медиана: ${{fmtCopper(v)}} · Замеров: ${{byHour[h].length}}"></div>`;
  }}).join("");

  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
      <span style="font-weight:700;color:var(--text);">⏰ Суточный профиль (24ч · местн. время)</span>
      <span class="mono" style="color:${{spreadPct >= 8 ? '#34D399' : 'var(--muted)'}};">Разброс: +${{spreadPct.toFixed(1)}}%</span>
    </div>
    <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-top:5px;">
      <span>🟢 Закуп: <b class="mono" style="color:#34D399;">${{padH(minE.h)}}</b> (${{fmtCoinsHtml(minE.v)}})</span>
      <span>🔥 Продажа: <b class="mono" style="color:#F59E0B;">${{padH(maxE.h)}}</b> (${{fmtCoinsHtml(maxE.v)}})</span>
    </div>
    <div class="hourly-bars">${{barsHtml}}</div>
    <div class="hourly-axis"><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>
    <div style="margin-top:6px;">${{nowHint}}</div>
  `;
  box.style.display = "block";
}}

function renderBatchAndSniperCalc(item) {{
  const box = document.getElementById("inspCalcBox");
  if (!box || !item) return;
  const floor = (item._live && item._live.p1 > 0) ? item._live.p1 : item.current_min;
  if (!(floor > 0)) {{
    box.style.display = "none";
    return;
  }}
  const lim15 = Math.max(1, Math.floor(floor * 0.85));
  const lim20 = Math.max(1, Math.floor(floor * 0.80));
  const isCraft = Boolean(item.is_craftable && item.craft_cost > 0);
  const unitIn = isCraft ? item.craft_cost : lim15;
  const unitNetOut = Math.floor(floor * 0.95);
  const unitProf = unitNetOut - unitIn;
  const qty = Math.max(1, Math.min(9999, Number(calcBatchQty) || 20));
  const totIn = unitIn * qty;
  const totProf = unitProf * qty;
  const modeLbl = isCraft ? "Крафт → АХ (-5%)" : "Снайп (-15%) → АХ (-5%)";

  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
      <span style="font-weight:700;color:var(--text);">🎯 Снайпер-лимит и калькулятор партии</span>
      <button class="btn" id="inspCopySnipeBtn" style="padding:3px 9px;font-size:11px;border-color:rgba(0,180,216,0.45);color:var(--accent);">📋 В Снайпер (-15%)</button>
    </div>
    <div class="calc-row" style="color:var(--muted);">
      <span>Лимит -15%: <b class="mono" style="color:#38BDF8;">${{fmtCoinsHtml(lim15)}}</b></span>
      <span>Агресс. -20%: <b class="mono" style="color:#34D399;">${{fmtCoinsHtml(lim20)}}</b></span>
    </div>
    <div class="calc-row" style="border-top:1px solid var(--border);padding-top:7px;">
      <div style="display:flex;align-items:center;gap:5px;">
        <span style="color:var(--muted);">Партия:</span>
        <input type="number" id="inspBatchInput" class="calc-input" min="1" max="9999" value="${{qty}}" />
        <button class="seg-btn" data-bqty="20">×20</button>
        <button class="seg-btn" data-bqty="100">×100</button>
        <button class="seg-btn" data-bqty="200">×200</button>
      </div>
      <span style="font-size:10.5px;color:var(--muted);">${{modeLbl}}</span>
    </div>
    <div class="calc-row" style="background:rgba(11,15,23,0.65);border:1px solid rgba(51,65,85,0.5);border-radius:6px;padding:6px 8px;">
      <span>Вложения: <b class="mono">${{fmtCoinsHtml(totIn)}}</b></span>
      <span>Чистыми: <b class="mono ${{totProf >= 0 ? 'pos' : 'neg'}}">${{totProf >= 0 ? '+' : ''}}${{fmtCoinsHtml(totProf)}}</b></span>
    </div>
  `;
  box.style.display = "block";

  document.getElementById("inspCopySnipeBtn")?.addEventListener("click", () => {{
    const str = `# GoblinBroker:Forever\n${{item.item_id}}=${{lim15}}`;
    navigator.clipboard?.writeText(str);
    showToastMsg(`Скопировано для ForeverSniper: ${{item.name_ru}} <= ${{fmtCopper(lim15)}}`, 2200);
  }});
  const inp = document.getElementById("inspBatchInput");
  inp?.addEventListener("input", () => {{
    calcBatchQty = Math.max(1, Math.min(9999, Number(inp.value) || 1));
    renderBatchAndSniperCalc(item);
    const reInp = document.getElementById("inspBatchInput");
    if (reInp) {{ reInp.focus(); reInp.setSelectionRange(reInp.value.length, reInp.value.length); }}
  }});
  box.querySelectorAll("[data-bqty]").forEach(b => {{
    b.addEventListener("click", () => {{
      calcBatchQty = Number(b.dataset.bqty) || 20;
      renderBatchAndSniperCalc(item);
    }});
  }});
}}

function matchesSearch(name, itemId, query) {{
  if (!query) return true;
  const idStr = String(itemId);
  if (idStr.includes(query)) return true;
  const hay = (name || "").toLowerCase();
  if (hay.includes(query)) return true;
  const tokens = query.split(/\s+/).filter(Boolean);
  return tokens.length > 1 && tokens.every(t => hay.includes(t) || idStr.includes(t));
}}

function renderExtraCatalogMatches(query, shownIds) {{
  const box = document.getElementById("extraSearchResults");
  if (!box) return;
  if (!query || query.length < 2) {{
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }}
  const hits = [];
  for (const [idStr, arr] of Object.entries(EXTRA_CATALOG)) {{
    if (shownIds.has(Number(idStr))) continue;
    const nm = (arr[0] || "");
    if (matchesSearch(nm, idStr, query)) {{
      hits.push({{ id: idStr, name: nm, qual: arr[2] || "COMMON" }});
      if (hits.length >= 12) break;
    }}
  }}
  if (!hits.length) {{
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }}
  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
      <span style="font-size:12px;font-weight:700;color:var(--text);">📚 Найдено в каталоге WoW: Forever (нет текущих лотов на АХ)</span>
      <span class="meta">Добавь ID в Снайпер, чтобы начать трекать</span>
    </div>
    <div class="extra-cat-grid">
      ${{hits.map(h => `
        <div class="extra-cat-item">
          <span class="q-${{h.qual}}" style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${{h.name}}">${{h.name}} <span class="mono" style="color:var(--muted);font-weight:400;">#${{h.id}}</span></span>
          <button class="btn extra-copy-id" data-cid="${{h.id}}" data-cname="${{h.name.replace(/"/g, '&quot;')}}" style="padding:2px 7px;font-size:11px;flex-shrink:0;">📋 ID</button>
        </div>
      `).join("")}}
    </div>
  `;
  box.classList.remove("hidden");
  box.querySelectorAll(".extra-copy-id").forEach(btn => {{
    btn.addEventListener("click", () => {{
      navigator.clipboard?.writeText(btn.dataset.cid);
      showToastMsg(`Скопирован ID #${{btn.dataset.cid}} (${{btn.dataset.cname}})`);
    }});
  }});
}}

function renderTable() {{
  applyViewVisibility();
  saveFavorites();
  const tbody = document.getElementById("itemsBody");
  const filtered = ITEMS.filter(it =>
    (currentView === "ALL" || currentView === "signals"
      ? (currentView !== "signals" || ["КРАФТИТЬ", "СКУПКА", "ВЫГОДНО"].includes(it.signal))
      : (currentView === "overview" ? (Boolean(currentQuery) || it.group !== "Весь рынок") : it.group === currentView)) &&
    (!onlyFavs || FAVORITES.has(it.item_id)) &&
    (!onlyLive || (it._live && it._live.p1 > 0)) &&
    (!onlyCraftable || it.is_craftable) &&
    (!onlySignals || ["КРАФТИТЬ", "СКУПКА", "ВЫГОДНО"].includes(it.signal)) &&
    (!onlyProfit || (it.craft_profit !== null && it.craft_profit > 0)) &&
    (activeScenario !== "sniper" || (it.liquidity !== "Низкая" && ((it._live && (it._live.vDrain >= 15 || it._live.dips >= 1)) || it.score >= 55))) &&
    (activeScenario !== "craft" || (it.is_craftable && it.craft_profit !== null && it.craft_profit > 0 && it.liquidity !== "Низкая")) &&
    (activeScenario !== "dip7d" || (it.trend_pct !== null && it.trend_pct <= -5 && it.liquidity !== "Низкая")) &&
    (activeScenario !== "pump7d" || (it.trend_pct !== null && it.trend_pct >= 25 && it.avail >= 10)) &&
    matchesSearch(it.name_ru, it.item_id, currentQuery)
  ).sort((a, b) => {{
    if (activeScenario === "sniper") {{
      const sa = (a._live && a._live.sniperScore ? a._live.sniperScore : 0) + (a._live && a._live.vDrain ? Math.min(40, Math.log10(a._live.vDrain + 1) * 15) : 0) + (a.score || 0) * 0.3;
      const sb = (b._live && b._live.sniperScore ? b._live.sniperScore : 0) + (b._live && b._live.vDrain ? Math.min(40, Math.log10(b._live.vDrain + 1) * 15) : 0) + (b.score || 0) * 0.3;
      if (sb !== sa) return sb - sa;
    }}
    const primary = compareValues(a, b);
    if (primary !== 0) return primary;
    return ((b.craft_profit ?? -1e12) - (a.craft_profit ?? -1e12));
  }});
  updateSortHeaders();
  const visible = filtered.slice(0, renderLimit);
  document.getElementById("countInfo").textContent = `Показано ${{visible.length}} из ${{filtered.length}}`;
  const moreBtn = document.getElementById("loadMoreBtn");
  moreBtn.style.display = filtered.length > renderLimit ? "inline-block" : "none";
  tbody.innerHTML = visible.map(it => {{
    const iconTag = it.icon
      ? `<img class="item-icon" src="${{it.icon}}" loading="lazy" alt="" />`
      : `<span class="item-icon" style="display:inline-grid;place-items:center;font-size:10px;color:var(--muted);">•</span>`;
    const qCls = it.quality ? `q-${{it.quality}}` : "";
    const isFav = FAVORITES.has(it.item_id);
    const roiBadge = (it.roi !== null && it.roi !== undefined)
      ? `<span class="roi-chip ${{it.roi >= 0 ? 'roi-pos' : 'roi-neg'}}">${{it.roi_fmt}}</span>`
      : '';
    const profSub = it.is_craftable ? `<div class="item-prof-sub">${{it.profession}}</div>` : '';
    return `
    <tr data-id="${{it.item_id}}" style="cursor:pointer;">
      <td><button class="fav-btn ${{isFav ? 'is-fav' : ''}}" data-fav="${{it.item_id}}" title="В избранное">★</button></td>
      <td><span class="item-cell" data-tip-id="${{it.item_id}}">${{iconTag}}<span style="display:inline-flex;flex-direction:column;min-width:0;"><span class="item-name-txt ${{qCls}}">${{it.name_ru}}</span>${{profSub}}</span><button class="copy-btn" data-copy="${{it.name_ru.replace(/"/g, '&quot;')}}" title="Копировать название"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg></button></span></td>
      <td class="mono num"><b style="color:${{it.score >= 65 ? 'var(--pos)' : it.score >= 45 ? 'var(--accent)' : 'var(--muted)'}}">${{it.score}}</b></td>
      <td>${{signalBadge(it.signal)}}</td>
      <td class="mono num"><b>${{fmtCoinsHtml(it.current_min)}}</b>${{(() => {{ if (!it._live || !(it._live.p1 > 0)) return ''; const dp = it._api_min > 0 ? ((it._live.p1 - it._api_min) / it._api_min) * 100 : 0; const dTxt = Math.abs(dp) >= 1 ? ` <span style="font-size:10px;color:${{dp < 0 ? '#34D399' : '#F59E0B'}};">${{dp > 0 ? '+' : ''}}${{Math.round(dp)}}%</span>` : ''; return `<span style="display:inline-block;margin-left:5px;padding:1px 5px;border-radius:4px;font-size:10px;font-weight:700;background:rgba(16,185,129,.16);color:#34D399;border:1px solid rgba(52,211,153,.35);vertical-align:middle;" title="Живая цена из аддона${{it._live.vDrain ? ' · Выкуп/ч: ' + it._live.vDrain : ''}}${{it._live.dips ? ' · Просадки: ' + it._live.dips : ''}}${{it._live.winRate != null ? ' · WR: ' + it._live.winRate + '%' : ''}}">LIVE</span>${{dTxt}}`; }})()}}</td>
      <td class="mono num" style="color:var(--muted);">${{fmtCoinsHtml(it.p25)}}</td>
      <td class="mono num">${{fmtTrendCell(it.trend_pct, it.trend_dir)}}</td>
      <td class="num ${{it.craft_profit > 0 ? 'pos' : it.craft_profit < 0 ? 'neg' : 'mono'}}">${{fmtCoinsHtml(it.craft_profit)}}${{roiBadge}}</td>
      <td style="font-size:11.5px; color:${{it.liquidity === 'Высокая' ? '#34D399' : it.liquidity === 'Средняя' ? '#94A3B8' : '#FB7185'}};">${{it.liquidity}}</td>
      <td class="col-reagents" style="color:var(--muted); font-size:12px;">${{it.reagents}}</td>
      <td class="mono num" style="color:var(--muted);">${{it.avail}}</td>
    </tr>
  `;}}).join("");
  tbody.querySelectorAll(".fav-btn").forEach(btn => {{
    btn.addEventListener("click", e => {{
      e.stopPropagation();
      const id = Number(btn.dataset.fav);
      if (FAVORITES.has(id)) FAVORITES.delete(id);
      else FAVORITES.add(id);
      renderTable();
    }});
  }});
  const tipEl = document.getElementById("itemTooltip");
  tbody.querySelectorAll(".item-cell[data-tip-id]").forEach(el => {{
    el.addEventListener("mouseenter", e => {{
      const it = ITEMS.find(x => String(x.item_id) === el.dataset.tipId);
      if (!it) return;
      const qCls = it.quality ? `q-${{it.quality}}` : "q-COMMON";
      const img = it.icon ? `<img src="${{it.icon}}" style="width:28px;height:28px;border-radius:4px;border:1px solid #475569;flex-shrink:0;" />` : "";
      let bodyHtml = "";
      let tipSourceBadge = "";
      const cleanWowTag = s => String(s || "").replace(/\|3-\d+\(([^)]+)\)/g, "$1");
      const liveTip = LIVE_TOOLTIPS[String(it.item_id)];
      if (liveTip && typeof liveTip.txt === "string" && liveTip.txt.trim()) {{
        liveTip.txt.split("||").forEach(rawLn => {{
          const m = rawLn.match(/^([wgy]):(.*)$/);
          if (!m) return;
          const cls = m[1] === "g" ? "wt-line-g" : m[1] === "y" ? "wt-line-y" : "wt-line-w";
          const content = m[2];
          if (content.includes("^")) {{
            const [left, right] = content.split("^");
            bodyHtml += `<div class="wt-split"><span>${{escHtml(left)}}</span><span>${{escHtml(right)}}</span></div>`;
          }} else {{
            bodyHtml += `<div class="${{cls}}">${{escHtml(content)}}</div>`;
          }}
        }});
        tipSourceBadge = `<div style="color:#34d399;font-size:10.5px;margin-top:4px;">✓ WoW: Forever (из клиента игры)</div>`;
      }} else if (it.desc && it.desc.startsWith("{{")) {{
        try {{
          const d = JSON.parse(it.desc);
          const hasLegacyTag = /\|3-\d+\(/.test(it.desc);
          if (d.b) bodyHtml += `<div class="wt-line-w">${{escHtml(cleanWowTag(d.b))}}</div>`;
          if (d.sl || d.sc) bodyHtml += `<div class="wt-split"><span>${{escHtml(d.sl || "")}}</span><span>${{escHtml(d.sc || "")}}</span></div>`;
          if (Array.isArray(d.l)) {{
            d.l.forEach(ln => {{
              const cls = ln.c === "g" ? "wt-line-g" : ln.c === "y" ? "wt-line-y" : "wt-line-w";
              bodyHtml += `<div class="${{cls}}">${{escHtml(cleanWowTag(ln.t))}}</div>`;
            }});
          }}
          if (d.sp) bodyHtml += `<div class="wt-line-w">Цена продажи: ${{fmtCoinsHtml(d.sp)}}</div>`;
          if ((d.src && d.src !== "forever_api") || hasLegacyTag) {{
            tipSourceBadge = `<div style="color:#fbbf24;font-size:10.5px;margin-top:4px;">⚠ Classic API — в Forever статы могут отличаться (наведи в игре с ForeverSniper)</div>`;
          }}
        }} catch (_err) {{
          bodyHtml = `<div class="wt-line-w">${{escHtml(cleanWowTag(it.desc))}}</div>`;
        }}
      }} else if (it.desc) {{
        bodyHtml = `<div class="wt-line-w">${{escHtml(cleanWowTag(it.desc))}}</div>`;
      }}
      tipEl.innerHTML = `
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:4px;">
          ${{img}}
          <div style="font-size:13.5px;font-weight:700;" class="${{qCls}}">${{escHtml(it.name_ru)}}</div>
        </div>
        ${{bodyHtml}}
        ${{tipSourceBadge}}
        <div style="border-top:1px solid rgba(148,163,184,0.22);margin-top:7px;padding-top:6px;">
          <div style="color:var(--accent);font-size:11.5px;">Скор: <b>${{it.score}}/100</b> · ${{escHtml(it.reason)}}</div>
          ${{it.reagents !== "—" ? `<div style="color:var(--muted);font-size:11px;margin-top:2px;">Реагенты: ${{escHtml(it.reagents)}}</div>` : ""}}
        </div>
      `;
      tipEl.style.display = "block";
    }});
    el.addEventListener("mousemove", e => {{
      const tw = tipEl.offsetWidth || 320;
      const th = tipEl.offsetHeight || 180;
      tipEl.style.left = Math.min(window.innerWidth - tw - 12, e.clientX + 16) + "px";
      tipEl.style.top = Math.min(window.innerHeight - th - 12, e.clientY + 14) + "px";
    }});
    el.addEventListener("mouseleave", () => {{ tipEl.style.display = "none"; }});
  }});
  tbody.querySelectorAll(".copy-btn").forEach(btn => {{
    btn.addEventListener("click", e => {{
      e.stopPropagation();
      navigator.clipboard?.writeText(btn.dataset.copy);
      const t = document.getElementById("toast");
      t.textContent = `Скопировано: ${{btn.dataset.copy}}`;
      t.classList.add("show");
      setTimeout(() => t.classList.remove("show"), 1600);
    }});
  }});
  tbody.querySelectorAll("tr[data-id]").forEach(tr => {{
    tr.addEventListener("click", () => {{
      tbody.querySelectorAll("tr.selected-row").forEach(x => x.classList.remove("selected-row"));
      tr.classList.add("selected-row");
      const found = ITEMS.find(x => String(x.item_id) === tr.dataset.id);
      if (found) drawDynamicsChart(found);
    }});
  }});
  if (visible.length) {{
    const firstRow = tbody.querySelector("tr[data-id]");
    if (firstRow) firstRow.classList.add("selected-row");
    drawDynamicsChart(visible[0]);
  }}
  renderExtraCatalogMatches(currentQuery, new Set(filtered.map(x => Number(x.item_id))));
}}

const ITEMS_BY_ID = new Map(ITEMS.map(it => [Number(it.item_id), it]));
for (const it of ITEMS) {{
  it._orig_min = it.current_min;
  it._orig_craft_cost = it.craft_cost;
  it._orig_craft_profit = it.craft_profit;
  it._orig_roi = it.roi;
  it._orig_roi_fmt = it.roi_fmt;
}}

let LIVE_ROWS = [];
let LIVE_TOOLTIPS = {{}};
let livePayloadMeta = null;
let liveFilterMode = "all";
let liveSortKey = "turnoverCopper";
let liveSortDir = -1;
let selectedLiveId = null;

function fmtAgeShort(ageSec) {{
  if (ageSec === null || ageSec === undefined || ageSec < 0) return {{ txt: "—", cls: "age-stale" }};
  if (ageSec < 120) return {{ txt: `${{Math.floor(ageSec)}}с LIVE`, cls: "age-live" }};
  if (ageSec < 900) return {{ txt: `${{Math.floor(ageSec / 60)}}м`, cls: "age-fresh" }};
  if (ageSec < 3600) return {{ txt: `${{Math.floor(ageSec / 60)}}м`, cls: "age-warm" }};
  const h = Math.floor(ageSec / 3600);
  if (h < 48) return {{ txt: `${{h}}ч`, cls: "age-stale" }};
  return {{ txt: `${{Math.floor(h / 24)}}д`, cls: "age-stale" }};
}}

function fmtHoursTTC(hrs) {{
  if (hrs === null || hrs === undefined || !Number.isFinite(hrs)) return "—";
  if (hrs < 0.05) return "< 3м";
  if (hrs < 1) return `~${{Math.max(1, Math.round(hrs * 60))}}м`;
  if (hrs < 24) return `~${{hrs.toFixed(1)}}ч`;
  return `>24ч`;
}}

function clsBadgeHtml(clsVal) {{
  if (clsVal === null || clsVal === undefined) return `<span class="meta">—</span>`;
  let bg = "rgba(148,163,184,0.14)", col = "#94A3B8", brd = "rgba(148,163,184,0.28)";
  if (clsVal >= 80) {{ bg = "rgba(42,184,111,0.16)"; col = "#34D399"; brd = "rgba(52,211,153,0.4)"; }}
  else if (clsVal >= 55) {{ bg = "rgba(0,180,216,0.14)"; col = "#38BDF8"; brd = "rgba(56,189,248,0.36)"; }}
  else if (clsVal >= 35) {{ bg = "rgba(245,158,11,0.14)"; col = "#FBBF24"; brd = "rgba(245,158,11,0.36)"; }}
  else {{ bg = "rgba(244,63,94,0.14)"; col = "#FB7185"; brd = "rgba(244,63,94,0.34)"; }}
  return `<span class="cls-pill" style="background:${{bg}};color:${{col}};border:1px solid ${{brd}};">${{clsVal}}</span>`;
}}

function buildGoblinVerdict(row) {{
  const notes = [];
  if (row.p1 > 0 && row.p2 > row.p1 && row.spreadPct >= 3) {{
    const flipNet = Math.floor(row.p2 * 0.95) - row.p1;
    if (flipNet > 0) {{
      notes.push(`<b style="color:#38BDF8;">🪤 Возможная приманка / Флип:</b> 1-й лот (${{row.q1 != null ? row.q1 + " шт." : "мин."}}) стоит на <b>${{row.spreadPct.toFixed(1)}}%</b> дешевле опорного пола p2. Чистая маржа выкупа под перевыставление по p2: <b class="pos">+${{fmtCoinsHtml(flipNet)}}/шт.</b>`);
    }} else {{
      notes.push(`<b style="color:#FBBF24;">Узкий спред p1→p2 (${{row.spreadPct.toFixed(1)}}%):</b> комиссия АХ 5% съест прямой флип, но лот выгоден как дешёвый реагент в крафт.`);
    }}
  }}
  if (row.apiDeltaPct !== null && Math.abs(row.apiDeltaPct) >= 8) {{
    if (row.apiDeltaPct < 0) {{
      notes.push(`<b style="color:#34D399;">📉 Просадка к часовому API (${{row.apiDeltaPct.toFixed(1)}}%):</b> внутриигровая цена заметно ниже часового снимка — отличное окно для закупа сырья.`);
    }} else {{
      notes.push(`<b style="color:#F59E0B;">📈 Выше часового API (+${{row.apiDeltaPct.toFixed(1)}}%):</b> дешёвые лоты уже выкупили в игре; ориентируйтесь на живой p1, а не старый часовой синк.`);
    }}
  }}
  if (row.vDrain >= 50) {{
    notes.push(`<b style="color:#34D399;">🔥 Высокая скорость выкупа (${{row.vDrain}} шт./ч):</b> живой спрос подтверждён, стена +5% (${{row.wallQty ?? 0}} шт.) уходит за <b>${{fmtHoursTTC(row.ttcHours)}}</b>. Безопасно продавать средними пачками без агрессивного демпинга.`);
  }} else if (row.vDrain > 0 && row.vDrain < 3 && (row.wallQty || 0) >= 50) {{
    notes.push(`<b style="color:#FB7185;">⚠ Медленный стакан:</b> выкуп всего ${{row.vDrain}} шт./ч при стене ${{row.wallQty}} шт. (${{fmtHoursTTC(row.ttcHours)}}). Не закупайте крупный объём и не делайте ресет.`);
  }} else if (row.p1 > 0 && row.vDrain === 0) {{
    notes.push(`<span style="color:var(--muted);">Позиционный рынок: за текущую сессию сканирования поглощения стены не зафиксировано (vDrain = 0). Торгуйте малыми партиями.</span>`);
  }}
  if (row.liveCraftProfit !== null && row.is_craftable) {{
    if (row.liveCraftProfit > 2000) {{
      notes.push(`<b style="color:#34D399;">⚒ LIVE-крафт в плюсе:</b> +${{fmtCoinsHtml(row.liveCraftProfit)}} (${{row.liveCraftRoi >= 0 ? "+" : ""}}${{Math.round(row.liveCraftRoi)}}% ROI, живых реагентов: ${{row.liveReagCount}}/${{row.totalReagCount}}).`);
    }} else if (row.liveCraftProfit <= 0) {{
      notes.push(`<b style="color:#FB7185;">⚒ Крафт убыточен по живым ценам:</b> ${{fmtCoinsHtml(row.liveCraftProfit)}} после 5% комиссии АХ.`);
    }}
  }}
  if (!notes.length) {{
    if (!row.p1 && row.avgFloor > 0) {{
      return `В пакете сохранена снайпер-история среднего пола (<b>${{fmtCoinsHtml(row.avgFloor)}}</b>). Прогоните предмет в Market Scanner в игре для полной раскладки стен +5%/+10%/+15%.`;
    }}
    return `Стабильный стакан без резких перекосов (CLS ${{row.cls ?? "—"}}/100, сканов: ${{row.scans}}). Используйте опорный пол p2 для выставления лотов.`;
  }}
  return notes.join("<br/>");
}}

function drawLiveInspector(row) {{
  if (!row) return;
  selectedLiveId = row.item_id;
  const qCls = row.quality ? `q-${{row.quality}}` : "q-COMMON";
  const iconHtml = row.icon
    ? `<img src="${{row.icon}}" style="width:26px;height:26px;border-radius:5px;border:1px solid #475569;vertical-align:middle;" />`
    : "";
  document.getElementById("liveInspTitle").innerHTML = `<span style="display:inline-flex;align-items:center;gap:8px;">${{iconHtml}}<span class="${{qCls}}">${{row.name_ru}}</span> <span class="mono meta">#${{row.item_id}}</span></span>`;

  const ageObj = fmtAgeShort(row.ageSec);
  const confTxt = row.confidence !== null ? `Надёжность: <b class="mono" style="color:${{row.confidence >= 75 ? '#34D399' : '#FBBF24'}};">${{row.confidence}}%</b>` : `Сканов: <b class="mono">${{row.scans}}</b>`;
  document.getElementById("liveInspConfidenceBadge").innerHTML = confTxt;
  const histPtsForLive = HISTORY[String(row.item_id)] || [];
  const liveTrendStats = histPtsForLive.length >= 2 ? computeDynamicsStats(histPtsForLive, row.p1) : null;
  const liveTrendBadge = liveTrendStats
    ? ` · Тренд дней: <span style="color:${{liveTrendStats.col}};font-weight:700;">${{liveTrendStats.icon}} ${{liveTrendStats.verdict}} (${{liveTrendStats.effPct > 0 ? '+' : ''}}${{liveTrendStats.effPct.toFixed(1)}}%)</span>`
    : "";
  document.getElementById("liveInspMeta").innerHTML =
    `Группа: <b>${{row.group}}</b> · Скан: <span class="mono ${{ageObj.cls}}">${{ageObj.txt}}</span> · Замеров: <b class="mono">${{row.scans}}</b>${{liveTrendBadge}}`;

  const histBtn = document.getElementById("liveOpenHistoryBtn");
  if (histBtn) {{
    const hasHist = Boolean(ITEMS_BY_ID.get(row.item_id));
    histBtn.style.display = hasHist ? "inline-block" : "none";
    histBtn.onclick = () => {{
      const target = ITEMS_BY_ID.get(row.item_id);
      if (!target) return;
      setActiveView("ALL", "Весь рынок");
      drawDynamicsChart(target);
      document.getElementById("inspectorSection")?.scrollIntoView({{ behavior: "smooth", block: "nearest" }});
    }};
  }}

  const q1Txt = row.q1 !== null ? ` <span class="meta">×${{row.q1}} шт.</span>` : "";
  document.getElementById("liP1").innerHTML = row.p1 > 0 ? `${{fmtCoinsHtml(row.p1)}}${{q1Txt}}` : "—";
  const spTxt = row.spreadPct > 0 ? ` <span style="font-size:11.5px;color:${{row.spreadPct >= 3 ? '#38BDF8' : 'var(--muted)'}};">(+${{row.spreadPct.toFixed(1)}}%)</span>` : "";
  document.getElementById("liP2").innerHTML = row.p2 > 0 ? `${{fmtCoinsHtml(row.p2)}}${{spTxt}}` : (row.avgFloor > 0 ? `${{fmtCoinsHtml(row.avgFloor)}} <span class="meta">(ср. пол)</span>` : "—");
  document.getElementById("liDrain").innerHTML = row.vDrain > 0
    ? `${{row.vDrain}} шт./ч <span class="meta">(${{fmtCoinsHtml(row.turnoverCopper)}}/ч)</span>`
    : `<span class="meta">0 шт./ч</span>`;
  document.getElementById("liTTC").innerHTML = row.wallQty !== null
    ? `${{fmtHoursTTC(row.ttcHours)}} <span class="meta">(${{row.wallQty}} / ${{row.totalDepth ?? row.wallQty}} шт. · CLS ${{row.cls ?? '—'}})</span>`
    : "—";
  document.getElementById("liReset").innerHTML = row.resetCost15 > 0
    ? `${{fmtCoinsHtml(row.resetCost15)}} <span class="meta">(${{row.wall15Qty ?? '—'}} шт.)</span>`
    : `<span class="meta">Нет глубоких стен</span>`;

  const snParts = [];
  if (row.sniperScore !== null) snParts.push(`Score ${{row.sniperScore}}`);
  if (row.dipsTotal > 0) snParts.push(`Просадок: ${{row.dipsTotal}}`);
  if (row.dipDepthAvg) snParts.push(`-${{row.dipDepthAvg}}%`);
  if (row.dipDurAvg) snParts.push(`${{row.dipDurAvg}}с`);
  if (row.winRate !== null) snParts.push(`WR ${{row.winRate}}% (${{row.attempts}})`);
  if (row.reboundRatio) snParts.push(`Отскок ${{row.reboundRatio}}x`);
  document.getElementById("liSniper").innerHTML = snParts.length
    ? `<span style="font-size:12px;color:#FBBF24;">${{snParts.join(" · ")}}</span>`
    : `<span class="meta">Просадок не было</span>`;

  const cmBox = document.getElementById("liveInspCraftMail");
  const cmLines = [];
  if (row.is_craftable && row.liveCraftCost !== null) {{
    const pCol = row.liveCraftProfit > 0 ? "pos" : "neg";
    cmLines.push(
      `<div><b>⚒ LIVE Крафт (${{row.profession}}):</b> Себест. <b class="mono">${{fmtCoinsHtml(row.liveCraftCost)}}</b> ` +
      `(LIVE реаг.: <b>${{row.liveReagCount}}/${{row.totalReagCount}}</b>) → Чистый профит: <span class="${{pCol}}">${{fmtCoinsHtml(row.liveCraftProfit)}}</span> ` +
      `<span class="mono">(${{row.liveCraftRoi !== null ? (row.liveCraftRoi >= 0 ? '+' : '') + Math.round(row.liveCraftRoi) + '%' : '—'}})</span></div>` +
      `<div class="meta" style="margin-top:2px;">${{row.reagBreakdownHtml || row.reagents}}</div>`
    );
  }}
  if (row.sale && row.sale.avgSellNet > 0) {{
    cmLines.push(
      `<div style="color:#C4B5FD;"><b>✉ Подтверждённые продажи с почты:</b> чистыми <b class="mono">${{fmtCoinsHtml(row.sale.avgSellNet)}}</b>/шт. · продано <b>${{row.sale.qty}} шт.</b> (${{row.sale.deals}} сд.)</div>`
    );
  }}
  if (cmLines.length) {{
    cmBox.innerHTML = cmLines.join("<div style='border-top:1px solid var(--border);margin:6px 0;'></div>");
    cmBox.style.display = "block";
  }} else {{
    cmBox.style.display = "none";
  }}

  document.getElementById("liveInspVerdict").innerHTML = buildGoblinVerdict(row);

  // Render Order-Book Depth Echelon SVG
  const svg = document.getElementById("liveDepthSvg");
  const sumEl = document.getElementById("liveDepthSummary");
  const tiers = [];
  if (row.q1 !== null && row.p1 > 0) tiers.push({{ lbl: "1-й лот (p1)", qty: row.q1, col: "#34D399" }});
  if (row.wallQty !== null) tiers.push({{ lbl: "Стена +5%", qty: row.wallQty, col: "#00B4D8" }});
  if (row.wall10Qty !== null && row.wall10Qty > 0) tiers.push({{ lbl: "Стена +10%", qty: row.wall10Qty, col: "#38BDF8" }});
  if (row.wall15Qty !== null && row.wall15Qty > 0) tiers.push({{ lbl: "Стена +15%", qty: row.wall15Qty, col: "#8B5CF6" }});
  if (row.totalDepth !== null) tiers.push({{ lbl: "Весь стакан", qty: row.totalDepth, col: "#64748B" }});

  sumEl.textContent = row.totalDepth !== null ? `Глубина: ${{row.totalDepth}} шт.` : (row.avgFloor ? `Ср. пол: ${{fmtCopper(row.avgFloor)}}` : "—");

  if (!tiers.length) {{
    svg.innerHTML = `<text x="16" y="88" fill="#94A3B8" font-size="12.5">В пакете только снайпер-история (средний пол: ${{fmtCopper(row.avgFloor)}})</text>`;
    return;
  }}

  const maxQ = Math.max(1, ...tiers.map(t => t.qty));
  const barAreaW = 250;
  const rowGap = Math.min(26, Math.floor(130 / tiers.length));
  const barsSvg = tiers.map((t, idx) => {{
    const y = 10 + idx * rowGap;
    const w = Math.max(5, Math.round((t.qty / maxQ) * barAreaW));
    const share = row.totalDepth > 0 ? `${{Math.min(100, Math.round((t.qty / row.totalDepth) * 100))}}%` : "";
    return `
      <text x="4" y="${{y + 13}}" fill="#CBD5E1" font-size="11.5" font-family="Fira Sans, sans-serif">${{t.lbl}}</text>
      <rect x="102" y="${{y + 2}}" width="${{barAreaW}}" height="14" rx="4" fill="#0B0F17" stroke="#1E293B" />
      <rect x="102" y="${{y + 2}}" width="${{w}}" height="14" rx="4" fill="${{t.col}}" opacity="0.86" />
      <text x="${{360}}" y="${{y + 13}}" fill="#F1F5F9" font-size="11.5" font-weight="600" font-family="Fira Code, monospace">${{t.qty}} шт. <tspan fill="#64748B" font-weight="400">${{share}}</tspan></text>
    `;
  }}).join("");

  const anchors = [];
  if (row.p1 > 0) anchors.push(`p1: ${{fmtCopper(row.p1)}}`);
  if (row.p2 > 0 && row.p2 !== row.p1) anchors.push(`p2: ${{fmtCopper(row.p2)}}`);
  if (row.avgFloor > 0) anchors.push(`Ср.пол: ${{fmtCopper(row.avgFloor)}}`);
  if (row.apiMin > 0) anchors.push(`API: ${{fmtCopper(row.apiMin)}}`);
  const footerY = 168;
  const anchorLine = `<line x1="4" y1="148" x2="454" y2="148" stroke="#1E293B" />` +
    `<text x="4" y="${{footerY}}" fill="#94A3B8" font-size="11" font-family="Fira Code, monospace">${{anchors.join("  ·  ")}}</text>`;
  svg.innerHTML = barsSvg + anchorLine;
}}

function updateLiveSortHeaders() {{
  document.querySelectorAll("th.live-sortable").forEach(th => {{
    const base = th.dataset.label || th.textContent.replace(/ [▲▼]$/, "");
    th.dataset.label = base;
    if (th.dataset.lsort === liveSortKey) {{
      th.classList.add("active-sort");
      th.textContent = base + (liveSortDir === 1 ? " ▲" : " ▼");
    }} else {{
      th.classList.remove("active-sort");
      th.textContent = base;
    }}
  }});
}}

function escHtml(s) {{
  return String(s ?? "").replace(/[&<>"']/g, c => ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }}[c]));
}}

function renderLiveScanView() {{
  const tbody = document.getElementById("liveScanBody");
  if (!tbody) return;

  // Update KPI cards & Bento summaries
  const withBook = LIVE_ROWS.filter(r => r.p1 > 0);
  const fresh15 = LIVE_ROWS.filter(r => r.ageSec !== null && r.ageSec < 900);
  const totalTurnover = withBook.reduce((acc, r) => acc + (r.turnoverCopper || 0), 0);
  const topDrainRow = [...withBook].sort((a, b) => (b.turnoverCopper - a.turnoverCopper) || (b.vDrain - a.vDrain))[0];
  const spreadRows = withBook.filter(r => (r.spreadPct >= 2.5) || (r.apiDeltaPct !== null && r.apiDeltaPct <= -8));
  const dipRows = LIVE_ROWS.filter(r => r.dipsTotal > 0 || (r.attempts > 0));
  const totalDipsSum = LIVE_ROWS.reduce((acc, r) => acc + (r.dipsTotal || 0), 0);
  const wrRows = LIVE_ROWS.filter(r => r.winRate !== null && r.attempts > 0);
  const avgWr = wrRows.length ? Math.round(wrRows.reduce((a, r) => a + r.winRate, 0) / wrRows.length) : null;
  const profLiveCrafts = LIVE_ROWS.filter(r => r.is_craftable && r.liveCraftProfit !== null && r.liveCraftProfit > 0)
    .sort((a, b) => b.liveCraftProfit - a.liveCraftProfit);
  const salesEntries = livePayloadMeta && livePayloadMeta.salesByName ? Object.entries(livePayloadMeta.salesByName).filter(([, s]) => s && s.qty > 0) : [];

  document.getElementById("lkTotal").textContent = String(LIVE_ROWS.length);
  const comm = livePayloadMeta && livePayloadMeta.community;
  const commSuffix = (comm && comm.active_scanners_today > 0)
    ? ` · ${{comm.active_scanners_today}} сканер(ов) сегодня (${{comm.reports_today}} отч.)`
    : "";
  document.getElementById("lkTotalSub").textContent = `${{withBook.length}} со стаканом${{commSuffix || (' · ' + (LIVE_ROWS.length - withBook.length) + ' снайпер-лог')}}`;
  document.getElementById("lkFresh").textContent = `${{fresh15.length}} / ${{LIVE_ROWS.length}}`;
  if (LIVE_ROWS.length > 0) {{
    const minAge = Math.min(...LIVE_ROWS.filter(r => r.ageSec !== null).map(r => r.ageSec));
    document.getElementById("lkFreshSub").textContent = Number.isFinite(minAge) ? `Новейший скан: ${{fmtAgeShort(minAge).txt}}` : "Свежесть < 15 мин";
  }}
  document.getElementById("lkTurnover").innerHTML = totalTurnover > 0 ? fmtCoinsHtml(totalTurnover) : "0";
  document.getElementById("lkTurnoverSub").textContent = topDrainRow ? `Лидер: ${{topDrainRow.name_ru}} (${{topDrainRow.vDrain}}/ч)` : "Ожидание замеров vDrain";
  document.getElementById("lkSpreads").textContent = String(spreadRows.length);
  document.getElementById("lkSpreadsSub").textContent = `Спред p1→p2 ≥ 2.5% или дисконт ≥ 8% к API`;
  document.getElementById("lkDips").textContent = String(totalDipsSum);
  document.getElementById("lkDipsSub").textContent = avgWr !== null ? `${{dipRows.length}} поз. · Средний Win Rate: ${{avgWr}}%` : `${{dipRows.length}} активных снайпер-целей`;

  if (profLiveCrafts.length > 0) {{
    document.getElementById("lkSalesCraft").innerHTML = `+${{fmtCoinsHtml(profLiveCrafts[0].liveCraftProfit)}}`;
    document.getElementById("lkSalesCraftSub").textContent = `${{profLiveCrafts.length}} LIVE-крафтов в плюсе (${{profLiveCrafts[0].name_ru}})`;
  }} else {{
    document.getElementById("lkSalesCraft").textContent = "0";
    document.getElementById("lkSalesCraftSub").textContent = "Нет прибыльных LIVE-крафтов";
  }}

  // Populate 3 Bento Panels
  const drainBox = document.getElementById("liveTopDrainBox");
  const top6Drain = [...withBook].filter(r => r.vDrain > 0).sort((a, b) => b.turnoverCopper - a.turnoverCopper).slice(0, 5);
  drainBox.innerHTML = top6Drain.length ? top6Drain.map(r => `
    <div class="live-mini-item" data-live-pick="${{r.item_id}}">
      <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><b class="${{r.quality ? 'q-' + r.quality : ''}}">${{escHtml(r.name_ru)}}</b> <span class="meta">· ${{r.vDrain}}/ч</span></span>
      <span class="mono pos">${{fmtCoinsHtml(r.turnoverCopper)}}/ч</span>
    </div>
  `).join("") : `<div class="meta">Нет позиций с ненулевым выкупом vDrain</div>`;

  const anomBox = document.getElementById("liveTopAnomaliesBox");
  const topAnom = [...withBook]
    .filter(r => r.spreadPct >= 2 || (r.apiDeltaPct !== null && Math.abs(r.apiDeltaPct) >= 5))
    .sort((a, b) => (Math.max(b.spreadPct * 2, Math.abs(b.apiDeltaPct || 0)) - Math.max(a.spreadPct * 2, Math.abs(a.apiDeltaPct || 0))))
    .slice(0, 5);
  anomBox.innerHTML = topAnom.length ? topAnom.map(r => {{
    const badgeTxt = r.spreadPct >= 2.5
      ? `<span class="mono" style="color:#38BDF8;">Спред +${{r.spreadPct.toFixed(1)}}%${{r.q1 !== null ? ' (×' + r.q1 + ')' : ''}}</span>`
      : `<span class="mono" style="color:${{(r.apiDeltaPct || 0) < 0 ? '#34D399' : '#F59E0B'}};">${{(r.apiDeltaPct || 0) > 0 ? '+' : ''}}${{Math.round(r.apiDeltaPct || 0)}}% к API</span>`;
    return `
      <div class="live-mini-item" data-live-pick="${{r.item_id}}">
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><b class="${{r.quality ? 'q-' + r.quality : ''}}">${{escHtml(r.name_ru)}}</b> <span class="meta">${{fmtCoinsHtml(r.p1)}}</span></span>
        ${{badgeTxt}}
      </div>
    `;
  }}).join("") : `<div class="meta">Все живые цены совпадают с опорным полом и часовым API</div>`;

  const snMailBox = document.getElementById("liveTopSniperMailBox");
  // Build day-to-day Community Win Rate trend (preferring Worker dailyWrHistory, falling back to UTC date grouping of LIVE_ROWS)
  let wrDays = [];
  if (livePayloadMeta && Array.isArray(livePayloadMeta.dailyWrHistory) && livePayloadMeta.dailyWrHistory.length > 0) {{
    wrDays = livePayloadMeta.dailyWrHistory
      .filter(d => d && /^\d{4}-\d{2}-\d{2}$/.test(String(d.date || "")))
      .slice(-7)
      .map(d => ({{
        label: escHtml(String(d.date).slice(5).split("-").reverse().join(".")),
        avgWr: Math.max(0, Math.min(100, Math.round(Number(d.avgWr || 0)))),
        dips: Math.max(0, Number(d.dips || 0)),
        reports: Math.max(1, Number(d.reports || 1))
      }}));
  }} else {{
    const byDay = new Map();
    for (const r of LIVE_ROWS) {{
      if (r.winRate === null || !(r.attempts > 0)) continue;
      const tsSec = r.updatedAt || (livePayloadMeta && livePayloadMeta.updated_ts) || Math.floor(Date.now() / 1000);
      const iso = new Date(tsSec * 1000).toISOString().slice(0, 10);
      if (!byDay.has(iso)) byDay.set(iso, {{ wrSum: 0, cnt: 0, dips: 0 }});
      const b = byDay.get(iso);
      b.wrSum += Number(r.winRate);
      b.cnt += 1;
      b.dips += Number(r.dipsTotal || 0);
    }}
    wrDays = Array.from(byDay.entries()).sort((a, b) => a[0].localeCompare(b[0])).slice(-7).map(([iso, b]) => ({{
      label: iso.slice(5).split("-").reverse().join("."),
      avgWr: Math.round(b.wrSum / Math.max(1, b.cnt)),
      dips: b.dips,
      reports: b.cnt
    }}));
  }}

  let wrTrendHtml = "";
  if (wrDays.length > 0) {{
    const lastD = wrDays[wrDays.length - 1];
    const prevD = wrDays.length >= 2 ? wrDays[wrDays.length - 2] : null;
    const dDelta = prevD ? (lastD.avgWr - prevD.avgWr) : null;
    const dBadge = dDelta === null
      ? `<span class="meta" style="font-size:10.5px;">накопление день-к-дню</span>`
      : `<span class="mono" style="font-size:11px;color:${{dDelta >= 0 ? '#34D399' : '#FB7185'}};">${{dDelta >= 0 ? '▲ +' : '▼ '}}${{dDelta}}% к вчера</span>`;
    const barsHtml = wrDays.map(d => {{
      const h = Math.max(14, Math.min(100, d.avgWr));
      const col = d.avgWr >= 65 ? '#34D399' : (d.avgWr >= 45 ? '#FBBF24' : '#FB7185');
      return `<div style="flex:1;display:flex;flex-direction:column;align-items:center;gap:3px;min-width:0;" title="${{d.label}}: общий WR ${{d.avgWr}}% · просадок: ${{d.dips}}">` +
        `<span class="mono" style="font-size:10px;color:${{col}};font-weight:700;">${{d.avgWr}}%</span>` +
        `<div style="width:100%;max-width:34px;height:44px;background:rgba(255,255,255,0.05);border-radius:4px;display:flex;align-items:flex-end;overflow:hidden;">` +
          `<div style="width:100%;height:${{h}}%;background:${{col}};opacity:0.85;border-radius:3px 3px 0 0;"></div>` +
        `</div>` +
        `<span class="mono" style="font-size:9.5px;color:var(--muted);">${{d.label}}</span>` +
      `</div>`;
    }}).join("");
    wrTrendHtml = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
        <span style="font-size:12px;">Общий WR: <b class="mono" style="color:#FBBF24;">${{lastD.avgWr}}%</b></span>
        ${{dBadge}}
      </div>
      <div style="display:flex;align-items:flex-end;gap:6px;padding:6px 4px 4px;border-radius:8px;background:rgba(7,10,17,0.65);border:1px solid var(--border);margin-bottom:6px;">
        ${{barsHtml}}
      </div>
    `;
  }}

  const topSn = [...LIVE_ROWS].filter(r => r.dipsTotal > 0).sort((a, b) => b.dipsTotal - a.dipsTotal).slice(0, 2);
  const snHtml = topSn.map(r => `
    <div class="live-mini-item" data-live-pick="${{r.item_id}}">
      <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><b>${{escHtml(r.name_ru)}}</b> <span class="meta">· просадок: ${{r.dipsTotal}}</span></span>
      <span class="mono" style="color:#38BDF8;">${{r.sniperScore ? 'Score ' + r.sniperScore : 'LIVE'}}</span>
    </div>
  `).join("");
  snMailBox.innerHTML = (wrTrendHtml + snHtml) || `<div class="meta">Ожидание общих данных сообщества по просадкам</div>`;

  document.querySelectorAll("[data-live-pick]").forEach(el => {{
    el.addEventListener("click", () => {{
      const found = LIVE_ROWS.find(x => String(x.item_id) === el.dataset.livePick);
      if (found) {{
        drawLiveInspector(found);
        tbody.querySelectorAll("tr.selected-row").forEach(x => x.classList.remove("selected-row"));
        tbody.querySelector(`tr[data-lid="${{found.item_id}}"]`)?.classList.add("selected-row");
      }}
    }});
  }});

  // Filter & sort table
  const filtered = LIVE_ROWS.filter(r => {{
    if (liveFilterMode === "fresh" && !(r.ageSec !== null && r.ageSec < 900)) return false;
    if (liveFilterMode === "drain" && !(r.vDrain >= 20)) return false;
    if (liveFilterMode === "spread" && !(r.spreadPct >= 2.0 || (r.apiDeltaPct !== null && r.apiDeltaPct <= -5))) return false;
    if (liveFilterMode === "sniper" && !(r.dipsTotal > 0 || (r.sniperScore || 0) >= 35 || r.winRate !== null)) return false;
    if (liveFilterMode === "craft" && !r.is_craftable) return false;
    if (liveFilterMode === "fav" && !FAVORITES.has(r.item_id)) return false;
    if (currentQuery && !matchesSearch(r.name_ru, r.item_id, currentQuery)) return false;
    return true;
  }}).sort((a, b) => {{
    const va = a[liveSortKey], vb = b[liveSortKey];
    const aNull = va === null || va === undefined;
    const bNull = vb === null || vb === undefined;
    if (aNull && bNull) return 0;
    if (aNull) return 1;
    if (bNull) return -1;
    if (typeof va === "string") return va.localeCompare(vb, "ru") * liveSortDir;
    return (va - vb) * liveSortDir;
  }});

  updateLiveSortHeaders();
  document.getElementById("liveCountInfo").textContent = `Показано ${{filtered.length}} из ${{LIVE_ROWS.length}} отсканированных в игре`;

  if (!filtered.length) {{
    tbody.innerHTML = `<tr><td colspan="13" style="text-align:center; padding:26px; color:var(--muted);">Нет позиций по выбранному фильтру. Нажмите «↻ Обновить с облака» или «📋 Вставить GB_LIVE_V2» для импорта свежего скана из игры.</td></tr>`;
    return;
  }}

  tbody.innerHTML = filtered.map(r => {{
    const iconTag = r.icon
      ? `<img class="item-icon" src="${{r.icon}}" loading="lazy" alt="" />`
      : `<span class="item-icon" style="display:inline-grid;place-items:center;font-size:10px;color:var(--muted);">•</span>`;
    const qCls = r.quality ? `q-${{r.quality}}` : "";
    const isFav = FAVORITES.has(r.item_id);
    const ageObj = fmtAgeShort(r.ageSec);
    const q1Badge = r.q1 !== null
      ? ` <span class="mono" style="font-size:10.5px;padding:1px 4px;border-radius:4px;background:${{r.q1 <= 3 ? 'rgba(245,158,11,0.18)' : 'rgba(255,255,255,0.05)'}};color:${{r.q1 <= 3 ? '#FBBF24' : 'var(--muted)'}};" title="Объём на лучшей цене p1">×${{r.q1}}</span>`
      : "";
    const p1Html = r.p1 > 0 ? `<b>${{fmtCoinsHtml(r.p1)}}</b>${{q1Badge}}` : (r.avgFloor > 0 ? `<span class="meta" title="Средний пол по снайперу">~${{fmtCoinsHtml(r.avgFloor)}}</span>` : "—");
    const p2Html = r.p2 > 0
      ? `${{fmtCoinsHtml(r.p2)}}${{r.spreadPct >= 0.5 ? ` <span class="mono" style="font-size:11px;color:${{r.spreadPct >= 3 ? '#38BDF8' : 'var(--muted)'}};">+${{r.spreadPct.toFixed(1)}}%</span>` : ""}}`
      : "—";
    const apiHtml = r.apiDeltaPct !== null
      ? `<span class="mono" style="color:${{r.apiDeltaPct <= -5 ? '#34D399' : r.apiDeltaPct >= 5 ? '#F59E0B' : 'var(--muted)'}};font-weight:${{Math.abs(r.apiDeltaPct) >= 5 ? 700 : 400}};">${{r.apiDeltaPct > 0 ? '+' : ''}}${{r.apiDeltaPct.toFixed(1)}}%</span>`
      : `<span class="meta">—</span>`;
    const drainHtml = r.vDrain > 0
      ? `<b class="mono" style="color:${{r.vDrain >= 50 ? '#34D399' : 'var(--text)'}};">${{r.vDrain}}</b><span class="meta">/ч</span>`
      : `<span class="meta">0</span>`;
    const wallHtml = r.wallQty !== null
      ? `<span class="mono">${{r.wallQty}}</span><span class="meta"> / ${{r.totalDepth ?? r.wallQty}} (${{fmtHoursTTC(r.ttcHours)}})</span>`
      : "—";
    const dipsHtml = (r.dipsTotal > 0 || r.winRate !== null)
      ? `<span class="mono" style="color:#FBBF24;">${{r.dipsTotal}}</span>${{r.winRate !== null ? ` <span class="mono" style="color:#38BDF8;font-size:11px;">· ${{r.winRate}}%</span>` : ""}}`
      : `<span class="meta">—</span>`;
    const craftHtml = r.is_craftable && r.liveCraftProfit !== null
      ? `<span class="${{r.liveCraftProfit > 0 ? 'pos' : 'neg'}}">${{fmtCoinsHtml(r.liveCraftProfit)}}</span>`
      : `<span class="meta">—</span>`;
    const selCls = selectedLiveId === r.item_id ? "selected-row" : "";
    return `
      <tr data-lid="${{r.item_id}}" class="${{selCls}}" style="cursor:pointer;">
        <td><button class="fav-btn ${{isFav ? 'is-fav' : ''}}" data-lfav="${{r.item_id}}" title="В избранное">★</button></td>
        <td><span class="item-cell">${{iconTag}}<span class="item-name-txt ${{qCls}}">${{r.name_ru}}</span><button class="copy-btn" data-lcopy="${{r.name_ru.replace(/"/g, '&quot;')}}" title="Копировать название"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg></button></span></td>
        <td class="mono num"><span class="${{ageObj.cls}}">${{ageObj.txt}}</span> <span class="meta">(${{r.scans}})</span></td>
        <td class="mono num">${{p1Html}}</td>
        <td class="mono num">${{p2Html}}</td>
        <td class="num">${{apiHtml}}</td>
        <td class="num">${{drainHtml}}</td>
        <td class="mono num" style="color:var(--muted);">${{r.turnoverCopper > 0 ? fmtCoinsHtml(r.turnoverCopper) : '—'}}</td>
        <td class="num">${{clsBadgeHtml(r.cls)}}</td>
        <td class="num">${{wallHtml}}</td>
        <td class="mono num" style="color:var(--muted);">${{r.resetCost15 > 0 ? fmtCoinsHtml(r.resetCost15) : '—'}}</td>
        <td class="num">${{dipsHtml}}</td>
        <td class="num">${{craftHtml}}</td>
      </tr>
    `;
  }}).join("");

  tbody.querySelectorAll("[data-lfav]").forEach(btn => {{
    btn.addEventListener("click", e => {{
      e.stopPropagation();
      const id = Number(btn.dataset.lfav);
      if (FAVORITES.has(id)) FAVORITES.delete(id);
      else FAVORITES.add(id);
      saveFavorites();
      renderLiveScanView();
    }});
  }});
  tbody.querySelectorAll("[data-lcopy]").forEach(btn => {{
    btn.addEventListener("click", e => {{
      e.stopPropagation();
      navigator.clipboard?.writeText(btn.dataset.lcopy);
      const t = document.getElementById("toast");
      t.textContent = `Скопировано: ${{btn.dataset.lcopy}}`;
      t.classList.add("show");
      setTimeout(() => t.classList.remove("show"), 1600);
    }});
  }});
  tbody.querySelectorAll("tr[data-lid]").forEach(tr => {{
    tr.addEventListener("click", () => {{
      tbody.querySelectorAll("tr.selected-row").forEach(x => x.classList.remove("selected-row"));
      tr.classList.add("selected-row");
      const found = LIVE_ROWS.find(x => String(x.item_id) === tr.dataset.lid);
      if (found) drawLiveInspector(found);
    }});
  }});

  const currentSel = filtered.find(x => x.item_id === selectedLiveId) || filtered[0];
  if (currentSel) {{
    tbody.querySelector(`tr[data-lid="${{currentSel.item_id}}"]`)?.classList.add("selected-row");
    drawLiveInspector(currentSel);
  }}
}}

function applyTelemetryPayload(payload, sourceLabel) {{
  if (!payload || !payload.items || typeof payload.items !== "object") return false;
  livePayloadMeta = payload;
  const liveItems = payload.items || {{}};
  const salesByName = payload.salesByName || {{}};
  if (payload.tooltips && typeof payload.tooltips === "object") {{
    Object.assign(LIVE_TOOLTIPS, payload.tooltips);
  }}
  const nowSec = Math.floor(Date.now() / 1000);

  // Reset baseline before applying overlay
  for (const it of ITEMS) {{
    it._live = null;
    it._sale = null;
    it.current_min = it._orig_min;
    it.craft_cost = it._orig_craft_cost;
    it.craft_profit = it._orig_craft_profit;
    it.roi = it._orig_roi;
    it.roi_fmt = it._orig_roi_fmt;
  }}

  let matchedP1 = 0;
  for (const it of ITEMS) {{
    const lv = liveItems[String(it.item_id)];
    if (lv) {{
      it._live = lv;
      if (lv.p1 > 0) {{
        it._api_min = it._orig_min;
        it.current_min = lv.p1;
        matchedP1++;
      }}
    }}
    const sale = salesByName[it.name_ru];
    if (sale && sale.qty > 0) it._sale = sale;
  }}

  // Recompute craft costs across ITEMS using LIVE reagent prices when available
  for (const it of ITEMS) {{
    if (it.is_craftable && Array.isArray(it.r_list) && it.r_list.length > 0) {{
      let sumC = 0, ok = true;
      for (const [rid, rqty] of it.r_list) {{
        const lvR = liveItems[String(rid)];
        const rItem = ITEMS_BY_ID.get(Number(rid));
        const unitP = (lvR && lvR.p1 > 0) ? lvR.p1 : (rItem ? rItem._orig_min : null);
        if (unitP === null || unitP === undefined) {{ ok = false; break; }}
        sumC += unitP * rqty;
      }}
      if (ok) {{
        it.craft_cost = Math.floor(sumC / Math.max(1, it.out_qty || 1));
      }}
      if (it.craft_cost > 0 && it.current_min > 0) {{
        const profit = Math.floor(it.current_min * 0.95) - it.craft_cost;
        it.craft_profit = profit;
        const roi = (profit / it.craft_cost) * 100;
        it.roi = Math.round(roi * 10) / 10;
        it.roi_fmt = (roi >= 0 ? "+" : "") + Math.round(roi) + "%";
      }}
    }}
  }}

  // Build dedicated LIVE_ROWS for every item scanned in-game (even if absent from hourly snapshot!)
  const rows = [];
  for (const [idStr, lv] of Object.entries(liveItems)) {{
    const iid = Number(idStr);
    if (!Number.isFinite(iid) || iid <= 0 || !lv || typeof lv !== "object") continue;
    const baseIt = ITEMS_BY_ID.get(iid);
    const ext = EXTRA_CATALOG[idStr];
    const name_ru = baseIt ? baseIt.name_ru : (ext ? ext[0] : `Предмет #${{iid}}`);
    const icon = baseIt ? baseIt.icon : (ext && ext[1] ? ext[1] : null);
    const quality = baseIt ? baseIt.quality : (ext ? ext[2] : "COMMON");
    const group = baseIt ? baseIt.group : (ext ? ext[3] : "Игровой скан");
    const p1 = lv.p1 > 0 ? lv.p1 : null;
    const q1 = lv.q1 !== undefined ? lv.q1 : null;
    const p2 = lv.p2 > 0 ? lv.p2 : p1;
    const avgFloor = lv.avgFloor > 0 ? lv.avgFloor : null;
    const anchor = p2 || p1 || avgFloor || 0;
    const spreadPct = lv.spreadPct !== undefined ? Number(lv.spreadPct) : ((p1 > 0 && p2 > p1) ? (((p2 - p1) / p1) * 100) : 0);
    const apiMin = baseIt ? baseIt._orig_min : null;
    const apiDeltaPct = (p1 > 0 && apiMin > 0) ? (((p1 - apiMin) / apiMin) * 100) : null;
    const vDrain = lv.vDrain ? Number(lv.vDrain) : 0;
    const turnoverCopper = (vDrain > 0 && anchor > 0) ? Math.round(vDrain * anchor) : 0;
    const wallQty = lv.wallQty !== undefined ? Number(lv.wallQty) : null;
    const ttcHours = (wallQty !== null && wallQty > 0 && vDrain >= 0.5) ? (wallQty / vDrain) : null;
    const ageSec = lv.updatedAt > 0 ? Math.max(0, nowSec - Number(lv.updatedAt)) : (lv.ageSec !== undefined ? Number(lv.ageSec) : null);
    const dipsTotal = Math.max(Number(lv.dipCount || 0), Number(lv.dips || 0));

    let liveCraftCost = null, liveCraftProfit = null, liveCraftRoi = null, liveReagCount = 0, totalReagCount = 0, reagBreakdownHtml = "";
    if (baseIt && baseIt.is_craftable && Array.isArray(baseIt.r_list) && baseIt.r_list.length > 0) {{
      totalReagCount = baseIt.r_list.length;
      let sumC = 0, ok = true;
      const bParts = [];
      for (const [rid, rqty] of baseIt.r_list) {{
        const lvR = liveItems[String(rid)];
        const rObj = ITEMS_BY_ID.get(Number(rid));
        const rExt = EXTRA_CATALOG[String(rid)];
        const rName = rObj ? rObj.name_ru : (rExt ? rExt[0] : `#${{rid}}`);
        const isLv = Boolean(lvR && lvR.p1 > 0);
        if (isLv) liveReagCount++;
        const uP = isLv ? lvR.p1 : (rObj ? rObj._orig_min : null);
        if (uP === null || uP === undefined) {{ ok = false; bParts.push(`${{rqty}}× ${{rName}} (?)`); }}
        else {{
          sumC += uP * rqty;
          bParts.push(`${{rqty}}× ${{rName}} (${{fmtCopper(uP)}}${{isLv ? ' <b style="color:#34D399;">LIVE</b>' : ''}})`);
        }}
      }}
      reagBreakdownHtml = bParts.join(", ");
      if (ok) {{
        liveCraftCost = Math.floor(sumC / Math.max(1, baseIt.out_qty || 1));
        const sellRef = p1 || apiMin;
        if (sellRef > 0) {{
          liveCraftProfit = Math.floor(sellRef * 0.95) - liveCraftCost;
          liveCraftRoi = liveCraftCost > 0 ? ((liveCraftProfit / liveCraftCost) * 100) : null;
        }}
      }}
    }}

    rows.push({{
      item_id: iid,
      name_ru,
      icon,
      quality,
      group,
      is_craftable: Boolean(baseIt && baseIt.is_craftable),
      profession: baseIt ? baseIt.profession : "—",
      reagents: baseIt ? baseIt.reagents : "—",
      p1,
      q1,
      p2,
      avgFloor,
      spreadPct,
      apiMin,
      apiDeltaPct,
      vDrain,
      turnoverCopper,
      cls: lv.cls !== undefined ? Number(lv.cls) : null,
      sniperScore: lv.sniperScore !== undefined ? Number(lv.sniperScore) : null,
      confidence: lv.confidence !== undefined ? Number(lv.confidence) : null,
      wallQty,
      wall10Qty: lv.wall10Qty !== undefined ? Number(lv.wall10Qty) : null,
      wall15Qty: lv.wall15Qty !== undefined ? Number(lv.wall15Qty) : null,
      totalDepth: lv.totalDepth !== undefined ? Number(lv.totalDepth) : null,
      resetCost15: lv.resetCost15 > 0 ? Number(lv.resetCost15) : null,
      ttcHours,
      dipsTotal,
      dipDepthAvg: lv.dipDepthAvg || null,
      dipDurAvg: lv.dipDurAvg || null,
      reboundRatio: lv.reboundRatio || null,
      winRate: lv.winRate !== undefined ? Number(lv.winRate) : null,
      attempts: Number(lv.attempts || 0),
      scans: Number(lv.scans || 0),
      updatedAt: lv.updatedAt ? Number(lv.updatedAt) : null,
      ageSec,
      sale: salesByName[name_ru] || null,
      liveCraftCost,
      liveCraftProfit,
      liveCraftRoi,
      liveReagCount,
      totalReagCount,
      reagBreakdownHtml
    }});
  }}

  LIVE_ROWS = rows;
  const totalScanned = rows.length;
  const navCnt = document.getElementById("navLiveScanCount");
  const tabCnt = document.getElementById("tabLiveScanCount");
  const liveCnt = document.getElementById("liveCount");
  const liveBtn = document.getElementById("onlyLiveBtn");
  const badge = document.getElementById("addonLiveBadge");
  const srcBadge = document.getElementById("liveSourceBadge");

  if (navCnt) navCnt.textContent = String(totalScanned);
  if (tabCnt) tabCnt.textContent = String(totalScanned);
  if (liveCnt) liveCnt.textContent = String(matchedP1);
  if (liveBtn && matchedP1 > 0) liveBtn.style.display = "inline-flex";

  const ageTxt = (() => {{
    if (!payload.updated_ts) return "активно";
    const ageMin = Math.max(0, Math.floor((Date.now() / 1000 - payload.updated_ts) / 60));
    return ageMin < 1 ? "только что" : ageMin < 60 ? `${{ageMin}}м назад` : `${{Math.floor(ageMin / 60)}}ч назад`;
  }})();

  if (srcBadge) {{
    srcBadge.textContent = `${{sourceLabel}} · ${{totalScanned}} поз. · ${{ageTxt}}`;
  }}
  if (badge && totalScanned > 0) {{
    badge.innerHTML = `<span class="live-dot" style="background:#34D399;box-shadow:0 0 8px #34D399;"></span><span class="mono">ИГРОВОЙ СКАН · ${{totalScanned}} поз. · ${{ageTxt}}</span>`;
    badge.style.display = "inline-flex";
  }}

  if (currentView === "live_scan") {{
    applyViewVisibility();
    renderLiveScanView();
  }} else {{
    renderTable();
    if (window._activeInspectorItem) drawDynamicsChart(window._activeInspectorItem);
  }}
  return true;
}}

function parseRawTelemetryString(rawTxt) {{
  if (!rawTxt || typeof rawTxt !== "string") return null;
  let clean = rawTxt.trim();
  if (clean.startsWith("GB_LIVE_V2:")) clean = clean.slice("GB_LIVE_V2:".length).trim();
  const parsed = JSON.parse(clean);
  if (!parsed || typeof parsed !== "object" || !parsed.items || typeof parsed.items !== "object") {{
    throw new Error("Некорректный формат пакета телеметрии");
  }}
  return parsed;
}}

document.querySelectorAll("th.sortable").forEach(th => {{
  th.addEventListener("click", () => {{
    const key = th.dataset.sort;
    if (sortKey === key) sortDir = -sortDir;
    else {{
      sortKey = key;
      sortDir = (key === "name_ru" || key === "group" || key === "reagents") ? 1 : -1;
    }}
    renderTable();
  }});
}});

document.querySelectorAll("th.live-sortable").forEach(th => {{
  th.addEventListener("click", () => {{
    const key = th.dataset.lsort;
    if (liveSortKey === key) liveSortDir = -liveSortDir;
    else {{
      liveSortKey = key;
      liveSortDir = (key === "name_ru" || key === "ageSec") ? 1 : -1;
    }}
    renderLiveScanView();
  }});
}});

document.querySelectorAll("#liveFilterBar .btn[data-lfilter]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    liveFilterMode = btn.dataset.lfilter;
    document.querySelectorAll("#liveFilterBar .btn[data-lfilter]").forEach(b => b.classList.toggle("active", b === btn));
    renderLiveScanView();
  }});
}});

function setActiveView(view, titleText) {{
  currentView = view;
  if (currentView === "signals") {{
    sortKey = "score";
    sortDir = -1;
  }}
  document.querySelectorAll(".nav-btn[data-view]").forEach(x => x.classList.toggle("active", x.dataset.view === view));
  document.querySelectorAll(".prof-tab[data-view]").forEach(x => x.classList.toggle("active", x.dataset.view === view));
  if (titleText) document.getElementById("viewTitle").textContent = titleText;
  renderLimit = 200;
  if (currentView === "live_scan") {{
    applyViewVisibility();
    saveFavorites();
    renderLiveScanView();
  }} else if (currentView === "heatmap") {{
    applyViewVisibility();
    saveFavorites();
    renderHeatmap();
  }} else if (currentView === "sniper_hub") {{
    applyViewVisibility();
    saveFavorites();
    renderSniperHub();
  }} else if (currentView === "prof_hub") {{
    applyViewVisibility();
    saveFavorites();
    renderProfHub();
  }} else {{
    renderTable();
  }}
}}

document.querySelectorAll(".nav-btn[data-view]").forEach(btn => {{
  btn.addEventListener("click", () => setActiveView(btn.dataset.view, btn.querySelector(".nav-left").textContent.trim()));
}});
document.querySelectorAll(".prof-tab[data-view]").forEach(tab => {{
  tab.addEventListener("click", () => setActiveView(tab.dataset.view, tab.textContent.replace(/●/g, "").replace(/\d+$/, "").trim()));
}});
(() => {{
  const tabsEl = document.getElementById("profTabs");
  const prevBtn = document.getElementById("tabsPrevBtn");
  const nextBtn = document.getElementById("tabsNextBtn");
  if (!tabsEl || !prevBtn || !nextBtn) return;
  const syncArrows = () => {{
    prevBtn.classList.toggle("hidden", tabsEl.scrollLeft <= 4);
    nextBtn.classList.toggle("hidden", tabsEl.scrollLeft + tabsEl.clientWidth >= tabsEl.scrollWidth - 4);
  }};
  prevBtn.addEventListener("click", () => tabsEl.scrollBy({{ left: -240, behavior: "smooth" }}));
  nextBtn.addEventListener("click", () => tabsEl.scrollBy({{ left: 240, behavior: "smooth" }}));
  tabsEl.addEventListener("scroll", syncArrows, {{ passive: true }});
  tabsEl.addEventListener("wheel", e => {{
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {{
      e.preventDefault();
      tabsEl.scrollLeft += e.deltaY;
    }}
  }}, {{ passive: false }});
  window.addEventListener("resize", syncArrows);
  setTimeout(syncArrows, 50);
}})();
document.getElementById("onlyFavsBtn").addEventListener("click", e => {{
  onlyFavs = !onlyFavs;
  e.currentTarget.classList.toggle("active", onlyFavs);
  renderLimit = 200;
  renderTable();
}});
document.getElementById("toggleReagentsBtn").addEventListener("click", e => {{
  showReagents = !showReagents;
  e.currentTarget.classList.toggle("active", showReagents);
  e.currentTarget.textContent = showReagents ? "Скрыть реагенты" : "Показать реагенты";
  document.getElementById("itemsTableWrap").classList.toggle("hide-reagents", !showReagents);
}});
document.getElementById("exportAddonBtn").addEventListener("click", () => {{
  const source = FAVORITES.size > 0
    ? ITEMS.filter(it => FAVORITES.has(it.item_id) && it.current_min > 0)
    : ITEMS.filter(it => ["СКУПКА", "КРАФТИТЬ"].includes(it.signal) && it.current_min > 0).slice(0, 40);
  const pairs = source.map(it => {{
    const cap = it.signal === "СКУПКА" && it.p25 > 0 ? Math.floor(it.p25 * 0.78) : it.current_min;
    return `${{it.item_id}}=${{Math.max(1, cap)}}`;
  }});
  const payload = `# GoblinBroker:Forever\n` + pairs.join(";");
  navigator.clipboard?.writeText(payload);
  const t = document.getElementById("toast");
  t.textContent = `Скопировано ${{pairs.length}} позиций для Goblin Broker!`;
  t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 2200);
}});

document.getElementById("liveExportSniperBtn")?.addEventListener("click", () => {{
  const candidates = LIVE_ROWS.filter(r => (r.p2 || r.p1 || r.avgFloor) > 0 && (r.vDrain >= 5 || r.dipsTotal > 0 || FAVORITES.has(r.item_id)))
    .sort((a, b) => (b.turnoverCopper - a.turnoverCopper) || (b.dipsTotal - a.dipsTotal))
    .slice(0, 50);
  const pairs = candidates.map(r => {{
    const floor = r.p2 || r.avgFloor || r.p1;
    const cap = Math.max(1, Math.floor(floor * 0.82));
    return `${{r.item_id}}=${{cap}}`;
  }});
  const out = `# GoblinBroker:Forever\n` + pairs.join(";");
  navigator.clipboard?.writeText(out);
  const t = document.getElementById("toast");
  t.textContent = `Скопировано ${{pairs.length}} снайпер-лимитов (82% от живого пола)!`;
  t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 2200);
}});

document.getElementById("toggleDockBtn")?.addEventListener("click", () => {{
  const sec = document.getElementById("inspectorSection");
  const btn = document.getElementById("toggleDockBtn");
  if (!sec || !btn) return;
  const collapsed = sec.classList.toggle("dock-collapsed");
  btn.textContent = collapsed ? "▼ Развернуть график" : "▲ Свернуть панель";
}});

document.querySelectorAll("#dockRightTabs .seg-btn[data-drtab]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    const t = btn.dataset.drtab;
    document.querySelectorAll("#dockRightTabs .seg-btn").forEach(b => b.classList.toggle("active", b === btn));
    document.getElementById("dockPaneCalc")?.classList.toggle("hidden", t !== "calc");
    document.getElementById("dockPaneHourly")?.classList.toggle("hidden", t !== "hourly");
  }});
}});

// --- Finviz-style Squarified Market Heatmap ---
let hmColorMode = "trend"; // "trend" | "roi" | "score"
let hmSizeMode = "cap";    // "cap" | "score"
let hmLiquidOnly = true;
let hmLiveOnly = false;

function hmStyleForValue(val, mode) {{
  if (mode === "score") {{
    const s = Math.max(0, Math.min(100, Number(val) || 0));
    if (s >= 80) return {{ bg: "rgba(16, 185, 129, 0.22)", brd: "rgba(52, 211, 153, 0.48)", txt: "#34D399" }};
    if (s >= 65) return {{ bg: "rgba(56, 189, 248, 0.18)", brd: "rgba(56, 189, 248, 0.42)", txt: "#38BDF8" }};
    if (s >= 50) return {{ bg: "rgba(59, 130, 246, 0.14)", brd: "rgba(96, 165, 250, 0.30)", txt: "#93C5FD" }};
    return {{ bg: "rgba(15, 23, 42, 0.72)", brd: "rgba(148, 163, 184, 0.14)", txt: "#94A3B8" }};
  }}
  if (val === null || val === undefined || isNaN(val)) {{
    return {{ bg: "rgba(15, 23, 42, 0.72)", brd: "rgba(148, 163, 184, 0.12)", txt: "#94A3B8" }};
  }}
  const v = Number(val);
  const scale = mode === "roi" ? 45 : 22;
  const t = Math.max(-1, Math.min(1, v / scale));
  if (Math.abs(t) < 0.06) {{
    return {{ bg: "rgba(17, 24, 39, 0.80)", brd: "rgba(148, 163, 184, 0.14)", txt: "#94A3B8" }};
  }}
  if (t > 0) {{
    const aBg = (0.09 + t * 0.21).toFixed(2);
    const aBrd = (0.22 + t * 0.38).toFixed(2);
    return {{ bg: `rgba(16, 185, 129, ${{aBg}})`, brd: `rgba(52, 211, 153, ${{aBrd}})`, txt: "#34D399" }};
  }} else {{
    const k = -t;
    const aBg = (0.09 + k * 0.21).toFixed(2);
    const aBrd = (0.22 + k * 0.38).toFixed(2);
    return {{ bg: `rgba(244, 63, 94, ${{aBg}})`, brd: `rgba(251, 113, 133, ${{aBrd}})`, txt: "#FB7185" }};
  }}
}}

function squarifyLayout(nodes, x, y, w, h) {{
  const out = [];
  if (!nodes.length || w <= 1 || h <= 1) return out;
  const total = nodes.reduce((s, n) => s + n.weight, 0);
  if (total <= 0) return out;
  const areaTotal = w * h;
  const scaled = nodes.map(n => ({{ ...n, area: (n.weight / total) * areaTotal }}));

  let rx = x, ry = y, rw = w, rh = h;
  let idx = 0;

  const worstAspect = (row, side) => {{
    if (!row.length || side <= 0) return Infinity;
    const sum = row.reduce((s, r) => s + r.area, 0);
    if (sum <= 0) return Infinity;
    const s2 = side * side;
    let mx = 0, mn = Infinity;
    for (const r of row) {{
      if (r.area > mx) mx = r.area;
      if (r.area < mn) mn = r.area;
    }}
    return Math.max((s2 * mx) / (sum * sum), (sum * sum) / Math.max(1e-6, s2 * mn));
  }};

  while (idx < scaled.length) {{
    const side = Math.min(rw, rh);
    const row = [scaled[idx++]];
    while (idx < scaled.length) {{
      const next = scaled[idx];
      if (worstAspect([...row, next], side) <= worstAspect(row, side)) {{
        row.push(next);
        idx++;
      }} else {{
        break;
      }}
    }}
    const rowSum = row.reduce((s, r) => s + r.area, 0);
    if (rw >= rh) {{
      const colW = rowSum / Math.max(1, rh);
      let cy = ry;
      for (const r of row) {{
        const ch = r.area / Math.max(1e-6, colW);
        out.push({{ ...r, x: rx, y: cy, w: colW, h: ch }});
        cy += ch;
      }}
      rx += colW;
      rw = Math.max(0, rw - colW);
    }} else {{
      const rowH = rowSum / Math.max(1, rw);
      let cx = rx;
      for (const r of row) {{
        const cw = r.area / Math.max(1e-6, rowH);
        out.push({{ ...r, x: cx, y: ry, w: cw, h: rowH }});
        cx += cw;
      }}
      ry += rowH;
      rh = Math.max(0, rh - rowH);
    }}
  }}
  return out;
}}

function renderHeatmapLegend() {{
  const el = document.getElementById("hmLegend");
  if (!el) return;
  const mk = (lbl, val, mode) => {{
    const st = hmStyleForValue(val, mode);
    return `<span class="hm-swatch" style="background:${{st.bg}};border-color:${{st.brd}};color:${{st.txt}};">${{lbl}}</span>`;
  }};
  if (hmColorMode === "score") {{
    el.innerHTML = mk("<50", 30, "score") + mk("50–64", 55, "score") + mk("65–79", 70, "score") + mk("80+", 85, "score");
  }} else if (hmColorMode === "roi") {{
    el.innerHTML = mk("-40%", -40, "roi") + mk("-15%", -15, "roi") + mk("0%", 0, "roi") + mk("+20%", 20, "roi") + mk("+50%", 50, "roi");
  }} else {{
    el.innerHTML = mk("-25%", -25, "trend") + mk("-10%", -10, "trend") + mk("0%", 0, "trend") + mk("+10%", 10, "trend") + mk("+25%", 25, "trend");
  }}
}}

function renderHeatmap() {{
  const stage = document.getElementById("heatmapStage");
  if (!stage) return;
  renderHeatmapLegend();

  const rect = stage.getBoundingClientRect();
  const W = Math.max(720, Math.round(rect.width || 1480));
  const H = Math.max(540, Math.round(rect.height || 660));

  // Filter candidate items
  let pool = ITEMS.filter(it => {{
    if (!it.current_min || it.current_min <= 0) return false;
    if (hmLiquidOnly && it.liquidity === "Низкая") return false;
    if (hmLiveOnly && !(it._live && it._live.p1 > 0)) return false;
    if (hmColorMode === "roi" && !it.is_craftable) return false;
    return true;
  }});

  if (!pool.length) {{
    stage.innerHTML = `<div style="display:grid;place-items:center;height:100%;color:var(--muted);font-size:13px;">Нет товаров под выбранные фильтры карты. Снимите фильтр «Только LIVE» или «Только ликвидные».</div>`;
    const st = document.getElementById("hmStatsInfo");
    if (st) st.textContent = "0 товаров";
    return;
  }}

  // Group by Sector (Profession or Market Group)
  const sectorMap = new Map();
  for (const it of pool) {{
    const sec = (it.profession && it.profession !== "—")
      ? it.profession
      : (it.group && it.group !== "—" ? it.group : "Рынок и сырьё");
    let wVal = 10;
    if (hmSizeMode === "score") {{
      wVal = Math.max(8, (it.score || 15) * (it.liquidity === "Высокая" ? 1.5 : 1.0));
    }} else {{
      const capGold = ((it.current_min || 0) * Math.max(1, it.avail || 1)) / 10000;
      const liveBoost = (it._live && it._live.vDrain > 0) ? Math.sqrt(it._live.vDrain * Math.max(0.5, it.current_min / 10000)) * 8 : 0;
      wVal = Math.max(6, Math.sqrt(Math.max(1, capGold)) + liveBoost);
    }}
    if (!sectorMap.has(sec)) sectorMap.set(sec, []);
    sectorMap.get(sec).push({{ it, weight: wVal }});
  }}

  // Keep top 12 sectors and top 18 items per sector for crisp Finviz readability
  const sectors = [];
  for (const [secName, list] of sectorMap.entries()) {{
    list.sort((a, b) => b.weight - a.weight);
    const topItems = list.slice(0, 18);
    // Soft-cap single giant item at 28% of sector so small tiles stay readable
    const rawSum = topItems.reduce((s, x) => s + x.weight, 0);
    const capW = Math.max(12, rawSum * 0.28);
    const capped = topItems.map(x => ({{ ...x, weight: Math.min(x.weight, capW) }}));
    const secWeight = capped.reduce((s, x) => s + x.weight, 0);
    const secCapGold = list.reduce((s, x) => s + (((x.it.current_min || 0) * Math.max(0, x.it.avail || 0)) / 10000), 0);
    sectors.push({{ name: secName, items: capped, weight: secWeight, totalCount: list.length, capGold: secCapGold }});
  }}
  sectors.sort((a, b) => b.weight - a.weight);
  const topSectors = sectors.slice(0, 12);

  const sectorRects = squarifyLayout(topSectors, 4, 4, W - 8, H - 8);
  let totalTiles = 0;
  let htmlParts = [];

  for (const sr of sectorRects) {{
    if (sr.w < 46 || sr.h < 42) continue;
    const sGap = 3;
    const sx = sr.x + sGap, sy = sr.y + sGap, sw = Math.max(20, sr.w - sGap * 2), sh = Math.max(20, sr.h - sGap * 2);
    const headH = 24;
    const pad = 4;
    const innerW = Math.max(1, sw - pad * 2 - 2);
    const innerH = Math.max(1, sh - headH - pad * 2 - 2);
    const tileRects = squarifyLayout(sr.items, pad, headH + pad, innerW, innerH);
    totalTiles += tileRects.length;

    const tilesHtml = tileRects.map(tr => {{
      const it = tr.it;
      const tGap = 2;
      const tx = tr.x + tGap, ty = tr.y + tGap;
      const tw = Math.max(4, tr.w - tGap * 2), th = Math.max(4, tr.h - tGap * 2);
      const metricVal = hmColorMode === "roi" ? it.roi : hmColorMode === "score" ? it.score : it.trend_pct;
      const st = hmStyleForValue(metricVal, hmColorMode);
      const valTxt = hmColorMode === "score"
        ? `★${{it.score}}`
        : (metricVal !== null && metricVal !== undefined ? `${{metricVal > 0 ? '+' : ''}}${{Number(metricVal).toFixed(1)}}%` : "0.0%");
      const liveDot = (it._live && it._live.p1 > 0 && tw >= 32 && th >= 26) ? `<span class="hm-live-dot" title="Есть LIVE-данные"></span>` : "";

      let inner = "";
      if (tw >= 115 && th >= 74) {{
        const fs = Math.min(13, Math.max(10.5, Math.floor(Math.min(tw / 11.5, th / 5.4))));
        const iconHtml = it.icon ? `<img class="hm-t-icon" src="${{it.icon}}" loading="lazy" alt="" />` : "";
        inner = `${{iconHtml}}<div class="hm-t-name" style="font-size:${{fs}}px;">${{it.name_ru}}</div>` +
                `<div class="hm-t-val" style="font-size:${{Math.max(11, fs)}}px;color:${{st.txt}};">${{valTxt}}</div>` +
                `<div class="hm-t-sub">${{it.current_min_fmt}}</div>`;
      }} else if (tw >= 68 && th >= 42) {{
        inner = `<div class="hm-t-name" style="font-size:10.5px;">${{it.name_ru}}</div>` +
                `<div class="hm-t-val" style="font-size:10.5px;color:${{st.txt}};">${{valTxt}}</div>`;
      }} else if (tw >= 36 && th >= 22) {{
        inner = `<div class="hm-t-val" style="font-size:9.5px;margin:0;color:${{st.txt}};">${{valTxt}}</div>`;
      }}

      return `<div class="hm-tile" data-hmid="${{it.item_id}}" style="left:${{tx.toFixed(1)}}px;top:${{ty.toFixed(1)}}px;width:${{tw.toFixed(1)}}px;height:${{th.toFixed(1)}}px;background:${{st.bg}};border:1px solid ${{st.brd}};">${{liveDot}}${{inner}}</div>`;
    }}).join("");

    const fmtSecVol = (g) => g >= 1000000 ? `${{(g / 1000000).toFixed(2)}}M з`
      : (g >= 10000 ? `${{Math.round(g / 1000)}}k з`
      : (g >= 1000 ? `${{(g / 1000).toFixed(1)}}k з` : `${{Math.round(g)}} з`));
    const secVolStr = fmtSecVol(sr.capGold || 0);
    const secVolTitle = `${{Math.round(sr.capGold || 0).toLocaleString('ru-RU')}} з`;
    const secMetaRight = sw >= 175
      ? `<span class="mono" style="font-size:9.5px;color:#FBBF24;flex-shrink:0;margin-left:auto;padding-right:6px;">${{secVolStr}}</span><span class="mono" style="font-size:9.5px;color:var(--muted);flex-shrink:0;">${{sr.totalCount}}</span>`
      : `<span class="mono" style="font-size:9.5px;color:#FBBF24;flex-shrink:0;">${{secVolStr}}</span>`;

    htmlParts.push(`
      <div class="hm-sector" style="left:${{sx.toFixed(1)}}px;top:${{sy.toFixed(1)}}px;width:${{sw.toFixed(1)}}px;height:${{sh.toFixed(1)}}px;">
        <div class="hm-sector-head" data-hmsec="${{sr.name.replace(/"/g, '&quot;')}}" title="Сектор «${{sr.name}}» · Объём рынка: ${{secVolTitle}} · ${{sr.totalCount}} товаров (клик — открыть в таблице)">
          <span style="overflow:hidden;text-overflow:ellipsis;">${{sr.name}}</span>
          ${{secMetaRight}}
        </div>
        ${{tilesHtml}}
      </div>
    `);
  }}

  stage.innerHTML = htmlParts.join("");
  const st = document.getElementById("hmStatsInfo");
  if (st) st.textContent = `Секторов: ${{topSectors.length}} · Плиток: ${{totalTiles}} (из ${{pool.length}} доступных)`;

  const tip = document.getElementById("heatmapTooltip");
  stage.querySelectorAll(".hm-tile[data-hmid]").forEach(tile => {{
    tile.addEventListener("mouseenter", ev => {{
      const it = ITEMS.find(x => String(x.item_id) === tile.dataset.hmid);
      if (!it || !tip) return;
      const img = it.icon ? `<img src="${{it.icon}}" style="width:24px;height:24px;border-radius:4px;border:1px solid #475569;flex-shrink:0;" />` : "";
      const trStr = (it.trend_pct !== null && it.trend_pct !== undefined)
        ? `<b style="color:${{it.trend_pct >= 0 ? '#34D399' : '#FB7185'}};">${{it.trend_pct > 0 ? '+' : ''}}${{Number(it.trend_pct).toFixed(1)}}%</b>`
        : "—";
      const profStr = it.is_craftable
        ? `<div>Крафт (-5%): <b class="${{(it.craft_profit || 0) >= 0 ? 'pos' : 'neg'}}">${{fmtCoinsHtml(it.craft_profit)}}</b> (${{it.roi_fmt}})</div>`
        : "";
      const liveStr = (it._live && it._live.p1 > 0)
        ? `<div style="color:#34D399;margin-top:3px;">● LIVE: ${{fmtCoinsHtml(it._live.p1)}}${{it._live.vDrain ? ' · Выкуп/ч: ' + it._live.vDrain : ''}}</div>`
        : "";
      tip.innerHTML = `
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:5px;">
          ${{img}}
          <div>
            <div style="font-weight:700;font-size:13px;" class="${{it.quality ? 'q-' + it.quality : ''}}">${{it.name_ru}}</div>
            <div style="font-size:10.5px;color:var(--muted);">${{it.profession !== '—' ? it.profession : it.group}} · Скор: <b>${{it.score}}</b></div>
          </div>
        </div>
        <div>Мин. АХ: <b class="mono">${{fmtCoinsHtml(it.current_min)}}</b> · P25: <span class="mono">${{fmtCoinsHtml(it.p25)}}</span></div>
        <div>Тренд 7д: ${{trStr}} · Ост.: <span class="mono">${{it.avail}}</span> (${{it.liquidity}})</div>
        ${{profStr}}
        ${{liveStr}}
        <div style="margin-top:5px;font-size:10.5px;color:var(--accent);">Клик — открыть график и снайпер-лимит →</div>
      `;
      tip.style.display = "block";
      tip.style.left = Math.min(window.innerWidth - 325, ev.clientX + 14) + "px";
      tip.style.top = Math.min(window.innerHeight - 190, ev.clientY + 14) + "px";
    }});
    tile.addEventListener("mousemove", ev => {{
      if (!tip || tip.style.display === "none") return;
      tip.style.left = Math.min(window.innerWidth - 325, ev.clientX + 14) + "px";
      tip.style.top = Math.min(window.innerHeight - 190, ev.clientY + 14) + "px";
    }});
    tile.addEventListener("mouseleave", () => {{ if (tip) tip.style.display = "none"; }});
    tile.addEventListener("click", () => {{
      if (tip) tip.style.display = "none";
      const it = ITEMS.find(x => String(x.item_id) === tile.dataset.hmid);
      if (!it) return;
      const targetView = (it.profession && it.profession !== "—" && document.querySelector(`.nav-btn[data-view="${{it.profession}}"]`))
        ? it.profession : "ALL";
      setActiveView(targetView, targetView === "ALL" ? "Весь рынок" : targetView);
      const sec = document.getElementById("inspectorSection");
      if (sec && sec.classList.contains("dock-collapsed")) {{
        sec.classList.remove("dock-collapsed");
        const b = document.getElementById("toggleDockBtn");
        if (b) b.textContent = "▲ Свернуть панель";
      }}
      drawDynamicsChart(it);
      tbody.querySelectorAll("tr.selected-row").forEach(x => x.classList.remove("selected-row"));
      tbody.querySelector(`tr[data-id="${{it.item_id}}"]`)?.classList.add("selected-row");
      window.scrollTo({{ top: 0, behavior: "smooth" }});
    }});
  }});

  stage.querySelectorAll(".hm-sector-head[data-hmsec]").forEach(hd => {{
    hd.addEventListener("click", () => {{
      const secName = hd.dataset.hmsec;
      const navExists = document.querySelector(`.nav-btn[data-view="${{secName}}"]`);
      setActiveView(navExists ? secName : "ALL", navExists ? secName : "Весь рынок");
    }});
  }});
}}

document.querySelectorAll("#hmColorGroup .seg-btn[data-hmcolor]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    hmColorMode = btn.dataset.hmcolor;
    document.querySelectorAll("#hmColorGroup .seg-btn").forEach(b => b.classList.toggle("active", b === btn));
    renderHeatmap();
  }});
}});
document.querySelectorAll("#hmSizeGroup .seg-btn[data-hmsize]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    hmSizeMode = btn.dataset.hmsize;
    document.querySelectorAll("#hmSizeGroup .seg-btn").forEach(b => b.classList.toggle("active", b === btn));
    renderHeatmap();
  }});
}});
document.getElementById("hmLiquidOnlyBtn")?.addEventListener("click", e => {{
  hmLiquidOnly = !hmLiquidOnly;
  e.currentTarget.classList.toggle("active", hmLiquidOnly);
  renderHeatmap();
}});
document.getElementById("hmLiveOnlyBtn")?.addEventListener("click", e => {{
  hmLiveOnly = !hmLiveOnly;
  e.currentTarget.classList.toggle("active", hmLiveOnly);
  renderHeatmap();
}});
window.addEventListener("resize", () => {{
  if (currentView === "heatmap") renderHeatmap();
}});

document.querySelectorAll("#scenarioBar .sc-btn[data-scenario]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    const sc = btn.dataset.scenario;
    activeScenario = (activeScenario === sc) ? "" : sc;
    document.querySelectorAll("#scenarioBar .sc-btn[data-scenario]").forEach(b => b.classList.toggle("active", b.dataset.scenario === activeScenario));
    document.getElementById("clearScenarioBtn")?.classList.toggle("hidden", !activeScenario);
    if (activeScenario === "craft") {{ sortKey = "craft_profit"; sortDir = -1; }}
    else if (activeScenario === "dip7d") {{ sortKey = "trend_pct"; sortDir = 1; currentView = "ALL"; }}
    else if (activeScenario === "pump7d") {{ sortKey = "trend_pct"; sortDir = -1; currentView = "ALL"; }}
    else if (activeScenario === "sniper") {{ sortKey = "score"; sortDir = -1; currentView = "ALL"; }}
    document.querySelectorAll(".nav-btn[data-view]").forEach(x => x.classList.toggle("active", x.dataset.view === currentView));
    document.querySelectorAll(".prof-tab[data-view]").forEach(x => x.classList.toggle("active", x.dataset.view === currentView));
    renderLimit = 200;
    renderTable();
  }});
}});
document.getElementById("clearScenarioBtn")?.addEventListener("click", () => {{
  activeScenario = "";
  document.querySelectorAll("#scenarioBar .sc-btn[data-scenario]").forEach(b => b.classList.remove("active"));
  document.getElementById("clearScenarioBtn")?.classList.add("hidden");
  sortKey = "score"; sortDir = -1;
  renderLimit = 200;
  renderTable();
}});

document.getElementById("loadMoreBtn").addEventListener("click", () => {{ renderLimit += 200; renderTable(); }});
document.getElementById("onlyCraftableBtn").addEventListener("click", e => {{ onlyCraftable = !onlyCraftable; e.target.classList.toggle("active", onlyCraftable); renderLimit = 200; renderTable(); }});
document.getElementById("onlySignalsBtn").addEventListener("click", e => {{ onlySignals = !onlySignals; e.target.classList.toggle("active", onlySignals); renderLimit = 200; renderTable(); }});
document.getElementById("onlyProfitBtn").addEventListener("click", e => {{ onlyProfit = !onlyProfit; e.target.classList.toggle("active", onlyProfit); renderLimit = 200; renderTable(); }});
document.getElementById("searchBox").addEventListener("input", e => {{
  currentQuery = e.target.value.trim().toLowerCase();
  renderLimit = 200;
  if (currentView === "live_scan") renderLiveScanView();
  else renderTable();
}});
document.addEventListener("keydown", e => {{
  const sb = document.getElementById("searchBox");
  if ((e.key === "/" || (e.ctrlKey && e.key.toLowerCase() === "k")) && document.activeElement !== sb) {{
    e.preventDefault();
    sb?.focus();
  }} else if (e.key === "Escape" && document.activeElement === sb) {{
    sb.value = "";
    currentQuery = "";
    sb.blur();
    if (currentView === "live_scan") renderLiveScanView();
    else renderTable();
  }}
}});
document.querySelectorAll(".quick-pill[data-id], .dt-bar-row[data-id]").forEach(el => {{
  el.addEventListener("click", () => {{
    const found = ITEMS.find(x => String(x.item_id) === el.dataset.id);
    if (found) {{
      drawDynamicsChart(found);
      document.getElementById("inspectorSection").scrollIntoView({{ behavior: "smooth", block: "nearest" }});
    }}
  }});
}});

document.querySelectorAll("#chartRangeGroup .seg-btn[data-crange]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    chartRangeHours = Number(btn.dataset.crange) || 0;
    document.querySelectorAll("#chartRangeGroup .seg-btn").forEach(b => b.classList.toggle("active", b === btn));
    if (window._activeInspectorItem) drawDynamicsChart(window._activeInspectorItem);
  }});
}});
document.querySelectorAll("#chartModeGroup .seg-btn[data-cmode]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    chartDisplayMode = btn.dataset.cmode || "auto";
    document.querySelectorAll("#chartModeGroup .seg-btn").forEach(b => b.classList.toggle("active", b === btn));
    if (window._activeInspectorItem) drawDynamicsChart(window._activeInspectorItem);
  }});
}});
document.getElementById("chartClipBtn")?.addEventListener("click", e => {{
  chartClipOutliers = !chartClipOutliers;
  e.currentTarget.classList.toggle("active", chartClipOutliers);
  if (window._activeInspectorItem) drawDynamicsChart(window._activeInspectorItem);
}});

renderTable();

(function initLiveTelemetryOverlay() {{
  let lastTs = 0;
  const SESSION_LIVE_KEY = "gb_live_manual_payload_v2";
  const LIVE_ENDPOINTS = [
    "https://goblin-broker-telemetry.d-remesnik-au.workers.dev/live_telemetry.json",
    "../live_telemetry.json",
    "./live_telemetry.json"
  ];
  const TOOLTIPS_ENDPOINT = "https://goblin-broker-telemetry.d-remesnik-au.workers.dev/tooltips.json";
  const pullLiveTooltips = async () => {{
    if (!location.protocol.startsWith("http")) return;
    try {{
      const res = await fetch(TOOLTIPS_ENDPOINT + "?t=" + Math.floor(Date.now() / 60000), {{ cache: "no-store" }});
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.tooltips && typeof data.tooltips === "object") {{
        Object.assign(LIVE_TOOLTIPS, data.tooltips);
      }}
    }} catch (_e) {{}}
  }};
  pullLiveTooltips();

  // 1. Seed immediately from embedded local build snapshot or sessionStorage
  try {{
    const savedRaw = sessionStorage.getItem(SESSION_LIVE_KEY);
    const savedParsed = savedRaw ? JSON.parse(savedRaw) : null;
    if (savedParsed && savedParsed.items && (!INITIAL_LIVE_TELEMETRY || (savedParsed.updated_ts || 0) >= (INITIAL_LIVE_TELEMETRY.updated_ts || 0))) {{
      lastTs = savedParsed.updated_ts || 0;
      applyTelemetryPayload(savedParsed, "ИМПОРТ СЕССИИ");
    }} else if (INITIAL_LIVE_TELEMETRY && INITIAL_LIVE_TELEMETRY.items) {{
      lastTs = INITIAL_LIVE_TELEMETRY.updated_ts || 0;
      applyTelemetryPayload(INITIAL_LIVE_TELEMETRY, "ЛОКАЛЬНЫЙ СНИМОК");
    }}
  }} catch (_e) {{}}

  const pullLive = async (forceToast) => {{
    if (!location.protocol.startsWith("http")) {{
      if (forceToast) {{
        const t = document.getElementById("toast");
        t.textContent = "При локальном открытии (file://) используйте «📋 Вставить GB_LIVE_V2» или «📂 Загрузить JSON»";
        t.classList.add("show");
        setTimeout(() => t.classList.remove("show"), 2800);
      }}
      return;
    }}
    try {{
      let payload = null;
      let usedCloud = false;
      for (const ep of LIVE_ENDPOINTS) {{
        try {{
          const res = await fetch(ep + "?_cb=" + Date.now(), {{ cache: "no-store" }});
          if (!res.ok) continue;
          const data = await res.json();
          if (data && data.items && Object.keys(data.items).length > 0) {{
            payload = data;
            usedCloud = ep.startsWith("https://");
            break;
          }}
        }} catch (_) {{}}
      }}
      if (!payload || !payload.items) return;
      if (!forceToast && payload.updated_ts && payload.updated_ts < lastTs) return;
      if (!forceToast && payload.updated_ts && payload.updated_ts === lastTs && LIVE_ROWS.length > 0) return;
      lastTs = payload.updated_ts || Math.floor(Date.now() / 1000);
      applyTelemetryPayload(payload, usedCloud ? "CLOUDFLARE LIVE" : "LIVE JSON");
      if (forceToast) {{
        const t = document.getElementById("toast");
        t.textContent = `Обновлено: ${{Object.keys(payload.items).length}} позиций из облачной телеметрии!`;
        t.classList.add("show");
        setTimeout(() => t.classList.remove("show"), 2200);
      }}
    }} catch (_e) {{}}
  }};

  document.getElementById("onlyLiveBtn")?.addEventListener("click", () => {{
    onlyLive = !onlyLive;
    document.getElementById("onlyLiveBtn")?.classList.toggle("active", onlyLive);
    if (onlyLive && currentView !== "ALL" && currentView !== "overview") currentView = "ALL";
    renderLimit = 200;
    renderTable();
  }});
  document.getElementById("addonLiveBadge")?.addEventListener("click", () => {{
    setActiveView("live_scan", "Игровой скан (LIVE)");
  }});
  document.getElementById("liveRefreshCloudBtn")?.addEventListener("click", () => pullLive(true));

  // Paste modal & clipboard import (GB_LIVE_V2:... or raw JSON)
  const modal = document.getElementById("pasteModalBackdrop");
  const modalInput = document.getElementById("pasteModalInput");
  const closeModal = () => modal?.classList.remove("open");
  document.getElementById("pasteModalCloseBtn")?.addEventListener("click", closeModal);
  document.getElementById("pasteModalCancelBtn")?.addEventListener("click", closeModal);
  modal?.addEventListener("click", e => {{ if (e.target === modal) closeModal(); }});

  document.getElementById("livePasteBtn")?.addEventListener("click", async () => {{
    if (navigator.clipboard && navigator.clipboard.readText) {{
      try {{
        const clipTxt = await navigator.clipboard.readText();
        if (clipTxt && (clipTxt.trim().startsWith("GB_LIVE_V2:") || clipTxt.trim().startsWith("{{"))) {{
          const parsed = parseRawTelemetryString(clipTxt);
          lastTs = parsed.updated_ts || Math.floor(Date.now() / 1000);
          try {{ sessionStorage.setItem(SESSION_LIVE_KEY, JSON.stringify(parsed)); }} catch (_e) {{}}
          applyTelemetryPayload(parsed, "БУФЕР CTRL+C");
          const t = document.getElementById("toast");
          t.textContent = `Импортировано ${{Object.keys(parsed.items).length}} позиций прямо из буфера обмена!`;
          t.classList.add("show");
          setTimeout(() => t.classList.remove("show"), 2400);
          return;
        }}
      }} catch (_e) {{}}
    }}
    if (modalInput) modalInput.value = "";
    modal?.classList.add("open");
    setTimeout(() => modalInput?.focus(), 40);
  }});

  document.getElementById("pasteModalApplyBtn")?.addEventListener("click", () => {{
    try {{
      const parsed = parseRawTelemetryString(modalInput?.value || "");
      lastTs = parsed.updated_ts || Math.floor(Date.now() / 1000);
      try {{ sessionStorage.setItem(SESSION_LIVE_KEY, JSON.stringify(parsed)); }} catch (_e) {{}}
      applyTelemetryPayload(parsed, "БУФЕР CTRL+C");
      closeModal();
      const t = document.getElementById("toast");
      t.textContent = `Успешно загружено ${{Object.keys(parsed.items).length}} позиций из пакета!`;
      t.classList.add("show");
      setTimeout(() => t.classList.remove("show"), 2400);
    }} catch (err) {{
      const t = document.getElementById("toast");
      t.textContent = "Ошибка разбора JSON / GB_LIVE_V2 — проверьте скопированную строку";
      t.classList.add("show");
      setTimeout(() => t.classList.remove("show"), 2600);
    }}
  }});

  document.getElementById("liveFileInput")?.addEventListener("change", e => {{
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {{
      try {{
        const parsed = parseRawTelemetryString(String(reader.result || ""));
        lastTs = parsed.updated_ts || Math.floor(Date.now() / 1000);
        try {{ sessionStorage.setItem(SESSION_LIVE_KEY, JSON.stringify(parsed)); }} catch (_e) {{}}
        applyTelemetryPayload(parsed, "ФАЙЛ JSON");
        const t = document.getElementById("toast");
        t.textContent = `Загружен файл ${{file.name}} (${{Object.keys(parsed.items).length}} поз.)!`;
        t.classList.add("show");
        setTimeout(() => t.classList.remove("show"), 2400);
      }} catch (_err) {{
        const t = document.getElementById("toast");
        t.textContent = "Не удалось прочитать JSON телеметрии";
        t.classList.add("show");
        setTimeout(() => t.classList.remove("show"), 2400);
      }}
      e.target.value = "";
    }};
    reader.readAsText(file, "utf-8");
  }});

  if (location.protocol.startsWith("http")) {{
    pullLive(false);
    setInterval(() => pullLive(false), 60000);
  }}
}})();

if (location.protocol.startsWith("http")) {{
  const curMeta = document.querySelector('meta[name="app-build"]')?.content || "";
  const checkFresh = async () => {{
    try {{
      const res = await fetch(location.pathname + "?_cb=" + Date.now(), {{ cache: "no-store" }});
      if (!res.ok) return;
      const htmlTxt = await res.text();
      const m = htmlTxt.match(/<meta\s+name="app-build"\s+content="([^"]+)"/i);
      if (m && m[1] && curMeta && m[1] !== curMeta) {{
        const u = new URL(location.href);
        u.searchParams.set("v", m[1].replace(/[^a-zA-Z0-9._-]/g, ""));
        location.replace(u.toString());
      }}
    }} catch (_e) {{}}
  }};
  setTimeout(checkFresh, 2500);
  setInterval(checkFresh, 300000);
}}
// --- 3-PILLAR MCKINSEY INTELLIGENCE RENDERERS ---
function jumpToItemById(itemId) {{
  const it = ITEMS.find(x => Number(x.item_id) === Number(itemId));
  if (!it) return;
  const targetView = (it.profession && it.profession !== "—" && document.querySelector(`.nav-btn[data-view="${{it.profession}}"]`))
    ? it.profession : "ALL";
  setActiveView(targetView, targetView === "ALL" ? "Весь рынок" : targetView);
  const sec = document.getElementById("inspectorSection");
  if (sec && sec.classList.contains("dock-collapsed")) {{
    sec.classList.remove("dock-collapsed");
    const b = document.getElementById("toggleDockBtn");
    if (b) b.textContent = "▲ Свернуть панель";
  }}
  drawDynamicsChart(it);
  tbody.querySelectorAll("tr.selected-row").forEach(x => x.classList.remove("selected-row"));
  tbody.querySelector(`tr[data-id="${{it.item_id}}"]`)?.classList.add("selected-row");
  window.scrollTo({{ top: 0, behavior: "smooth" }});
}}

function renderMacroPulse() {{
  const m = INTEL && INTEL.macro ? INTEL.macro : null;
  const kpiEl = document.getElementById("hourlyKpiGrid");
  const stripEl = document.getElementById("sectorMomentumStrip");
  if (!m || !kpiEl) return;

  const idxSign = m.price_index_7d > 0 ? "+" : "";
  const idxCol = m.regime_tone === "pos" ? "#34D399" : m.regime_tone === "neg" ? "#FB7185" : "#38BDF8";
  const topSec = (m.sectors && m.sectors.length) ? m.sectors[0] : null;
  const botSec = (m.sectors && m.sectors.length > 1) ? m.sectors[m.sectors.length - 1] : null;

  kpiEl.innerHTML = `
    <div class="card">
      <div class="card-label">Индекс цен сервера (7д)</div>
      <div class="card-val" style="color:${{idxCol}};">${{idxSign}}${{m.price_index_7d}}%</div>
      <div class="card-sub">${{m.regime}}</div>
    </div>
    <div class="card">
      <div class="card-label">Ширина рынка (Breadth)</div>
      <div class="card-val" style="font-size:18px;">
        <span style="color:#34D399;">▲ ${{m.breadth_up_pct}}%</span>
        <span style="color:var(--muted);font-size:13px;margin:0 4px;">/</span>
        <span style="color:#FB7185;">▼ ${{m.breadth_down_pct}}%</span>
      </div>
      <div class="breadth-bar"><div class="breadth-up" style="width:${{m.breadth_up_pct}}%;"></div><div class="breadth-dn" style="width:${{m.breadth_down_pct}}%;"></div></div>
    </div>
    <div class="card">
      <div class="card-label">Окна входа (Дно vs Пик)</div>
      <div class="card-val" style="font-size:18px;">
        <span style="color:#34D399;">${{m.at_floor_cnt}}</span> <span style="font-size:12px;color:var(--muted);font-weight:500;">на дне</span>
        <span style="color:var(--muted);margin:0 4px;">·</span>
        <span style="color:#FBBF24;">${{m.at_peak_cnt}}</span> <span style="font-size:12px;color:var(--muted);font-weight:500;">на пике</span>
      </div>
      <div class="card-sub">Ликвидные позиции у P20 / P80 за 7д</div>
    </div>
    <div class="card">
      <div class="card-label">Лидер / Аутсайдер сектора</div>
      <div class="card-val" style="font-size:16px;color:#34D399;">${{topSec ? topSec.name + ' (' + (topSec.avg_trend > 0 ? '+' : '') + topSec.avg_trend + '%)' : '—'}}</div>
      <div class="card-sub">${{botSec ? 'Аутсайдер: ' + botSec.name + ' (' + (botSec.avg_trend > 0 ? '+' : '') + botSec.avg_trend + '%)' : '—'}}</div>
    </div>
  `;

  if (stripEl && Array.isArray(m.sectors)) {{
    stripEl.innerHTML = m.sectors.slice(0, 8).map(s => {{
      const col = s.avg_trend >= 2 ? "#34D399" : s.avg_trend <= -2 ? "#FB7185" : "#94A3B8";
      const sgn = s.avg_trend > 0 ? "+" : "";
      return `
        <div class="sec-pill" data-secjump="${{s.name.replace(/"/g, '&quot;')}}">
          <div class="sec-pill-top">
            <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${{s.name}}</span>
            <span class="mono" style="color:${{col}};flex-shrink:0;">${{sgn}}${{s.avg_trend}}%</span>
          </div>
          <div class="sec-pill-sub">${{s.cnt}} ликв. · <span style="color:#34D399;">${{s.floor_cnt}} на дне</span></div>
        </div>
      `;
    }}).join("");
    stripEl.querySelectorAll(".sec-pill[data-secjump]").forEach(el => {{
      el.addEventListener("click", () => {{
        const nm = el.dataset.secjump;
        const navExists = document.querySelector(`.nav-btn[data-view="${{nm}}"]`);
        setActiveView(navExists ? nm : "ALL", navExists ? nm : "Весь рынок");
      }});
    }});
  }}
}}

document.getElementById("openMapLink")?.addEventListener("click", e => {{
  e.preventDefault();
  setActiveView("heatmap", "Карта рынка");
}});

function renderSellGauge(ease, ttsLbl, tier, isLive) {{
  const col = tier === "instant" ? "#34D399" : tier === "fast" ? "#38BDF8" : tier === "med" ? "#F59E0B" : "#FB7185";
  const ico = tier === "instant" ? "⚡" : tier === "fast" ? "●" : tier === "med" ? "◐" : "○";
  const tip = isLive ? "По реальному LIVE-выкупу vDrain из аддона" : "Оценка по часовым снимкам API";
  return `<span class="sell-gauge" title="${{tip}} · Простота продажи: ${{ease}}/100">` +
    `<span class="sell-track"><span class="sell-fill" style="width:${{Math.max(10, Math.min(100, ease || 15))}}%;background:${{col}};"></span></span>` +
    `<span class="mono" style="font-size:11px;color:${{col}};font-weight:600;">${{ico}} ${{ttsLbl || '—'}}</span>` +
  `</span>`;
}}

let activeSniperTactic = (INTEL && INTEL.sniper && INTEL.sniper.counts && INTEL.sniper.counts.live_dips > 0) ? "live_dips" : "all";
const TACTIC_META = {{
  all: {{ title: "Все тактики", icon: "🎯", desc: "Общий рейтинг лучших снайп-позиций по EV-скору", col: "#38BDF8" }},
  live_dips: {{ title: "LIVE-Просадки", icon: "🔥", desc: "Живой скан аддона: реальные шт/мин, размер рынка (з/ч), частота и длительность просадок.", col: "#34D399" }},
  micro_flip: {{ title: "Микро-Флип", icon: "⚡", desc: "Высокий оборот + дневная волна ≥10%. Быстрый возврат золота (1–4ч).", col: "#38BDF8" }},
  wall_reset: {{ title: "Сброс стены", icon: "🧱", desc: "Цена на АХ сильно ниже P25/p2. Выкуп тонкой стенки и релист на P25.", col: "#F59E0B" }},
  swing_dip: {{ title: "Свинг / Дно 7д", icon: "📉", desc: "Товар на 7-дневном дне (P20) с доказанным отскоком к P80.", col: "#C084FC" }},
  floor_zero_risk: {{ title: "Вендор / DE-Пол", icon: "🛡", desc: "Цена ниже вендора или распыла — 0% риска убытка.", col: "#94A3B8" }},
}};

let sniperSortKey = "units_per_min";
let sniperSortDir = -1;

function renderSniperHub() {{
  const sn = INTEL && INTEL.sniper ? INTEL.sniper : null;
  const macro = INTEL && INTEL.macro ? INTEL.macro : null;
  if (!sn) return;

  // 1. Global 24h Local-Time Clock
  const barsEl = document.getElementById("sniperGlobalBars");
  const verdEl = document.getElementById("sniperClockVerdict");
  if (barsEl && macro && Array.isArray(macro.hourly_global)) {{
    const tzOffMin = -new Date().getTimezoneOffset();
    const tzOffH = Math.round(tzOffMin / 60);
    const localVals = new Array(24).fill(0);
    for (let uh = 0; uh < 24; uh++) {{
      const lh = ((uh + tzOffH) % 24 + 24) % 24;
      localVals[lh] = macro.hourly_global[uh] || 0;
    }}
    const mn = Math.min(...localVals), mx = Math.max(...localVals), sp = Math.max(0.5, mx - mn);
    let bestBuy = 0, bestSell = 0;
    localVals.forEach((v, h) => {{ if (v < localVals[bestBuy]) bestBuy = h; if (v > localVals[bestSell]) bestSell = h; }});
    const nowH = new Date().getHours();
    const pad2 = n => String(n).padStart(2, "0");

    barsEl.innerHTML = localVals.map((v, h) => {{
      const pct = Math.max(12, Math.round(((v - mn) / sp) * 100));
      let bg = "rgba(148,163,184,0.28)";
      if (h === bestBuy || v <= mn + sp * 0.22) bg = "rgba(16,185,129,0.78)";
      else if (h === bestSell || v >= mx - sp * 0.22) bg = "rgba(245,158,11,0.78)";
      const ring = h === nowH ? "box-shadow:0 0 0 1.5px #38BDF8;" : "";
      return `<div class="gh-bar" style="height:${{pct}}%;background:${{bg}};${{ring}}" title="${{pad2(h)}}:00 (местн.): ${{v > 0 ? '+' : ''}}${{v.toFixed(1)}}% к 7д медиане"></div>`;
    }}).join("");

    if (verdEl) {{
      verdEl.innerHTML = `Лучшее окно снайпа/закупа: <b style="color:#34D399;">${{pad2(bestBuy)}}:00 (${{localVals[bestBuy].toFixed(1)}}%)</b> · Пик цен для продажи: <b style="color:#FBBF24;">${{pad2(bestSell)}}:00 (+${{localVals[bestSell].toFixed(1)}}%)</b> · Сейчас: <b style="color:#38BDF8;">${{pad2(nowH)}}:00</b>`;
    }}
  }}

  // 2. 5 Tactical Playbook Cards
  const cardsEl = document.getElementById("sniperTacticCards");
  if (cardsEl) {{
    const order = ["live_dips", "micro_flip", "wall_reset", "swing_dip", "floor_zero_risk"];
    cardsEl.innerHTML = order.map(k => {{
      const m = TACTIC_META[k];
      const cnt = (sn.counts && sn.counts[k]) || 0;
      const act = activeSniperTactic === k ? "active" : "";
      return `
        <div class="tactic-card ${{act}}" data-stactic="${{k}}">
          <div class="tactic-title">
            <span>${{m.icon}} ${{m.title}}</span>
            <span class="mono" style="color:${{m.col}};font-size:13px;">${{cnt}}</span>
          </div>
          <div class="tactic-desc">${{m.desc}}</div>
        </div>
      `;
    }}).join("");
    cardsEl.querySelectorAll(".tactic-card[data-stactic]").forEach(c => {{
      c.addEventListener("click", () => {{
        const t = c.dataset.stactic;
        activeSniperTactic = (activeSniperTactic === t) ? "all" : t;
        renderSniperHub();
      }});
    }});
  }}

  // 3. Sniper Playbook Table (default sorted by units_per_min = шт/м DESC)
  const bodyEl = document.getElementById("sniperHubBody");
  if (!bodyEl) return;
  const rows = (sn.rows || [])
    .filter(r => activeSniperTactic === "all" || r.tactic === activeSniperTactic)
    .sort((a, b) => ((Number(a[sniperSortKey]) || 0) - (Number(b[sniperSortKey]) || 0)) * sniperSortDir);
  document.querySelectorAll("#sniperHubTable th[data-ssort]").forEach(th => {{
    const k = th.dataset.ssort;
    const base = th.textContent.replace(/\s*[▲▼]$/, "");
    th.classList.toggle("active-sort", k === sniperSortKey);
    th.textContent = k === sniperSortKey ? `${{base}} ${{sniperSortDir < 0 ? '▼' : '▲'}}` : base;
  }});

  if (!rows.length) {{
    bodyEl.innerHTML = `<tr><td colspan="9" style="text-align:center;color:var(--muted);padding:24px;">По выбранной тактике сейчас нет активных позиций — кликните по карточке ещё раз, чтобы показать все.</td></tr>`;
    return;
  }}

  const tzOffH = Math.round(-new Date().getTimezoneOffset() / 60);
  const pad2H = n => String(((n + tzOffH) % 24 + 24) % 24).padStart(2, "0");

  bodyEl.innerHTML = rows.map(r => {{
    const m = TACTIC_META[r.tactic] || TACTIC_META.all;
    const iconTag = r.icon ? `<img class="item-icon" src="${{r.icon}}" loading="lazy" alt="" />` : "";
    const qCls = r.quality ? `q-${{r.quality}}` : "";
    const upm = r.units_per_min >= 10 ? r.units_per_min.toFixed(1) : r.units_per_min.toFixed(2);
    const liveTag = r.is_live_vel ? `<span class="live-mini-pill">LIVE</span>` : "";
    const ghrTxt = r.market_gold_hr >= 1 ? `${{Math.round(r.market_gold_hr)}} з/ч` : `${{(r.market_gold_hr || 0).toFixed(1)}} з/ч`;
    const knifeTag = r.falling_knife
      ? `<span class="badge sig-bad" style="margin-left:5px;font-size:9.5px;padding:1px 5px;" title="Тренд ${{r.trend_pct}}% — лимит автоматически углублён">⚠ Нож ${{r.trend_pct}}%</span>`
      : "";
    const compBadge = r.comp_tier === "low"
      ? `<span style="color:#34D399;font-size:10.5px;margin-left:5px;" title="Высокий WinRate / долго живут просадки — низкая конкуренция">🟢 Свободно</span>`
      : r.comp_tier === "bots"
      ? `<span style="color:#FB7185;font-size:10.5px;margin-left:5px;" title="Низкий WinRate или мгновенный выкуп ботами">🔴 Боты</span>`
      : "";

    let dipCell = `<span style="color:var(--muted);font-size:11px;">${{r.why}}</span>${{compBadge}}`;
    if (r.dips > 0) {{
      const pDepth = r.dip_depth > 0 ? `<span style="color:#FBBF24;margin-left:4px;">-${{r.dip_depth}}%</span>` : "";
      const pDur = r.dip_dur > 0 ? `<span style="color:#94A3B8;margin-left:4px;" title="Среднее время жизни просадки">⏱${{r.dip_dur}}с</span>` : "";
      const pWr = r.win_rate !== null && r.win_rate !== undefined ? `<span style="color:${{r.win_rate >= 60 ? '#34D399' : '#38BDF8'}};margin-left:4px;font-weight:700;">WR ${{r.win_rate}}%</span>` : "";
      dipCell = `<div><span class="mono" style="font-size:11.5px;"><b style="color:#E2E8F0;">${{r.dips}}</b> прос.${{pDepth}}${{pDur}}${{pWr}}</span>${{compBadge}}</div>`;
    }}

    const exitTxt = (r.exit_kind === "hold_peak" && r.sell_h !== null)
      ? `⏳ До ${{pad2H(r.sell_h)}}:00`
      : (r.exit_lbl || "📌 Релист на P25");
    const exitCol = r.exit_kind === "craft" ? "#C084FC" : r.exit_kind === "fast_p2" ? "#34D399" : r.exit_kind === "hold_peak" ? "#FBBF24" : "#94A3B8";
    const evCol = r.ev_gold_hr >= 25 ? "#34D399" : r.ev_gold_hr >= 5 ? "#38BDF8" : "#94A3B8";

    const evTip = `<b>Расчёт EV (з/ч) — ${{r.name_ru.replace(/"/g, '&quot;')}}</b><br>` +
      `• Просадок/ч: <b>${{r.dips_per_hr ?? '—'}}</b><br>` +
      `• Профит за 1 клик (×${{r.est_lot_qty}}): <b>+${{fmtCopper(r.deal_profit)}}</b><br>` +
      `• WinRate: <b>${{r.wr_eff_pct ?? 55}}%</b>${{r.win_rate == null ? ' (баз.)' : ' (LIVE)'}}<br>` +
      `• Коэф. сбыта (TTS): <b>×${{r.tts_mult ?? 1}}</b> (${{r.tts_lbl}})<br>` +
      `• Защита от ножа: <b>×${{r.knife_mult ?? 1}}</b> (тренд ${{r.trend_pct > 0 ? '+' : ''}}${{r.trend_pct}}%)<br>` +
      `<div style='margin-top:4px;padding-top:4px;border-top:1px solid rgba(148,163,184,0.2);color:#34D399;font-weight:700;'>Итого: ${{r.ev_gold_hr >= 1 ? r.ev_gold_hr.toFixed(1) : r.ev_gold_hr.toFixed(2)}} з/ч на 1 слот</div>`;
    const volTip = `<b>Оборот рынка — ${{r.name_ru.replace(/"/g, '&quot;')}}</b><br>` +
      `• Скорость выкупа: <b>${{upm}} шт/мин</b> (${{r.is_live_vel ? 'живой vDrain из аддона' : 'оценка по снимкам API'}})<br>` +
      `• Денежный объём рынка: <b>${{ghrTxt}}</b> (все покупки сервера в час)<br>` +
      `• Сейчас на АХ: <b>${{r.avail}} шт.</b> (${{r.liquidity}})`;
    const capTip = `<b>Умный лимит — ${{fmtCopper(r.smart_cap)}}</b><br>` +
      `• Текущий мин. АХ: <b>${{fmtCopper(r.cur_min)}}</b><br>` +
      `• Цель продажи: <b>${{fmtCopper(r.target_sell)}}</b><br>` +
      `• Чистая маржа/шт (-5% АХ): <b>+${{fmtCopper(r.net_margin)}} (+${{r.margin_pct}}%)</b>` +
      `${{r.falling_knife ? '<br><span style=\"color:#FB7185;\">⚠ Активна защита от падающего ножа (лимит углублён).</span>' : ''}}`;

    return `
      <tr data-jump-id="${{r.item_id}}" style="cursor:pointer;">
        <td><span class="item-cell">${{iconTag}}<span style="display:inline-flex;flex-direction:column;min-width:0;"><span class="item-name-txt ${{qCls}}" style="max-width:205px;">${{r.name_ru}}</span><span style="font-size:10px;color:${{m.col}};">${{m.icon}} ${{m.title}}${{knifeTag}}</span></span></span></td>
        <td class="mono num" data-mtip="${{evTip.replace(/"/g, '&quot;')}}"><span class="has-mtip"><b style="color:${{evCol}};font-size:13px;">${{r.ev_gold_hr >= 1 ? r.ev_gold_hr.toFixed(1) : r.ev_gold_hr.toFixed(2)}}</b> <span style="color:var(--muted);font-size:10px;">з/ч</span></span></td>
        <td class="mono num" data-mtip="${{volTip.replace(/"/g, '&quot;')}}"><div><b>${{upm}}</b> <span style="color:var(--muted);font-size:10px;">шт/м</span>${{liveTag}}</div><div style="font-size:10px;color:#94A3B8;">${{ghrTxt}}</div></td>
        <td>${{dipCell}}</td>
        <td>${{renderSellGauge(r.sell_ease, r.tts_lbl, r.tts_tier, r.is_live_vel)}}</td>
        <td class="mono num" style="color:#38BDF8;font-weight:700;" data-mtip="${{capTip.replace(/"/g, '&quot;')}}"><span class="has-mtip">${{fmtCoinsHtml(r.smart_cap)}}</span></td>
        <td class="mono num"><div><b class="pos">+${{fmtCoinsHtml(r.deal_profit)}}</b> <span style="font-size:10px;color:var(--muted);">×${{r.est_lot_qty}}</span></div><div style="font-size:10px;color:#94A3B8;">+${{r.margin_pct}}% / шт</div></td>
        <td style="font-size:11.5px;font-weight:600;color:${{exitCol}};white-space:nowrap;" title="${{r.craft_target ? 'Сырьё для прибыльного крафта: ' + r.craft_target : exitTxt}}">${{exitTxt}}</td>
        <td><button class="btn" data-snipe-copy="${{r.item_id}}=${{r.smart_cap}}" style="padding:3px 7px;font-size:11px;color:#FBBF24;border-color:rgba(245,158,11,0.35);" title="Скопировать лимит в ForeverSniper">📋</button></td>
      </tr>
    `;
  }}).join("");

  bodyEl.querySelectorAll("tr[data-jump-id]").forEach(tr => {{
    tr.addEventListener("click", () => jumpToItemById(tr.dataset.jumpId));
  }});
  bodyEl.querySelectorAll("button[data-snipe-copy]").forEach(b => {{
    b.addEventListener("click", ev => {{
      ev.stopPropagation();
      navigator.clipboard?.writeText(`# GoblinBroker:Forever\\n${{b.dataset.snipeCopy}}`);
      showToastMsg("Лимит скопирован для ForeverSniper!");
    }});
  }});
}}

document.querySelectorAll("#sniperHubTable th[data-ssort]").forEach(th => {{
  th.addEventListener("click", () => {{
    const k = th.dataset.ssort;
    if (sniperSortKey === k) sniperSortDir = -sniperSortDir;
    else {{ sniperSortKey = k; sniperSortDir = -1; }}
    renderSniperHub();
  }});
}});

document.getElementById("sniperExportTop20Btn")?.addEventListener("click", () => {{
  const sn = INTEL && INTEL.sniper ? INTEL.sniper : null;
  if (!sn) return;
  const best20 = [...(sn.rows || [])]
    .filter(r => !r.falling_knife && r.comp_tier !== "bots" && r.units_per_min > 0)
    .sort((a, b) => (b.units_per_min - a.units_per_min) || (b.ev_gold_hr - a.ev_gold_hr))
    .slice(0, 20);
  if (!best20.length) return;
  const out = "# GoblinBroker:Forever\\n" + best20.map(r => `${{r.item_id}}=${{r.smart_cap}}`).join(";");
  navigator.clipboard?.writeText(out);
  showToastMsg(`Скопирован Топ-${{best20.length}} Watchlist (макс. шт/м, без падающих ножей и бот-гонки)!`, 2600);
}});

document.getElementById("sniperExportActiveBtn")?.addEventListener("click", () => {{
  const sn = INTEL && INTEL.sniper ? INTEL.sniper : null;
  if (!sn) return;
  const rows = (sn.rows || []).filter(r => activeSniperTactic === "all" || r.tactic === activeSniperTactic).slice(0, 50);
  if (!rows.length) return;
  const out = "# GoblinBroker:Forever\\n" + rows.map(r => `${{r.item_id}}=${{r.smart_cap}}`).join(";");
  navigator.clipboard?.writeText(out);
  showToastMsg(`Скопировано ${{rows.length}} умных лимитов (${{(TACTIC_META[activeSniperTactic] || TACTIC_META.all).title}})!`);
}});

let activeProfSubTab = "ranking";
function renderProfHub() {{
  const pr = INTEL && INTEL.professions ? INTEL.professions : null;
  if (!pr) return;

  // 1. Profession Ranking Cards
  const gridEl = document.getElementById("profRankGrid");
  if (gridEl) {{
    gridEl.innerHTML = (pr.ranking || []).map((p, idx) => `
      <div class="prof-rank-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <span style="font-size:13.5px;font-weight:700;">#${{idx + 1}} ${{p.profession}}</span>
          <span class="badge" style="background:rgba(15,23,42,0.85);color:#E2E8F0;border:1px solid var(--border-strong);">${{p.verdict}}</span>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:baseline;margin-top:2px;gap:6px;">
          <span class="meta" style="white-space:nowrap;">Потенциал / день:</span>
          <span class="mono pos" style="font-size:14.5px;white-space:nowrap;">${{fmtCoinsHtml(p.daily_gold)}}</span>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:11.5px;color:var(--muted);">
          <span>Профитных рецептов: <b style="color:var(--text);">${{p.profitable_cnt}}</b></span>
          <span>Мед. ROI: <b style="color:#34D399;">+${{p.median_roi}}%</b></span>
        </div>
        <div style="font-size:11.5px;padding-top:6px;border-top:1px solid var(--border);display:flex;justify-content:space-between;gap:6px;cursor:pointer;" data-jump-id="${{p.best_id}}">
          <span style="color:var(--accent);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">★ ${{p.best_name}}</span>
          <span class="mono pos" style="flex-shrink:0;">+${{fmtCoinsHtml(p.best_profit)}}</span>
        </div>
      </div>
    `).join("");
    gridEl.querySelectorAll("[data-jump-id]").forEach(el => {{
      el.addEventListener("click", () => jumpToItemById(el.dataset.jumpId));
    }});
  }}

  // 2. Top-50 Realistic Gold/Day Crafts
  const tcBody = document.getElementById("profTopCraftsBody");
  if (tcBody) {{
    tcBody.innerHTML = (pr.top_crafts || []).map(r => {{
      const iconTag = r.icon ? `<img class="item-icon" src="${{r.icon}}" loading="lazy" alt="" />` : "";
      const qCls = r.quality ? `q-${{r.quality}}` : "";
      const upm = (r.units_per_min || 0) >= 10 ? r.units_per_min.toFixed(1) : (r.units_per_min || 0).toFixed(2);
      const liveTag = r.is_live_vel ? `<span class="live-mini-pill">LIVE</span>` : "";
      return `
        <tr data-jump-id="${{r.item_id}}" style="cursor:pointer;">
          <td><span class="item-cell">${{iconTag}}<span class="item-name-txt ${{qCls}}" style="max-width:250px;">${{r.name_ru}}</span></span></td>
          <td style="color:var(--muted);font-size:12px;">${{r.profession}}</td>
          <td class="mono num" style="color:var(--muted);">${{fmtCoinsHtml(r.cost)}}</td>
          <td class="mono num pos">+${{fmtCoinsHtml(r.profit)}} <span class="roi-chip roi-pos">+${{r.roi}}%</span></td>
          <td class="mono num"><b>${{upm}}</b> <span style="color:var(--muted);font-size:10.5px;">шт/м</span>${{liveTag}}</td>
          <td>${{renderSellGauge(r.sell_ease, r.tts_lbl, r.tts_tier, r.is_live_vel)}}</td>
          <td class="mono num">${{r.is_cd ? r.est_daily + ' шт/д <span style="color:#F59E0B;font-size:10px;">(КД)</span>' : '~' + r.est_daily + ' шт/д'}}</td>
          <td class="mono num pos" style="font-weight:700;">${{fmtCoinsHtml(r.daily_gold)}}</td>
        </tr>
      `;
    }}).join("");
    tcBody.querySelectorAll("tr[data-jump-id]").forEach(tr => {{
      tr.addEventListener("click", () => jumpToItemById(tr.dataset.jumpId));
    }});
  }}

  // 3. Disenchanting Matrices (Craft -> DE & AH -> DE)
  const dcBody = document.getElementById("deCraftBody");
  const dcCnt = document.getElementById("deCraftCount");
  if (dcCnt) dcCnt.textContent = `Найдено: ${{(pr.de_craft || []).length}}`;
  if (dcBody) {{
    const list = pr.de_craft || [];
    dcBody.innerHTML = list.length ? list.map(r => {{
      const iconTag = r.icon ? `<img class="item-icon" src="${{r.icon}}" loading="lazy" alt="" />` : "";
      return `
        <tr data-jump-id="${{r.item_id}}" style="cursor:pointer;">
          <td><span class="item-cell">${{iconTag}}<span class="item-name-txt q-${{r.quality}}" style="max-width:250px;">${{r.name_ru}}</span></span></td>
          <td style="color:var(--muted);font-size:12px;">${{r.profession}}</td>
          <td class="mono num" style="color:var(--muted);">${{r.ilvl}}</td>
          <td style="font-size:12px;color:#C084FC;">✨ ${{r.yield_lbl}}</td>
          <td class="mono num">${{fmtCoinsHtml(r.craft_cost)}}</td>
          <td class="mono num" style="color:#38BDF8;">${{fmtCoinsHtml(r.de_ev)}}</td>
          <td class="mono num pos">+${{fmtCoinsHtml(r.net_profit)}} <span class="roi-chip roi-pos">+${{r.roi}}%</span></td>
        </tr>
      `;
    }}).join("") : `<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:18px;">Сейчас нет прибыльных рецептов «Крафт → Распыл» выше +5с после 5% АХ.</td></tr>`;
    dcBody.querySelectorAll("tr[data-jump-id]").forEach(tr => tr.addEventListener("click", () => jumpToItemById(tr.dataset.jumpId)));
  }}

  const daBody = document.getElementById("deAhBody");
  const daCnt = document.getElementById("deAhCount");
  if (daCnt) daCnt.textContent = `Найдено: ${{(pr.de_ah || []).length}}`;
  if (daBody) {{
    const list = pr.de_ah || [];
    daBody.innerHTML = list.length ? list.map(r => {{
      const iconTag = r.icon ? `<img class="item-icon" src="${{r.icon}}" loading="lazy" alt="" />` : "";
      return `
        <tr data-jump-id="${{r.item_id}}" style="cursor:pointer;">
          <td><span class="item-cell">${{iconTag}}<span class="item-name-txt q-${{r.quality}}" style="max-width:260px;">${{r.name_ru}}</span></span></td>
          <td class="mono num" style="color:var(--muted);">${{r.ilvl}}</td>
          <td style="font-size:12px;color:#C084FC;">✨ ${{r.yield_lbl}}</td>
          <td class="mono num">${{fmtCoinsHtml(r.ah_min)}}</td>
          <td class="mono num" style="color:#38BDF8;">${{fmtCoinsHtml(r.de_ev)}}</td>
          <td class="mono num pos">+${{fmtCoinsHtml(r.net_profit)}} <span class="roi-chip roi-pos">+${{r.roi}}%</span></td>
          <td class="mono num" style="color:var(--muted);">${{r.avail}}</td>
        </tr>
      `;
    }}).join("") : `<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:18px;">Сейчас на АХ нет BoE-вещей дешевле их ожидаемой стоимости распыления (+5с).</td></tr>`;
    daBody.querySelectorAll("tr[data-jump-id]").forEach(tr => tr.addEventListener("click", () => jumpToItemById(tr.dataset.jumpId)));
  }}
}}

document.querySelectorAll("#profHubTabs .sub-tab-btn[data-ptab]").forEach(btn => {{
  btn.addEventListener("click", () => {{
    activeProfSubTab = btn.dataset.ptab;
    document.querySelectorAll("#profHubTabs .sub-tab-btn").forEach(b => b.classList.toggle("active", b === btn));
    document.getElementById("profPaneRanking")?.classList.toggle("hidden", activeProfSubTab !== "ranking");
    document.getElementById("profPaneDisenchant")?.classList.toggle("hidden", activeProfSubTab !== "disenchant");
    document.getElementById("profPaneCooldowns")?.classList.toggle("hidden", activeProfSubTab !== "cooldowns");
  }});
}});

// Global delegated rich Obsidian Glass tooltip for any [data-mtip] element
(() => {{
  const mt = document.getElementById("metricTooltip");
  if (!mt) return;
  let activeEl = null;
  document.addEventListener("mouseover", ev => {{
    const el = ev.target && ev.target.closest ? ev.target.closest("[data-mtip]") : null;
    if (!el || el === activeEl) return;
    activeEl = el;
    mt.innerHTML = el.dataset.mtip;
    mt.style.display = "block";
    mt.style.left = Math.min(window.innerWidth - 355, ev.clientX + 14) + "px";
    mt.style.top = Math.min(window.innerHeight - 210, ev.clientY + 14) + "px";
  }});
  document.addEventListener("mousemove", ev => {{
    if (!activeEl || mt.style.display === "none") return;
    mt.style.left = Math.min(window.innerWidth - 355, ev.clientX + 14) + "px";
    mt.style.top = Math.min(window.innerHeight - 210, ev.clientY + 14) + "px";
  }});
  document.addEventListener("mouseout", ev => {{
    if (!activeEl) return;
    const rel = ev.relatedTarget;
    if (!rel || !activeEl.contains(rel)) {{
      activeEl = null;
      mt.style.display = "none";
    }}
  }});
}})();

renderMacroPulse();

if (location.hash === "#map" || location.hash === "#heatmap") {{
  setActiveView("heatmap", "Карта рынка");
}} else if (location.hash === "#sniper") {{
  setActiveView("sniper_hub", "Снайп-Центр");
}} else if (location.hash === "#professions" || location.hash === "#prof") {{
  setActiveView("prof_hub", "Профессии и P&L");
}} else if (location.hash === "#de") {{
  setActiveView("prof_hub", "Профессии и P&L");
  document.querySelector('#profHubTabs .sub-tab-btn[data-ptab="disenchant"]')?.click();
}}
</script>
</body>
</html>
"""


def generate_dashboard_file(
    conn: sqlite3.Connection,
    output_path: str | Path = Path("data/dashboard.html"),
    *,
    house_id: int | None = 113,
    hours_back: int = 24,
) -> Path:
    """Build current snapshot analytics and overwrite self-contained HTML dashboard."""
    data = build_dashboard_data(conn, house_id=house_id, hours_back=hours_back)
    out = Path(output_path)
    for cand in (out.parent / "live_telemetry.json", Path("data/live_telemetry.json")):
        if cand.is_file():
            try:
                parsed_live = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(parsed_live, dict) and isinstance(parsed_live.get("items"), dict):
                    data["initial_live"] = parsed_live
                    break
            except Exception:
                pass
    html_text = render_dashboard_html(data)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    return out
