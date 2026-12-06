# -*- coding: utf-8 -*-
"""StatsMixin: вкладка Статистика (с чистыми названиями из Nowtrack)."""
import re
import openpyxl
import threading
import time
import urllib3
from datetime import datetime, timedelta
from pathlib import Path
import flet as ft
import requests

from write_off_data import WAREHOUSES
from write_off_utils import load_supply_file, load_wb_cookie
from write_off_api import wb_fetch_overview
from write_off_mappings import DYNAMIC_SET_MARKERS, WAREHOUSE_MAPPING
from write_off_user_mapping import lookup_by_article as um_art
from write_off_receipt import get_catalog, load_catalog_cache
from flet_theme import (
    TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, EMERALD, TEAL, SKY, AMBER, ROSE, VIOLET,
    ALIGN_C, wo, glass, gradient_btn
)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

class StatsMixin:

    def build_stats_body(self):
        if not hasattr(self, "stats_date_from"):
            self.stats_date_from = (datetime.now() - timedelta(days=6)).strftime("%d.%m.%Y")
        if not hasattr(self, "stats_date_to"):
            self.stats_date_to = datetime.now().strftime("%d.%m.%Y")

        self._stats_from_field = ft.TextField(
            label="С даты", value=self.stats_date_from, width=130, text_size=12,
            bgcolor=wo(0.05, "white"), border_color=wo(0.20, "white"), color=TEXT
        )
        self._stats_to_field = ft.TextField(
            label="По дату", value=self.stats_date_to, width=130, text_size=12,
            bgcolor=wo(0.05, "white"), border_color=wo(0.20, "white"), color=TEXT
        )

        filter_row = ft.Row([
            self._stats_from_field,
            self._stats_to_field,
            gradient_btn("Обновить", ft.Icons.REFRESH, self.on_stats_refresh, colors=[INDIGO, "#4338ca"]),
            gradient_btn("Скачать с WB", ft.Icons.CLOUD_DOWNLOAD, self.on_stats_download_wb, colors=[SKY, "#0ea5e9"]),
            gradient_btn("Очистить кэш", ft.Icons.DELETE_SWEEP, self.on_stats_clear, colors=[ROSE, "#be123c"])
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER, wrap=True)

        stats = self._collect_fbs_stats(self.stats_date_from, self.stats_date_to)
        print(f"[STATS] Собрано файлов: {stats['total_files']}, единиц: {stats['total_units']}")

        if stats["total_files"] == 0:
            return [
                glass(ft.Column([
                    ft.Text("Аналитика заказов FBS", size=16, weight=ft.FontWeight.W_600, color=TEXT),
                    ft.Text("Данные берутся из папки incoming и из кэша.", size=11, color=TEXT_DIM),
                    filter_row
                ], spacing=12)),
                glass(ft.Container(
                    height=300, alignment=ALIGN_C,
                    content=ft.Column([
                        ft.Icon(ft.Icons.INSERT_CHART_OUTLINED, size=64, color=TEXT_FAINT),
                        ft.Text(f"Нет данных за {self.stats_date_from} - {self.stats_date_to}", size=14, color=TEXT_DIM),
                        ft.Text("Нажми «Скачать с WB», чтобы подтянуть данные за этот период.", size=11, color=TEXT_FAINT),
                    ], spacing=10, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
                ))
            ]

        kpi_row = ft.Row([
            self._stat_kpi("Файлов", str(stats["total_files"]), "поставок", INDIGO),
            self._stat_kpi("Заказано", str(stats["total_units"]), "единиц", EMERALD),
            self._stat_kpi("SKU", str(stats["unique_skus"]), "позиций", AMBER),
            self._stat_kpi("Топ склад", stats["top_wh_name"], "по объему", ROSE),
        ], spacing=12)

        top_row = ft.Row([
            ft.Container(content=self._build_top_items_by_wh(stats, 9, "Атлантик", "#94A3B8"), padding=16, bgcolor=wo(0.03, "white"), border=ft.Border.all(1, wo(0.08, "white")), border_radius=12, expand=1),
            ft.Container(content=self._build_top_items_by_wh(stats, 7, "Краер", "#60A5FA"), padding=16, bgcolor=wo(0.03, "white"), border=ft.Border.all(1, wo(0.08, "white")), border_radius=12, expand=1),
            ft.Container(content=self._build_top_items_by_wh(stats, 8, "Арго", "#FBBF24"), padding=16, bgcolor=wo(0.03, "white"), border=ft.Border.all(1, wo(0.08, "white")), border_radius=12, expand=1),
        ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)

        sets_card = ft.Container(content=self._build_top_sets(stats), padding=16, bgcolor=wo(0.03, "white"), border=ft.Border.all(1, wo(0.08, "white")), border_radius=12)

        return [
            glass(ft.Column([
                ft.Text("Аналитика заказов FBS", size=16, weight=ft.FontWeight.W_600, color=TEXT),
                ft.Text("Названия берутся из Nowtrack (по артикулу)", size=11, color=TEXT_DIM),
                filter_row
            ], spacing=12)),
            ft.Container(height=4),
            kpi_row,
            ft.Container(height=4),
            ft.Text("ТОП-5 ТОВАРОВ ПО СКЛАДАМ (ПО АРТИКУЛУ)", size=13, weight=ft.FontWeight.W_600, color=TEXT),
            top_row,
            ft.Container(height=4),
            sets_card,
        ]

    def on_stats_refresh(self):
        self.stats_date_from = self._stats_from_field.value
        self.stats_date_to = self._stats_to_field.value
        self.rebuild()

    def on_stats_clear(self):
        count = 0
        for d in [self.root_dir / "incoming", self.root_dir / "сверка_excel" / "cache"]:
            if d.exists():
                for f in d.glob("*.xlsx"):
                    try:
                        f.unlink()
                        count += 1
                    except Exception:
                        pass
        self.set_status(f"Удалено файлов: {count}", AMBER)
        self.rebuild()

    def on_stats_download_wb(self):
        if not self.session_ok():
            self.set_status("Нет сессии Nowtrack", ROSE)
            return

        cookie = load_wb_cookie(self.root_dir)
        if not cookie:
            self.set_status("Нет WB-cookie. Зайдите в настройки.", ROSE)
            return

        dt_from = self._stats_from_field.value
        dt_to = self._stats_to_field.value

        self.set_status(f"Скачиваю с WB за {dt_from} - {dt_to}...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                data = wb_fetch_overview(cookie)
                supplies = data.get("supplies", [])
                
                try:
                    d_from = datetime.strptime(dt_from, "%d.%m.%Y").date()
                    d_to = datetime.strptime(dt_to, "%d.%m.%Y").date()
                except ValueError:
                    self.page.run_task(self._async_status, "Неверный формат дат", ROSE)
                    self.page.run_task(self._set_progress, False)
                    return

                filtered = []
                for s in supplies:
                    created_str = (s.get("createdAt") or "")[:10]
                    if not created_str: continue
                    
                    lifecycle = str(s.get("lifecycle") or "").lower()
                    if lifecycle in ("canceled", "cancelled", "rejected", "declined", "draft"):
                        continue

                    try:
                        c_date = datetime.strptime(created_str, "%Y-%m-%d").date()
                        if d_from <= c_date <= d_to:
                            filtered.append(s)
                    except ValueError:
                        continue

                if not filtered:
                    self.page.run_task(self._async_status, "Нет подходящих поставок за этот период", AMBER)
                    self.page.run_task(self._set_progress, False)
                    return

                excel_dir = self.root_dir / "сверка_excel" / "cache"
                excel_dir.mkdir(parents=True, exist_ok=True)

                ok_count = 0
                for s in filtered:
                    sid = s.get("id", "")
                    store_oid = str(s.get("storeOid", ""))
                    created = s.get("createdAt", "")[:10]
                    
                    supply_str = str(sid) if str(sid).startswith("WB-GI-") else f"WB-GI-{sid}"
                    target_file = excel_dir / f"{store_oid}_{sid}_{created}.xlsx"
                    
                    if target_file.exists() and target_file.stat().st_size > 1000:
                        ok_count += 1
                        continue

                    url = "https://138.124.54.180.sslip.io/api/fbs/supply-export"
                    params = {
                        "store": store_oid, 
                        "supply": supply_str, 
                        "sheets": "components,orders,products",
                        "productColumns": "productName,inputProductName,supplierArticle,wbArticle,barcode,quantity,unitPrice,totalPrice",
                        "orderColumns": "orderId,createdAt,productName,supplierArticle,wbArticle,barcode,price,supplierStatus,supplierStatusAt,wbStatus,wbStatusAt",
                        "componentColumns": "componentName,quantity,componentArticle"
                    }
                    headers = {
                        "Accept": "*/*", 
                        "Referer": "https://138.124.54.180.sslip.io/fbs/",
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                    }
                    
                    try:
                        r = requests.get(url, params=params, cookies={"wbfbssess": cookie}, headers=headers, verify=False, timeout=30)
                        if r.status_code == 200 and r.content.startswith(b'PK'):
                            with open(target_file, "wb") as f:
                                f.write(r.content)
                            ok_count += 1
                            self.page.run_task(self._async_status, f"Скачано: {ok_count} / {len(filtered)}", INDIGO)
                        else:
                            print(f"[STATS DL] Ошибка HTTP {r.status_code} для {sid} ({lifecycle}): {r.text[:100]}")
                    except Exception as e:
                        print(f"[STATS DL] Ошибка {sid}: {e}")
                    
                    time.sleep(0.5) 

                self.page.run_task(self._async_status, f"Скачано файлов: {ok_count}", EMERALD)
            except Exception as e:
                self.page.run_task(self._async_status, f"Ошибка: {e}", ROSE)
            finally:
                self.page.run_task(self._set_progress, False)
                self.page.run_task(self._after_stats_dl)

        threading.Thread(target=worker, daemon=True).start()

    async def _after_stats_dl(self):
        self.rebuild()

    def _stat_kpi(self, title, value, sub, color):
        return ft.Container(
            content=ft.Column([
                ft.Text(title, size=11, color=TEXT_DIM),
                ft.Text(value, size=24, color=color, weight=ft.FontWeight.W_700),
                ft.Text(sub, size=10, color=TEXT_FAINT),
            ], spacing=2, tight=True),
            padding=ft.Padding.all(16), bgcolor=wo(0.04, "white"),
            border=ft.Border.all(1, wo(0.15, color)), border_radius=12,
            width=200
        )

    # ⬇️ ⬇️ ⬇️ ВОТ ОНА, МАГИЯ ЧИСТЫХ НАЗВАНИЙ ⬇️ ⬇️ ⬇️
    def _get_clean_name(self, wid, art, fallback_name):
        """Ищет чистое имя в Nowtrack по артикулу. Если нет - чистит WB-мусор."""
        # 1. Ищем ID по артикулу
        item_id = None
        try:
            item_id = um_art(wid, art)
            if not item_id:
                item_id = WAREHOUSE_MAPPING.get(wid, {}).get(art)
        except Exception:
            pass

        # 2. Если нашли ID, ищем имя в каталоге
        if item_id:
            try:
                load_catalog_cache(self.root_dir)
                cat = get_catalog(wid)
                for it in cat:
                    if int(it["id"]) == item_id:
                        return it["name"]
            except Exception:
                pass
        
        # 3. Если в каталоге нет, чистим ебанутое WB-название
        # Убираем всё, что начинается с "от", "для", "с эффектом" и т.д.
        clean = re.sub(r'(?i)\s+(от|для|с эффектом|при|вкус|вкуса|уп|шт|саше|дой-пак|стик).*', '', fallback_name)
        clean = clean.strip()
        
        # Если после чистки стало слишком коротко (меньше 3 символов), оставляем как было
        if len(clean) < 3:
            return fallback_name.strip()
            
        return clean

    def _parse_stats_file(self, path):
        try:
            wb = openpyxl.load_workbook(path, data_only=True)
            
            target_sheet = None
            for sn in wb.sheetnames:
                if "товар" in sn.lower() or "product" in sn.lower():
                    target_sheet = wb[sn]
                    break
            if not target_sheet:
                for sn in wb.sheetnames:
                    if "заказ" in sn.lower() or "order" in sn.lower():
                        target_sheet = wb[sn]
                        break
            if not target_sheet:
                target_sheet = wb.active

            ws = target_sheet
            res = []
            
            for r_idx in range(1, 15):
                row = [str(ws.cell(row=r_idx, column=c).value or "").strip().lower() for c in range(1, 30)]
                
                name_col, art_col, qty_col = None, None, None
                for i, h in enumerate(row):
                    if ("inputproductname" in h or "наименование" in h or "название" in h or "товар" in h) and name_col is None:
                        name_col = i
                    if ("supplierarticle" in h or "артикул" in h or "sku" in h or "wbarticle" in h) and art_col is None:
                        art_col = i
                    if ("quantity" in h or "кол-во" in h or "количество" in h or "шт" in h) and qty_col is None:
                        qty_col = i
                
                if name_col is None:
                    for i, h in enumerate(row):
                        if "productname" in h:
                            name_col = i
                            break

                if name_col is not None:
                    for r in range(r_idx + 1, ws.max_row + 1):
                        name = str(ws.cell(row=r, column=name_col+1).value or "").strip()
                        
                        art = "—"
                        if art_col is not None:
                            art_val = ws.cell(row=r, column=art_col+1).value
                            if art_val:
                                art = str(art_val).strip()

                        qty = 1
                        if qty_col is not None:
                            qty_val = ws.cell(row=r, column=qty_col+1).value
                            if qty_val:
                                try:
                                    q = int(float(str(qty_val).replace(' ', '').replace(',', '.')))
                                    if q < 10000: # ЗАЩИТА ОТ ШТРИХКОДОВ
                                        qty = q
                                except: pass
                        
                        if not name: continue
                        res.append({"art": art, "name": name, "qty": qty})
                    return res
            return []
        except Exception as e:
            print(f"  -> Ошибка парсинга {path.name}: {e}")
            return []

    def _collect_fbs_stats(self, date_from_str, date_to_str):
        try:
            dt_from = datetime.strptime(date_from_str, "%d.%m.%Y")
            dt_to = datetime.strptime(date_to_str, "%d.%m.%Y").replace(hour=23, minute=59, second=59)
        except ValueError:
            dt_from = datetime.now() - timedelta(days=6)
            dt_to = datetime.now()

        dirs = [self.root_dir / "incoming", self.root_dir / "сверка_excel" / "cache"]
        
        total_files = 0
        total_units = 0
        wh_units = {9: 0, 7: 0, 8: 0}
        wh_names = {9: "Атлантик", 7: "Краер", 8: "Арго"}
        
        wh_items = {9: {}, 7: {}, 8: {}}
        set_counts = {}

        set_markers = ["набор", "формула", "тройка", "трёшка", "трешка", "3ка", "комплект", "start", "slim", "strong"]
        if DYNAMIC_SET_MARKERS:
            set_markers.extend([m.lower() for m in DYNAMIC_SET_MARKERS])

        for d in dirs:
            if not d.exists(): continue
            for path in d.glob("*.xlsx"):
                m = re.search(r"(\d{4}-\d{2}-\d{2})", path.name)
                if m:
                    date_str = m.group(1)
                else:
                    mtime = path.stat().st_mtime
                    date_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")

                try:
                    file_dt = datetime.strptime(date_str, "%Y-%m-%d")
                except ValueError:
                    continue

                if file_dt < dt_from or file_dt > dt_to:
                    continue

                items = self._parse_stats_file(path)
                if not items: continue

                total_files += 1
                
                wid = 9
                if "36041" in path.name or "краер" in path.name.lower(): wid = 7
                elif "686359" in path.name or "арго" in path.name.lower(): wid = 8
                elif "41685" in path.name or "атлантик" in path.name.lower(): wid = 9

                for it in items:
                    qty = it.get("qty", 0)
                    name = it.get("name", "Неизвестный")
                    art = it.get("art", "—")
                    
                    total_units += qty
                    if wid in wh_units:
                        wh_units[wid] += qty

                    low_name = name.lower()
                    is_set = any(marker in low_name for marker in set_markers)
                    
                    if is_set:
                        set_counts[name] = set_counts.get(name, 0) + qty
                    else:
                        if wid in wh_items:
                            # ⬇️ ЗДЕСЬ ВЫЗЫВАЕМ ОЧИСТКУ ИМЕНИ ⬇️
                            clean_name = self._get_clean_name(wid, art, name)
                            
                            if art not in wh_items[wid]:
                                wh_items[wid][art] = {"name": clean_name, "qty": 0}
                            wh_items[wid][art]["qty"] += qty

        top_by_wh = {}
        for w in (9, 7, 8):
            items_list = [(art, data["name"], data["qty"]) for art, data in wh_items[w].items()]
            items_list.sort(key=lambda x: x[2], reverse=True)
            top_by_wh[w] = items_list[:5]

        top_sets = sorted(set_counts.items(), key=lambda x: x[1], reverse=True)[:10]

        top_wh_id = max(wh_units.items(), key=lambda x: x[1])[0] if total_units > 0 else 9
        top_wh_name = wh_names.get(top_wh_id, "—") if total_units > 0 else "—"

        unique_skus = sum(len(items) for items in wh_items.values())

        return {
            "total_files": total_files,
            "total_units": total_units,
            "unique_skus": unique_skus,
            "top_by_wh": top_by_wh,
            "top_sets": top_sets,
            "top_wh_name": top_wh_name,
        }

    def _build_top_items_by_wh(self, stats, wid, wh_name, color):
        top = stats["top_by_wh"].get(wid, [])
        
        header = ft.Row([
            ft.Container(width=10, height=10, bgcolor=color, border_radius=ft.BorderRadius.all(5)),
            ft.Text(wh_name, size=14, weight=ft.FontWeight.W_600, color=TEXT),
        ], spacing=6)

        if not top:
            return ft.Column([header, ft.Text("Нет заказов", size=11, color=TEXT_DIM, italic=True)])

        max_qty = top[0][2] or 1
        rows = []
        for idx, (item_id, name, qty) in enumerate(top):
            percent = (qty / max_qty) if max_qty else 0
            bar_width = int(180 * percent) if percent > 0 else 0
            
            bar = ft.Container(
                content=ft.Container(width=bar_width, height=6, bgcolor=color, border_radius=3),
                width=180, height=6, bgcolor=wo(0.05, "white"), border_radius=3
            )

            display_name = f"[{item_id}] {name}" if item_id and item_id != "—" else name

            rows.append(ft.Column([
                ft.Row([
                    ft.Text(f"{idx+1}.", size=10, color=TEXT_FAINT, width=15), 
                    ft.Text(display_name[:50], size=11, color=TEXT, expand=True), 
                    ft.Text(f"{qty}", size=11, color=color, weight=ft.FontWeight.W_600)
                ]),
                bar
            ], spacing=2))

        return ft.Column([header, ft.Container(height=6), ft.Column(rows, spacing=8)], spacing=4)

    def _build_top_sets(self, stats):
        top = stats["top_sets"]
        
        header = ft.Row([
            ft.Icon(ft.Icons.CATEGORY, size=18, color=VIOLET),
            ft.Text("ТОП ЗАКАЗЫВАЕМЫХ НАБОРОВ", size=13, weight=ft.FontWeight.W_600, color=TEXT),
        ], spacing=8)

        if not top:
            return ft.Column([header, ft.Text("Наборы не заказывали", size=11, color=TEXT_DIM, italic=True)])

        max_qty = top[0][1] or 1
        rows = []
        for idx, (name, qty) in enumerate(top):
            percent = (qty / max_qty) if max_qty else 0
            bar_width = int(400 * percent) if percent > 0 else 0
            
            bar = ft.Container(
                content=ft.Container(width=bar_width, height=8, bgcolor=VIOLET, border_radius=4),
                width=400, height=8, bgcolor=wo(0.05, "white"), border_radius=4
            )

            rows.append(ft.Column([
                ft.Row([
                    ft.Text(f"{idx+1}.", size=11, color=TEXT_FAINT, width=20), 
                    ft.Text(name[:80], size=12, color=TEXT, expand=True), 
                    ft.Text(f"{qty} шт", size=12, color=VIOLET, weight=ft.FontWeight.W_600)
                ]),
                bar
            ], spacing=4))

        return ft.Column([header, ft.Container(height=6), ft.Column(rows, spacing=10)], spacing=4)