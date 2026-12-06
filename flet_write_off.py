# -*- coding: utf-8 -*-
"""WriteOffMixin: вкладка Списание (WB + Ozon + FBO + ЗЯ)."""
import asyncio
import re
import shutil
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
import flet as ft

from write_off_user_mapping import lookup_by_article as um_art
from write_off_mappings import WAREHOUSE_MAPPING
from write_off_receipt import get_catalog, load_catalog_cache

from write_off_data import (
    WAREHOUSES, WAREHOUSE_ORDER, WB_STORES,
)
from write_off_utils import (
    detect_file_type, compute_positions_for_file,
    load_wb_processed, save_wb_processed,
    load_manual_orders, get_orders_count, get_marking_info,
    detect_ozon_warehouse,
    _invoice_base_from_filename,
    update_summary, sanitize_filename, get_next_number,
    load_wb_cookie, load_supply_file, load_ozon_txt_file, load_zy_file,
)
from write_off_api import (
    wb_fetch_overview, wb_fetch_supply_detail,
    wb_download_supply, wb_format_filename,
    _do_post_transaction, fetch_history, _history_tx_to_view, 
)
from write_off_user_mapping import (
    lookup_by_name as um_lookup_name,
    lookup_by_article as um_lookup_art,
    lookup_by_barcode as um_lookup_barcode,
)
from flet_theme import (
    TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, INDIGO_DK, EMERALD, TEAL,
    TEAL_DK, SKY, AMBER, ROSE, VIOLET, ALIGN_TL, ALIGN_BR, ALIGN_C,
    wo, glass, attach_hover, glass_btn, gradient_btn, wh_accent,
    dark_dialog, dark_text_button, file_open,
)
from flet_ozon import (
    read_fbs_page_from_browser, parse_ozon_page_text,
    FBS_URL,
)

try:
    from write_off_mappings import (
        DYNAMIC_SET_MARKERS, DYNAMIC_SET_DEFAULT, DYNAMIC_SET_LABEL,
    )
except Exception:
    DYNAMIC_SET_MARKERS = []
    DYNAMIC_SET_DEFAULT = []
    DYNAMIC_SET_LABEL = "Набор"

EXCLUDED_LIFECYCLES = {"canceled", "cancelled", "closed", "archived",
                        "rejected", "declined"}
WB_PARALLEL_WORKERS = 5


# ============================================================
#  Хелперы для матчинга имён и артикулов
# ============================================================

_UNIT_SUFFIX_RE = re.compile(
    r"\s+\d+\s*"
    r"(?:упаков(?:ка|ки|ок)|уп\.?|"
    r"шт\.?|саше|стик(?:ов|а)?|"
    r"капсул(?:а|ы)?|таблет(?:ка|ки|ок)?|"
    r"пачк(?:а|и|ек)?)"
    r"\.?\s*$",
    re.IGNORECASE)


def _strip_unit_suffix(name):
    return _UNIT_SUFFIX_RE.sub("", (name or "").strip()).strip()


def _norm_key(s):
    return re.sub(r"\s+", " ", str(s or "").lower().strip())


def _normalize_article(s):
    s = str(s or "").lower().strip()
    s = s.split("/")[0]
    s = re.sub(r"0?bao\d*$", "", s)
    s = re.sub(r"ob\d*$", "", s)
    s = re.sub(r"[^a-zа-я0-9]+", "", s)
    return s


def _match_name_in_map(name, name_map):
    if not name or not name_map:
        return None
    if name in name_map:
        return name_map[name]
    clean = _strip_unit_suffix(name)
    if clean and clean in name_map:
        return name_map[clean]
    nk = _norm_key(name)
    for k, v in name_map.items():
        if _norm_key(k) == nk:
            return v
    ck = _norm_key(clean) if clean else ""
    if ck and ck != nk:
        for k, v in name_map.items():
            if _norm_key(k) == ck:
                return v
    for k, v in name_map.items():
        kk = _norm_key(k)
        if len(kk) >= 10 and kk in nk:
            return v
    return None


class WriteOffMixin:

    def on_zy_city_labels(self):
        """Загрузка свода (Excel) и генерация ОТДЕЛЬНЫХ файлов по городам."""
        try:
            from flet_zy_labels import generate_city_labels
        except ImportError:
            self.set_status("Нет модуля flet_zy_labels.py", ROSE)
            return

        def handler(files):
            if not files:
                return
            src = Path(files[0].path)
            if src.suffix.lower() not in (".xlsx", ".xls"):
                self.set_status("Нужен файл Excel (.xlsx)", AMBER)
                return

            self.set_status(f"Парсю свод {src.name}...", INDIGO)
            self.page.run_task(self._set_progress, True)

            import threading
            def worker():
                try:
                    import openpyxl
                    import re
                    
                    print(f"[ZY] Начинаю парсить {src.name}")

                    cat_dict = {}
                    try:
                        load_catalog_cache(self.root_dir)
                        cat = get_catalog(5)
                        cat_dict = {int(it["id"]): it["name"] for it in cat if "id" in it}
                        print(f"[ZY] Каталог загружен: {len(cat_dict)} товаров")
                    except Exception as e:
                        print(f"[ZY] Ошибка загрузки каталога: {e}")

                    wb = openpyxl.load_workbook(src, data_only=True)
                    city_data = {}
                    art_cache = {}

                    def get_short_name(art, long_name):
                        if art in art_cache:
                            return art_cache[art]
                        item_id = None
                        try:
                            item_id = um_art(5, art)
                            if not item_id:
                                item_id = WAREHOUSE_MAPPING.get(5, {}).get(art)
                        except Exception:
                            pass

                        if item_id and item_id in cat_dict:
                            res_name = cat_dict[item_id]
                            art_cache[art] = res_name
                            return res_name

                        # ТОЧЕЧНАЯ ЧИСТКА (без удаления полезных слов)
                        clean = long_name
                        clean = re.sub(r'(?i)БАД к пище', '', clean)
                        clean = re.sub(r'(?i)напиток', '', clean)
                        clean = re.sub(r'(?i)д/уменьшения объ[её]мов', '', clean)
                        clean = re.sub(r'(?i)и снятия от[её]ков', '', clean)
                        clean = re.sub(r'(?i)для похудения', '', clean)
                        clean = re.sub(r'(?i)с эффектом', '', clean)
                        
                        clean = re.sub(r'\s+', ' ', clean).strip()
                        
                        final_name = clean if len(clean) >= 5 else long_name.strip()
                        art_cache[art] = final_name
                        return final_name

                    for sheet_name in wb.sheetnames:
                        low_sn = sheet_name.lower()
                        if "свод" in low_sn or "лист" in low_sn:
                            continue
                        
                        ws = wb[sheet_name]
                        art_col, name_col, qty_col = None, None, None
                        header_row = 0

                        # Ищем шапку таблицы
                        for r in range(1, 25):
                            row_vals = [str(ws.cell(row=r, column=c).value or "").strip().lower() for c in range(1, 20)]
                            temp_name, temp_qty, temp_art = None, None, None
                            
                            # ⬇️ ЛОГИРУЕМ СТРОКУ, ЧТОБЫ ВИДЕТЬ ЗАГОЛОВКИ ⬇️
                            if any(row_vals): 
                                print(f"  [{sheet_name}] Строка {r}: {row_vals[:5]}")
                            
                            for i, h in enumerate(row_vals):
                                if not h or len(h) > 20: continue
                                if ("название" in h or "номенклатура" in h or "товар" in h) and not temp_name:
                                    temp_name = i + 1
                                elif ("кол-во" in h or "количество" in h or "заказ" in h or "шт" in h) and "штрих" not in h and "sku" not in h and not temp_qty:
                                    temp_qty = i + 1
                                elif ("артикул" in h or "sku" in h) and not temp_art:
                                    temp_art = i + 1
                            
                            if temp_name and temp_qty:
                                header_row = r
                                name_col, qty_col, art_col = temp_name, temp_qty, temp_art
                                print(f"  -> Найдена шапка в строке {r}: name={name_col}, qty={qty_col}")
                                break

                        if not header_row:
                            continue 

                        clean_city = re.sub(r'\s*\(\d+\)$', '', sheet_name).strip()
                        items = []
                        empty_streak = 0
                        max_row = min(ws.max_row, 20000)
                        
                        for r in range(header_row + 1, max_row + 1):
                            name = str(ws.cell(row=r, column=name_col).value or "").strip()
                            qty_val = ws.cell(row=r, column=qty_col).value
                            art = str(ws.cell(row=r, column=art_col).value or "").strip() if art_col else ""
                            
                            if not name and not qty_val:
                                empty_streak += 1
                                if empty_streak > 20: break
                                continue
                            empty_streak = 0

                            try:
                                qty = int(float(str(qty_val).replace(' ', '').replace(',', '.')))
                                if 0 < qty < 5000: 
                                    short_name = get_short_name(art, name) 
                                    items.append({"name": short_name, "qty": qty})
                            except:
                                continue

                        if items:
                            city_data[clean_city] = items
                            print(f"  -> Собрано {len(items)} позиций")

                    if not city_data:
                        self.page.run_task(self._async_status, "В файле не найдено данных", AMBER)
                        self.page.run_task(self._set_progress, False)
                        return

                    # ГЕНЕРАЦИЯ ВОРДА ПО ШАБЛОНУ
                    out_dir = Path("C:/wb") / "Бирки_по_городам"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    
                    template_file = Path("C:/wb") / "templates" / "label_template.docx"
                    if not template_file.exists():
                        self.page.run_task(self._async_status, "НЕТ ШАБЛОНА! Положите файл в C:/wb/templates/label_template.docx", ROSE)
                        self.page.run_task(self._set_progress, False)
                        return

                    print(f"[ZY] Генерирую Word-файлы для {len(city_data)} городов...")
                    success_count = 0
                    
                    for city, items in city_data.items():
                        safe_city = re.sub(r'[\\/:*?"<>|]', '_', city)
                        out_path = out_dir / f"Бирки_{safe_city}.docx"
                        
                        try:
                            generate_city_labels(city, items, template_file, out_path)
                            print(f"  -> Сохранено: {out_path.name}")
                            success_count += 1
                        except Exception as e:
                            print(f"  -> Ошибка для {city}: {e}")

                    self.page.run_task(self._async_status, f"Готово! Создано файлов: {success_count}", EMERALD)
                    
                    try:
                        import os
                        os.startfile(str(out_dir))
                    except Exception:
                        pass

                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    self.page.run_task(self._async_status, f"Ошибка: {e}", ROSE)
                finally:
                    self.page.run_task(self._set_progress, False)

            threading.Thread(target=worker, daemon=True).start()

        self._pick_files_async(["xlsx", "xls"], handler)
        
        
        
        
    def build_write_off_body(self):
        return [
            self.build_platform_row(),
            self.build_warehouses_row(),
            self.build_selected_file_card(),
            self.build_files_card(),
            self.build_positions_card(),
        ]

    def on_reconcile(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return

        from datetime import datetime, timedelta
        today = datetime.now()
        
        date_from_f = ft.TextField(
            label="С даты (ДД.ММ.ГГГГ)",
            value=(today - timedelta(days=6)).strftime("%d.%m.%Y"),
            text_size=13, bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT, width=190
        )
        date_to_f = ft.TextField(
            label="По дату (ДД.ММ.ГГГГ)",
            value=today.strftime("%d.%m.%Y"),
            text_size=13, bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT, width=190
        )

        def open_cal(e, target_field):
            try:
                dt_val = datetime.strptime(target_field.value, "%d.%m.%Y")
            except Exception:
                dt_val = today

            dp = ft.DatePicker(
                first_date=datetime(2023, 1, 1),
                last_date=datetime(2030, 12, 31),
                value=dt_val
            )
            
            def on_date_change(ev):
                if ev.control.value:
                    val = ev.control.value
                    if hasattr(val, 'strftime'):
                        # ⬇️⬇️⬇️ ЕБАНЫЙ КОСТЫЛЬ ДЛЯ FLET (сдвиг UTC, чтобы не выбиралось 23 вместо 24) ⬇️⬇️⬇️
                        if val.hour >= 12:
                            val = val + timedelta(days=1)
                        # ⬆️⬆️⬆️ КОНЕЦ КОСТЫЛЯ ⬆️⬆️⬆️
                        target_field.value = val.strftime("%d.%m.%Y")
                    else:
                        target_field.value = str(val)
                    self.page.update()
                try:
                    dp.open = False
                    self.page.update()
                except Exception:
                    pass
                    
            dp.on_change = on_date_change
            
            try:
                self.page.open(dp)
            except Exception:
                try:
                    self.page.overlay.append(dp)
                    dp.open = True
                    self.page.update()
                except Exception as ex:
                    self.set_status(f"Ошибка календаря: {ex}", ROSE)

        def make_cal_btn(target_field):
            return ft.Container(
                content=ft.Icon(ft.Icons.CALENDAR_MONTH, size=20, color=TEXT),
                padding=ft.Padding.symmetric(horizontal=10, vertical=10),
                bgcolor=wo(0.10, "white"),
                border=ft.Border.all(1, wo(0.20, "white")),
                border_radius=ft.BorderRadius.all(8),
                on_click=lambda e: open_cal(e, target_field),
                ink=True
            )

        cal_btn_from = make_cal_btn(date_from_f)
        cal_btn_to = make_cal_btn(date_to_f)

        def run_comparison(_e=None):
            try:
                datetime.strptime(date_from_f.value, "%d.%m.%Y")
                datetime.strptime(date_to_f.value, "%d.%m.%Y")
            except ValueError:
                self.set_status("Введите даты в формате ДД.ММ.ГГГГ", ROSE)
                return
            self._pop_dialog()
            self._reconcile_run(date_from_f.value, date_to_f.value)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Сверка FBS (Период)", size=16, weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                content=ft.Column([
                    ft.Text("Выберите период. Проверяются: Атлантик, Краер, Арго.", size=11, color=TEXT_DIM),
                    ft.Text("Скачанные файлы кэшируются, повторно ждать не придется.", size=10, color=TEXT_FAINT),
                    ft.Container(height=6),
                    ft.Row([date_from_f, cal_btn_from], spacing=10),
                    ft.Row([date_to_f, cal_btn_to], spacing=10),
                ], spacing=8),
                width=460
            ),
            actions=[
                dark_text_button("Отмена", lambda e: self._pop_dialog(), color=TEXT_DIM),
                dark_text_button("Сверить", run_comparison, color=EMERALD)
            ])
        self._show_dialog(dlg)

    def _reconcile_run(self, date_from_str, date_to_str):
        self.set_status(f"Загрузка данных за {date_from_str} - {date_to_str}...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            import re
            import os
            from pathlib import Path
            from datetime import datetime, timedelta
            from concurrent.futures import ThreadPoolExecutor
            import requests
            import openpyxl
            
            from write_off_api import wb_fetch_supply_orders, fetch_history, _wid_from_trademission
            from write_off_utils import load_wb_cookie
            from write_off_mappings import WAREHOUSE_MAPPING
            from write_off_data import WB_STORES
            from write_off_user_mapping import lookup_by_article as um_art
            
            excel_dir = Path(self.root_dir) / "сверка_excel" / "cache"
            excel_dir.mkdir(parents=True, exist_ok=True)

            def parse_wb_excel(path):
                try:
                    wb = openpyxl.load_workbook(path, data_only=True)
                    target_sheet = None
                    for sn in wb.sheetnames:
                        if "компонент" in sn.lower():
                            target_sheet = wb[sn]
                            break
                    if not target_sheet:
                        target_sheet = wb.active

                    ws = target_sheet
                    for r_idx in range(1, 15):
                        row = [str(ws.cell(row=r_idx, column=c).value or "").strip().lower() for c in range(1, 20)]
                        art_col, name_col, qty_col = None, None, None

                        for i, h in enumerate(row):
                            if "артикул" in h and art_col is None: art_col = i
                            if ("компонент" in h or "наименование" in h or "название" in h) and name_col is None and "артикул" not in h: name_col = i
                            if ("списать" in h or "кол-во" in h or "количество" in h) and qty_col is None and "артикул" not in h: qty_col = i

                        if name_col is not None and qty_col is not None:
                            res = []
                            for r in range(r_idx + 1, ws.max_row + 1):
                                name = str(ws.cell(row=r, column=name_col+1).value or "").strip()
                                art = str(ws.cell(row=r, column=art_col+1).value or "").strip() if art_col is not None else ""
                                qty_val = ws.cell(row=r, column=qty_col+1).value
                                try:
                                    qty_str = str(qty_val).replace(' ', '').replace(',', '.')
                                    qty = int(float(qty_str))
                                    if qty > 10000: continue
                                except (ValueError, TypeError): continue
                                if not name and not art: continue
                                if qty > 0: res.append({"art": art, "name": name, "qty": qty})
                            if res: return res
                    return []
                except Exception as e:
                    print(f"[СВЕРКА] Ошибка парсинга {path.name}: {e}")
                    return []

            def download_excel(cookie, store_oid, sid, target_path):
                url = "https://138.124.54.180.sslip.io/api/fbs/supply-export"
                params = {"store": store_oid, "supply": f"WB-GI-{sid}", "sheets": "components,orders,products", "componentColumns": "componentName,quantity,componentArticle"}
                headers = {"Accept": "*/*", "Referer": "https://138.124.54.180.sslip.io/fbs/", "User-Agent": "Mozilla/5.0"}
                try:
                    r = requests.get(url, params=params, cookies={"wbfbssess": cookie}, headers=headers, verify=False, timeout=15)
                    if r.status_code == 200 and r.content.startswith(b'PK'):
                        with open(target_path, "wb") as f: f.write(r.content)
                        return True
                except Exception: pass
                return False

            cookie = load_wb_cookie(self.root_dir)
            if not cookie:
                self.page.run_task(self._async_status, "Нет WB-cookie", ROSE)
                self.page.run_task(self._set_progress, False)
                return
            
            dt_from = datetime.strptime(date_from_str, "%d.%m.%Y")
            dt_to = datetime.strptime(date_to_str, "%d.%m.%Y")
            
            date_list = []
            curr = dt_from
            while curr <= dt_to:
                date_list.append(curr.strftime("%Y-%m-%d"))
                curr += timedelta(days=1)

            all_combined = []
            
            days_ago = (datetime.now().date() - dt_from.date()).days
            fetch_days = max(2, days_ago + 2) 

            try:
                txs = fetch_history(self.session, days_back=fetch_days)
            except Exception as e:
                self.page.run_task(self._async_status, f"Ошибка Nowtrack: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return

            for wid in [9, 7, 8]:
                track_supplies = {}
                
                for raw in txs:
                    st = raw.get("state")
                    is_done = (st == 1) if isinstance(st, (int, float)) else (str(st).strip().lower() in ("проведена", "принято", "done", "1", "true"))
                    if not is_done: continue

                    inv = str(raw.get("invoice_number") or "")
                    if not any(d in inv for d in date_list): continue
                    
                    wh_str = str(raw.get("trademission") or raw.get("warehouse") or "")
                    if _wid_from_trademission(wh_str) != wid: continue
                    
                    # ⬇️ ВЫТАСКИВАЕМ ДАТУ ИЗ ИМЕНИ НАКЛАДНОЙ ⬇️
                    m = re.search(r"\[(\d+)_(\d{4}-\d{2}-\d{2})\]", inv)
                    if not m: continue
                    sid = m.group(1)
                    supply_date = m.group(2)
                    
                    if sid not in track_supplies:
                        track_supplies[sid] = {"id": sid, "name": inv, "items": {}, "date": supply_date}
                    
                    for it in (raw.get("contents") or []):
                        aid = it.get("id") or it.get("asset_id") or it.get("product_id")
                        qty = it.get("quantity") or it.get("amount") or it.get("qty")
                        name = it.get("name") or it.get("asset_name") or f"ID {aid}"
                        if aid and qty:
                            aid = int(aid)
                            if aid not in track_supplies[sid]["items"]:
                                track_supplies[sid]["items"][aid] = {"name": name, "qty": 0}
                            track_supplies[sid]["items"][aid]["qty"] += abs(int(qty))

                if not track_supplies:
                    continue

                store_oid = next((oid for oid, info in WB_STORES.items() if info["our_wid"] == wid), None)
                if not store_oid: continue

                def process_sid(sid, date_val): # ⬅️ ДОБАВИЛИ date_val
                    target_file = excel_dir / f"{wid}_{sid}_{date_val}.xlsx" # ⬅️ ТЕПЕРЬ ФАЙЛ НАЗЫВАЕТСЯ С ДАТОЙ
                    wb_items = {}
                    
                    success = False
                    if target_file.exists() and target_file.stat().st_size > 1000:
                        success = True
                    else:
                        success = download_excel(cookie, store_oid, sid, target_file)
                    
                    if success:
                        parsed = parse_wb_excel(target_file)
                        for it in parsed:
                            art = it["art"]
                            item_id = um_art(wid, art) or WAREHOUSE_MAPPING.get(wid, {}).get(art)
                            if not item_id:
                                base_art = art[:-1] if art.endswith(("2", "3")) else art
                                item_id = um_art(wid, base_art) or WAREHOUSE_MAPPING.get(wid, {}).get(base_art)
                            
                            key = item_id if item_id else art
                            if key not in wb_items:
                                wb_items[key] = {"name": it["name"], "art": art, "id": item_id, "qty": 0}
                            wb_items[key]["qty"] += it["qty"]
                    
                    if not success or not wb_items:
                        try:
                            orders = wb_fetch_supply_orders(cookie, store_oid, f"WB-GI-{sid}")
                            for o in orders:
                                art = str(o.get("supplierArticle") or o.get("barcode") or "").strip()
                                if not art: continue
                                name = o.get("productName") or o.get("inputProductName") or o.get("name") or art
                                item_id = um_art(wid, art) or WAREHOUSE_MAPPING.get(wid, {}).get(art)
                                if not item_id:
                                    base_art = art[:-1] if art.endswith(("2", "3")) else art
                                    item_id = um_art(wid, base_art) or WAREHOUSE_MAPPING.get(wid, {}).get(base_art)
                                key = item_id if item_id else art
                                if key not in wb_items:
                                    wb_items[key] = {"name": name, "art": art, "id": item_id, "qty": 0}
                                wb_items[key]["qty"] += 1
                        except Exception:
                            pass
                            
                    return sid, wb_items

                self.page.run_task(self._async_status, f"Качаю/читаю {len(track_supplies)} пос. ({date_from_str}-{date_to_str})...", INDIGO)
                wb_results = {}
                with ThreadPoolExecutor(max_workers=5) as pool:
                    # ⬇️ ПЕРЕДАЕМ ДАТУ В ПОТОК ⬇️
                    futures = [pool.submit(process_sid, sid, info.get("date", "")) for sid, info in track_supplies.items()]
                    for fut in futures:
                        sid, wb_items = fut.result()
                        wb_results[sid] = wb_items

                for sid, wb_items in wb_results.items():
                    tk_info = track_supplies[sid]
                    final_items = []
                    all_keys = set(wb_items.keys()) | set(tk_info["items"].keys())
                    
                    for key in all_keys:
                        wb_it = wb_items.get(key, {})
                        tk_it = tk_info["items"].get(key, {})
                        
                        wb_qty = wb_it.get("qty", 0)
                        tk_qty = tk_it.get("qty", 0)
                        
                        name = wb_it.get("name") or tk_it.get("name") or str(key)
                        art = wb_it.get("art") or ""
                        item_id = key if isinstance(key, int) else None
                        
                        final_items.append({
                            "name": name, "art": art, "id": item_id,
                            "wb_qty": wb_qty, "track_qty": tk_qty
                        })
                    
                    total_wb = sum(i["wb_qty"] for i in final_items)
                    total_track = sum(i["track_qty"] for i in final_items)
                    
                    all_combined.append({
                        "wid": wid, "sid": sid, "wb_name": f"Поставка WB: {sid}",
                        "track_name": tk_info["name"], "total_wb": total_wb,
                        "total_track": total_track, "items": final_items
                    })

            if not all_combined:
                self.page.run_task(self._async_status, f"Расхождений не найдено, либо нет данных", EMERALD)
                self.page.run_task(self._set_progress, False)
                return

            all_combined.sort(key=lambda x: (x["wid"], x["sid"]))
            self.page.run_task(self._show_reconcile_result, all_combined, f"{date_from_str} - {date_to_str}")
            
        threading.Thread(target=worker, daemon=True).start()


    async def _show_reconcile_result(self, combined, date_str):
        await self._set_progress(False)

        stats = self._compute_reconcile_stats(combined)

        kpi_row = ft.Row([
            self._kpi_card("Поставок", str(stats["supplies_total"]), INDIGO),
            self._kpi_card("Всё сошлось", str(stats["supplies_ok"]), EMERALD),
            self._kpi_card("Расхождения", str(stats["supplies_diff"]), AMBER),
            self._kpi_card("WB / Трек",
                           f"{stats['wb_total']} / {stats['track_total']}",
                           TEXT),
            self._kpi_card("Разница", f"{stats['diff_total']} шт", ROSE),
        ], spacing=10, wrap=True, run_spacing=10)

        charts_row = ft.Row([
            ft.Container(
                content=self._build_warehouse_bar_chart(stats),
                padding=ft.Padding.all(14),
                bgcolor=wo(0.03, "white"),
                border=ft.Border.all(1, wo(0.08, "white")),
                border_radius=ft.BorderRadius.all(12),
                expand=3, height=320),
            ft.Container(
                content=self._build_status_pie_chart(stats),
                padding=ft.Padding.all(14),
                bgcolor=wo(0.03, "white"),
                border=ft.Border.all(1, wo(0.08, "white")),
                border_radius=ft.BorderRadius.all(12),
                expand=2, height=320),
        ], spacing=10)

        supplies_list = ft.ListView(expand=True, spacing=10)

        WH_COLORS = {9: "#94A3B8", 7: "#60A5FA", 8: "#FBBF24"}
        WH_NAMES = {9: "Атлантик", 7: "Краер", 8: "Арго"}

        def supp_sort_key(supp):
            has_diff = any(it["wb_qty"] != it["track_qty"]
                           for it in supp["items"])
            return 0 if has_diff else 1

        for supp in sorted(combined, key=supp_sort_key):
            wid = supp["wid"]
            wh_color = WH_COLORS.get(wid, INDIGO)
            wh_name = WH_NAMES.get(wid, "?")

            has_supp_diff = any(it["wb_qty"] != it["track_qty"]
                                for it in supp["items"])

            item_rows = []

            def sort_key(it):
                return -abs(it["wb_qty"] - it["track_qty"])

            for it in sorted(supp["items"], key=sort_key):
                wb_qty = it["wb_qty"]
                tk_qty = it["track_qty"]

                if wb_qty == 0 and tk_qty == 0:
                    continue

                if wb_qty == 0:
                    color = SKY
                    status_text = "Только в Треке"
                elif tk_qty == 0:
                    color = VIOLET
                    status_text = "Только в WB"
                elif wb_qty != tk_qty:
                    color = ROSE if wb_qty > tk_qty else AMBER
                    status_text = (f"Недосписано: {wb_qty - tk_qty}"
                                   if wb_qty > tk_qty
                                   else f"Пересписано: {tk_qty - wb_qty}")
                else:
                    color = EMERALD
                    status_text = "ОК"

                meta = []
                if it.get("id"):
                    meta.append(f"ID: {it['id']}")
                if it.get("art"):
                    meta.append(f"Art: {it['art']}")
                meta_str = f"[{' | '.join(meta)}] " if meta else ""

                item_rows.append(ft.Container(
                    content=ft.Row([
                        ft.Text(f"{meta_str}{it['name']}", size=12,
                                color=TEXT, expand=True),
                        ft.Text(f"WB: {wb_qty}", size=11, color=TEXT_DIM, width=60),
                        ft.Text(f"Трек: {tk_qty}", size=11, color=TEXT_DIM, width=60),
                        ft.Text(status_text, size=11, color=color,
                                weight=ft.FontWeight.W_600, width=130,
                                text_align=ft.TextAlign.RIGHT),
                    ]),
                    padding=ft.Padding.all(8),
                    bgcolor=wo(0.03, "white"),
                    border=(ft.Border.all(1, wo(0.1, color))
                            if color != EMERALD else None),
                    border_radius=ft.BorderRadius.all(6)))

            details_box = ft.Container(
                content=ft.Column(item_rows, spacing=4),
                padding=ft.Padding.only(top=8, bottom=4),
                visible=False)

            arrow_icon = ft.Icon(ft.Icons.EXPAND_MORE, color=TEXT_DIM)

            def toggle_details(e, box=details_box, icon=arrow_icon):
                box.visible = not box.visible
                icon.name = (ft.Icons.EXPAND_LESS if box.visible
                             else ft.Icons.EXPAND_MORE)
                self.page.update()

            border_color = (wo(0.2, wh_color) if has_supp_diff
                            else wo(0.5, EMERALD))
            status_badge = (ft.Text("ВСЁ ОК", size=10, color=EMERALD,
                                    weight=ft.FontWeight.W_700)
                            if not has_supp_diff else ft.Container())

            header = ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(wh_name, size=11, color="#0B0F19",
                                        weight=ft.FontWeight.W_700),
                        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                        bgcolor=wh_color,
                        border_radius=ft.BorderRadius.all(4)),
                    ft.Text(supp["wb_name"], size=13, color=TEXT,
                            weight=ft.FontWeight.W_600, expand=True),
                    status_badge,
                    ft.Text(f"WB: {supp['total_wb']} шт", size=12, color=INDIGO),
                    ft.Text("|", size=12, color=TEXT_FAINT),
                    ft.Text(f"Трек: {supp['total_track']} шт", size=12, color=EMERALD),
                    arrow_icon,
                ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=10),
                bgcolor=wo(0.08, "white"),
                border=ft.Border.all(1, border_color),
                border_radius=ft.BorderRadius.all(8),
                ink=True, on_click=toggle_details)

            supplies_list.controls.append(ft.Container(
                content=ft.Column([header, details_box], spacing=0),
                border_radius=ft.BorderRadius.all(8)))

        content = ft.Column([
            ft.Text(f"Сверка за {date_str} (все склады)", size=16,
                    weight=ft.FontWeight.W_600, color=TEXT),
            ft.Text("Сверху проблемные поставки, снизу — где всё сошлось.",
                    size=11, color=TEXT_DIM),
            ft.Container(height=6),
            kpi_row,
            ft.Container(height=6),
            charts_row,
            ft.Container(height=8),
            ft.Text("ПОСТАВКИ", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Container(content=supplies_list, height=420),
        ], spacing=6, tight=True)

        def do_export(_e=None):
            self._reconcile_export_run(combined, date_str)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text(f"Сверка FBS · {date_str}", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                content=ft.Column([content], scroll=ft.ScrollMode.AUTO),
                width=1050, height=780),
            actions=[
                dark_text_button("📥  Экспорт в Excel",
                                 do_export, color=EMERALD),
                dark_text_button("Закрыть",
                                 lambda e: self._pop_dialog(),
                                 color=TEXT_DIM),
            ])
        self._show_dialog(dlg)

    # ── Хелперы для сверки ────────────────────────────────────

    def _compute_reconcile_stats(self, combined):
        stats = {
            "supplies_total": len(combined),
            "supplies_ok": 0,
            "supplies_diff": 0,
            "wb_total": 0,
            "track_total": 0,
            "diff_total": 0,
            "by_warehouse": {w: {"wb": 0, "track": 0,
                                 "supplies": 0, "ok": 0}
                             for w in (9, 7, 8)},
            "status_counts": {"ok": 0, "over": 0, "under": 0,
                              "only_wb": 0, "only_track": 0},
        }
        for supp in combined:
            wid = supp["wid"]
            bwh = stats["by_warehouse"].setdefault(
                wid, {"wb": 0, "track": 0, "supplies": 0, "ok": 0})
            bwh["supplies"] += 1
            supply_ok = True
            for it in supp["items"]:
                wb_q = it["wb_qty"]
                tk_q = it["track_qty"]
                stats["wb_total"] += wb_q
                stats["track_total"] += tk_q
                bwh["wb"] += wb_q
                bwh["track"] += tk_q
                if wb_q == 0 and tk_q == 0:
                    continue
                if wb_q == 0:
                    stats["status_counts"]["only_track"] += 1
                    supply_ok = False
                elif tk_q == 0:
                    stats["status_counts"]["only_wb"] += 1
                    supply_ok = False
                elif wb_q == tk_q:
                    stats["status_counts"]["ok"] += 1
                elif wb_q > tk_q:
                    stats["status_counts"]["over"] += 1
                    supply_ok = False
                else:
                    stats["status_counts"]["under"] += 1
                    supply_ok = False
            if supply_ok:
                stats["supplies_ok"] += 1
                bwh["ok"] += 1
            else:
                stats["supplies_diff"] += 1
        stats["diff_total"] = abs(stats["wb_total"] - stats["track_total"])
        return stats

    def _kpi_card(self, label, value, color):
        return ft.Container(
            content=ft.Column([
                ft.Text(label, size=11, color=TEXT_DIM),
                ft.Text(value, size=20, color=color,
                        weight=ft.FontWeight.W_700),
            ], spacing=2, tight=True),
            padding=ft.Padding.symmetric(horizontal=16, vertical=12),
            bgcolor=wo(0.04, "white"),
            border=ft.Border.all(1, wo(0.15, color)),
            border_radius=ft.BorderRadius.all(10),
            width=180)

    def _build_warehouse_bar_chart(self, stats):
        WH_COLOR = {9: "#94A3B8", 7: "#60A5FA", 8: "#FBBF24"}
        WH_NAMES = {9: "Атлантик", 7: "Краер", 8: "Арго"}

        max_val = 1
        for wid in (9, 7, 8):
            wh = stats["by_warehouse"][wid]
            max_val = max(max_val, wh["wb"], wh["track"])

        rows = []
        for wid in (9, 7, 8):
            wh = stats["by_warehouse"][wid]
            wb_w = int(200 * wh["wb"] / max_val) if max_val else 0
            tr_w = int(200 * wh["track"] / max_val) if max_val else 0
            rows.append(ft.Column([
                ft.Text(WH_NAMES[wid], size=11, color=TEXT_DIM,
                        weight=ft.FontWeight.W_600),
                ft.Row([
                    ft.Text("WB", size=9, color=TEXT_FAINT, width=22),
                    ft.Container(width=wb_w, height=8, bgcolor=WH_COLOR[wid],
                                 border_radius=ft.BorderRadius.all(4)),
                    ft.Text(str(wh["wb"]), size=10, color=TEXT_DIM),
                ], spacing=6, tight=True),
                ft.Row([
                    ft.Text("Тр", size=9, color=TEXT_FAINT, width=22),
                    ft.Container(width=tr_w, height=8, bgcolor=EMERALD,
                                 border_radius=ft.BorderRadius.all(4)),
                    ft.Text(str(wh["track"]), size=10, color=TEXT_DIM),
                ], spacing=6, tight=True),
            ], spacing=4, tight=True))

        legend = ft.Row([
            ft.Row([
                ft.Container(width=10, height=10, bgcolor=INDIGO,
                             border_radius=ft.BorderRadius.all(2)),
                ft.Text("WB", size=10, color=TEXT_DIM),
            ], spacing=4, tight=True),
            ft.Row([
                ft.Container(width=10, height=10, bgcolor=EMERALD,
                             border_radius=ft.BorderRadius.all(2)),
                ft.Text("Трек", size=10, color=TEXT_DIM),
            ], spacing=4, tight=True),
        ], spacing=12, tight=True)

        return ft.Column([
            ft.Row([
                ft.Text("WB vs Трек по складам", size=12, color=TEXT,
                        weight=ft.FontWeight.W_600),
                ft.Container(expand=True),
                legend,
            ], spacing=8),
            ft.Container(
                content=ft.Column(rows, spacing=10),
                height=240, alignment=ALIGN_TL),
        ], spacing=6, tight=True)

    def _build_status_pie_chart(self, stats):
        sc = stats["status_counts"]
        pairs = [
            ("ok",         EMERALD, "ОК"),
            ("over",       ROSE,    "Недосписано"),
            ("under",      AMBER,   "Переписано"),
            ("only_wb",    VIOLET,  "Только в WB"),
            ("only_track", SKY,     "Только в Треке"),
        ]
        total = sum(sc.values()) or 1

        rows = []
        for key, color, label in pairs:
            val = sc[key]
            if not val:
                continue
            pct = int(100 * val / total)
            bar_w = int(160 * val / total) if total else 0
            rows.append(ft.Column([
                ft.Row([
                    ft.Container(width=10, height=10, bgcolor=color,
                                 border_radius=ft.BorderRadius.all(5)),
                    ft.Text(label, size=11, color=TEXT, expand=True),
                    ft.Text(f"{val} · {pct}%", size=11, color=color,
                            weight=ft.FontWeight.W_600),
                ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Container(width=bar_w, height=6, bgcolor=color,
                             border_radius=ft.BorderRadius.all(3)),
            ], spacing=3, tight=True))

        if not rows:
            rows = [ft.Text("Нет данных", size=11, color=TEXT_FAINT)]

        return ft.Column([
            ft.Text("Статусы позиций", size=12, color=TEXT,
                    weight=ft.FontWeight.W_600),
            ft.Container(height=6),
            ft.Column(rows, spacing=10, tight=True),
        ], spacing=6, tight=True)

    def _reconcile_export_run(self, combined, date_str):
        self.set_status("Готовлю Excel-отчёт сверки...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                from write_off_reconcile_export import export_reconcile_report
                path = export_reconcile_report(self.root_dir, combined, date_str)
                self.page.run_task(
                    self._async_status,
                    f"Отчёт сохранён: {path.name}", EMERALD)
                try:
                    file_open(path)
                except Exception:
                    pass
            except Exception as e:
                self.page.run_task(
                    self._async_status, f"Ошибка экспорта: {e}", ROSE)
            finally:
                self.page.run_task(self._set_progress, False)

        threading.Thread(target=worker, daemon=True).start()

    # ── «ФАЙЛЫ» ────────────────────────────────────────────────

    def build_files_card(self):
        incoming = self.root_dir / "incoming"
        incoming.mkdir(exist_ok=True)
        files = sorted(
            list(incoming.glob("*.xlsx")) + list(incoming.glob("*.txt")),
            key=lambda p: p.name.lower())

        wb_btns = []
        if self.current_platform == "WB":
            wb_btns.extend([
                gradient_btn("Забрать WB", ft.Icons.CLOUD_DOWNLOAD_ROUNDED,
                             on_click=lambda: self.on_fetch_wb(None),
                             colors=[INDIGO, INDIGO_DK],
                             glow=INDIGO, size=13),
                glass_btn("Атлантик", ft.Icons.CIRCLE,
                          lambda: self.on_fetch_wb("41685")),
                glass_btn("Краер", ft.Icons.CIRCLE,
                          lambda: self.on_fetch_wb("36041")),
                glass_btn("Арго", ft.Icons.CIRCLE,
                          lambda: self.on_fetch_wb("686359")),
            ])
        elif self.current_platform == "OZON":
            wb_btns.append(
                gradient_btn("Забрать Ozon", ft.Icons.CLOUD_DOWNLOAD_ROUNDED,
                             on_click=self.on_fetch_ozon,
                             colors=[SKY, "#0ea5e9"],
                             glow=SKY, size=13))
        elif self.current_platform in ("WB_FBO", "OZON_FBO"):
            wb_btns.append(
                gradient_btn("Загрузить FBO расчёт",
                             ft.Icons.UPLOAD_FILE_ROUNDED,
                             on_click=self.on_fetch_fbo,
                             colors=[SKY, "#0ea5e9"],
                             glow=SKY, size=13))
        elif self.current_platform == "ZY":
            wb_btns.extend([
                gradient_btn(
                    "Загрузить ЗЯ свод",
                    ft.Icons.UPLOAD_FILE_ROUNDED,
                    on_click=self.on_fetch_zy,
                    colors=[SKY, "#0ea5e9"],
                    glow=SKY, size=13
                ),
                gradient_btn(
                    "🏷 Маркировка ЗЯ",
                    ft.Icons.LOCAL_OFFER_ROUNDED,
                    on_click=self.on_zy_labels,
                    colors=[VIOLET, "#7c3aed"],
                    glow=VIOLET, size=13
                ),
                gradient_btn(
                    "📦 Бирки по городам",
                    ft.Icons.QR_CODE_ROUNDED,
                    on_click=self.on_zy_city_labels,
                    colors=[EMERALD, TEAL],
                    glow=EMERALD, size=13
                ),
            ])            
        elif self.current_platform == "OTHER":
            wb_btns.append(
                gradient_btn("Загрузить XLSX",
                             ft.Icons.UPLOAD_FILE_ROUNDED,
                             on_click=self.on_browse_files,
                             colors=[SKY, "#0ea5e9"],
                             glow=SKY, size=13))


        header = ft.Row([
            ft.Column([
                ft.Text("ФАЙЛЫ", size=14,
                        weight=ft.FontWeight.W_600, color=TEXT),
                ft.Text(f"{len(files)} в incoming", size=11, color=TEXT_DIM),
            ], spacing=2, tight=True),
            ft.Checkbox(ref=self._select_all_var, label="Все", value=False,
                        fill_color=INDIGO, check_color="#0B0F19",
                        label_style=ft.TextStyle(color=TEXT_DIM, size=12),
                        on_change=self.on_toggle_select_all),
            ft.Container(expand=True),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        row_btns = ft.Row([
            gradient_btn("Списать выбранные", ft.Icons.BOLT_ROUNDED,
                         on_click=self.on_batch_send,
                         colors=[EMERALD, TEAL], glow=EMERALD, size=13),
            *wb_btns,
            glass_btn("Очистить", ft.Icons.DELETE_OUTLINE_ROUNDED,
                      self.on_clear_files),
            glass_btn("Обзор...", ft.Icons.FOLDER_OPEN_ROUNDED,
                      self.on_browse_files),
        ], spacing=8, wrap=True, run_spacing=8)

        if files:
            body = ft.Column([self._file_row(p) for p in files[:50]],
                             spacing=6)
        else:
            body = ft.Container(
                height=150, alignment=ALIGN_C,
                content=ft.Column([
                    ft.Icon(ft.Icons.CLOUD_UPLOAD_OUTLINED,
                            size=54, color=TEXT_FAINT),
                    ft.Text("Нет файлов. Нажмите «Обзор...» или «Забрать WB».",
                            size=13, color=TEXT_FAINT),
                ], spacing=10, tight=True,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER))

        return glass(ft.Column([
            header, ft.Container(height=8), row_btns,
            ft.Container(height=4), body,
        ], spacing=6, tight=True), no_blur=True)

    def _orders_info_for_file(self, p: Path, ftype: str):
        if ftype == "FBO":
            try:
                from write_off_fbo import parse_fbo_xlsx
                rows = parse_fbo_xlsx(p)
                if rows:
                    return len(rows), "file", f"Строк в FBO: {len(rows)}"
            except Exception:
                pass
            return None, None, ""
        try:
            n = get_orders_count(self.root_dir, p, ftype)
            if isinstance(n, int) and n > 0:
                processed = load_wb_processed(self.root_dir)
                for info in processed.values():
                    if info.get("file") == p.name:
                        return n, "wb", f"Заказов в поставке: {n}"
                manual = load_manual_orders(self.root_dir)
                if str(n) == str(manual.get(p.name, "")):
                    return n, "man", f"Заказов (вручную): {n}"
                return n, "wb", f"Заказов: {n}"
        except Exception:
            pass
        try:
            if ftype == "OZON_TXT":
                items = load_ozon_txt_file(p)
            elif ftype == "ZY":
                items = load_zy_file(p)
            else:
                items = load_supply_file(p)
            n = len(items or [])
            if n > 0:
                return n, "file", f"Позиций в файле: {n}"
        except Exception:
            pass
        return None, None, ""

    def _file_row(self, p: Path):
        ftype = detect_file_type(p)
        fwid = self._get_file_warehouse(p, ftype)
        wh = WAREHOUSES.get(fwid) if fwid in WAREHOUSES else None
        icon = {"OZON_TXT": "[OZON]", "OZON_FBS": "[OZON]",
                "ZY": "[ЗЯ]", "FBO": "[FBO]"}.get(ftype, "[FBS]")

        orders_n, orders_src, orders_tip = self._orders_info_for_file(p, ftype)

        mark_info = None
        if self.current_platform == "WB":
            try:
                mark_info = get_marking_info(self.root_dir, p, ftype)
            except Exception:
                mark_info = None
        mark_errors = (mark_info or {}).get("errors", 0) or 0
        mark_ready = (mark_info or {}).get("ready")
        mark_required = (mark_info or {}).get("required")

        selected = (self.selected_file == p)
        base_bg = wo(0.12, "white") if selected else wo(0.04, "white")
        hover_bg = wo(0.16, "white")

        def click(_e, path=p):
            self.on_select_file(path)

        def delete(_e, path=p):
            self.on_delete_file(path)

        wh_badge = ft.Container()
        if wh:
            accent = wh_accent(fwid)
            wh_badge = ft.Container(
                content=ft.Text(f"{wh['emoji']} {wh['name']}",
                                size=11, weight=ft.FontWeight.W_600,
                                color=TEXT),
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                bgcolor=wo(0.18, accent),
                border_radius=ft.BorderRadius.all(6))

        mark_badges = []
        if (mark_ready is not None and mark_required is not None
                and mark_required > 0):
            ok_all = (mark_ready == mark_required)
            col = EMERALD if ok_all else AMBER
            mark_badges.append(ft.Container(
                content=ft.Text(f"собрано {mark_ready}/{mark_required}",
                                size=11, weight=ft.FontWeight.W_600,
                                color="white"),
                padding=ft.Padding.symmetric(horizontal=7, vertical=4),
                bgcolor=col,
                border_radius=ft.BorderRadius.all(6),
                tooltip="Собрано / требуется с маркировкой"))
        if mark_errors > 0:
            mark_badges.append(ft.Container(
                content=ft.Text(f"⚠ ошибок: {mark_errors}",
                                size=11, weight=ft.FontWeight.W_600,
                                color="white"),
                padding=ft.Padding.symmetric(horizontal=7, vertical=4),
                bgcolor=ROSE,
                border_radius=ft.BorderRadius.all(6),
                tooltip="Заказы, которые не прошли по маркировке"))

        orders_badge = ft.Container()
        if orders_n is not None:
            if orders_src == "wb":
                bg, brd, ic = TEAL_DK, wo(0.35, TEAL), ft.Icons.CALENDAR_TODAY_ROUNDED
            elif orders_src == "man":
                bg, brd, ic = "#7c3aed", wo(0.35, VIOLET), ft.Icons.EDIT_CALENDAR_ROUNDED
            else:
                bg, brd, ic = wo(0.15, "white"), wo(0.20, "white"), ft.Icons.LIST_ALT_ROUNDED
            orders_badge = ft.Container(
                content=ft.Row([
                    ft.Icon(ic, size=12, color="white"),
                    ft.Text(str(orders_n), size=11,
                            weight=ft.FontWeight.W_600, color="white"),
                ], spacing=4, tight=True),
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                bgcolor=bg,
                border=ft.Border.all(1, brd),
                border_radius=ft.BorderRadius.all(6),
                tooltip=orders_tip)

        file_chk = ft.Checkbox(
            value=(p.name in self._selected_files),
            fill_color=INDIGO, check_color="#0B0F19",
            on_change=lambda e, name=p.name:
                self.on_toggle_file(name, e.control.value))

        right_group = ft.Row([
            orders_badge,
            ft.Container(
                content=ft.Text("✕", size=13, color="white",
                                weight=ft.FontWeight.W_600),
                width=36, height=30,
                alignment=ALIGN_C, bgcolor="#d946ef",
                border_radius=ft.BorderRadius.all(8),
                on_click=delete, ink=True),
        ], spacing=8, tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        c = ft.Container(
            content=ft.Row([
                file_chk,
                ft.Icon(ft.Icons.DESCRIPTION_ROUNDED, size=18, color=TEXT_DIM),
                wh_badge, *mark_badges,
                ft.Text(f"{icon}  {p.name}", size=12, color=TEXT, expand=True),
                right_group,
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=14, vertical=10),
            bgcolor=base_bg,
            border=ft.Border.all(
                1, wo(0.35, INDIGO) if selected else wo(0.08, "white")),
            border_radius=ft.BorderRadius.all(10),
            on_click=click, ink=True)
        return attach_hover(c, base_bg=base_bg, hover_bg=hover_bg, scale=1.005)

    def _get_file_warehouse(self, path, ftype=None):
        if ftype is None:
            ftype = detect_file_type(path)

        if ftype == "ZY":
            return 5

        if ftype == "OZON_TXT":
            return self.current_wid

        if ftype == "OZON_FBS":
            try:
                wid, _, _ = detect_ozon_warehouse(path)
                if wid is not None:
                    return wid
            except Exception:
                pass
            return self._detect_wid_by_content_for_file(path, ftype)

        if ftype == "FBO":
            return self._detect_wid_by_content_for_file(path, ftype)

        processed = load_wb_processed(self.root_dir)
        for info in processed.values():
            if info.get("file") == path.name:
                wid = info.get("our_wid")
                if wid in WAREHOUSES:
                    return wid
        return self._detect_wid_by_content_for_file(path, ftype)

    def _detect_wid_by_content_for_file(self, path, ftype):
        try:
            if ftype == "FBO":
                from write_off_fbo import parse_fbo_xlsx
                rows = parse_fbo_xlsx(path)
                items = [{"name": r.name, "qty": r.qty,
                          "article": r.article, "shk": r.barcode}
                         for r in rows]
            elif ftype == "OZON_FBS":
                items = load_supply_file(path)
            elif ftype == "ZY":
                items = load_zy_file(path)
            else:
                items = load_supply_file(path)
        except Exception:
            return None
        try:
            from write_off_utils import detect_wid_by_content
            wid, scores = detect_wid_by_content(items)
        except Exception:
            return None
        return wid

    # ── «ПОЗИЦИИ» ──────────────────────────────────────────────

    def build_positions_card(self):
        self._bundle_containers = []
        n = len(self.contents)
        total = self.total_units
        skipped = sum(len(v) for v in self.skipped.values())
        mark_bad_n = sum(1 for c in self.contents
                         if c.get("_marking_error"))
        excl_n = sum(1 for c in self.contents
                     if c.get("_marking_excluded"))

        info_parts = [f"{n} поз. · {total} шт. · пропущено {skipped}"]
        if mark_bad_n:
            info_parts.append(f"маркировка ⚠ {mark_bad_n}")
        if excl_n:
            info_parts.append(f"исключено {excl_n}")

        header = ft.Row([
            ft.Column([
                ft.Text("ПОЗИЦИИ К СПИСАНИЮ", size=14,
                        weight=ft.FontWeight.W_600, color=TEXT),
                ft.Text(" · ".join(info_parts),
                        size=11, color=TEXT_DIM),
            ], spacing=2, tight=True),
            ft.Container(expand=True),
            glass_btn("+ Добавить", ft.Icons.ADD_ROUNDED, self.on_add_item),
            glass_btn("Сбросить", ft.Icons.RESTART_ALT_ROUNDED,
                      self.on_reset_edits),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        if self.contents:
            body = ft.Column([self._pos_row(c) for c in self.contents[:200]],
                             spacing=4)
        else:
            body = ft.Container(
                height=160, alignment=ALIGN_C,
                content=ft.Column([
                    ft.Icon(ft.Icons.INBOX_OUTLINED, size=44, color=TEXT_FAINT),
                    ft.Text("Нет позиций к списанию", size=13, color=TEXT_FAINT),
                ], spacing=10, tight=True,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER))

        skipped_block = ft.Container()
        if skipped:
            skipped_block = self._build_skipped_block()

        return glass(ft.Column([header, ft.Container(height=4), body,
                                skipped_block], spacing=6, tight=True),
                     no_blur=True)

    # ── Блок «ПРОПУЩЕНО» с кнопкой добавления ID ─────────────

    def _build_skipped_block(self):
        parts = []

        no_map = self.skipped.get("no_mapping", []) or []
        if no_map:
            rows = [ft.Text(f"Нет ID (не в маппинге): {len(no_map)}",
                            size=12, color=AMBER,
                            weight=ft.FontWeight.W_600)]
            for it in no_map[:30]:
                rows.append(self._skipped_add_row(it))
            if len(no_map) > 30:
                rows.append(ft.Text(f"  · и ещё {len(no_map)-30}...",
                                    size=11, color=TEXT_FAINT))
            parts.append(ft.Column(rows, spacing=4, tight=True))

        for title, key, color in [
            ("Нет строки в остатках", "no_csv_row", AMBER),
            ("Недостаточно остатка", "insufficient", ROSE)]:
            block = self._skipped_group(title, self.skipped.get(key, []), color)
            if block is not None:
                parts.append(block)

        if not parts:
            return ft.Container()
        return ft.Container(
            content=ft.Column([
                ft.Text("ПРОПУЩЕНО", size=11, color=TEXT_FAINT,
                        weight=ft.FontWeight.W_600), *parts,
            ], spacing=8, tight=True),
            padding=ft.Padding.only(top=10))

    def _skipped_group(self, title, items, color):
        if not items:
            return None
        rows = [ft.Text(f"{title}: {len(items)}", size=12,
                        color=color, weight=ft.FontWeight.W_600)]
        for it in items[:8]:
            rows.append(ft.Text(
                f"  · {it.get('name','?')[:80]} (x{it.get('qty','?')})",
                size=11, color=TEXT_DIM))
        if len(items) > 8:
            rows.append(ft.Text(f"  · и ещё {len(items)-8}...",
                                size=11, color=TEXT_FAINT))
        return ft.Column(rows, spacing=2, tight=True)

    def _skipped_add_row(self, it):
        name = it.get("name", "?")
        qty = it.get("qty", 0)
        art = (it.get("article") or "").strip()
        shk = (it.get("shk") or "").strip()

        id_f = ft.TextField(
            hint_text="ID", width=84, height=30, text_size=12,
            text_align=ft.TextAlign.CENTER,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT,
            content_padding=ft.Padding.symmetric(horizontal=6, vertical=2))

        def do_save(_e=None):
            raw = (id_f.value or "").strip()
            if not raw.isdigit():
                self.set_status(f"{name[:40]}: ID должен быть числом", ROSE)
                return
            try:
                from write_off_user_mapping import add as um_add
                ok = um_add(self.root_dir, self.current_wid,
                            name=name or None,
                            barcode=shk or None,
                            article=art or None,
                            item_id=int(raw))
            except Exception as e:
                self.set_status(f"Ошибка сохранения: {e}", ROSE)
                return
            if not ok:
                self.set_status("Не удалось сохранить", ROSE)
                return
            self.set_status(f"{name[:40]} → ID {raw}", EMERALD)
            try:
                self.recompute()
            except Exception:
                pass
            self.rebuild()

        id_f.on_submit = lambda e: do_save()

        btn = ft.Container(
            content=ft.Text("＋", size=15, color="white",
                            weight=ft.FontWeight.W_600),
            width=30, height=30, alignment=ALIGN_C,
            bgcolor=EMERALD,
            border_radius=ft.BorderRadius.all(6),
            on_click=do_save, ink=True,
            tooltip="Привязать ID к этому товару")

        parts = []
        if art:
            parts.append(f"арт: {art}")
        if shk:
            parts.append(f"ШК: {shk}")
        hint_txt = "  ·  ".join(parts)

        name_block = ft.Column([
            ft.Text(name[:90], size=11, color=TEXT, expand=True),
            (ft.Text(hint_txt, size=9, color=TEXT_FAINT)
             if hint_txt else ft.Container(height=0)),
        ], spacing=1, tight=True)

        return ft.Container(
            content=ft.Row([
                ft.Text("·", size=11, color=TEXT_DIM, width=8),
                ft.Container(content=name_block, expand=True),
                ft.Text(f"×{qty}", size=11, color=TEXT_FAINT, width=40,
                        text_align=ft.TextAlign.RIGHT),
                id_f,
                btn,
            ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=4, vertical=2))

    # ── строка позиции ────────────────────────────────────────

    def _pos_row(self, c):
        src = c.get("_src") or {}
        base_name = src.get("name", "—")
        extra = src.get("_extra_sources") or []
        track_name = src.get("_track_name", "")
        if track_name:
            name = f"{base_name}  [➔ {track_name}]"
        else:
            name = f"{base_name}  (+{len(extra)} поз.)" if extra else base_name

        qty = abs(int(c["amount"]))
        item_id = c["id"]
        
        have = c.get("_have")
        if have is None:
            have_txt = ""
            have_color = TEXT_DIM
        elif have > 0:
            have_txt = f"ост. {have} → {c.get('_have_after','?')}"
            have_color = EMERALD
        else:
            have_txt = f"ост. {have} ⚠"
            have_color = ROSE

        marking_err = bool(c.get("_marking_error"))
        marking_excl = bool(c.get("_marking_excluded"))

        if marking_err and marking_excl:
            bg = wo(0.02, "white")
        elif marking_err:
            bg = wo(0.10, ROSE)
        else:
            bg = wo(0.04, "white")

        left_parts = []

        if marking_err:
            chk = ft.Checkbox(
                value=(not marking_excl),
                fill_color=ROSE, check_color="#ffffff",
                on_change=lambda e, cc=c:
                    self._toggle_marking(c, e.control.value))
            left_parts.append(chk)

        left_parts.append(ft.Container(
            content=ft.Text(str(item_id), size=11,
                            color=TEXT, weight=ft.FontWeight.W_600),
            padding=ft.Padding.symmetric(horizontal=10, vertical=4),
            bgcolor=wo(0.18, INDIGO),
            border_radius=ft.BorderRadius.all(6), width=72))

        if marking_err:
            badge_txt = "⚠ МАРКИРОВКА · выкл" if marking_excl else "⚠ МАРКИРОВКА"
            left_parts.append(ft.Container(
                content=ft.Text(badge_txt, size=10,
                                weight=ft.FontWeight.W_600, color="white"),
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                bgcolor=ROSE if not marking_excl else wo(0.35, ROSE),
                border_radius=ft.BorderRadius.all(6)))

        if marking_err:
            qty_f = ft.TextField(
                value=str(qty),
                width=70, height=30, text_size=13,
                text_align=ft.TextAlign.CENTER,
                keyboard_type=ft.KeyboardType.NUMBER,
                bgcolor=wo(0.05, "white"),
                border_color=wo(0.20, "white"),
                color=(TEXT_DIM if marking_excl else TEXT),
                content_padding=ft.Padding.symmetric(horizontal=6, vertical=2))
            qty_f.on_blur = lambda e, cc=c, f=qty_f: \
                self._edit_marking_qty(cc, f.value)
            qty_f.on_submit = lambda e, cc=c, f=qty_f: \
                self._edit_marking_qty(cc, f.value)
            right = ft.Row([
                ft.Text("−", size=13, color=ROSE,
                        weight=ft.FontWeight.W_600),
                qty_f,
            ], spacing=4, tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER)
        else:
            right = ft.Text(f"−{qty}", size=13,
                            color=(TEXT_DIM if marking_excl else ROSE),
                            weight=ft.FontWeight.W_600, width=60)

        row_content = ft.Row([
            *left_parts,
            ft.Text(name, size=12,
                    color=(TEXT_DIM if marking_excl else TEXT),
                    expand=True),
            ft.Text(have_txt, size=11, color=have_color, weight=ft.FontWeight.W_600),
            right,
        ], spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        # Проверяем, является ли эта позиция раскрытым набором
        is_bundle = bool(src.get("_track_name")) or src.get("_set_from") is not None

        if is_bundle:
            container = ft.Container(
                content=row_content,
                padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                bgcolor=bg,
                border_radius=ft.BorderRadius.all(8),
                border=ft.Border.all(1, wo(0.15, "#A78BFA")),
                animate=ft.Animation(1200, ft.AnimationCurve.EASE_IN_OUT)
            )
            
            # Регистрируем контейнер для пульсации
            if not hasattr(self, "_bundle_containers"):
                self._bundle_containers = []
            self._bundle_containers.append(container)
            self._start_bundle_pulse()
            
        else:
            container = ft.Container(
                content=row_content,
                padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                bgcolor=bg,
                border_radius=ft.BorderRadius.all(8)
            )

        if extra:
            def _show_sources(_e=None, _id=c["id"], _base=base_name,
                              _extra=list(extra),
                              _amount=abs(int(c["amount"]))):
                lines = [f"ID {_id}  ·  итого −{_amount}", "",
                         "Базовое имя:", f"  · {_base}"]
                if _extra:
                    lines.append("")
                    lines.append("Дополнительные источники:")
                    for e in _extra:
                        lines.append(f"  · {e}")
                dlg = dark_dialog(
                    modal=True,
                    title=ft.Text(f"Источники ID {_id}", size=15,
                                  weight=ft.FontWeight.W_600, color=TEXT),
                    content=ft.Container(
                        content=ft.Column([
                            ft.Text(line, size=11, color=TEXT,
                                    selectable=True)
                            for line in lines
                        ], spacing=2, tight=True),
                        width=680, height=400),
                    actions=[dark_text_button(
                        "Понятно", lambda e: self._pop_dialog(),
                        color=INDIGO)])
                self._show_dialog(dlg)
            container.on_click = _show_sources
            container.ink = True

        return container

    def _edit_marking_qty(self, item, raw_value):
        raw = (raw_value or "").strip()
        if not raw.isdigit():
            return
        q = int(raw)
        if q <= 0:
            return
        old = abs(int(item["amount"]))
        if q == old:
            return
        item["amount"] = -q
        if item.get("_have") is not None:
            item["_have_after"] = item["_have"] - q
        self.total_units = sum(abs(int(x["amount"]))
                               for x in self.contents)
        try:
            self._save_current_edits()
        except Exception:
            pass
        self.rebuild()
        self.set_status(f"ID {item['id']}: количество → {q}", INDIGO)

    def _toggle_marking(self, item, is_on):
        item["_marking_excluded"] = (not is_on)
        try:
            self._save_current_edits()
        except Exception:
            pass
        self.rebuild()

    # ── общие обработчики файлов ──────────────────────────────

    def on_browse_files(self):
        def handler(files):
            if not files:
                return
            incoming = self.root_dir / "incoming"
            incoming.mkdir(exist_ok=True)
            copied = 0
            for f in files:
                src = Path(f.path)
                target = incoming / src.name
                if target.exists():
                    stamp = datetime.now().strftime("%H%M%S")
                    target = incoming / f"{src.stem}_{stamp}{src.suffix}"
                try:
                    shutil.copy2(str(src), str(target))
                    copied += 1
                except Exception:
                    pass
            self.rebuild()
            self.set_status(f"Загружено файлов: {copied}", EMERALD)

        self._pick_files_async(["xlsx", "txt"], handler)

    def on_fetch_zy(self):
        def handler(files):
            if not files:
                return
            incoming = self.root_dir / "incoming"
            incoming.mkdir(exist_ok=True)
            last = None
            for f in files:
                src = Path(f.path)
                target = incoming / src.name
                if target.exists():
                    stamp = datetime.now().strftime("%H%M%S")
                    target = incoming / f"{src.stem}_{stamp}{src.suffix}"
                try:
                    shutil.copy2(str(src), str(target))
                    last = target
                except Exception:
                    pass
            if last is None:
                self.set_status("Не удалось загрузить файл", ROSE)
                return
            self.rebuild()
            try:
                self.on_select_file(last)
            except Exception:
                pass
            self.set_status(f"ЗЯ: загружен {last.name}", EMERALD)

        self._pick_files_async(["xlsx"], handler)

    # ── Генератор маркировки ЗЯ ──────────────────────────────

    def on_zy_labels(self):
        """Точка входа: выбрать исходный docx → превью → генерация."""
        try:
            from flet_zy_labels import HAS_DOCX
        except ImportError:
            self.set_status("Нет модуля flet_zy_labels.py", ROSE)
            return
        if not HAS_DOCX:
            self.set_status(
                "Нужен python-docx:  pip install python-docx", ROSE)
            return

        def handler(files):
            if not files:
                return
            src = Path(files[0].path)
            if src.suffix.lower() != ".docx":
                self.set_status("Нужен файл .docx", AMBER)
                return
            try:
                from flet_zy_labels import parse_shipments
                shipments = parse_shipments(src)
            except Exception as e:
                self.set_status(f"Ошибка парсинга: {e}", ROSE)
                return
            if not shipments:
                self.set_status(
                    "Не нашёл ни одной отгрузки. Проверь, что это "
                    "«Маркировка ЗЯ» с блоками «Грузоотправитель:»",
                    AMBER)
                return
            self._zy_labels_preview(src, shipments)

        self._pick_files_async(["docx"], handler)

    def _zy_labels_preview(self, src: Path, shipments):
        """Диалог: чекбоксы отгрузок → генерация ОТДЕЛЬНЫХ файлов для каждой."""
        import re
        from flet_zy_labels import build_document_for_shipment, plan_summary

        plans = plan_summary(shipments)
        total_boxes = sum(n for _, n, _ in plans)
        total_pages = sum(p for _, _, p in plans)

        checkboxes = []
        rows = []
        for idx, (sh, boxes, pages) in enumerate(plans):
            upd = sh.get("upd") or f"Отгрузка {idx + 1}"
            cb = ft.Checkbox(
                value=True,
                fill_color=EMERALD, check_color="#0B0F19")
            checkboxes.append((cb, sh))

            rows.append(ft.Container(
                content=ft.Row([
                    cb,
                    ft.Container(
                        content=ft.Text("УПД", size=10, color="white",
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(
                            horizontal=8, vertical=3),
                        bgcolor=wo(0.18, INDIGO),
                        border_radius=ft.BorderRadius.all(5), width=52),
                    ft.Text(upd[:70], size=11, color=TEXT, expand=True),
                    ft.Text(f"{boxes} шт", size=11,
                            color=EMERALD, weight=ft.FontWeight.W_600,
                            width=70, text_align=ft.TextAlign.RIGHT),
                    ft.Text(f"{pages} стр.", size=11, color=TEXT_DIM,
                            width=60, text_align=ft.TextAlign.RIGHT),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                bgcolor=wo(0.04, "white"),
                border_radius=ft.BorderRadius.all(8)))

        summary_lbl = ft.Text(
            f"Всего этикеток: {total_boxes}  ·  страниц: {total_pages}",
            size=11, color=TEXT_DIM)

        def on_generate(_e=None):
            selected = [sh for cb, sh in checkboxes if cb.value]
            if not selected:
                self.set_status("Выбери хотя бы одну отгрузку", AMBER)
                return
                
            out_dir = Path("C:/wb") / "Маркировка_ЗЯ_этикетки"
            out_dir.mkdir(parents=True, exist_ok=True) 
            
            ok_count = 0
            try:
                for sh in selected:
                    upd_str = sh.get("upd", "УПД")
                    safe_name = re.sub(r'[\\/:*?"<>|]', '_', upd_str)
                    safe_name = f"{safe_name} ({sh['total_boxes']} коробов).docx"
                    out_path = out_dir / safe_name
                    
                    build_document_for_shipment(sh, out_path)
                    ok_count += 1
            except Exception as e:
                self.set_status(f"Ошибка генерации: {e}", ROSE)
                return
                
            self._pop_dialog()
            self.set_status(
                f"🏷 Готово! Создано файлов: {ok_count}. Папка: C:\\wb\\Маркировка_ЗЯ_этикетки", EMERALD)
            try:
                file_open(out_dir)
            except Exception:
                pass

        content = ft.Column([
            ft.Text(f"📄 {src.name}", size=12, color=TEXT,
                    weight=ft.FontWeight.W_600),
            ft.Text("Будет создана папка 'Маркировка_ЗЯ_этикетки' с отдельным "
                    "Word-файлом для каждого выбранного УПД.",
                    size=11, color=TEXT_DIM),
            ft.Container(height=6),
            ft.Container(
                content=ft.Column(rows, spacing=4),
                height=min(340, 60 * len(rows) + 20)),
            ft.Container(height=6),
            summary_lbl,
        ], spacing=6, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("🏷 Маркировка ЗЯ (отдельные файлы)", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=720),
            actions=[
                dark_text_button("Отмена",
                                 lambda e: self._pop_dialog(),
                                 color=TEXT_DIM),
                dark_text_button("Сгенерировать файлы", on_generate,
                                 color=EMERALD)])
        self._show_dialog(dlg)

    def on_clear_files(self):
        incoming = self.root_dir / "incoming"
        files = list(incoming.glob("*.xlsx")) + list(incoming.glob("*.txt"))
        if not files:
            self.set_status("Список пуст", AMBER)
            return
        for f in files:
            try:
                f.unlink()
            except Exception:
                pass
        self.selected_file = None
        self.contents = []
        self.total_units = 0
        self._selected_files.clear()
        self.rebuild()
        self.set_status(f"Удалено файлов: {len(files)}", EMERALD)

    def on_select_file(self, path: Path):
        self.selected_file = path
        self.selected_file_type = detect_file_type(path)
        fwid = self._get_file_warehouse(path, self.selected_file_type)
        if fwid in WAREHOUSES:
            self.locked_wid = fwid
            self.current_wid = fwid
        else:
            self.locked_wid = None

        if self.selected_file_type == "FBO":
            if self.current_platform in ("WB_FBO", "OZON_FBO"):
                try:
                    from write_off_fbo import parse_fbo_xlsx
                    rows = parse_fbo_xlsx(path)
                    self._apply_fbo_rows(rows)
                except Exception as e:
                    self.set_status(f"FBO: ошибка парсинга {e}", ROSE)
            else:
                self.set_status(
                    f"{path.name} — FBO-файл. Переключитесь на "
                    f"«Wildberries FBO» или «Ozon FBO».", AMBER)
            self.rebuild()
            return

        self.recompute()
        self.rebuild()
        self.set_status(f"Выбран: {path.name} · {len(self.contents)} поз.",
                        INDIGO)

    def on_delete_file(self, path: Path):
        try:
            path.unlink()
        except Exception:
            pass
        if self.selected_file == path:
            self.selected_file = None
            self.contents = []
            self.total_units = 0
        self._selected_files.discard(path.name)
        self.rebuild()

    def on_reset_edits(self):
        if not self.selected_file:
            return
        self.edits.pop(self.selected_file.name, None)
        self.recompute()
        self.rebuild()

    def on_toggle_select_all(self, e):
        val = bool(e.control.value)
        if val:
            incoming = self.root_dir / "incoming"
            self._selected_files = {
                p.name for p in
                list(incoming.glob("*.xlsx")) + list(incoming.glob("*.txt"))}
            self.set_status(f"Выбрано файлов: {len(self._selected_files)}",
                            INDIGO)
        else:
            self._selected_files.clear()
            self.set_status("Снято выделение", TEXT_DIM)
        self.rebuild()

    def on_toggle_file(self, name, val):
        if val:
            self._selected_files.add(name)
        else:
            self._selected_files.discard(name)
        self.set_status(f"Выбрано файлов: {len(self._selected_files)}",
                        INDIGO if self._selected_files else TEXT_DIM)

    def _pick_files_async(self, extensions, on_result, allow_multiple=True):
        async def run():
            if self._filepicker is None:
                self._filepicker = ft.FilePicker()
                placed = False
                for cname in ("services", "overlay"):
                    try:
                        getattr(self.page, cname).append(self._filepicker)
                        placed = True
                        break
                    except Exception:
                        continue
                if not placed:
                    self.set_status("FilePicker недоступен", ROSE)
                    return
                self.page.update()
            try:
                files = await self._filepicker.pick_files(
                    allow_multiple=allow_multiple,
                    allowed_extensions=extensions,
                    dialog_title="Выберите файлы")
            except Exception as e:
                self.set_status(f"Файлы: {e}", ROSE)
                return
            on_result(files or [])
        try:
            self.page.run_task(run)
        except Exception as e:
            self.set_status(f"Файловый диалог: {e}", ROSE)

    # ── WB забор ──────────────────────────────────────────────

    def _set_date_field(self, field, dt):
        if dt is None:
            return
        try:
            field.value = dt.strftime("%d.%m.%Y")
            field.update()
        except Exception:
            pass

    def on_fetch_wb(self, store_filter=None):
        if self.current_platform not in ("WB",):
            self.set_status("Забор WB недоступен для этой платформы", AMBER)
            return
        date_f = ft.TextField(
            label="Дата", hint_text="ДД.ММ.ГГГГ  ·  пусто = все",
            text_size=13, expand=True,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        cal_btn = ft.Container(
            content=ft.Icon(ft.Icons.CALENDAR_MONTH_ROUNDED,
                            size=20, color=TEXT),
            padding=ft.Padding.symmetric(horizontal=14, vertical=12),
            bgcolor=wo(0.10, "white"),
            border=ft.Border.all(1, wo(0.15, "white")),
            border_radius=ft.BorderRadius.all(10), ink=True,
            on_click=lambda e: self._open_calendar(
                lambda dt: self._set_date_field(date_f, dt)))
        only_new_sw = ft.Switch(
            label="Только новые (не скачанные ранее)",
            value=False, active_color=EMERALD)

        def go():
            raw = (date_f.value or "").strip()
            date_filter = "all"
            if raw:
                try:
                    d = datetime.strptime(raw, "%d.%m.%Y").date()
                    date_filter = d.strftime("%Y-%m-%d")
                except Exception:
                    self.set_status("Дата ДД.ММ.ГГГГ", ROSE)
                    return False
            self._fetch_wb_run(date_filter, store_filter,
                               only_new=only_new_sw.value)
            return True

        store_label = ""
        if store_filter:
            store_label = WB_STORES.get(str(store_filter), {}).get(
                "label", str(store_filter))
        title = "Забрать WB" + (f" · {store_label}" if store_label else "")

        self._dialog(title,
            ft.Column([
                ft.Text("Пусто — все активные. Параллельно 5 потоков.",
                        size=11, color=TEXT_DIM),
                ft.Row([date_f, cal_btn], spacing=8,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                only_new_sw,
            ], spacing=12, tight=True),
            go, ok_text="Забрать", ok_color=INDIGO)

    def _fetch_wb_run(self, date_filter, store_filter=None, only_new=True):
        cookie = load_wb_cookie(self.root_dir)
        if not cookie:
            self.set_status("Нет WB-cookie", AMBER)
            return

        self.set_status("Забираю WB...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                data = wb_fetch_overview(cookie)
            except Exception as e:
                self.page.run_task(self._async_status, f"WB: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return

            supplies = data.get("supplies", []) or []
            log = [f"Всего от WB: {len(supplies)}"]

            # 1. Фильтр по статусу
            active = [s for s in supplies
                      if (s.get("lifecycle") or "").lower()
                      not in EXCLUDED_LIFECYCLES]
            log.append(f"В доставке/активных: {len(active)}")

            # 2. Фильтр по дате
            if date_filter != "all":
                active = [s for s in active
                          if (s.get("createdAt") or "")[:10] == date_filter]
                log.append(f"Совпало по дате ({date_filter}): {len(active)}")

            # 3. Фильтр по магазину
            if store_filter:
                active = [s for s in active
                          if str(s.get("storeOid", "")) == str(store_filter)]
                log.append(f"Совпало по магазину: {len(active)}")

            processed = load_wb_processed(self.root_dir)
            
            # 4. Фильтр "Только новые"
            new_supplies = ([s for s in active if s.get("id") not in processed]
                            if only_new else active)
            
            skipped = len(active) - len(new_supplies)
            if skipped > 0:
                log.append(f"Пропущено (уже качали): {skipped}")

            if not new_supplies:
                log.append("Нет новых поставок для скачивания.")
                self.page.run_task(self._show_wb_log, log)
                self.page.run_task(self._async_status, "Нет новых поставок", AMBER)
                self.page.run_task(self._set_progress, False)
                return

            self.page.run_task(self._async_status,
                               f"Скачиваю {len(new_supplies)}...", INDIGO)
            incoming = self.root_dir / "incoming"
            incoming.mkdir(exist_ok=True)
            lock = threading.Lock()
            counter = {"done": 0}
            ok = 0
            errs = []

            def dl(s):
                sid = s.get("id", "")
                store_oid = str(s.get("storeOid", ""))
                info = WB_STORES.get(store_oid, {})
                our_wid = info.get("our_wid")
                
                if not our_wid:
                    return None, f"{sid}: Неизвестный магазин (storeOid={store_oid})", sid
                
                fname = wb_format_filename(s)
                target = incoming / fname
                try:
                    wb_download_supply(cookie, store_oid, sid, target)
                except Exception as e:
                    return None, f"{sid}: Ошибка файла ({str(e)[:60]})", sid
                
                try:
                    detail = wb_fetch_supply_detail(cookie, store_oid, sid) or {}
                except Exception:
                    detail = {}
                
                return {"sid": sid, "our_wid": our_wid, "file": fname,
                        "store": info.get("label", ""), "detail": detail}, None, sid

            with ThreadPoolExecutor(max_workers=WB_PARALLEL_WORKERS) as pool:
                futs = [pool.submit(dl, s) for s in new_supplies]
                for fut in as_completed(futs):
                    try:
                        result, err, sid = fut.result()
                    except Exception as e:
                        errs.append(f"Ошибка потока: {e}")
                        continue
                        
                    with lock:
                        counter["done"] += 1
                        done = counter["done"]
                        
                    if result is None:
                        errs.append(err)
                    else:
                        d = result["detail"]
                        processed[result["sid"]] = {
                            "downloaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "store": result["store"],
                            "our_wid": result["our_wid"],
                            "file": result["file"],
                            "orders_count": d.get("orders_count"),
                            "assembled_count": d.get("assembled_count"),
                            "marking_required": d.get("marking_required"),
                            "marking_ready": d.get("marking_ready"),
                            "marking_errors": int(d.get("marking_errors") or 0),
                            "problem_orders": d.get("problem_orders") or [],
                        }
                        ok += 1
                        self.page.run_task(self._async_status,
                            f"Скачано {done}/{len(new_supplies)}: {result['file']}", INDIGO)

            save_wb_processed(self.root_dir, processed)
            
            log.append(f"Успешно скачано: {ok}")
            if errs:
                log.append(f"Ошибок: {len(errs)}")
                log.extend(errs)
                
            self.page.run_task(self._show_wb_log, log)
            self.page.run_task(self._async_status, 
                               f"Забрано: {ok} из {len(new_supplies)}", 
                               EMERALD if ok else ROSE)
            self.page.run_task(self._after_fetch)

        threading.Thread(target=worker, daemon=True).start()

    async def _show_wb_log(self, log_lines):
        """Показывает подробный отчет о скачивании WB."""
        import asyncio
        await asyncio.sleep(0)
        
        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Отчёт: Забрать WB", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                content=ft.Column([
                    ft.Text(line, size=12, 
                            color=(ROSE if "Ошибка" in line or "Неизвестный" in line else TEXT),
                            selectable=True)
                    for line in log_lines
                ], spacing=4, scroll=ft.ScrollMode.AUTO),
                width=600, height=min(400, 40 * len(log_lines) + 40)),
            actions=[dark_text_button("Ок", lambda e: self._pop_dialog(), color=EMERALD)])
        self._show_dialog(dlg)

    async def _after_fetch(self):
        self.rebuild()
        await self._set_progress(False)

    # ── Ozon FBS ──────────────────────────────────────────────

    def on_fetch_ozon(self):
        paste_f = ft.TextField(
            label="Текст со страницы поставки",
            multiline=True, min_lines=8, max_lines=14,
            text_size=11,
            hint_text="Можно Ctrl+V вручную, но проще кнопка ниже.",
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        err_lbl = ft.Text("", size=11, color=ROSE)
        preview_lbl = ft.Text("", size=11, color=TEXT_DIM)
        status_lbl = ft.Text("", size=11, color=SKY)

        pending = {"issues": None, "ok": False}

        def do_read_browser():
            status_lbl.value = "Подключаюсь..."
            err_lbl.value = ""
            try:
                status_lbl.update(); err_lbl.update()
            except Exception:
                pass

            def worker():
                def on_st(s):
                    self.page.run_task(self._ozon_read_status, status_lbl, s)
                try:
                    txt, err = read_fbs_page_from_browser(on_status=on_st)
                except Exception as e:
                    txt, err = None, str(e)
                if err:
                    self.page.run_task(self._ozon_read_status,
                                       status_lbl, f"Ошибка: {err}", ROSE)
                    return
                self.page.run_task(self._ozon_read_done,
                                   paste_f, txt, status_lbl,
                                   err_lbl, preview_lbl)
            threading.Thread(target=worker, daemon=True).start()

        def do_parse() -> bool:
            text = paste_f.value or ""
            if not text.strip():
                err_lbl.value = "Поле пустое"
                try: err_lbl.update()
                except Exception: pass
                return False
            items = parse_ozon_page_text(text)
            if not items:
                err_lbl.value = ("Не нашёл позиций. Убедись, что текст "
                                 "содержит блок «Мой склад».")
                try: err_lbl.update()
                except Exception: pass
                return False

            self._ozon_show_preview(items, preview_lbl)
            issues = self._ozon_apply_parsed(items)
            pending["issues"] = issues
            pending["ok"] = True

            status_lbl.value = (f"Применено: {len(items)} поз. "
                                 f"Проверь главное окно.")
            status_lbl.color = EMERALD
            try: status_lbl.update()
            except Exception: pass
            return True

        def on_ok_handler() -> bool:
            ok = do_parse()
            if ok and pending["issues"] is not None:
                self.page.run_task(self._show_ozon_issues_async,
                                   pending["issues"])
            return ok

        self._dialog("Забрать Ozon",
            ft.Column([
                ft.Text("1. Открой поставку в отдельном браузере (или нажми "
                        "«Прочитать из браузера»).\n"
                        "2. Программа сама логинится, открывает Ozon → "
                        "Поставки и раскрывает составы.",
                        size=11, color=TEXT_DIM),
                ft.Row([
                    gradient_btn("📥  Прочитать из браузера",
                                 ft.Icons.DOWNLOAD_ROUNDED, do_read_browser,
                                 colors=[SKY, "#0ea5e9"],
                                 glow=SKY, size=13),
                    ft.Container(expand=True),
                ], spacing=10),
                status_lbl, paste_f, err_lbl, preview_lbl,
            ], spacing=10, tight=True),
            on_ok_handler, ok_text="Распарсить",
            ok_color=SKY, width=920)

    async def _ozon_read_status(self, lbl, text, color=SKY):
        try:
            lbl.value = text; lbl.color = color; lbl.update()
        except Exception:
            pass
        import asyncio
        await asyncio.sleep(0)

    async def _ozon_read_done(self, paste_f, text, status_lbl,
                               err_lbl, preview_lbl):
        try:
            paste_f.value = text; paste_f.update()
        except Exception:
            pass
        items = parse_ozon_page_text(text)
        if not items:
            try:
                status_lbl.value = ("Прочитал, но позиций не нашёл. "
                                    "Похоже, вкладка не та — открой поставку "
                                    "и нажми снова.")
                status_lbl.color = AMBER; status_lbl.update()
            except Exception:
                pass
            return
        self._ozon_show_preview(items, preview_lbl)
        try:
            status_lbl.value = ("Прочитано. Нажми «Распарсить».")
            status_lbl.color = EMERALD; status_lbl.update()
        except Exception:
            pass

    def _ozon_show_preview(self, items, preview_lbl):
        bundles = [it for it in items
                   if it.get("is_bundle") and it.get("components")]
        bundles_empty = [it for it in items
                         if it.get("is_bundle")
                         and not it.get("components")]
        total = sum(it["qty"] for it in items if not it.get("cancelled"))
        lines = []
        for it in items[:6]:
            if it.get("cancelled"):
                lines.append(f"· {it['name'][:52]} × {it['qty']} (отменён)")
            elif it.get("is_bundle") and it.get("components"):
                lines.append(f"· {it['name'][:52]} × {it['qty']} "
                             f"→ {len(it['components'])} комп.")
            elif it.get("is_bundle"):
                lines.append(f"· {it['name'][:52]} × {it['qty']} "
                             f"(состав НЕ раскрыт)")
            else:
                lines.append(f"· {it['name'][:52]} × {it['qty']}")
        if len(items) > 6:
            lines.append(f"· … и ещё {len(items)-6}")
        preview_lbl.value = (
            f"Найдено: {len(items)} шт · {total} ед."
            + (f" · наборов: {len(bundles)}" if bundles else "")
            + (f" · не раскрыто: {len(bundles_empty)}"
               if bundles_empty else "")
            + "\n\n" + "\n".join(lines))
        try: preview_lbl.update()
        except Exception: pass

    # ── Матчинг Ozon-позиции ──────────────────────────────────

    def _detect_wid_from_parsed(self, items):
        from write_off_mappings import NAME_MAPPING, WAREHOUSE_MAPPING
        scores = {wid: 0 for wid in WAREHOUSE_ORDER}
        for wid in WAREHOUSE_ORDER:
            nm = NAME_MAPPING.get(wid, {}) or {}
            wm = WAREHOUSE_MAPPING.get(wid, {}) or {}
            if not nm and not wm:
                continue
            for it in items:
                if it.get("cancelled"):
                    continue
                name = it.get("name") or ""
                art = it.get("article") or ""
                if _match_name_in_map(name, nm) is not None:
                    scores[wid] += 2
                elif art and art in wm:
                    scores[wid] += 1
                for c in (it.get("components") or []):
                    cn = c.get("name") or ""
                    ca = c.get("article") or ""
                    if _match_name_in_map(cn, nm) is not None:
                        scores[wid] += 2
                    elif ca and ca in wm:
                        scores[wid] += 1
        if not any(scores.values()):
            return None, scores
        best = max(scores.items(), key=lambda kv: kv[1])
        return best[0], scores

    def _match_ozon_item(self, wid, name, art):
        from write_off_mappings import (
            NAME_MAPPING, OZON_MAPPING, WAREHOUSE_MAPPING)

        try:
            u = um_lookup_name(wid, name)
            if u is not None:
                return int(u), "user:имя"
        except Exception:
            pass
        if art:
            try:
                u = um_lookup_art(wid, art)
                if u is not None:
                    return int(u), "user:арт"
            except Exception:
                pass

        nid = _match_name_in_map(name, NAME_MAPPING.get(wid, {}) or {})
        if nid is not None:
            return int(nid), "NAME_MAPPING"

        if art:
            v = (WAREHOUSE_MAPPING.get(wid, {}) or {}).get(art)
            if v is None:
                v = (OZON_MAPPING.get(wid, {}) or {}).get(art)
            if v is not None:
                try:
                    return int(v), "арт-маппинг"
                except Exception:
                    pass

            nart = _normalize_article(art)
            if nart:
                for src_name, src in (
                    ("арт-маппинг (WB)", WAREHOUSE_MAPPING.get(wid, {}) or {}),
                    ("арт-маппинг (OZON)", OZON_MAPPING.get(wid, {}) or {}),
                ):
                    for k, vv in src.items():
                        if _normalize_article(k) == nart:
                            try:
                                return int(vv), src_name
                            except Exception:
                                break
        return None, ""

    def _ozon_apply_parsed(self, items):
        wid = self.current_wid

        switched_wid = None
        if getattr(self, "locked_wid", None) is None and len(items) >= 3:
            best_wid, scores = self._detect_wid_from_parsed(items)
            if best_wid is not None:
                best_score = scores.get(best_wid, 0)
                second = max((s for w, s in scores.items()
                              if w != best_wid), default=0)
                if best_score >= 5 and best_score >= 2 * second:
                    if best_wid != self.current_wid:
                        switched_wid = best_wid
                        self.current_wid = best_wid
                        wid = best_wid

        matched, unmatched, skipped, bundles_empty = [], [], [], []
        src_by_id = defaultdict(list)

        for it in items:
            name = it["name"]; qty = it["qty"]; art = it.get("article") or ""
            if it.get("cancelled"):
                skipped.append(name); continue

            if it.get("is_bundle"):
                comps = it.get("components") or []
                if not comps:
                    bundles_empty.append(name)
                    iid, src = self._match_ozon_item(wid, name, art)
                    if iid is None:
                        unmatched.append((name, qty, art))
                    else:
                        matched.append((name, qty, iid, src))
                        src_by_id[iid].append((name, qty, "набор?"))
                    continue
                for c in comps:
                    cname = c["name"]
                    cqty = c["qty"]
                    cart = c.get("article") or ""
                    cid, csrc = self._match_ozon_item(wid, cname, cart)
                    if cid is None:
                        unmatched.append((cname, cqty, cart))
                    else:
                        matched.append((cname, cqty, cid, csrc))
                        src_by_id[cid].append((cname, cqty, "компонент"))
            else:
                iid, src = self._match_ozon_item(wid, name, art)
                if iid is None:
                    unmatched.append((name, qty, art))
                else:
                    matched.append((name, qty, iid, src))
                    src_by_id[iid].append((name, qty, "товар"))

        for name, qty, iid, _src in matched:
            self._add_content_item(iid, qty, name)

        self.total_units = sum(abs(x["amount"]) for x in self.contents)
        try:
            self._save_current_edits()
        except Exception:
            pass
        self.rebuild()

        dups = {iid: srcs for iid, srcs in src_by_id.items()
                if len(srcs) > 1}

        parts = [f"Ozon: {len(matched)}/{len(matched)+len(unmatched)}"]
        if switched_wid is not None:
            parts.append(f"склад → {WAREHOUSES[switched_wid]['name']}")
        if bundles_empty:
            parts.append(f"наборов без состава: {len(bundles_empty)}")
        if dups:
            parts.append(f"сборных ID: {len(dups)}")
        if skipped:
            parts.append(f"отменённых: {len(skipped)}")
        self.set_status(" · ".join(parts),
                        EMERALD if not unmatched else AMBER)

        if unmatched or bundles_empty or switched_wid is not None or dups:
            return {
                "matched": matched, "unmatched": unmatched,
                "skipped": skipped, "bundles_empty": bundles_empty,
                "switched_wid": switched_wid, "dups": dups,
            }
        return None

    # ── FBO (WB / Ozon) ───────────────────────────────────────

    def _show_fbo_debug_dialog(self, meta):
        cols = meta.get("qty_cols") or []
        headers = meta.get("headers_by_col") or {}
        samples = meta.get("sample_rows") or []
        art_col = meta.get("article_col")
        bar_col = meta.get("barcode_col")
        name_col = meta.get("name_col")
        hdr_row = meta.get("header_row")

        lines = [
            f"Заголовок найден в строке: {hdr_row}",
            f"Артикул:   колонка #{art_col}" if art_col else "Артикул:   —",
            f"ШК:        колонка #{bar_col}" if bar_col else "ШК:        —",
            f"Название:  колонка #{name_col}" if name_col else "Название:  —",
            "",
            f"Колонки количества (склады) — {len(cols)}:",
        ]
        for c in cols:
            lines.append(f"  · колонка #{c}   «{headers.get(c, '?')}»")

        lines.append("")
        lines.append("Первые строки — что видит парсер:")
        for smp in samples[:6]:
            nm = smp.get("name", "")[:60]
            rs = smp.get("raw_sum", "?")
            pk = smp.get("packs", "?")
            qt = smp.get("qty", "?")
            lines.append(f"  · {nm}")
            for c in cols:
                v = smp.get("cells", {}).get(c)
                lines.append(f"      [{c}] {headers.get(c, '?')} = {v!r}")
            lines.append(f"      → raw_sum={rs} × packs={pk} = "
                         f"qty={qt}")
            lines.append("")

        body = ft.Column([
            ft.Text("Что распознано в FBO",
                    size=15, weight=ft.FontWeight.W_600, color=TEXT),
            ft.Text("Если здесь лишние колонки — пришли скриншот.",
                    size=11, color=TEXT_DIM),
            ft.Container(height=6),
            ft.Container(
                content=ft.Column([
                    ft.Text(line, size=11, color=TEXT, selectable=True)
                    for line in lines
                ], spacing=2, tight=True),
                padding=12, bgcolor=wo(0.04, "white"),
                border=ft.Border.all(1, wo(0.10, "white")),
                border_radius=ft.BorderRadius.all(8)),
        ], spacing=6, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Диагностика FBO", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                content=ft.Column([body], scroll=ft.ScrollMode.AUTO),
                width=760, height=560),
            actions=[dark_text_button(
                "Понятно", lambda e: self._pop_dialog(),
                color=INDIGO)])
        self._show_dialog(dlg)
        
    def on_fetch_fbo(self):
        selected_color = {"val": "yellow"}
        btns_row = ft.Row(spacing=8, wrap=True, run_spacing=8)
        
        def make_btn(val, label, color, icon):
            is_active = (selected_color["val"] == val)
            btn = ft.Container(
                content=ft.Row([
                    ft.Icon(icon, size=16, color="#0B0F19" if is_active else TEXT_DIM),
                    ft.Text(label, size=13, color="#0B0F19" if is_active else TEXT_DIM, weight=ft.FontWeight.W_600)
                ], spacing=6, alignment=ft.MainAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=16, vertical=10),
                bgcolor=color if is_active else wo(0.05, "white"),
                border=ft.Border.all(2, color if is_active else wo(0.10, "white")),
                border_radius=ft.BorderRadius.all(12),
                ink=True,
                animate=ft.Animation(250, ft.AnimationCurve.EASE_OUT),
                animate_scale=ft.Animation(250, ft.AnimationCurve.EASE_OUT),
                scale=1.05 if is_active else 1.0,
                on_click=lambda e: select(val)
            )
            btn.data = val
            return btn
            
        def select(val):
            selected_color["val"] = val
            for b in btns_row.controls:
                b_val = b.data
                is_act = (b_val == selected_color["val"])
                
                if b_val == "yellow": bg_col = "#FBBF24"
                elif b_val == "blue": bg_col = "#60A5FA"
                elif b_val == "white": bg_col = "#F1F5F9"
                else: bg_col = "#A78BFA"
                    
                b.bgcolor = bg_col if is_act else wo(0.05, "white")
                b.border = ft.Border.all(2, bg_col if is_act else wo(0.10, "white"))
                b.scale = 1.05 if is_act else 1.0
                b.content.controls[0].color = "#0B0F19" if is_act else TEXT_DIM
                b.content.controls[1].color = "#0B0F19" if is_act else TEXT_DIM
            self.page.update()

        b_yellow = make_btn("yellow", "Жёлтые", "#FBBF24", ft.Icons.SQUARE_ROUNDED)
        b_blue = make_btn("blue", "Синие", "#60A5FA", ft.Icons.SQUARE_ROUNDED)
        b_white = make_btn("white", "Белые", "#F1F5F9", ft.Icons.SQUARE_ROUNDED)
        b_all = make_btn("all", "Все строки", "#A78BFA", ft.Icons.LAYERS_ROUNDED)
        
        btns_row.controls = [b_yellow, b_blue, b_white, b_all]

        def go(_e=None):
            self._pop_dialog()
            self._fetch_fbo_file(selected_color["val"])

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Загрузка FBO", size=16, weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                content=ft.Column([
                    ft.Text("Выберите, какие строки нужно списать из файла:", size=12, color=TEXT_DIM),
                    ft.Container(height=8),
                    btns_row
                ], spacing=12, tight=True), width=480),
            actions=[
                dark_text_button("Отмена", lambda e: self._pop_dialog(), color=TEXT_DIM),
                dark_text_button("Загрузить", go, color=EMERALD)
            ])
        self._show_dialog(dlg)

    def _fetch_fbo_file(self, color_filter):
        def handler(files):
            if not files:
                return
            p = Path(files[0].path)
            try:
                from write_off_fbo import parse_fbo_xlsx
                rows = parse_fbo_xlsx(p, color_filter=color_filter)
            except Exception as e:
                self.set_status(f"FBO: ошибка парсинга {e}", ROSE)
                return
            if not rows:
                if color_filter != "all":
                    self.set_status(f"⚠ Не найдено ячеек цвета '{color_filter}'!", ROSE)
                else:
                    self.set_status("FBO: не найдено строк с количеством", AMBER)
                return

            try:
                incoming = self.root_dir / "incoming"
                incoming.mkdir(exist_ok=True)
                target = incoming / p.name
                if target.exists():
                    stamp = datetime.now().strftime("%H%M%S")
                    target = incoming / f"{p.stem}_{stamp}{p.suffix}"
                if not target.exists():
                    shutil.copy2(str(p), str(target))
            except Exception:
                target = p

            fwid = self._detect_wid_by_content_for_file(target, "FBO")
            if fwid in WAREHOUSES:
                self.current_wid = fwid
                self.locked_wid = fwid
                self.set_status(f"Склад определён: {WAREHOUSES[fwid]['name']}", EMERALD)
            else:
                self.locked_wid = None
                self.set_status("⚠ Склад не определён! Выберите вручную.", AMBER)

            self.selected_file = target
            self.selected_file_type = "FBO"

            self._apply_fbo_rows(rows)
            self.rebuild()
            self.set_status(f"Добавлено позиций: {len(self.contents)}", EMERALD)

        self._pick_files_async(["xlsx"], handler)

    def _match_by_article(self, wid, article):
        if not article:
            return None, ""
        from write_off_mappings import WAREHOUSE_MAPPING, OZON_MAPPING
        wm = WAREHOUSE_MAPPING.get(wid, {}) or {}
        om = OZON_MAPPING.get(wid, {}) or {}

        v = wm.get(article)
        if v is None:
            v = om.get(article)
        if v is not None:
            try:
                return int(v), "арт"
            except Exception:
                pass

        nart = _normalize_article(article)
        if nart:
            for src_name, src in (("арт (WB)", wm), ("арт (OZON)", om)):
                for k, vv in src.items():
                    if _normalize_article(k) == nart:
                        try:
                            return int(vv), src_name
                        except Exception:
                            continue
        return None, ""

    def _find_fbo_row_by_part(self, rows, base_words, part_name):
        part_low = (part_name or "").strip().lower()
        if not part_low or not rows:
            return None
        candidates = []
        bad_marks = ("2 упаковки", "2 уп", "2 шт", "дой-пак",
                     "3 вкуса", "коктейл", "набор", "тройка", "трёшка")
        for row in rows:
            nm = (row.name or "").lower()
            if part_low not in nm:
                continue
            if base_words and not any(bw in nm for bw in base_words):
                continue
            if row.is_bundle:
                continue
            penalty = sum(1 for b in bad_marks if b in nm)
            candidates.append((penalty, len(row.name), row))
        if not candidates:
            return None
        candidates.sort(key=lambda x: (x[0], x[1]))
        return candidates[0][2]

    def _match_fbo_row(self, wid, row):
        from write_off_mappings import NAME_MAPPING

        if row.article:
            try:
                u = um_lookup_art(wid, row.article)
                if u is not None:
                    return int(u), "user:арт"
            except Exception:
                pass
        if row.barcode:
            try:
                u = um_lookup_barcode(wid, row.barcode)
                if u is not None:
                    return int(u), "user:ШК"
            except Exception:
                pass
        if row.name:
            try:
                u = um_lookup_name(wid, row.name)
                if u is not None:
                    return int(u), "user:имя"
            except Exception:
                pass

        iid, src = self._match_by_article(wid, row.article)
        if iid is not None:
            return iid, src

        if row.article and re.search(r"\d$", row.article):
            art2 = re.sub(r"\d+$", "", row.article)
            if art2 != row.article:
                iid, src = self._match_by_article(wid, art2)
                if iid is not None:
                    return iid, src + " (без N)"

        nid = _match_name_in_map(row.name, NAME_MAPPING.get(wid, {}) or {})
        if nid is not None:
            return int(nid), "NAME_MAPPING"
        return None, ""

    def _match_fbo_component(self, wid, rows, base_name, part_name):
        from write_off_mappings import NAME_MAPPING

        try:
            u = um_lookup_name(wid, part_name)
            if u is not None:
                return int(u), "user:имя"
        except Exception:
            pass

        nid = _match_name_in_map(part_name, NAME_MAPPING.get(wid, {}) or {})
        if nid is not None:
            return int(nid), f"{part_name} → NAME_MAPPING"

        from write_off_fbo import _base_words_from_name
        base_words = _base_words_from_name(base_name)
        target_row = self._find_fbo_row_by_part(rows, base_words, part_name)

        if target_row is not None:
            iid, src = self._match_by_article(wid, target_row.article)
            if iid is not None:
                return iid, f"{part_name} → {src}"
            try:
                u = um_lookup_art(wid, target_row.article)
                if u is not None:
                    return int(u), f"{part_name} → user:арт"
            except Exception:
                pass
            nid2 = _match_name_in_map(target_row.name,
                                      NAME_MAPPING.get(wid, {}) or {})
            if nid2 is not None:
                return int(nid2), f"{part_name} → NAME_MAPPING"

        try:
            from write_off_receipt import get_catalog, load_catalog_cache
            from write_off_utils import _find_id_by_name_in_catalog
            load_catalog_cache(self.root_dir)
            cat = get_catalog(wid) or []
            if cat:
                clean_name = _strip_unit_suffix(part_name)
                dyn = _find_id_by_name_in_catalog(cat, clean_name)
                if dyn is not None:
                    return int(dyn), f"{part_name} → каталог"
        except Exception:
            pass

        return None, ""

    def _apply_fbo_rows(self, rows):
        self.contents = []
        self.total_units = 0
        self.skipped = {"no_mapping": [], "no_article": [],
                        "insufficient": [], "no_csv_row": []}

        regular = []
        bundle_queue = []
        review_queue = []
        dynamic_queue = []

        for row in rows:
            if self._is_dynamic_set_row(row):
                dynamic_queue.append(row)
                continue
            if getattr(row, "needs_review", False):
                review_queue.append(row)
                continue
            if (getattr(row, "is_bundle", False)
                    and getattr(row, "bundle_parts", None)):
                bundle_queue.append(row)
                continue
            regular.append(row)

        if regular:
            self._apply_fbo_regular(regular)

        if bundle_queue:
            self._process_fbo_bundle_queue(bundle_queue)

        if review_queue:
            self._process_fbo_review_queue(review_queue)

        if dynamic_queue:
            self._process_dynamic_queue(dynamic_queue)

    def _process_fbo_bundle_queue(self, queue):
        if not queue:
            return
        row = queue[0]
        rest = queue[1:]

        def after():
            self.rebuild()
            self._process_fbo_bundle_queue(rest)

        self._show_fbo_bundle_dialog(row, after)

    def _apply_fbo_regular(self, rows):
        wid = self.current_wid

        matched, unmatched = [], []
        src_by_id = defaultdict(list)

        for row in rows:
            if row.is_bundle and row.bundle_parts:
                for part in row.bundle_parts:
                    iid, src = self._match_fbo_component(
                        wid, rows, row.name, part)
                    if iid is None:
                        unmatched.append((f"{row.name} → {part}",
                                          row.qty, row.article))
                    else:
                        label = f"{row.name.split('(')[0].strip()} · {part}"
                        matched.append((label, row.qty, iid, src))
                        src_by_id[iid].append((label, row.qty, "компонент"))
            else:
                iid, src = self._match_fbo_row(wid, row)
                if iid is None:
                    unmatched.append((row.name, row.qty, row.article))
                else:
                    matched.append((row.name, row.qty, iid, src))
                    src_by_id[iid].append((row.name, row.qty, "товар"))

        for name, qty, iid, _src in matched:
            self._add_content_item(iid, qty, name)

        self.total_units = sum(abs(x["amount"]) for x in self.contents)
        try:
            self._save_current_edits()
        except Exception:
            pass

        parts = [f"FBO: {len(matched)}/{len(matched)+len(unmatched)}"]
        if unmatched:
            parts.append(f"не сопоставлено: {len(unmatched)}")
        self.set_status(" · ".join(parts),
                        EMERALD if not unmatched else AMBER)

        if unmatched:
            issues = {
                "matched": matched,
                "unmatched": unmatched,
                "skipped": [],
                "bundles_empty": [],
                "switched_wid": None,
                "dups": {iid: srcs for iid, srcs in src_by_id.items()
                         if len(srcs) > 1},
            }
            self.page.run_task(self._show_ozon_issues_async, issues)

    def _process_dynamic_queue(self, queue):
        if not queue:
            return
        row = queue[0]
        rest = queue[1:]

        def after_done():
            self.rebuild()
            self._process_dynamic_queue(rest)

        self._show_dynamic_set_dialog(row, after_done)

    def _show_dynamic_set_dialog(self, row, on_done):
        qty = row.qty or 1
        name = row.name

        rows_ui = []
        for art, cq in DYNAMIC_SET_DEFAULT:
            iid, _ = self._match_by_article(self.current_wid, art)
            id_txt = str(iid) if iid is not None else "нет в маппинге"
            id_col = EMERALD if iid is not None else ROSE
            rows_ui.append(ft.Container(
                content=ft.Row([
                    ft.Text(art, size=12, color=TEXT, width=110,
                            weight=ft.FontWeight.W_600),
                    ft.Text("→", size=11, color=TEXT_DIM),
                    ft.Text(id_txt, size=11, color=id_col, width=140),
                    ft.Text(f"× {cq}  →  итог {cq * qty}", size=11,
                            color=TEXT_DIM, expand=True),
                ], spacing=8, tight=True),
                padding=ft.Padding.symmetric(horizontal=6, vertical=3),
                bgcolor=wo(0.04, "white"),
                border_radius=ft.BorderRadius.all(5)))

        def click_yes(_e=None):
            self._pop_dialog()
            self._apply_dynamic_set(row, list(DYNAMIC_SET_DEFAULT))
            on_done()

        def click_edit(_e=None):
            self._pop_dialog()
            import asyncio
            async def _later():
                await asyncio.sleep(0.12)
                self._show_dynamic_set_editor(row, on_done)
            self.page.run_task(_later)

        def click_skip(_e=None):
            self._pop_dialog()
            on_done()

        content = ft.Column([
            ft.Text(f"⚠  Динамический набор: {DYNAMIC_SET_LABEL}",
                    size=13, color=AMBER, weight=ft.FontWeight.W_600),
            ft.Text(f"Позиция: {name}", size=12, color=TEXT),
            ft.Text(f"Количество набора: {qty}", size=11, color=TEXT_DIM),
            ft.Container(height=4),
            ft.Text("Базовый состав (проверь перед списанием):",
                    size=11, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Container(
                content=ft.Column(rows_ui, spacing=2, tight=True),
                padding=8, bgcolor=wo(0.03, "white"),
                border_radius=ft.BorderRadius.all(8), height=320),
            ft.Text("Состав верный?", size=12, color=TEXT_DIM),
        ], spacing=6, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text(f"Набор: {DYNAMIC_SET_LABEL}", size=15,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=760),
            actions=[
                dark_text_button("Пропустить", click_skip, color=TEXT_DIM),
                dark_text_button("✎  Редактировать", click_edit, color=AMBER),
                dark_text_button("✓  Да, верный", click_yes, color=EMERALD),
            ],
            actions_alignment=ft.MainAxisAlignment.END)
        self._show_dialog(dlg)

    def _show_dynamic_set_editor(self, row, on_done):
        qty = row.qty or 1
        entries = []
        rows_col = ft.Column(spacing=4, tight=True)

        def make_row(art_val="", qty_val=1):
            art_f = ft.TextField(
                value=art_val, width=150, height=32, text_size=12,
                bgcolor=wo(0.05, "white"),
                border_color=wo(0.20, "white"), color=TEXT,
                content_padding=ft.Padding.symmetric(
                    horizontal=6, vertical=2))
            qty_f = ft.TextField(
                value=str(qty_val), width=70, height=32, text_size=12,
                text_align=ft.TextAlign.CENTER,
                keyboard_type=ft.KeyboardType.NUMBER,
                bgcolor=wo(0.05, "white"),
                border_color=wo(0.20, "white"), color=TEXT,
                content_padding=ft.Padding.symmetric(
                    horizontal=6, vertical=2))
            pair = (art_f, qty_f)
            entries.append(pair)

            line = ft.Container(
                content=ft.Row([art_f, qty_f], spacing=8, tight=True),
                padding=ft.Padding.symmetric(horizontal=4, vertical=2))

            def click_del(_e=None):
                try:
                    entries.remove(pair)
                except ValueError:
                    pass
                try:
                    rows_col.controls.remove(line)
                except ValueError:
                    pass
                try: self.page.update()
                except Exception: pass

            line.content.controls.append(
                ft.Container(
                    content=ft.Text("✕", size=12, color="white"),
                    width=28, height=28, alignment=ALIGN_C,
                    bgcolor=ROSE,
                    border_radius=ft.BorderRadius.all(6),
                    on_click=click_del, ink=True))
            rows_col.controls.append(line)

        for art, q in DYNAMIC_SET_DEFAULT:
            make_row(art, q)

        def click_add(_e=None):
            make_row("", 1)
            try: self.page.update()
            except Exception: pass

        def click_apply(_e=None):
            result = []
            for art_f, qty_f in entries:
                a = (art_f.value or "").strip()
                q = (qty_f.value or "").strip()
                if not a or not q.isdigit():
                    continue
                try:
                    result.append((a, int(q)))
                except Exception:
                    continue
            self._pop_dialog()
            self._apply_dynamic_set(row, result)
            on_done()

        def click_cancel(_e=None):
            self._pop_dialog()
            on_done()

        scroll_body = ft.Column([rows_col], spacing=0,
                                scroll=ft.ScrollMode.AUTO)
        content = ft.Column([
            ft.Text(f"Позиция: {row.name}", size=12, color=TEXT),
            ft.Text(f"Количество набора: {qty}", size=11, color=TEXT_DIM),
            ft.Container(height=4),
            ft.Text("Состав (артикул + кол-во на 1 набор):",
                    size=11, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Container(content=scroll_body, height=340, padding=6,
                         bgcolor=wo(0.03, "white"),
                         border_radius=ft.BorderRadius.all(8)),
            ft.Row([
                ft.Container(
                    content=ft.Text("＋  Добавить строку", size=11,
                                    color="white"),
                    padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                    bgcolor=EMERALD,
                    border_radius=ft.BorderRadius.all(6),
                    on_click=click_add, ink=True),
            ]),
        ], spacing=6, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Редактор состава набора", size=15,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=520),
            actions=[
                dark_text_button("Отмена", click_cancel, color=TEXT_DIM),
                dark_text_button("Применить", click_apply, color=EMERALD),
            ])
        self._show_dialog(dlg)

    def _apply_dynamic_set(self, row, components):
        wid = self.current_wid
        qty = row.qty or 1
        added = 0
        missed = []

        for art, cq in components:
            if not art or cq <= 0:
                continue
            iid, src = self._match_by_article(wid, art)
            if iid is None:
                missed.append(art)
                continue
            self._add_content_item(
                iid, cq * qty,
                f"[{DYNAMIC_SET_LABEL}] {art}",
                article=art)
            added += 1

        self.total_units = sum(abs(int(x["amount"]))
                               for x in self.contents)
        try:
            self._save_current_edits()
        except Exception:
            pass

        msg = f"Набор {row.name}: +{added} комп."
        if missed:
            msg += f" · без ID: {', '.join(missed[:4])}"
        self.set_status(msg, EMERALD if not missed else AMBER)

    def _process_fbo_review_queue(self, queue):
        if not queue:
            return
        row = queue[0]
        rest = queue[1:]

        def after():
            self.rebuild()
            self._process_fbo_review_queue(rest)

        if getattr(row, "review_kind", "") == "troika":
            self._show_fbo_troika_dialog(row, after)
        else:
            self._show_fbo_unknown_dialog(row, after)

    def _show_fbo_bundle_dialog(self, row, on_done):
        wid = self.current_wid
        qty_per_item = row.qty or 0
        parts = list(row.bundle_parts or [])

        try:
            self._ensure_review_catalog(wid)
        except Exception:
            pass
        try:
            from write_off_receipt import get_catalog
            cat_n = len(get_catalog(wid) or [])
        except Exception:
            cat_n = 0

        slots = []
        status_lbl = ft.Text("", size=11, color=SKY)

        def make_slot(index, part_name):
            state = {"iid": None, "name": part_name}

            name_field = ft.TextField(
                value=part_name,
                label=f"Компонент {index + 1}",
                hint_text="начни вводить название или ID…",
                text_size=12, expand=True,
                bgcolor=wo(0.05, "white"),
                border_color=wo(0.20, "white"), color=TEXT)
            id_lbl = ft.Text("ID: —", size=11, color=TEXT_FAINT)
            picked_lbl = ft.Text("", size=11, color=EMERALD)

            results_col = ft.Column(spacing=2, tight=True, height=160)
            results_box = ft.Container(
                content=ft.Column([results_col], spacing=0,
                                  scroll=ft.ScrollMode.AUTO),
                height=160, padding=6, bgcolor=wo(0.03, "white"),
                border_radius=ft.BorderRadius.all(6),
                border=ft.Border.all(1, wo(0.08, "white")),
                visible=False)

            def pick(iid, nm):
                state["iid"] = iid
                state["name"] = nm
                name_field.value = nm
                id_lbl.value = f"ID: {iid}"
                id_lbl.color = EMERALD
                picked_lbl.value = f"✓ {nm[:50]}"
                results_box.visible = False
                try:
                    name_field.update()
                    id_lbl.update()
                    picked_lbl.update()
                    results_box.update()
                except Exception:
                    pass

            def render_results(cands):
                for w in list(results_col.controls):
                    try: results_col.controls.remove(w)
                    except Exception: pass
                for iid, nm in cands[:40]:
                    def _click(_e, _iid=iid, _nm=nm):
                        pick(_iid, _nm)
                    results_col.controls.append(ft.Container(
                        content=ft.Row([
                            ft.Container(
                                content=ft.Text(f"ID {iid}", size=10,
                                                color=TEXT,
                                                weight=ft.FontWeight.W_600),
                                padding=ft.Padding.symmetric(
                                    horizontal=6, vertical=2),
                                bgcolor=wo(0.18, INDIGO),
                                border_radius=ft.BorderRadius.all(4),
                                width=64),
                            ft.Text(nm[:70], size=10, color=TEXT,
                                    expand=True),
                        ], spacing=6, tight=True),
                        padding=ft.Padding.symmetric(
                            horizontal=6, vertical=3),
                        bgcolor=wo(0.03, "white"),
                        border_radius=ft.BorderRadius.all(5),
                        ink=True, on_click=_click))
                results_box.visible = bool(cands)
                try:
                    results_box.update()
                except Exception:
                    pass

            def on_search(e):
                q = (name_field.value or "").strip()
                if len(q) < 2:
                    cands = self._search_catalog_and_map(wid, "", limit=100)
                else:
                    cands = self._search_catalog_and_map(wid, q)
                render_results(cands)

            name_field.on_change = on_search
            name_field.on_focus = lambda e: on_search(e)

            try:
                iid, _src = self._match_ozon_item(wid, part_name, "")
                if iid is not None:
                    pick(iid, part_name)
                else:
                    cands = self._search_catalog_and_map(wid, part_name,
                                                          limit=1)
                    if cands:
                        pick(cands[0][0], cands[0][1])
            except Exception:
                pass

            def click_clear(_e=None):
                state["iid"] = None
                name_field.value = ""
                id_lbl.value = "ID: —"
                id_lbl.color = TEXT_FAINT
                picked_lbl.value = ""
                results_box.visible = False
                try:
                    name_field.update()
                    id_lbl.update()
                    picked_lbl.update()
                    results_box.update()
                except Exception:
                    pass

            slot = ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Container(
                            content=ft.Text(str(index + 1), size=12,
                                            color="white",
                                            weight=ft.FontWeight.W_600),
                            width=26, height=26, alignment=ALIGN_C,
                            bgcolor=wo(0.25, VIOLET),
                            border_radius=ft.BorderRadius.all(13)),
                        name_field,
                        ft.Container(
                            content=ft.Text("✕", size=11, color="white"),
                            width=26, height=26, alignment=ALIGN_C,
                            bgcolor=ROSE,
                            border_radius=ft.BorderRadius.all(6),
                            ink=True, on_click=click_clear),
                    ], spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ft.Row([id_lbl, picked_lbl], spacing=10, tight=True),
                    results_box,
                ], spacing=4, tight=True),
                padding=8, bgcolor=wo(0.04, "white"),
                border=ft.Border.all(1, wo(0.10, "white")),
                border_radius=ft.BorderRadius.all(8))

            slots.append((slot, state))
            return slot

        slots_ui = [make_slot(i, p) for i, p in enumerate(parts)]

        def do_load_catalog(_e=None):
            status_lbl.value = "Тяну каталог..."
            status_lbl.color = SKY
            try: status_lbl.update()
            except Exception: pass

            def worker():
                ok = False
                try:
                    ok = self._ensure_review_catalog(wid)
                except Exception:
                    ok = False
                try:
                    from write_off_receipt import get_catalog
                    n = len(get_catalog(wid) or [])
                except Exception:
                    n = 0
                self.page.run_task(self._after_catalog_load,
                                   status_lbl, ok, n)

            import threading
            threading.Thread(target=worker, daemon=True).start()

        if cat_n > 0:
            status_lbl.value = f"Каталог склада: {cat_n} позиций"
            status_lbl.color = EMERALD
        elif self.session_ok():
            status_lbl.value = "Каталог пуст — нажми «Загрузить каталог»."
            status_lbl.color = AMBER
        else:
            status_lbl.value = "Нет сессии — каталог недоступен."
            status_lbl.color = AMBER

        def click_apply(_e=None):
            chosen = [(s["iid"], s["name"]) for (_c, s) in slots
                      if s["iid"] is not None]
            if not chosen:
                self.set_status("Выбери хотя бы один компонент", AMBER)
                return
            applied = 0
            base_name = row.name
            for iid, nm in chosen:
                self._add_content_item(iid, qty_per_item,
                                       f"{base_name} · {nm}")
                applied += 1
            self.total_units = sum(abs(x["amount"])
                                    for x in self.contents)
            try:
                self._save_current_edits()
            except Exception:
                pass
            self._pop_dialog()
            self.set_status(
                f"Набор «{row.name[:40]}»: {applied} компонентов × "
                f"{qty_per_item} шт", EMERALD)
            on_done()

        def click_skip(_e=None):
            self._pop_dialog()
            self.set_status(f"Набор пропущен: {row.name[:50]}", AMBER)
            on_done()

        content = ft.Column([
            ft.Text("⚠  Набор с явным составом", size=13,
                    color=AMBER, weight=ft.FontWeight.W_600),
            ft.Text(f"Позиция из файла: {row.name}", size=12, color=TEXT,
                    selectable=True),
            ft.Text(f"Каждый компонент: по {qty_per_item} шт",
                    size=11, color=TEXT_DIM),
            ft.Row([
                ft.Container(
                    content=ft.Text("🔄  Загрузить каталог", size=11,
                                    color="white"),
                    padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                    bgcolor=SKY,
                    border_radius=ft.BorderRadius.all(6),
                    ink=True, on_click=do_load_catalog),
                ft.Container(expand=True),
            ], spacing=8),
            status_lbl,
            ft.Container(height=4),
            ft.Text("Проверь компоненты (можно переопределить):",
                    size=11, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            *slots_ui,
        ], spacing=6, tight=True, scroll=ft.ScrollMode.AUTO)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Набор: состав", size=15,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=680, height=660),
            actions=[
                dark_text_button("Пропустить", click_skip, color=TEXT_DIM),
                dark_text_button("Применить", click_apply, color=EMERALD),
            ],
            actions_alignment=ft.MainAxisAlignment.END)
        self._show_dialog(dlg)

    def _show_fbo_troika_dialog(self, row, on_done):
        qty_per_item = (row.raw_qty or 0) * (row.packs or 1)
        wid = self.current_wid

        slots = []
        status_lbl = ft.Text("", size=11, color=SKY)

        try:
            self._ensure_review_catalog(wid)
        except Exception:
            pass
        try:
            from write_off_receipt import get_catalog
            cat_n = len(get_catalog(wid) or [])
        except Exception:
            cat_n = 0

        def make_slot(index):
            state = {"iid": None, "name": ""}

            name_field = ft.TextField(
                label=f"Позиция {index + 1}",
                hint_text="начни вводить название или ID…",
                text_size=12, expand=True,
                bgcolor=wo(0.05, "white"),
                border_color=wo(0.20, "white"), color=TEXT)
            id_lbl = ft.Text("ID: —", size=11, color=TEXT_FAINT)
            picked_lbl = ft.Text("", size=11, color=EMERALD)

            results_col = ft.Column(spacing=2, tight=True, height=180)
            results_box = ft.Container(
                content=ft.Column([results_col], spacing=0,
                                  scroll=ft.ScrollMode.AUTO),
                height=180, padding=6, bgcolor=wo(0.03, "white"),
                border_radius=ft.BorderRadius.all(6),
                border=ft.Border.all(1, wo(0.08, "white")),
                visible=False)

            def pick(iid, nm):
                state["iid"] = iid
                state["name"] = nm
                name_field.value = nm
                id_lbl.value = f"ID: {iid}"
                id_lbl.color = EMERALD
                picked_lbl.value = f"✓ {nm[:50]}"
                results_box.visible = False
                try:
                    name_field.update()
                    id_lbl.update()
                    picked_lbl.update()
                    results_box.update()
                except Exception:
                    pass

            def render_results(cands):
                for w in list(results_col.controls):
                    try: results_col.controls.remove(w)
                    except Exception: pass
                for iid, nm in cands[:40]:
                    def _click(_e, _iid=iid, _nm=nm):
                        pick(_iid, _nm)
                    results_col.controls.append(ft.Container(
                        content=ft.Row([
                            ft.Container(
                                content=ft.Text(f"ID {iid}", size=10,
                                                color=TEXT,
                                                weight=ft.FontWeight.W_600),
                                padding=ft.Padding.symmetric(
                                    horizontal=6, vertical=2),
                                bgcolor=wo(0.18, INDIGO),
                                border_radius=ft.BorderRadius.all(4),
                                width=64),
                            ft.Text(nm[:70], size=10, color=TEXT,
                                    expand=True),
                        ], spacing=6, tight=True),
                        padding=ft.Padding.symmetric(
                            horizontal=6, vertical=3),
                        bgcolor=wo(0.03, "white"),
                        border_radius=ft.BorderRadius.all(5),
                        ink=True, on_click=_click))
                results_box.visible = bool(cands)
                try:
                    results_box.update()
                except Exception:
                    pass

            def on_search(e):
                q = (name_field.value or "").strip()
                if len(q) < 2:
                    cands = self._search_catalog_and_map(wid, "", limit=100)
                else:
                    cands = self._search_catalog_and_map(wid, q)
                render_results(cands)

            name_field.on_change = on_search
            name_field.on_focus = lambda e: on_search(e)

            def click_clear(_e=None):
                state["iid"] = None
                name_field.value = ""
                id_lbl.value = "ID: —"
                id_lbl.color = TEXT_FAINT
                picked_lbl.value = ""
                results_box.visible = False
                try:
                    name_field.update()
                    id_lbl.update()
                    picked_lbl.update()
                    results_box.update()
                except Exception:
                    pass

            slot = ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Container(
                            content=ft.Text(str(index + 1), size=12,
                                            color="white",
                                            weight=ft.FontWeight.W_600),
                            width=26, height=26, alignment=ALIGN_C,
                            bgcolor=wo(0.25, VIOLET),
                            border_radius=ft.BorderRadius.all(13)),
                        name_field,
                        ft.Container(
                            content=ft.Text("✕", size=11, color="white"),
                            width=26, height=26, alignment=ALIGN_C,
                            bgcolor=ROSE,
                            border_radius=ft.BorderRadius.all(6),
                            ink=True, on_click=click_clear),
                    ], spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ft.Row([id_lbl, picked_lbl], spacing=10, tight=True),
                    results_box,
                ], spacing=4, tight=True),
                padding=8, bgcolor=wo(0.04, "white"),
                border=ft.Border.all(1, wo(0.10, "white")),
                border_radius=ft.BorderRadius.all(8))

            slots.append((slot, state))
            return slot

        slots_ui = [make_slot(i) for i in range(3)]

        def do_load_catalog(_e=None):
            status_lbl.value = "Тяну каталог..."
            status_lbl.color = SKY
            try: status_lbl.update()
            except Exception: pass

            def worker():
                ok = False
                try:
                    ok = self._ensure_review_catalog(wid)
                except Exception:
                    ok = False
                try:
                    from write_off_receipt import get_catalog
                    n = len(get_catalog(wid) or [])
                except Exception:
                    n = 0
                self.page.run_task(self._after_catalog_load,
                                   status_lbl, ok, n)

            import threading
            threading.Thread(target=worker, daemon=True).start()

        if cat_n > 0:
            status_lbl.value = f"Каталог склада: {cat_n} позиций"
            status_lbl.color = EMERALD
        elif self.session_ok():
            status_lbl.value = "Каталог пуст — нажми «Загрузить каталог»."
            status_lbl.color = AMBER
        else:
            status_lbl.value = "Нет сессии — каталог недоступен."
            status_lbl.color = AMBER

        def click_apply(_e=None):
            chosen = [(s["iid"], s["name"]) for (_c, s) in slots
                      if s["iid"] is not None]
            if not chosen:
                self.set_status("Выбери хотя бы одну позицию", AMBER)
                return
            applied = 0
            base_name = row.name.split('(')[0].strip()
            for iid, nm in chosen:
                self._add_content_item(iid, qty_per_item,
                                       f"{base_name} · {nm}")
                applied += 1
            self.total_units = sum(abs(x["amount"])
                                    for x in self.contents)
            try:
                self._save_current_edits()
            except Exception:
                pass
            self._pop_dialog()
            self.set_status(
                f"Тройка «{row.name[:40]}»: {applied} поз × {qty_per_item} шт",
                EMERALD)
            on_done()

        def click_skip(_e=None):
            self._pop_dialog()
            self.set_status(f"Тройка пропущена: {row.name[:50]}", AMBER)
            on_done()

        content = ft.Column([
            ft.Text("⚠  Тройка / набор без состава", size=13,
                    color=AMBER, weight=ft.FontWeight.W_600),
            ft.Text(f"Позиция из файла: {row.name}", size=12, color=TEXT,
                    selectable=True),
            ft.Text(f"Из файла: {row.raw_qty} × {row.packs} уп. = "
                    f"по {qty_per_item} шт на каждую из 3 позиций",
                    size=11, color=TEXT_DIM),
            ft.Row([
                ft.Container(
                    content=ft.Text("🔄  Загрузить каталог", size=11,
                                    color="white"),
                    padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                    bgcolor=SKY,
                    border_radius=ft.BorderRadius.all(6),
                    ink=True, on_click=do_load_catalog),
                ft.Container(expand=True),
            ], spacing=8),
            status_lbl,
            ft.Container(height=4),
            ft.Text("Выберите 3 позиции (кликни в поле — покажу каталог):",
                    size=11, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            *slots_ui,
        ], spacing=6, tight=True, scroll=ft.ScrollMode.AUTO)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Тройка: состав", size=15,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=680, height=660),
            actions=[
                dark_text_button("Пропустить", click_skip, color=TEXT_DIM),
                dark_text_button("Применить", click_apply, color=EMERALD),
            ],
            actions_alignment=ft.MainAxisAlignment.END)
        self._show_dialog(dlg)

    def _show_fbo_unknown_dialog(self, row, on_done):
        wid = self.current_wid
        state = {"iid": None, "name": ""}
        status_lbl = ft.Text("", size=11, color=SKY)

        try:
            self._ensure_review_catalog(wid)
        except Exception:
            pass
        try:
            from write_off_receipt import get_catalog
            cat_n = len(get_catalog(wid) or [])
        except Exception:
            cat_n = 0

        name_field = ft.TextField(
            label="Позиция", hint_text="кликни — покажу каталог",
            text_size=12, expand=True,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        picked_lbl = ft.Text("", size=11, color=EMERALD)
        results_col = ft.Column(spacing=2, tight=True, height=240)
        results_box = ft.Container(
            content=ft.Column([results_col], spacing=0,
                              scroll=ft.ScrollMode.AUTO),
            height=240, padding=6, bgcolor=wo(0.03, "white"),
            border_radius=ft.BorderRadius.all(6),
            border=ft.Border.all(1, wo(0.08, "white")),
            visible=False)

        def pick(iid, name):
            state["iid"] = iid
            state["name"] = name
            name_field.value = name
            picked_lbl.value = f"✓ ID {iid} · {name[:50]}"
            results_box.visible = False
            try:
                name_field.update()
                picked_lbl.update()
                results_box.update()
            except Exception:
                pass

        def render_results(cands):
            for w in list(results_col.controls):
                try: results_col.controls.remove(w)
                except Exception: pass
            for iid, nm in cands[:60]:
                def _click(_e, _iid=iid, _nm=nm):
                    pick(_iid, _nm)
                results_col.controls.append(ft.Container(
                    content=ft.Row([
                        ft.Container(
                            content=ft.Text(f"ID {iid}", size=10,
                                            color=TEXT,
                                            weight=ft.FontWeight.W_600),
                            padding=ft.Padding.symmetric(
                                horizontal=6, vertical=2),
                            bgcolor=wo(0.18, INDIGO),
                            border_radius=ft.BorderRadius.all(4),
                            width=64),
                        ft.Text(nm[:80], size=10, color=TEXT, expand=True),
                    ], spacing=6, tight=True),
                    padding=ft.Padding.symmetric(
                        horizontal=6, vertical=3),
                    bgcolor=wo(0.03, "white"),
                    border_radius=ft.BorderRadius.all(5),
                    ink=True, on_click=_click))
            results_box.visible = bool(cands)
            try:
                results_box.update()
            except Exception:
                pass

        def on_search(e):
            q = (name_field.value or "").strip()
            if len(q) < 2:
                cands = self._search_catalog_and_map(wid, "", limit=100)
            else:
                cands = self._search_catalog_and_map(wid, q)
            render_results(cands)

        name_field.on_change = on_search
        name_field.on_focus = lambda e: on_search(e)

        def do_load_catalog(_e=None):
            status_lbl.value = "Тяну каталог..."
            status_lbl.color = SKY
            try: status_lbl.update()
            except Exception: pass

            def worker():
                ok = False
                try:
                    ok = self._ensure_review_catalog(wid)
                except Exception:
                    ok = False
                try:
                    from write_off_receipt import get_catalog
                    n = len(get_catalog(wid) or [])
                except Exception:
                    n = 0
                self.page.run_task(self._after_catalog_load,
                                   status_lbl, ok, n)

            import threading
            threading.Thread(target=worker, daemon=True).start()

        if cat_n > 0:
            status_lbl.value = f"Каталог склада: {cat_n} позиций"
            status_lbl.color = EMERALD
        elif self.session_ok():
            status_lbl.value = "Каталог пуст — нажми «Загрузить каталог»."
            status_lbl.color = AMBER
        else:
            status_lbl.value = "Нет сессии — каталог недоступен."
            status_lbl.color = AMBER

        def click_apply(_e=None):
            if state["iid"] is None:
                self.set_status("Выбери позицию или «Пропустить»", AMBER)
                return
            iid = state["iid"]
            self._add_content_item(iid, row.qty, state["name"])
            self.total_units = sum(abs(x["amount"]) for x in self.contents)
            try:
                self._save_current_edits()
            except Exception:
                pass
            self._pop_dialog()
            self.set_status(f"Применено: ID {iid} × {row.qty}", EMERALD)
            on_done()

        def click_skip(_e=None):
            self._pop_dialog()
            self.set_status(f"Пропущено: {row.name[:50]}", AMBER)
            on_done()

        content = ft.Column([
            ft.Text("⚠  Не удалось однозначно сопоставить",
                    size=13, color=AMBER, weight=ft.FontWeight.W_600),
            ft.Text(f"Позиция из файла: {row.name}", size=12, color=TEXT,
                    selectable=True),
            ft.Text(f"Количество: {row.qty} шт  "
                    f"(= {row.raw_qty} × {row.packs})",
                    size=11, color=TEXT_DIM),
            ft.Row([
                ft.Container(
                    content=ft.Text("🔄  Загрузить каталог", size=11,
                                    color="white"),
                    padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                    bgcolor=SKY,
                    border_radius=ft.BorderRadius.all(6),
                    ink=True, on_click=do_load_catalog),
                ft.Container(expand=True),
            ], spacing=8),
            status_lbl,
            ft.Container(height=4),
            ft.Text("Что списывать?", size=11, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            name_field,
            picked_lbl,
            results_box,
        ], spacing=6, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Уточнение позиции", size=15,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=640, height=600),
            actions=[
                dark_text_button("Пропустить", click_skip, color=TEXT_DIM),
                dark_text_button("Применить", click_apply, color=EMERALD),
            ],
            actions_alignment=ft.MainAxisAlignment.END)
        self._show_dialog(dlg)

    def _ensure_review_catalog(self, wid):
        from write_off_receipt import (
            get_catalog, load_catalog_cache, save_catalog_cache,
        )
        try:
            load_catalog_cache(self.root_dir)
        except Exception:
            pass
        cat = get_catalog(wid)
        if cat:
            return True
        if not self.session_ok():
            return False
        try:
            from write_off_receipt_api import refresh_all_catalogs
            refresh_all_catalogs(self.session, wids=(wid,))
            save_catalog_cache(self.root_dir)
        except Exception:
            return False
        return bool(get_catalog(wid))

    async def _after_catalog_load(self, status_lbl, ok, n):
        import asyncio
        await asyncio.sleep(0)
        try:
            if ok and n > 0:
                status_lbl.value = f"✓ Каталог загружен: {n} позиций"
                status_lbl.color = EMERALD
            elif ok and n == 0:
                status_lbl.value = "Сервер вернул пустой каталог"
                status_lbl.color = AMBER
            else:
                status_lbl.value = "Не удалось загрузить каталог"
                status_lbl.color = ROSE
            status_lbl.update()
        except Exception:
            pass

    def _search_catalog_and_map(self, wid, query, limit=100):
        out = []
        seen = set()

        try:
            from write_off_receipt import (
                get_catalog, load_catalog_cache,
            )
            load_catalog_cache(self.root_dir)
            cat = get_catalog(wid) or []
        except Exception:
            cat = []

        q = (query or "").strip().lower()
        q_is_digit = q.isdigit()
        short_q = (len(q) < 2)

        for c in cat:
            try:
                iid = int(c.get("id"))
            except Exception:
                continue
            nm = (c.get("name") or "").strip()
            if not nm:
                continue
            if short_q:
                out.append((iid, nm))
                seen.add(iid)
            elif q_is_digit and str(iid) == q:
                out.append((iid, nm))
                seen.add(iid)
            elif q in nm.lower():
                out.append((iid, nm))
                seen.add(iid)
            if len(out) >= limit:
                break

        if len(out) < limit and not short_q:
            try:
                from write_off_user_mapping import all_entries as um_all
                for kind, key, iid in um_all(wid):
                    if iid in seen:
                        continue
                    if q in str(key).lower() or q == str(iid):
                        out.append((int(iid), str(key)))
                        seen.add(int(iid))
                    if len(out) >= limit:
                        break
            except Exception:
                pass

        if len(out) < limit and not short_q:
            try:
                from write_off_mappings import (
                    WAREHOUSE_MAPPING, NAME_MAPPING,
                )
                for src in (WAREHOUSE_MAPPING.get(wid, {}) or {},
                            NAME_MAPPING.get(wid, {}) or {}):
                    for k, v in src.items():
                        try:
                            iid = int(v)
                        except Exception:
                            continue
                        if iid in seen:
                            continue
                        if q in str(k).lower() or q == str(iid):
                            out.append((iid, str(k)))
                            seen.add(iid)
                        if len(out) >= limit:
                            break
            except Exception:
                pass

        return out[:limit]

    def _is_dynamic_set_row(self, row):
        if not DYNAMIC_SET_MARKERS:
            return False
        art = (getattr(row, "article", "") or "").lower()
        name = (getattr(row, "name", "") or "").lower()
        for m in DYNAMIC_SET_MARKERS:
            if m in art or m in name:
                return True
        return False

    def _show_ozon_issues(self, issues):
        matched = issues.get("matched", [])
        unmatched = list(issues.get("unmatched", []))
        skipped = issues.get("skipped", [])
        bundles_empty = issues.get("bundles_empty", [])
        switched_wid = issues.get("switched_wid")
        dups = issues.get("dups") or {}

        head_extra = []
        if switched_wid is not None:
            head_extra.append(
                ft.Text(f"Склад определён: {WAREHOUSES[switched_wid]['name']}",
                        size=12, color=INDIGO,
                        weight=ft.FontWeight.W_600))

        no_id_lbl = ft.Text(f"Без ID: {len(unmatched)}", size=12, color=AMBER)
        unmatched_col = ft.Column(spacing=6, tight=True)

        def rebuild_unmatched():
            for w in list(unmatched_col.controls):
                try: unmatched_col.controls.remove(w)
                except Exception: pass
            if not unmatched:
                unmatched_col.controls.append(ft.Container(
                    content=ft.Text("✓ Все позиции привязаны", size=11,
                                    color=EMERALD),
                    padding=ft.Padding.symmetric(horizontal=8, vertical=10)))
            else:
                for nm, q, a in list(unmatched):
                    unmatched_col.controls.append(
                        self._unmatched_row(nm, q, a, unmatched,
                                            rebuild_unmatched))
            no_id_lbl.value = f"Без ID: {len(unmatched)}"
            no_id_lbl.color = EMERALD if not unmatched else AMBER
            try:
                no_id_lbl.update()
                unmatched_col.update()
            except Exception:
                pass

        rebuild_unmatched()

        dup_block = ft.Container()
        if dups:
            dup_lines = []
            for iid, srcs in sorted(dups.items(),
                                     key=lambda kv: -len(kv[1])):
                total = sum(q for _, q, _ in srcs)
                parts = " + ".join(str(q) for _, q, _ in srcs)
                dup_lines.append(
                    ft.Text(f"ID {iid}: {parts} = {total} шт",
                            size=11, color=AMBER,
                            weight=ft.FontWeight.W_600))
                for nm, q, kind in srcs[:6]:
                    dup_lines.append(
                        ft.Text(f"   · [{kind}] {nm[:60]} × {q}",
                                size=10, color=TEXT_DIM))
            dup_block = ft.Container(
                content=ft.Column([
                    ft.Text("Собрано из нескольких позиций — проверь:",
                            size=11, color=AMBER,
                            weight=ft.FontWeight.W_600),
                    *dup_lines,
                ], spacing=2, tight=True),
                padding=10, bgcolor=wo(0.06, AMBER),
                border=ft.Border.all(1, wo(0.30, AMBER)),
                border_radius=ft.BorderRadius.all(8))

        bundles_block = ft.Container()
        if bundles_empty:
            bundles_block = ft.Container(
                content=ft.Column([
                    ft.Text("Не раскрыт состав набора:",
                            size=11, color=AMBER,
                            weight=ft.FontWeight.W_600),
                    *[ft.Text(f"  · {n[:70]}", size=10, color=TEXT_DIM)
                      for n in bundles_empty[:15]],
                ], spacing=2, tight=True),
                padding=10, bgcolor=wo(0.04, "white"),
                border_radius=ft.BorderRadius.all(8))

        content = ft.Column([
            *head_extra,
            ft.Text(f"Распознано: {len(matched)}",
                    size=12, color=EMERALD),
            no_id_lbl,
            (ft.Text(f"Наборов без состава: {len(bundles_empty)}",
                     size=12, color=AMBER)
             if bundles_empty else ft.Container()),
            ft.Text(f"Отменённых: {len(skipped)}",
                    size=12, color=TEXT_DIM),
            ft.Container(height=6),
            dup_block,
            ft.Container(height=6),
            (ft.Text("БЕЗ ID — найди позицию и нажми ＋:",
                     size=11, color=AMBER, weight=ft.FontWeight.W_600)
             if unmatched else ft.Container()),
            ft.Container(
                content=ft.Column([unmatched_col], spacing=0,
                                  scroll=ft.ScrollMode.AUTO),
                height=420, padding=8,
                bgcolor=wo(0.04, "white"),
                border=ft.Border.all(1, wo(0.15, "white")),
                border_radius=ft.BorderRadius.all(8),
                visible=bool(unmatched)),
            ft.Container(height=6),
            bundles_block,
        ], spacing=6, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Замечания", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                content=ft.Column([content], scroll=ft.ScrollMode.AUTO),
                width=820, height=700),
            actions=[dark_text_button("Понятно",
                                       lambda e: self._pop_dialog(),
                                       color=INDIGO)])
        self._show_dialog(dlg)

    def _unmatched_row(self, name, qty, art, unmatched_list, rebuild_cb):
        wid = self.current_wid
        state = {"iid": None, "picked_name": ""}

        search_f = ft.TextField(
            hint_text="начни вводить название или ID…",
            text_size=11, expand=True, height=34,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT,
            content_padding=ft.Padding.symmetric(
                horizontal=8, vertical=4))

        picked_lbl = ft.Text("", size=10, color=EMERALD)

        results_col = ft.Column(spacing=2, tight=True)
        results_box = ft.Container(
            content=ft.Column([results_col], spacing=0,
                              scroll=ft.ScrollMode.AUTO),
            height=200, padding=6, bgcolor=wo(0.02, "white"),
            border_radius=ft.BorderRadius.all(6),
            border=ft.Border.all(1, wo(0.10, "white")),
            visible=False)

        def pick(iid, nm):
            state["iid"] = iid
            state["picked_name"] = nm
            search_f.value = nm
            picked_lbl.value = f"✓ ID {iid}"
            results_box.visible = False
            try:
                search_f.update()
                picked_lbl.update()
                results_box.update()
            except Exception:
                pass

        def render_results(cands):
            for w in list(results_col.controls):
                try: results_col.controls.remove(w)
                except Exception: pass
            for iid, nm in cands[:60]:
                def _click(_e, _iid=iid, _nm=nm):
                    pick(_iid, _nm)
                results_col.controls.append(ft.Container(
                    content=ft.Row([
                        ft.Container(
                            content=ft.Text(f"ID {iid}", size=10,
                                            color=TEXT,
                                            weight=ft.FontWeight.W_600),
                            padding=ft.Padding.symmetric(
                                horizontal=6, vertical=2),
                            bgcolor=wo(0.18, INDIGO),
                            border_radius=ft.BorderRadius.all(4),
                            width=64),
                        ft.Text(nm[:70], size=10, color=TEXT,
                                expand=True),
                    ], spacing=6, tight=True),
                    padding=ft.Padding.symmetric(
                        horizontal=6, vertical=3),
                    bgcolor=wo(0.03, "white"),
                    border_radius=ft.BorderRadius.all(5),
                    ink=True, on_click=_click))
            results_box.visible = bool(cands)
            try:
                results_box.update()
            except Exception:
                pass

        def on_search(e):
            q = (search_f.value or "").strip()
            if len(q) < 2:
                cands = self._search_catalog_and_map(wid, "", limit=100)
                render_results(cands)
                return
            cands = self._search_catalog_and_map(wid, q)
            render_results(cands)

        search_f.on_change = on_search
        search_f.on_focus = lambda e: on_search(e)

        def do_save(_e=None):
            if state["iid"] is None:
                self.set_status(
                    "Сначала выбери позицию в выпадающем списке", AMBER)
                return
            iid = state["iid"]

            try:
                from write_off_user_mapping import add as um_add
                um_add(self.root_dir, self.current_wid,
                       name=name or None,
                       article=art or None,
                       item_id=iid)
            except Exception as e:
                self.set_status(f"user_mapping: {e}", ROSE)
                return

            self._add_content_item(iid, qty, name, article=art)
            self.total_units = sum(abs(int(x["amount"]))
                                    for x in self.contents)
            try:
                self._save_current_edits()
            except Exception:
                pass

            try:
                unmatched_list.remove((name, qty, art))
            except ValueError:
                pass

            self.set_status(f"{name[:50]} → ID {iid}", EMERALD)
            self.rebuild()
            try:
                rebuild_cb()
            except Exception:
                pass

        btn = ft.Container(
            content=ft.Text("＋", size=15, color="white",
                            weight=ft.FontWeight.W_600),
            width=32, height=32, alignment=ALIGN_C,
            bgcolor=EMERALD,
            border_radius=ft.BorderRadius.all(6),
            ink=True, on_click=do_save,
            tooltip="Привязать выбранный ID")

        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text("·", size=11, color=TEXT_DIM, width=8),
                    ft.Text(name[:80], size=11, color=TEXT, expand=True),
                    ft.Text(f"×{qty}", size=11, color=TEXT_FAINT,
                            width=50, text_align=ft.TextAlign.RIGHT),
                    (ft.Text(f"{art}", size=10, color=TEXT_DIM, width=100)
                     if art else ft.Container(width=100)),
                ], spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([
                    ft.Container(width=14),
                    search_f,
                    btn,
                    picked_lbl,
                ], spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Container(content=results_box,
                             padding=ft.Padding.only(left=14)),
            ], spacing=4, tight=True),
            padding=ft.Padding.symmetric(horizontal=4, vertical=6),
            bgcolor=wo(0.03, "white"),
            border_radius=ft.BorderRadius.all(6))

    async def _show_ozon_issues_async(self, issues):
        import asyncio
        await asyncio.sleep(0.12)
        try:
            self._show_ozon_issues(issues)
        except Exception as e:
            print(f"[issues] {e}")

    # ── история / добавить / батч / send ──────────────────────

    def on_open_history(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE); return
        self.set_status("Загружаю историю...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                txs = fetch_history(self.session, 2)
            except Exception as e:
                self.page.run_task(self._async_status,
                                   f"История: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return
            self.page.run_task(self._show_history, txs)
        threading.Thread(target=worker, daemon=True).start()

    async def _show_history(self, txs):
        await self._set_progress(False)
        if not txs:
            self.set_status("История пуста", TEXT_DIM); return
        rows = []
        for raw in txs[:60]:
            try:
                v = _history_tx_to_view(raw)
            except Exception:
                continue
            bc = EMERALD if v["done"] else AMBER
            rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(f"#{v['id']}", size=11, color=TEXT,
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                        bgcolor=wo(0.22, INDIGO),
                        border_radius=ft.BorderRadius.all(5), width=72),
                    ft.Text(v["invoice"][:40], size=12, color=TEXT, expand=True),
                    ft.Text(v["warehouse"], size=11, color=TEXT_DIM),
                    ft.Text(f"{v['total_items']} поз / {v['total_units']} шт",
                            size=11, color=TEXT_DIM),
                    ft.Text(v["dt"].strftime("%d.%m %H:%M"), size=11,
                            color=TEXT_FAINT),
                    ft.Container(
                        content=ft.Text(v["state_str"], size=10,
                                        color="#0B0F19",
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(
                            horizontal=6, vertical=2),
                        bgcolor=bc,
                        border_radius=ft.BorderRadius.all(4)),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                bgcolor=wo(0.05, "white"),
                border=ft.Border.all(1, wo(0.06, "white")),
                border_radius=ft.BorderRadius.all(8)))

        dlg = dark_dialog(
            modal=True,
            title=ft.Text(f"📜  История транзакций ({len(txs)})", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                width=820, height=560,
                content=ft.Column(rows, spacing=4,
                                  scroll=ft.ScrollMode.AUTO)),
            actions=[dark_text_button("Закрыть",
                                      lambda e: self._pop_dialog(),
                                      color=TEXT)])
        self._show_dialog(dlg)

    def on_add_item(self):
        if not self.selected_file and self.current_platform != "OZON":
            self.set_status("Сначала выбери файл", AMBER); return
        id_f = ft.TextField(label="ID", hint_text="379", text_size=14,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.05, "white"), border_color=wo(0.20, "white"),
            color=TEXT)
        qty_f = ft.TextField(label="Кол-во", value="1", text_size=14,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.05, "white"), border_color=wo(0.20, "white"),
            color=TEXT)

        def add():
            raw_id = (id_f.value or "").strip()
            raw_qty = (qty_f.value or "").strip()
            if not raw_id.isdigit():
                self.set_status("ID должен быть числом", ROSE); return False
            try:
                qty = int(raw_qty)
                if qty <= 0: raise ValueError
            except Exception:
                self.set_status("Количество > 0", ROSE); return False
            iid = int(raw_id)
            for c in self.contents:
                if c["id"] == iid:
                    c["amount"] = -qty
                    self.total_units = sum(abs(x["amount"])
                                            for x in self.contents)
                    self.rebuild()
                    self.set_status(f"Обновлено ID {iid} → {qty}", EMERALD)
                    return True
            self.contents.append({
                "id": iid, "amount": -qty,
                "_src": {"name": f"ID {iid} (вручную)",
                         "qty": qty, "article": "", "shk": ""},
                "_manual": True, "_have": None, "_have_after": None,
                "_marking_error": False, "_marking_excluded": False})
            self.total_units = sum(abs(x["amount"]) for x in self.contents)
            self.rebuild()
            self.set_status(f"Добавлено ID {iid} × {qty}", EMERALD)
            return True

        self._dialog("Добавить позицию",
                     ft.Column([id_f, qty_f], spacing=12, tight=True),
                     add, ok_text="Добавить")

    def on_batch_send(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE); return
        if not self._selected_files:
            self.set_status("Ни один файл не выбран", AMBER); return
        incoming = self.root_dir / "incoming"
        paths = [incoming / n for n in self._selected_files
                 if (incoming / n).exists()]
        if not paths:
            self.set_status("Файлы не найдены", ROSE); return

        def go(_e=None):
            self._pop_dialog(); self._batch_send_run(paths)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Списать выбранные?", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Text(
                f"Файлов: {len(paths)}\n"
                f"Склад: {WAREHOUSES[self.current_wid]['name']}",
                color=TEXT),
            actions=[
                dark_text_button("Отмена", lambda e: self._pop_dialog(),
                                 color=TEXT_DIM),
                dark_text_button("Списать", go, color=EMERALD)])
        self._show_dialog(dlg)

    def _batch_send_run(self, paths):
        session = self.session
        platform = self.current_platform
        self.set_status(f"Пакет: 0/{len(paths)}", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            ok_count = 0; errs = []
            for i, p in enumerate(paths, 1):
                try:
                    ftype = detect_file_type(p)
                    fwid = self._get_file_warehouse(p, ftype)
                    if fwid not in WAREHOUSES:
                        errs.append(f"{p.name}: склад не определён")
                        continue
                    
                    wh = WAREHOUSES[fwid]
                    contents, _, _ = compute_positions_for_file(
                        p, ftype, fwid, stocks=None,
                        platform=platform, catalog=None)
                    
                    if not contents:
                        errs.append(f"{p.name}: нет позиций для {wh['name']}")
                        continue
                        
                    base = _invoice_base_from_filename(p.stem)
                    orders_n = get_orders_count(self.root_dir, p, ftype)
                    order_str = f" [{orders_n}]" if orders_n is not None else ""
                    invoice = f"[{base}] Списание FBS {wh['name']}{order_str}"

                    payload = [{"id": int(c["id"]),
                                "amount": int(c["amount"])} for c in contents]
                                
                    ok, err, _ = _do_post_transaction(
                        session, self.root_dir, fwid, 
                        payload, invoice, platform)
                        
                    if not ok:
                        errs.append(f"{p.name}: {err[:60]}")
                        continue
                        
                    try:
                        today = datetime.now().strftime("%Y-%m-%d")
                        proc = (self.root_dir / "incoming" / "processed"
                                / wh["folder"] / today)
                        proc.mkdir(parents=True, exist_ok=True)
                        n = get_next_number(proc)
                        base_fname = sanitize_filename(p.stem)
                        target = (proc /
                                  f"N{n} - "
                                  f"{datetime.now().strftime('%d.%m.%Y')} "
                                  f"{base_fname} ({invoice}){p.suffix}")
                        shutil.move(str(p), str(target))
                    except Exception as e:
                        print(f"[batch archive] {e}")
                        
                    ok_count += 1
                    self.page.run_task(self._async_status,
                        f"Пакет: {i}/{len(paths)} — {p.name}", INDIGO)
                except Exception as e:
                    errs.append(f"{p.name}: {e}")
            msg = f"Готово: {ok_count}/{len(paths)}"
            if errs: msg += f" · ошибок {len(errs)}"
            self.page.run_task(self._async_status, msg,
                               EMERALD if ok_count else ROSE)
            self.page.run_task(self._after_batch)
        threading.Thread(target=worker, daemon=True).start()

    # ============================================================
    #                     СОЗДАТЬ СПИСАНИЕ
    # ============================================================

    def _send_wid_from_positions(self):
        locked = getattr(self, "locked_wid", None)
        if locked in WAREHOUSES:
            return locked
        return self.current_wid

    def _active_contents(self):
        return [c for c in self.contents
                if not c.get("_marking_excluded")]

    def _marking_problem_contents(self):
        return [c for c in self.contents if c.get("_marking_error")]

    def recompute(self):
        if not self.selected_file:
            self.contents = []
            self.total_units = 0
            return

        ftype = self.selected_file_type or detect_file_type(self.selected_file)
        if ftype == "FBO":
            return

        stocks = self._stocks.get(self.current_wid)
        
        catalog = []
        try:
            from write_off_receipt import get_catalog, load_catalog_cache
            load_catalog_cache(self.root_dir)
            catalog = get_catalog(self.current_wid) or []
        except Exception:
            pass

        try:
            contents, skipped, total = compute_positions_for_file(
                self.selected_file,
                ftype,
                self.current_wid, stocks=stocks,
                platform=self.current_platform, catalog=catalog)
        except Exception as e:
            self.set_status(f"Ошибка разбора: {e}", ROSE)
            return
        if contents is None:
            self.contents = []
            self.total_units = 0
            return

        problem_articles = set()
        if self.current_platform == "WB":
            try:
                mark_info = get_marking_info(self.root_dir, self.selected_file,
                                             self.selected_file_type)
                for po in ((mark_info or {}).get("problem_orders") or []):
                    a = (po.get("article") or "").strip().lower()
                    if a:
                        problem_articles.add(a)
            except Exception:
                pass

        name = self.selected_file.name
        if name in self.edits:
            self.contents = list(self.edits[name])
        else:
            self.contents = contents

        for c in self.contents:
            art = (c["_src"].get("article") or "").strip().lower()
            c["_marking_error"] = bool(art and art in problem_articles)
            if "_marking_excluded" not in c:
                c["_marking_excluded"] = False

        self.skipped = skipped
        self.total_units = sum(abs(c["amount"]) for c in self.contents)

    def _add_content_item(self, iid, qty, name, article="", shk=""):
        iid = int(iid)
        qty = int(qty)
        for c in self.contents:
            if int(c["id"]) == iid:
                c["amount"] = int(c["amount"]) - qty
                src = c.get("_src") or {}
                old_name = (src.get("name") or "").strip()
                extra = list(src.get("_extra_sources") or [])
                if name and name != old_name:
                    entry = f"{name}  ×{qty}"
                    if entry not in extra:
                        extra.append(entry)
                    src["_extra_sources"] = extra
                if not old_name:
                    src["name"] = name
                return c
        new_c = {
            "id": iid, "amount": -qty,
            "_src": {"name": name, "qty": qty,
                     "article": article, "shk": shk},
            "_have": None, "_have_after": None,
            "_marking_error": False,
            "_marking_excluded": False,
        }
        self.contents.append(new_c)
        return new_c

    def _save_current_edits(self):
        if self.selected_file:
            self.edits[self.selected_file.name] = list(self.contents)

    def _current_invoice_label(self):
        if self.selected_file:
            try:
                return _invoice_base_from_filename(self.selected_file.stem)
            except Exception:
                pass
        if self.current_platform in ("OZON", "OZON_FBO"):
            return f"Ozon {datetime.now().strftime('%d.%m.%Y %H:%M')}"
        return "manual"

    def on_send(self):
        if not self.session_ok():
            self.set_status("Нет сессии. Войдите.", ROSE); return
        if not self.contents:
            self.set_status("Нет позиций к списанию", AMBER); return
        if not self.selected_file and self.current_platform not in ("OZON", "OZON_FBO"):
            self.set_status("Не выбран файл", AMBER); return

        problem = self._marking_problem_contents()
        if problem:
            self._ask_about_marking(problem)
            return
        self._show_send_dialog()

    def _ask_about_marking(self, problem):
        n_bad = len(problem)
        n_ok = len(self.contents) - n_bad

        lines = []
        for c in problem[:15]:
            src = c.get("_src") or {}
            name = src.get("name", "—")
            qty = abs(c["amount"])
            lines.append(f"  · {name[:70]} × {qty}")
        if len(problem) > 15:
            lines.append(f"  · … и ещё {len(problem)-15}")

        def pick_only_ok(_e=None):
            for c in self.contents:
                if c.get("_marking_error"):
                    c["_marking_excluded"] = True
            self._save_current_edits()
            self._pop_dialog()
            self.rebuild()
            if not self._active_contents():
                self.set_status("Нечего списывать после исключения", AMBER)
                return
            self._show_send_dialog()

        def pick_all(_e=None):
            for c in self.contents:
                c["_marking_excluded"] = False
            self._save_current_edits()
            self._pop_dialog()
            self.rebuild()
            self._show_send_dialog()

        def cancel(_e=None):
            self._pop_dialog()

        content = ft.Column([
            ft.Text("Есть позиции с ошибками маркировки",
                    size=14, color=ROSE, weight=ft.FontWeight.W_600),
            ft.Text(f"Проблемных: {n_bad} · без проблем: {n_ok}",
                    size=12, color=TEXT_DIM),
            ft.Container(height=6),
            ft.Container(
                content=ft.Column([
                    ft.Text(line, size=11, color=TEXT, selectable=True)
                    for line in lines
                ], spacing=2, tight=True),
                padding=10, bgcolor=wo(0.06, ROSE),
                border=ft.Border.all(1, wo(0.30, ROSE)),
                border_radius=ft.BorderRadius.all(8), height=240),
            ft.Container(height=6),
            ft.Text("Что делаем?", size=12, color=TEXT_DIM),
        ], spacing=6, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Маркировка", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=680),
            actions=[
                dark_text_button("Отмена", cancel, color=TEXT_DIM),
                dark_text_button(f"Только без проблем ({n_ok})",
                                 pick_only_ok, color=AMBER),
                dark_text_button(f"Списать всё ({n_ok + n_bad})",
                                 pick_all, color=EMERALD),
            ],
            actions_alignment=ft.MainAxisAlignment.END)
        self._show_dialog(dlg)

    def _show_send_dialog(self):
        try:
            self._show_send_dialog_impl()
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.set_status(f"Ошибка окна: {e}", ROSE)

    def _show_send_dialog_impl(self):
        active = self._active_contents()
        if not active:
            self.set_status("Нет позиций к списанию", AMBER)
            return

        wid = self._send_wid_from_positions()
        wh = WAREHOUSES.get(wid)
        if wh is None:
            self.set_status("Склад не определён", ROSE)
            return

        today = datetime.now()
        date_str = f"{today.day}/{today.month}/{today.year}"

        if self.current_platform == "OZON":
            default_invoice = f"[Ozon_{today.strftime('%Y-%m-%d')}] Списание FBS Озон {wh['name']} "
        elif self.selected_file and self.selected_file_type in ("FBS", "OZON_TXT"):
            base = _invoice_base_from_filename(self.selected_file.stem)
            orders_n = get_orders_count(self.root_dir, self.selected_file, self.selected_file_type)
            order_str = f" [{orders_n}]" if orders_n is not None else ""
            default_invoice = f"[{base}] Списание FBS {wh['name']}{order_str}"
        else:
            if self.current_platform == "OZON_FBO":
                prefix = "ФБО ОЗОН"
            elif self.current_platform == "WB_FBO":
                prefix = "ФБО ВБ"
            elif self.current_platform == "ZY":
                prefix = "ЗЯ"
            elif self.current_platform == "OTHER":
                prefix = "ПРОЧЕЕ"
            else:
                prefix = "ФБС"
            default_invoice = f"Списание {wh['name']} {date_str} {prefix} "

        invoice_f = ft.TextField(
            value=default_invoice,
            width=660,
            text_size=14, 
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), 
            color=EMERALD,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=8)
        )

        err_lbl = ft.Text("", size=11, color=ROSE)

        qty_entries = []
        rows = []
        for c in active:
            src = c.get("_src") or {}
            name = src.get("name", "—")
            qty_f = ft.TextField(
                value=str(abs(int(c["amount"]))),
                width=90, height=36, text_size=13,
                text_align=ft.TextAlign.CENTER,
                keyboard_type=ft.KeyboardType.NUMBER,
                bgcolor=wo(0.05, "white"),
                border_color=wo(0.20, "white"), color=TEXT,
                content_padding=ft.Padding.symmetric(
                    horizontal=6, vertical=4))
            qty_entries.append((c, qty_f))
            rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(str(c["id"]), size=11, color=TEXT,
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(
                            horizontal=10, vertical=4),
                        bgcolor=wo(0.18, INDIGO),
                        border_radius=ft.BorderRadius.all(6), width=72),
                    ft.Text(name[:80], size=12, color=TEXT, expand=True),
                    qty_f,
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                bgcolor=wo(0.04, "white"),
                border_radius=ft.BorderRadius.all(6)))

        def do_send(_e=None):
            new_total = 0
            for c, f in qty_entries:
                raw = (f.value or "").strip()
                if not raw.isdigit():
                    err_lbl.value = f"ID {c['id']}: количество — целое число"
                    try: err_lbl.update()
                    except Exception: pass
                    return
                q = int(raw)
                if q <= 0:
                    err_lbl.value = f"ID {c['id']}: количество должно быть > 0"
                    try: err_lbl.update()
                    except Exception: pass
                    return
                c["amount"] = -q
                new_total += q

            invoice = (invoice_f.value or "").strip()
            if not invoice:
                err_lbl.value = "Накладная не может быть пустой"
                try: err_lbl.update()
                except Exception: pass
                return
                
            self.total_units = new_total
            self._pop_dialog()
            self._send_thread(invoice_override=invoice)

        content = ft.Column([
            ft.Text(f"Склад: {wh['name']}", size=13, color=TEXT,
                    weight=ft.FontWeight.W_600),
            ft.Text(f"Позиций: {len(active)}", size=12, color=TEXT_DIM),
            ft.Container(height=8),
            ft.Text("НАКЛАДНАЯ (можно редактировать)", size=10, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            invoice_f,
            ft.Container(height=8),
            ft.Text("КОЛИЧЕСТВО (можно править)", size=10, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Container(
                content=ft.Column(rows, spacing=4,
                                  scroll=ft.ScrollMode.AUTO),
                height=280),
            err_lbl,
        ], spacing=4, tight=True)

        confirm_dlg = dark_dialog(
            modal=True,
            title=ft.Text("Создать списание?", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=720),
            actions=[
                dark_text_button("Отмена", lambda e: self._pop_dialog(),
                                 color=TEXT_DIM),
                dark_text_button("Создать", do_send, color=EMERALD)])
        self._show_dialog(confirm_dlg)

    def _send_thread(self, invoice_override=None):
        wid = self._send_wid_from_positions() 
        wh = WAREHOUSES[wid]

        if invoice_override:
            invoice = invoice_override
        elif self.selected_file:
            ftype = self.selected_file_type or detect_file_type(self.selected_file)
            if ftype in ("FBS", "OZON_TXT") or self.current_platform == "WB":
                base = _invoice_base_from_filename(self.selected_file.stem)
                orders_n = get_orders_count(self.root_dir, self.selected_file, ftype)
                order_str = f" [{orders_n}]" if orders_n is not None else ""
                invoice = f"[{base}] Списание FBS {wh['name']}{order_str}"
            else:
                invoice = _invoice_base_from_filename(self.selected_file.stem)
        elif self.current_platform in ("OZON", "OZON_FBO"):
            invoice = f"Ozon {datetime.now().strftime('%d.%m.%Y %H:%M')}"
        else:
            invoice = "manual"

        contents_snapshot = self._active_contents()
        total_items = len(contents_snapshot)
        total_units = sum(abs(int(c["amount"])) for c in contents_snapshot)
        payload_in = [{"id": int(c["id"]), "amount": int(c["amount"])}
                      for c in contents_snapshot]
        selected_file_snapshot = self.selected_file

        self.set_status("Отправляю списание...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                ok, err, payload = _do_post_transaction(
                    self.session, self.root_dir, wid,
                    payload_in, invoice, self.current_platform)
            except Exception as e:
                ok, err, payload = False, str(e), None
            if not ok:
                self.page.run_task(self._async_status, err or "Ошибка", ROSE)
                self.page.run_task(self._set_progress, False); return
            try:
                today = datetime.now().strftime("%Y-%m-%d")
                logs_dir = self.root_dir / "logs" / wh["folder"] / today
                logs_dir.mkdir(parents=True, exist_ok=True)
                import json as _json
                (logs_dir / f"{datetime.now().strftime('%H%M%S')}"
                            f"_wh{wid}.json").write_text(
                    _json.dumps({
                        "invoice": invoice,
                        "warehouse": wh["full_name"],
                        "payload": payload,
                        "total_items": total_items,
                        "total_units": total_units,
                    }, ensure_ascii=False, indent=2), encoding="utf-8")
                if selected_file_snapshot and selected_file_snapshot.exists():
                    processed_dir = (self.root_dir / "incoming" / "processed"
                                     / wh["folder"] / today)
                    processed_dir.mkdir(parents=True, exist_ok=True)
                    n = get_next_number(processed_dir)
                    base = sanitize_filename(selected_file_snapshot.stem)
                    target = (processed_dir /
                              f"N{n} - "
                              f"{datetime.now().strftime('%d.%m.%Y')} "
                              f"{base} ({invoice}){selected_file_snapshot.suffix}")
                    shutil.move(str(selected_file_snapshot), str(target))
                update_summary(
                    self.root_dir, wh, wid, invoice,
                    selected_file_snapshot, invoice,
                    contents_snapshot, self.current_platform)
            except Exception as e:
                print(f"[archive] {e}")
            self.page.run_task(self._async_status,
                               f"Списание создано: {invoice}", EMERALD)
            self.page.run_task(self._after_send)
        threading.Thread(target=worker, daemon=True).start()

    async def _after_send(self):
        self.selected_file = None
        self.contents = []
        self.total_units = 0
        self.skipped = {"no_mapping": [], "no_article": [],
                        "insufficient": [], "no_csv_row": []}
        self.rebuild()
        await self._set_progress(False)

    async def _after_batch(self):
        """Вызывается после пакетного списания."""
        self._selected_files.clear()
        self.rebuild()
        await self._set_progress(False)        
        
    def _start_bundle_pulse(self):
        """Запускает плавную пульсацию для всех раскрытых наборов на экране."""
        if getattr(self, "_pulse_running", False):
            return
        self._pulse_running = True
        
        async def loop():
            state = False
            while getattr(self, "_pulse_running", False):
                # Чистим контейнеры, которые уже стерты с экрана, чтобы не было ошибок
                self._bundle_containers = [c for c in getattr(self, "_bundle_containers", []) if getattr(c, "page", None) is not None]
                
                if not self._bundle_containers:
                    break
                    
                state = not state
                if state:
                    # Яркая фаза (мягкий неон)
                    border_col = wo(0.35, "#A78BFA")
                else:
                    # Затухание (почти невидимо)
                    border_col = wo(0.05, "#A78BFA")
                    
                for c in self._bundle_containers:
                    try:
                        c.border = ft.Border.all(1, border_col)
                        c.update()
                    except Exception:
                        pass
                await asyncio.sleep(1.5) # Пауза между вдохом и выдохом
            
            self._pulse_running = False
            
        self.page.run_task(loop)