# Goblin Broker: Forever (`v4.0.0`) — WoW: Forever EU Horde Suite

Квантовая экосистема для анализа и торговли на аукционе **World of Warcraft: Forever (EU Орда)** с нулевым риском бана Blizzard ToS:
1. **Промо-сайт (RU / EN):** [dremesnik.github.io/wow-auction-scanner](https://dremesnik.github.io/wow-auction-scanner/) ([English version](https://dremesnik.github.io/wow-auction-scanner/?lang=en))
2. **Живой веб-терминал v4.0 (Obsidian Glass):** [dremesnik.github.io/wow-auction-scanner/app/](https://dremesnik.github.io/wow-auction-scanner/app/) — 4-опорный квантовый терминал: Обзор рынка, Карта рынка (Squarified Treemap с объёмом профессий в золоте), Снайп-Центр (`vDrain`, `TTS`, защита `⚠ Падающий нож`, `⚡ Топ-20 Watchlist`), Профессии и P&L (учёт КД и матрица `Крафт → Распыл`) и Игровой скан сообщества.
3. **Игровой аддон (`addon/ForeverSniper/` v4.0.0):** 1-клик Сканер всего АХ + миллисекундный Снайпер (`120ms RTT`) в стиле Modern Obsidian.
4. **Desktop-компаньон (`desktop/GoblinBrokerDesktop.exe`):** нативное Windows-приложение (`46.5 КБ`, без установки, `0% CPU` в простое) с автообновлением аддона в 1 клик и мгновенной анонимной облачной синхронизацией.

## Быстрый старт (v4.0.0, 60 секунд)
1. **Скачайте релиз:** [Releases → Latest (`v4.0.0`)](https://github.com/DRemesnik/wow-auction-scanner/releases/latest) (`ForeverSniper-v4.0.0.zip` + `GoblinBrokerDesktop.exe`).
2. **Аддон:** распакуйте `ForeverSniper` в `World of Warcraft\_forever_\Interface\AddOns\ForeverSniper` (или обновите в 1 клик через `GoblinBrokerDesktop.exe`).
3. **Готово:** откройте [Снайп-Центр](https://dremesnik.github.io/wow-auction-scanner/app/), нажмите **`⚡ Топ-20 Watchlist`** и вставьте лимиты в `/fs` в игре — при остановке скана или `/reload` анонимные рыночные цены автоматически объединяются на общем терминале.

---

## Бэкенд и аналитика (Python 3.11+ / SQLite)

## Возможности
- Хранение всех цен строго в целых числах (**медные монеты `int`**), форматирование `g / s / c` только при выводе.
- Коннектор **Blizzard Game Data API** (`dynamic-forever-eu`, OAuth2 `client_credentials`, кэш-заголовки `Last-Modified` / `If-Modified-Since`, поддержка обычных лотов `buyout` и товаров `unit_price`).
- Парсер локальных дампов аддонов **`SavedVariables`** (`PriceLog.lua`, `Auctionator.lua`, универсальные экспорты) с пометкой `partial` / `full`.
- Предзаполненный справочник под **Алхимию 275** (трансмутации `23h`, `47h`, `1h`, ключевые субстанции, кристаллы и слитки).
- Расчёт чистой прибыли с учётом комиссии АХ (по умолчанию 5%), окупаемости рецепта в циклах и днях, сравнения с ценой вендора и исторической дельты за 7/14 дней.

## Установка и запуск

```bash
# Через uv (рекомендуется)
uv sync --extra dev
uv run pytest
```

Или через стандартный `pip`:
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

## Переменные окружения

```powershell
$env:BLIZZARD_CLIENT_ID="your_client_id"
$env:BLIZZARD_CLIENT_SECRET="your_client_secret"
$env:BLIZZARD_REGION="eu"
$env:BLIZZARD_NAMESPACE="dynamic-forever-eu"
$env:BLIZZARD_LOCALE="ru_RU"
$env:SAVED_VARIABLES_PATH="C:\Program Files (x86)\World of Warcraft\_classic_\WTF\Account\YOUR_ACC\SavedVariables\PriceLog.lua"
```

## Примеры команд CLI

```bash
# Инициализация SQLite (data/ah_tracker.sqlite) и загрузка стартового справочника
uv run ah-tracker init-db

# Выгрузка снимка через Blizzard Game Data API
uv run ah-tracker fetch-api --ruleset-id 1 --window prime

# Импорт локального дампа SavedVariables
uv run ah-tracker import-lua path/to/PriceLog.lua --scan-type partial --window morning

# Отчёт по трансмутациям и окупаемости рецептов (окно 14 дней, комиссия 5%)
uv run ah-tracker report --days 14 --fee-rate 0.05

# Быстрый срез по предметам (по item_id или названию)
uv run ah-tracker watch 12363 "Субстанция Земли" Арканит
```
