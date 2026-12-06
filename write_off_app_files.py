"""
FilesMixin: файлы, WB-поставки, редактирование позиций.
"""
import shutil
import threading
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, filedialog

import customtkinter as ctk

from write_off_data import (
    WAREHOUSES, WB_STORES, get_colors, get_current_theme,
    wh_accent, wh_accent_text,
)
from write_off_utils import (
    detect_file_type, load_supply_file, load_ozon_txt_file, load_zy_file,
    compute_positions_for_file, get_marking_info, get_orders_count,
    _invoice_base_from_filename, load_wb_processed, save_wb_processed,
    load_manual_orders, save_manual_orders,
    load_wb_cookie, load_wb_credentials, save_wb_cookie,
    play_success_sound, play_error_sound,
    detect_ozon_warehouse, detect_ozon_warehouse_detail,
)
from write_off_api import (
    wb_fetch_overview, wb_fetch_supply_detail, wb_download_supply,
    wb_format_filename, fetch_wb_cookie_via_browser,
)
from write_off_ui_dialogs_a import (
    OrderCountDialog, AddPositionDialog, WBDateDialog,
)
from write_off_ui_dialogs_b import WBCookieDialog


class FilesMixin:
    """Работа с файлами, WB-поставки, редактирование позиций."""

    def on_browse_files(self):
        if not self._require_profile(): return
        incoming = self.root_dir / "incoming"; incoming.mkdir(exist_ok=True)
        paths = filedialog.askopenfilenames(title="Выберите файлы (.xlsx / .txt)",
            filetypes=[("Excel и TXT", "*.xlsx *.txt"), ("Excel файлы", "*.xlsx"),
                       ("Текстовые файлы", "*.txt"), ("Все файлы", "*.*")],
            initialdir=str(Path.home() / "Downloads"))
        if not paths: return
        copied, skipped = [], []
        for p in paths:
            p = Path(p)
            if p.suffix.lower() not in (".xlsx", ".txt"):
                skipped.append(p.name); continue
            target = incoming / p.name
            try:
                if target.exists():
                    stamp = datetime.now().strftime("%H%M%S")
                    target = incoming / f"{p.stem}_{stamp}{p.suffix}"
                shutil.copy2(str(p), str(target)); copied.append(target.name)
            except Exception as e: skipped.append(f"{p.name} ({e})")
        self._load_files()
        if copied: self.toast(f"Загружено: {len(copied)}", "success")
        if skipped: self.toast(f"Пропущено: {len(skipped)}", "warn")

    def _get_file_warehouse(self, path, ftype=None):
        """Определяет, к какому складу привязан файл.
        OZON_FBS — автоопределение по содержимому (только OZON_MAPPING).
        ZY — Аполлон 7. WB FBS — по processed_wb.json."""
        if ftype is None: ftype = detect_file_type(path)
        if ftype == "ZY": return 5
        if ftype == "OZON_TXT": return self.current_wid
        if ftype == "OZON_FBS":
            try:
                wid, matched, total = detect_ozon_warehouse(path)
                return wid
            except Exception:
                return None
        processed = load_wb_processed(self.root_dir)
        for info in processed.values():
            if info.get("file") == path.name:
                wid = info.get("our_wid")
                if wid in WAREHOUSES: return wid
        return None

    def _load_files(self, preserve_selection=False):
        prev = str(self.selected_file) if self.selected_file else None
        for w in self.files_container.winfo_children(): w.destroy()
        self.file_rows = []
        incoming = self.root_dir / "incoming"; incoming.mkdir(exist_ok=True)
        files = list(incoming.glob("*.xlsx")) + list(incoming.glob("*.txt"))
        WH_SORT = {7: 0, 8: 1, 9: 2, 5: 3}
        def sort_key(p):
            ftype = detect_file_type(p)
            wid = self._get_file_warehouse(p, ftype)
            return (WH_SORT.get(wid, 99), p.name.lower())
        files = sorted(files, key=sort_key)
        self.lbl_files_count.configure(text=f"— {len(files)}")
        C = get_colors()
        if not files:
            empty = ctk.CTkFrame(self.files_container, fg_color="transparent")
            empty.pack(fill="x", padx=10, pady=18)
            ctk.CTkLabel(empty, text="Нет файлов. Нажмите «📥 Забрать WB» или «Обзор...».",
                font=("Segoe UI", 11), text_color=C["text_dim"]).pack()
            self.selected_file = None
            self.lbl_wb.configure(text="Выбранный файл: —", text_color=C["text_dim"])
            self.locked_wid = None; self._update_header()
            self._reset_state(); self._render_positions(); return
        for path in files: self._add_file_row(path)
        target = None
        if preserve_selection and prev:
            for r in self.file_rows:
                if str(r["path"]) == prev: target = r["path"]; break
        if target is None and self.file_rows: target = self.file_rows[0]["path"]
        if target: self._select_file(target)

    def _add_file_row(self, path):
        C = get_colors()
        cyber = get_current_theme() == "cyber"
        idx = 0 if get_current_theme() == "light" else 1
        mono = C["mono"] if cyber else "Segoe UI"
        ftype = detect_file_type(path)
        file_wid = self._get_file_warehouse(path, ftype)
        mark_info = get_marking_info(self.root_dir, path, ftype)
        mark_errors = mark_info["errors"] if mark_info else 0
        orders_n = get_orders_count(self.root_dir, path, ftype)

        ozon_matched = 0
        ozon_total = 0
        if ftype == "OZON_FBS":
            try:
                _, ozon_matched, ozon_total = detect_ozon_warehouse(path)
            except Exception:
                pass

        if file_wid and file_wid in WAREHOUSES:
            wh = WAREHOUSES[file_wid]
            wh_border = wh_accent(file_wid, idx)
            wh_width = 2 if cyber else 3
        else:
            wh = None; wh_border = None; wh_width = 1
        if mark_errors > 0:
            wh_border = "#dc2626" if not cyber else "#ff5577"
            wh_width = max(wh_width, 3)

        row = ctk.CTkFrame(self.files_container, fg_color=C["file_bg"], corner_radius=10,
                           border_width=wh_width,
                           border_color=wh_border if wh_border else C["file_brd"])
        row.pack(fill="x", pady=3, padx=2)

        check_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(row, text="", width=22, variable=check_var,
                        command=self._update_batch_button,
                        fg_color="#00f0ff" if cyber else "#2563eb",
                        hover_color="#0891b2" if cyber else "#1d4ed8",
                        border_color=wh_border if wh_border else ("#00f0ff" if cyber else "#2563eb"),
                        checkmark_color="#05070d" if cyber else "#ffffff",
                        corner_radius=6).pack(side="left", padx=(10, 0), pady=10)

        if wh:
            ctk.CTkLabel(row, text=f"  {wh['emoji']} {wh['name']}  ",
                font=(mono, 11, "bold"),
                text_color=wh_accent_text(file_wid, idx),
                fg_color=wh_accent(file_wid, idx),
                corner_radius=6,
            ).pack(side="left", padx=(6, 4), pady=10)
        elif ftype == "OZON_FBS" and ozon_total > 0:
            ctk.CTkLabel(row, text=f"  ⚠ склад? ({ozon_matched}/{ozon_total})  ",
                font=(mono, 10, "bold"), text_color="#ffffff",
                fg_color="#d97706" if not cyber else "#ffcc00",
                corner_radius=6,
            ).pack(side="left", padx=(6, 4), pady=10)

        if mark_errors > 0:
            ctk.CTkLabel(row, text=f" ⚠ МАРКИРОВКА: {mark_errors} ",
                font=(mono, 11, "bold"), text_color="#ffffff",
                fg_color="#dc2626" if not cyber else "#ff5577",
                corner_radius=6,
            ).pack(side="left", padx=(2, 4), pady=10)

        if ftype == "OZON_TXT": icon = "[OZON]"
        elif ftype == "OZON_FBS": icon = "[OZON]"
        elif ftype == "ZY": icon = "[ЗЯ]"
        else: icon = "[FBS]"
        name_lbl = ctk.CTkLabel(row, text=f"{icon}  {path.name}",
            font=(mono, 12), anchor="w", text_color=C["text_main"])
        name_lbl.pack(side="left", padx=(6, 0), pady=10)

        try:
            if ftype == "OZON_TXT": items = load_ozon_txt_file(path)
            elif ftype == "ZY": items = load_zy_file(path)
            else: items = load_supply_file(path)
            info_text = f"{len(items)} поз."; info_color = C["text_dim"]
        except Exception:
            info_text = "ошибка"; info_color = C["text_err"]
        info_lbl = ctk.CTkLabel(row, text=info_text, font=(mono, 11),
                                 text_color=info_color, width=100)
        info_lbl.pack(side="left", padx=(10, 0))

        inv_preview = _invoice_base_from_filename(path.stem)
        inv_text = f"📄 {inv_preview}[{orders_n}]" if orders_n else f"📄 {inv_preview}"
        preview_lbl = ctk.CTkLabel(row, text=inv_text, font=(mono, 11),
                                    text_color=C["text_dim"])
        preview_lbl.pack(side="left", padx=(20, 0))

        orders_text = f"🔢 {orders_n}" if orders_n else "🔢 N?"
        ctk.CTkButton(row, text=orders_text, font=(mono, 10, "bold"),
                      height=26, width=70, corner_radius=6,
                      fg_color="#0d9488" if orders_n else "#94a3b8",
                      hover_color="#0f766e" if orders_n else "#64748b",
                      text_color="#ffffff",
                      command=lambda p=path, t=ftype: self.on_edit_orders(p, t)
                      ).pack(side="right", padx=(0, 6), pady=6)
        ctk.CTkButton(row, text="✕", font=(mono, 11, "bold"),
                      height=32, width=40, corner_radius=8,
                      fg_color="#ef4444" if not cyber else "#ff00e5",
                      hover_color="#dc2626" if not cyber else "#be185d",
                      text_color="#ffffff" if not cyber else "#05070d",
                      command=lambda p=path: self.on_delete_file(p)
                      ).pack(side="right", padx=(0, 6), pady=6)

        def on_enter(e, r=row):
            if self.selected_file != path: r.configure(fg_color=C["file_hover"])
        def on_leave(e, r=row):
            if self.selected_file != path: r.configure(fg_color=C["file_bg"])
        for w in (row, name_lbl, info_lbl, preview_lbl):
            w.bind("<Button-1>", lambda e, p=path: self._select_file(p))
            w.bind("<Enter>", on_enter); w.bind("<Leave>", on_leave)

        self.file_rows.append({
            "path": path, "frame": row, "name_lbl": name_lbl,
            "info_lbl": info_lbl, "entry": None, "type": ftype,
            "wh_border": wh_border, "wh_width": wh_width,
            "check_var": check_var, "file_wid": file_wid,
        })

    def on_edit_orders(self, path, ftype=None):
        if self._orders_dialog_open: return
        self._orders_dialog_open = True
        current = get_orders_count(self.root_dir, path, ftype)
        def on_confirm(n):
            try:
                manual = load_manual_orders(self.root_dir)
                if n is None: manual.pop(path.name, None)
                else: manual[path.name] = int(n)
                save_manual_orders(self.root_dir, manual)
                self.toast(f"Заказов: {n if n else 'сброшено'}",
                           "success" if n else "info")
                self._load_files(preserve_selection=True)
                if self.selected_file and self.selected_file.name == path.name:
                    self._recompute_positions()
            finally:
                self._orders_dialog_open = False
        dlg = OrderCountDialog(self, path.name, on_confirm)
        if current: dlg.entry.insert(0, str(current))

    def _update_batch_button(self):
        n = sum(1 for r in self.file_rows if r["check_var"].get())
        self.btn_batch.configure(text=f"⚡  СПИСАТЬ ВЫБРАННЫЕ ({n})" if n
                                       else "⚡  СПИСАТЬ ВЫБРАННЫЕ")

    def on_toggle_select_all(self):
        val = bool(self.var_select_all.get())
        for r in self.file_rows: r["check_var"].set(val)
        self._update_batch_button()

    def on_delete_file(self, path):
        if not messagebox.askyesno("Удалить файл?",
            f"Удалить файл из списка и с диска?\n\n{path.name}\n\n"
            "Файл будет удалён из папки incoming. Восстановить нельзя."): return
        try: path.unlink()
        except Exception as e:
            play_error_sound(); self.toast(f"Не удалось удалить: {e}", "error"); return
        self.edits.pop(path.name, None)
        if self.selected_file == path:
            self.selected_file = None; self.selected_file_type = None
            self.locked_wid = None; self._update_header(); self._reset_state()
        self.toast(f"Удалён: {path.name}", "success")
        self._load_files(preserve_selection=False)
        self._update_live_stocks_label(); self._recompute_positions()

    def on_clear_files(self):
        if not self._require_profile(): return
        incoming = self.root_dir / "incoming"
        files = list(incoming.glob("*.xlsx")) + list(incoming.glob("*.txt"))
        if not files:
            self.toast("Список пуст", "info"); return
        if not messagebox.askyesno("Очистить список?",
            f"Удалить все {len(files)} файлов из incoming?\n\n"
            "Файлы будут удалены с диска. Восстановить нельзя.\n"
            "Папка processed (уже списанные) не затрагивается."):
            return
        deleted, errors = 0, []
        for f in files:
            try:
                f.unlink(); deleted += 1
                self.edits.pop(f.name, None)
            except Exception as e: errors.append(f"{f.name}: {e}")
        self.selected_file = None; self.selected_file_type = None
        self.locked_wid = None; self._update_header(); self._reset_state()
        self._load_files(preserve_selection=False)
        self._update_live_stocks_label(); self._recompute_positions()
        if deleted: play_success_sound(); self.toast(f"Удалено: {deleted}", "success")
        if errors:  play_error_sound();  self.toast(f"Ошибок: {len(errors)}", "error")

    def _select_file(self, path):
        self.selected_file = path; self.selected_file_type = None
        C = get_colors()
        for r in self.file_rows:
            wh_border = r.get("wh_border"); wh_width  = r.get("wh_width", 1)
            if r["path"] == path:
                self.selected_file_type = r["type"]
                r["frame"].configure(fg_color=C["file_sel_bg"],
                    border_color=wh_border if wh_border else C["file_sel_brd"],
                    border_width=(wh_width + 1) if wh_border else 2)
            else:
                r["frame"].configure(fg_color=C["file_bg"],
                    border_color=wh_border if wh_border else C["file_brd"],
                    border_width=wh_width)
        self.lbl_wb.configure(text=f"{path.name}", text_color=C["text_ok"])
        file_wid = self._get_file_warehouse(path, self.selected_file_type)

        if file_wid is not None and file_wid in WAREHOUSES:
            self._apply_warehouse_lock(file_wid)
            # Диагностика для Ozon — тост со счётом по всем складам
            if self.selected_file_type == "OZON_FBS":
                try:
                    detail = detect_ozon_warehouse_detail(path)
                    parts = []
                    for w in (9, 7, 8, 5):
                        parts.append(f"{WAREHOUSES[w]['name'][:6]}:{detail.get(w,0)}")
                    _, matched, total = detect_ozon_warehouse(path)
                    self.toast(
                        f"Склад: {WAREHOUSES[file_wid]['name']} ({matched}/{total}) | "
                        f"{' '.join(parts)}",
                        "info")
                except Exception:
                    pass
        else:
            self.locked_wid = None; self._update_header()
            if self.selected_file_type == "OZON_FBS":
                try:
                    detail = detect_ozon_warehouse_detail(path)
                    parts = []
                    for w in (9, 7, 8, 5):
                        parts.append(f"{WAREHOUSES[w]['name'][:6]}:{detail.get(w,0)}")
                    _, matched, total = detect_ozon_warehouse(path)
                    self.toast(
                        f"⚠ Склад не определён ({matched}/{total}) | "
                        f"{' '.join(parts)}",
                        "warn")
                except Exception:
                    pass
        self._update_mark_label(path)
        self._recompute_positions()

    def _update_mark_label(self, path):
        C = get_colors(); cyber = get_current_theme() == "cyber"
        info = get_marking_info(self.root_dir, path, self.selected_file_type)
        if not info or info["errors"] == 0:
            self.lbl_mark.configure(
                text="◈ Маркировка: OK" if cyber else "Маркировка: готова",
                text_color=C["text_ok"]); return
        err = info["errors"]
        ready = info.get("ready"); req = info.get("required")
        suffix = f" ({ready}/{req})" if (ready is not None and req is not None) else ""
        self.lbl_mark.configure(
            text=(f"◈ ⚠ МАРКИРОВКА: ошибок {err}{suffix}" if cyber
                  else f"⚠ Маркировка: ошибок {err}{suffix}"),
            text_color=C["text_err"])

    def _apply_warehouse_lock(self, wid):
        self.locked_wid = wid
        if wid is not None and self.current_wid != wid:
            self.current_wid = wid
            self._update_live_stocks_label()
            self._recompute_positions()
        self._update_header()

    def _recompute_positions(self):
        if not self.selected_file:
            self._reset_state(); self._render_positions(); return
        catalog = None
        if self.current_platform in ("OZON", "ZY") or \
           self.selected_file_type in ("OZON_TXT", "OZON_FBS", "ZY"):
            catalog = self._get_catalog(self.current_wid)
        stocks = self._get_effective_stocks(self.current_wid)
        contents, skipped, total = compute_positions_for_file(
            self.selected_file, self.selected_file_type, self.current_wid, stocks,
            platform=self.current_platform, catalog=catalog)
        if contents is None:
            self._set_status(skipped, "text_err")
            self._reset_state(); self._render_positions(); return
        problem_articles = set()
        mark_info = get_marking_info(self.root_dir, self.selected_file, self.selected_file_type)
        if mark_info:
            for po in (mark_info.get("problem_orders") or []):
                a = (po.get("article") or "").strip().lower()
                if a: problem_articles.add(a)
        for c in contents:
            art = (c["_src"].get("article") or "").strip().lower()
            c["_marking_error"] = bool(art and art in problem_articles)
        name = self.selected_file.name
        if name in self.edits:
            self.contents = list(self.edits[name])
            for c in self.contents:
                art = (c["_src"].get("article") or "").strip().lower()
                c["_marking_error"] = bool(art and art in problem_articles)
        else:
            self.contents = contents
        self.skipped = skipped
        self.total_units = sum(abs(c["amount"]) for c in self.contents)
        self._render_positions()

    def _save_current_edits(self):
        if self.selected_file:
            self.edits[self.selected_file.name] = list(self.contents)

    def _on_qty_change(self, item_id, new_qty_str):
        try:
            q = int(str(new_qty_str).strip())
            if q <= 0: raise ValueError
        except (ValueError, TypeError):
            play_error_sound(); self._render_positions(); return
        changed = False
        for c in self.contents:
            if c["id"] == item_id:
                if abs(c["amount"]) != q:
                    c["amount"] = -q; changed = True
                    if c.get("_have") is not None:
                        c["_have_after"] = c["_have"] - q
                break
        if not changed: return
        self._save_current_edits()
        self.total_units = sum(abs(c["amount"]) for c in self.contents)
        self._render_positions()

    def _on_remove_item(self, item_id):
        before = len(self.contents)
        self.contents = [c for c in self.contents if c["id"] != item_id]
        if len(self.contents) == before: return
        self._save_current_edits()
        self.total_units = sum(abs(c["amount"]) for c in self.contents)
        self._render_positions()

    def on_add_item(self):
        if not self.selected_file:
            play_error_sound(); self.toast("Сначала выберите файл", "warn"); return
        AddPositionDialog(self, self._add_item_confirm)

    def _add_item_confirm(self, item_id, qty, name):
        stocks = self._get_effective_stocks(self.current_wid) or {}
        have = stocks.get(item_id)
        have_after = (have - qty) if have is not None else None
        for c in self.contents:
            if c["id"] == item_id:
                c["amount"] = -qty
                if name: c["_src"]["name"] = name
                c["_have"] = have; c["_have_after"] = have_after
                self._save_current_edits()
                self.total_units = sum(abs(x["amount"]) for x in self.contents)
                self._render_positions()
                self.toast(f"Обновлено: ID {item_id} → {qty}", "info"); return
        self.contents.append({
            "id": item_id, "amount": -qty,
            "_src": {"name": name or f"ID {item_id} (добавлено вручную)",
                     "qty": qty, "article": "", "shk": ""},
            "_manual": True, "_have": have, "_have_after": have_after,
        })
        self._save_current_edits()
        self.total_units = sum(abs(x["amount"]) for x in self.contents)
        self._render_positions()
        self.toast(f"Добавлено: ID {item_id} × {qty}", "success")

    def on_reset_edits(self):
        if not self.selected_file: return
        name = self.selected_file.name
        if name not in self.edits:
            self.toast("Нет изменений для сброса", "info"); return
        if not messagebox.askyesno("Сбросить изменения?",
            f"Вернуть список позиций к исходному виду из файла?\n\n{name}"): return
        self.edits.pop(name, None)
        self._recompute_positions()
        self.toast("Изменения сброшены", "success")

    # ============ ЗАБРАТЬ WB ============

    def on_fetch_wb(self, store_filter=None):
        if not self._require_profile(): return
        if self.current_platform == "OZON":
            play_error_sound()
            self.toast("Забрать WB нельзя при платформе Ozon. Переключитесь на WB.", "warn")
            return
        cookie = load_wb_cookie(self.root_dir)
        if cookie:
            if self._wb_fetch_thread and self._wb_fetch_thread.is_alive():
                self.toast("Уже загружается...", "warn"); return
            WBDateDialog(self, lambda d: self._start_fetch_wb(d, store_filter)); return
        login, password = load_wb_credentials(self.root_dir)
        if login and password:
            self._auto_wb_login_and_fetch(login, password, store_filter)
        else:
            WBCookieDialog(self, self)

    def _auto_wb_login_and_fetch(self, login, password, store_filter=None):
        if self._wb_login_thread and self._wb_login_thread.is_alive():
            self.toast("Браузер уже открывается...", "warn"); return
        self._set_status("Открываю браузер... автовход в WB-прокси...", "text_dim")
        self._wb_login_thread = threading.Thread(
            target=self._auto_wb_login_thread, args=(login, password, store_filter),
            daemon=True)
        self._wb_login_thread.start()

    def _auto_wb_login_thread(self, login, password, store_filter=None):
        value, msg = fetch_wb_cookie_via_browser(
            on_status=lambda s: self.after(0, lambda: self._set_status(s, "text_dim")),
            credentials=(login, password))
        if value:
            save_wb_cookie(self.root_dir, value)
            self.after(0, lambda: play_success_sound())
            self.after(0, lambda: self.toast("Cookie WB получен", "success"))
            self.after(0, lambda: self._update_wb_cookie_label())
            self.after(0, lambda: self.on_fetch_wb(store_filter))
        else:
            self.after(0, lambda: play_error_sound())
            self.after(0, lambda: self._set_status(f"WB: {msg}", "text_err"))
            self.after(0, lambda: self.toast(f"WB: {msg}", "error"))
            self.after(0, lambda: WBCookieDialog(self, self))

    def _start_fetch_wb(self, date_filter, store_filter=None):
        if self.current_platform == "OZON":
            play_error_sound()
            self.toast("WB-забор недоступен на платформе Ozon", "warn")
            return
        cookie = load_wb_cookie(self.root_dir)
        if not cookie: return
        self._wb_fetch_thread = threading.Thread(
            target=self._fetch_wb_thread, args=(cookie, date_filter, store_filter),
            daemon=True)
        self._wb_fetch_thread.start()

    def _fetch_wb_thread(self, cookie, date_filter, store_filter=None):
        filter_label = ""
        if store_filter:
            store_info = WB_STORES.get(str(store_filter), {})
            filter_label = f" · {store_info.get('label','')}"

        if date_filter == "all":
            self.after(0, lambda: self._set_status(
                f"Забираю все поставки WB{filter_label}...", "text_dim"))
        else:
            self.after(0, lambda: self._set_status(
                f"Забираю поставки WB{filter_label} за {date_filter}...", "text_dim"))
        try: data = wb_fetch_overview(cookie)
        except Exception as e:
            self.after(0, lambda: play_error_sound())
            self.after(0, lambda: self._set_status(f"Ошибка запроса: {e}", "text_err"))
            self.after(0, lambda: self.toast(f"Ошибка: {e}", "error")); return
        supplies = data.get("supplies", [])
        in_delivery = [s for s in supplies if s.get("lifecycle") == "in_delivery"]
        if date_filter != "all":
            in_delivery = [s for s in in_delivery if (s.get("createdAt", "")[:10] == date_filter)]
        if store_filter:
            in_delivery = [s for s in in_delivery
                           if str(s.get("storeOid", "")) == str(store_filter)]
        if not in_delivery:
            self.after(0, lambda: play_error_sound())
            if date_filter == "all":
                msg = "Поставки еще не в доставке, списать невозможно"
            else:
                try: d = datetime.strptime(date_filter, "%Y-%m-%d").strftime("%d.%m.%Y")
                except Exception: d = date_filter
                msg = f"Поставки еще не в доставке, списать невозможно ({d})"
            self.after(0, lambda: self._set_status(msg, "text_warn"))
            self.after(0, lambda: self.toast(msg, "warn")); return
        processed = load_wb_processed(self.root_dir)
        new_supplies = [s for s in in_delivery if s.get("id") not in processed]
        if not new_supplies:
            self.after(0, lambda: self._set_status(
                f"Все {len(in_delivery)} поставок за эту дату уже забирались ранее.", "text_ok"))
            self.after(0, lambda: self.toast("Новых нет", "info")); return
        self.after(0, lambda: self._set_status(
            f"Найдено новых: {len(new_supplies)}. Скачиваю...", "text_dim"))
        incoming = self.root_dir / "incoming"; incoming.mkdir(exist_ok=True)
        ok_count = 0; errors = []; warns = 0
        for s in new_supplies:
            sid = s.get("id", "")
            store_oid = str(s.get("storeOid", ""))
            store_info = WB_STORES.get(store_oid, {})
            our_wid = store_info.get("our_wid")
            if not our_wid:
                errors.append(f"{sid}: неизвестный магазин {store_oid}"); continue
            fname = wb_format_filename(s)
            target = incoming / fname
            try:
                wb_download_supply(cookie, store_oid, sid, target)
                self.after(0, lambda n=fname: self._set_status(
                    f"✓ {n} · читаю детали...", "text_ok"))
                detail = wb_fetch_supply_detail(cookie, store_oid, sid) or {}
                mark_errors = detail.get("marking_errors", 0) or 0
                if mark_errors > 0: warns += 1
                processed[sid] = {
                    "downloaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "store": store_info.get("label", ""),
                    "our_wid": our_wid, "file": fname,
                    "orders_count": detail.get("orders_count"),
                    "assembled_count": detail.get("assembled_count"),
                    "marking_required": detail.get("marking_required"),
                    "marking_ready": detail.get("marking_ready"),
                    "marking_errors": mark_errors,
                    "problem_orders": detail.get("problem_orders") or [],
                }
                ok_count += 1
                self.after(0, lambda n=fname: self._set_status(f"✓ {n}", "text_ok"))
            except Exception as e: errors.append(f"{sid}: {e}")
        save_wb_processed(self.root_dir, processed)
        self.after(0, lambda: play_success_sound() if ok_count else play_error_sound())
        def finalize():
            msg = f"Готово. Загружено: {ok_count}, ошибок: {len(errors)}."
            if warns: msg += f" ⚠ Поставок с ошибками маркировки: {warns}."
            self._set_status(msg, "text_ok" if ok_count else "text_err")
            if ok_count: self.toast(f"Забрано поставок: {ok_count}", "success")
            if warns: self.toast(f"⚠ С проблемами маркировки: {warns}", "warn")
            if errors: self.toast(f"Ошибок: {len(errors)} (см. лог)", "warn")
            self._load_files(preserve_selection=True)
        self.after(0, finalize)