# Архитектура проекта «Списание FBS — nowtrack.me»

## Что это

Десктопное приложение для складов: списание/приёмка/ревизия товаров
в системе nowtrack.me. Два UI-слоя: старое CTk-приложение и новое Flet.

## Точки входа

| Файл | Что запускает |
|---|---|
| `main.py` | **Flet-приложение** (новое, актуальное). `ft.run(main, assets_dir="assets")` |
| `write_off.py` | CTk-приложение (старое). Вызывает `write_off_app.main()` |

## Данные и логика (без UI)

| Файл | Что внутри |
|---|---|
| `write_off_data.py` | Константы, URL, `WAREHOUSES`, `PLATFORMS`, `PLATFORM_ORDER`, `PLATFORM_WAREHOUSES`, темы (`THEMES`, `get_colors`) |
| `write_off_utils.py` | Парсеры файлов (`detect_file_type`, `load_zy_file`, `load_supply_file`, `load_ozon_txt_file`), `compute_positions_for_file`, `detect_wid_by_content`, `_match_set`, настройки/креды |
| `write_off_api.py` | nowtrack REST, WB-прокси, Playwright-логин |
| `write_off_mappings.py` | **Только данные**: `WAREHOUSE_MAPPING`, `OZON_MAPPING`, `NAME_MAPPING`, `SHK_MAPPING`, `SETS_MAPPING`, `DYNAMIC_SET_*` |
| `write_off_user_mapping.py` | `user_mapping.json` — правки пользователя. **Приоритет №1** при матчинге |
| `write_off_receipt*.py` | Приёмка (парсеры, API, экспорт, история, picker) |
| `write_off_revision*.py` | Ревизия (парсер, XLSX-генератор, отправка в nowtrack) |
| `write_off_fbo.py` | Парсер FBO XLSX + разбор наборов (`_split_bundle_components`) |

## Flet UI (новое приложение, main.py)

| Файл | Что внутри |
|---|---|
| `flet_theme.py` | Палитра + хелперы: `glass`, `glass_btn`, `gradient_btn`, `pill`, `dark_dialog`, `wo`, `wh_accent` |
| `flet_core.py` | `CoreMixin`: init, header, footer, dev-меню, профиль, диалоги, платформа/склад |
| `flet_write_off.py` | `WriteOffMixin`: файлы, позиции, WB/Ozon/FBO/ЗЯ, списание, маркировка, динамические наборы |
| `flet_receipt.py` | `ReceiptMixin` |
| `flet_revision.py` | `RevisionMixin` |
| `flet_mapping.py` | `MappingMixin` (вкладка Маппинг) |
| `flet_mapping_editor.py` | `MappingEditorDialog` — редактор маппинга из dev-меню |
| `flet_ozon.py` | Парсер страницы Ozon + автовход через отдельный профиль Яндекс.Браузера |

## CTk UI (старое приложение, write_off.py)

Часть модулей обфусцирована PyArmor — править нельзя:
`write_off_app_send.py`, `write_off_app_live.py`, `write_off_app_render.py`,
`write_off_ui_base.py`, `write_off_ui_dialogs_a.py`, `write_off_views.py`.

Открытые CTk-модули: `write_off_app_core.py`, `write_off_app_ui.py`,
`write_off_app_files.py`, `write_off_app_receipt.py`, `write_off_app_revision.py`,
`write_off_app_mapping.py`, `write_off_app_row_actions.py`, `write_off_ui_dialogs_b.py`.

## Платформы и склады

`PLATFORMS` в `write_off_data.py`:

- `WB`       — Wildberries FBS. Склады: 9, 7, 8
- `OZON`     — Ozon FBS.         Склады: 9, 7, 8
- `WB_FBO`   — Wildberries FBO.  Склады: 9, 7, 8
- `OZON_FBO` — Ozon FBO.         Склады: 9, 7, 8
- `ZY`       — ЗЯ (Аполлон 7).   Склады: 5
- `OTHER`    — Другое.           Склады: 5, 1, 4

`WAREHOUSES`:
- 9 = Атлантик, 7 = Краер, 8 = Арго,
- 5 = Аполлон 7, 1 = Основное, 4 = Расходные

## Как определяется тип файла

`write_off_utils.detect_file_type(path)` → `"OZON_TXT" | "OZON_FBS" | "ZY" | "FBO" | "FBS"`:
1. `.txt` → OZON_TXT
2. `ozon_fbs_*.xlsx` → OZON_FBS
3. Имя содержит «зя/золот» + «свод/заказ» → ZY
4. Лист «свод» и нет «Компоненты» → ZY
5. Нет «Компоненты», первая строка «Артикул»+«Номенклатура» → FBO
6. Иначе → FBS

## Автовыбор склада для файла

`WriteOffMixin._get_file_warehouse(path, ftype)`:
- ZY → всегда 5
- OZON_TXT → текущий `current_wid`
- OZON_FBS → `detect_ozon_warehouse`, потом по содержимому
- FBO → по содержимому (`detect_wid_by_content`)
- WB FBS → `processed_wb.json`, потом по содержимому

`detect_wid_by_content(items)` в `write_off_utils.py`: артикул в
`WAREHOUSE_MAPPING[wid]` = +2, ШК в `SHK_MAPPING[wid]` = +3,
имя в `NAME_MAPPING[wid]` = +2. Порог ≥ 3.

## Приоритеты матчинга (compute_positions_for_file)

1. `user_mapping.json` (по ШК → артикул → имя) — приоритет №1
2. `SHK_MAPPING[wid]`
3. `WAREHOUSE_MAPPING[wid]` (артикул)
4. `NAME_MAPPING[wid]` (имя, точное или нормализованное)
5. Каталог nowtrack (fuzzy-поиск по имени)

## Наборы

### Статичные (`SETS_MAPPING[wid]`)

Пример:
```python
SETS_MAPPING = {
    5: {
        "мужская формула": [(190, 1), (369, 1), (187, 1)],
        "женская формула": [(186, 1), (458, 1), (181, 1)],
    },
}