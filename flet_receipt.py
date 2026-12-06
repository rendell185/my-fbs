# -*- coding: utf-8 -*-
"""ReceiptMixin: вкладка Приёмка."""
import threading
from pathlib import Path
import flet as ft

from write_off_data import WAREHOUSES
from write_off_receipt import (
    parse_receipt, resolve_doc, ReceiptDoc,
    load_catalog_cache, save_catalog_cache, load_catalog_from_csvs,
    load_name_mapping, set_name_id, name_mapping_count,
    get_name_mapping_file, get_catalog,
    load_counter, set_counter, peek_next_number,
)
from write_off_receipt_api import (
    send_document, load_today_receipts, refresh_all_catalogs,
    preview_numbers,
)
from write_off_receipt_export import export_receipt_to_xls
from write_off_receipt_history import (
    sync_counter as _history_sync_counter,
    scan_all as receipt_scan_all,
)
from flet_theme import (
    TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, EMERALD, TEAL, SKY, AMBER, ROSE,
    VIOLET, ALIGN_C, wo, glass, glass_btn, gradient_btn,
    dark_dialog, dark_text_button, file_open,
)


class ReceiptMixin:

    def _receipt_init_cache(self):
        for fn in (load_catalog_cache, load_catalog_from_csvs,
                   load_name_mapping, load_counter):
            try: fn(self.root_dir)
            except Exception: pass
        try: _history_sync_counter(self.root_dir)
        except Exception: pass

    def build_receipt_body(self):
        self._receipt_init_cache()
        row1 = ft.Row([
            gradient_btn("Загрузить накладные", ft.Icons.UPLOAD_FILE_ROUNDED,
                         self.on_receipt_browse,
                         colors=[SKY, "#0ea5e9"], glow=SKY),
            glass_btn("Подтянуть каталоги", ft.Icons.CLOUD_SYNC_ROUNDED,
                      self.on_receipt_refresh_catalogs),
            gradient_btn("Оформить выбранные", ft.Icons.CHECK_CIRCLE_ROUNDED,
                         self.on_receipt_send_selected,
                         colors=[EMERALD, TEAL], glow=EMERALD),
            glass_btn("История", ft.Icons.HISTORY_ROUNDED,
                      self.on_receipt_history),
            glass_btn("Очистить", ft.Icons.DELETE_SWEEP_ROUNDED,
                      self.on_receipt_clear),
        ], spacing=10, wrap=True, run_spacing=10)

        try: next_n = peek_next_number()
        except Exception: next_n = 0
        try: nm_count = name_mapping_count()
        except Exception: nm_count = 0
        try:
            cat_total = sum(len(get_catalog(w)) for w in (5, 7, 8, 9))
        except Exception:
            cat_total = 0

        threshold_btns = []
        for val, label in [(0.5, "50%"), (0.6, "60%"),
                           (0.7, "70%"), (0.8, "80%"), (0.9, "90%")]:
            active = abs(self._receipt_threshold - val) < 0.01
            def mk(v=val):
                self._receipt_threshold = v
                for d in self._receipt_docs:
                    try: resolve_doc(d, threshold=v)
                    except Exception: pass
                self.rebuild()
            c = ft.Container(
                content=ft.Text(label, size=12,
                                color=TEXT if active else TEXT_DIM,
                                weight=ft.FontWeight.W_600),
                padding=ft.Padding.symmetric(horizontal=12, vertical=7),
                bgcolor=wo(0.12, "white") if active else "transparent",
                border_radius=ft.BorderRadius.all(8),
                ink=True, on_click=lambda e, f=mk: f())
            threshold_btns.append(c)

        row2 = ft.Row([
            ft.Text("Порог:", size=12, color=TEXT_DIM),
            ft.Container(content=ft.Row(threshold_btns, spacing=2),
                padding=ft.Padding.all(3),
                bgcolor=wo(0.03, "white"),
                border=ft.Border.all(1, wo(0.06, "white")),
                border_radius=ft.BorderRadius.all(11)),
            ft.Container(width=14),
            ft.Text(f"Следующий №: {next_n}", size=12, color=AMBER,
                    weight=ft.FontWeight.W_600),
            glass_btn("Счётчик", ft.Icons.TAG_ROUNDED,
                      self.on_receipt_set_counter),
            ft.Container(width=8),
            ft.Text(f"каталог: {cat_total} · ручных: {nm_count}",
                    size=11, color=TEXT_DIM),
            glass_btn("name_mapping", ft.Icons.FOLDER_OPEN_ROUNDED,
                      lambda: file_open(get_name_mapping_file(self.root_dir))),
        ], spacing=8, wrap=True, run_spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        if self._receipt_docs:
            docs_col = ft.Column(
                [self._receipt_doc_card(doc) for doc in self._receipt_docs],
                spacing=6)
        else:
            docs_col = ft.Container(
                height=160, alignment=ALIGN_C,
                content=ft.Column([
                    ft.Icon(ft.Icons.INBOX_OUTLINED, size=44,
                            color=TEXT_FAINT),
                    ft.Text("Нет загруженных накладных", size=13,
                            color=TEXT_FAINT),
                ], spacing=10, tight=True,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER))

        try: today_rows = load_today_receipts(self.root_dir)
        except Exception: today_rows = []

        if today_rows:
            done_col = ft.Column([self._receipt_done_row(r)
                                  for r in today_rows[:30]], spacing=4)
        else:
            done_col = ft.Container(
                height=100, alignment=ALIGN_C,
                content=ft.Text("За сегодня приёмок нет", size=12,
                                color=TEXT_FAINT))

        body = ft.Row([
            ft.Container(content=glass(ft.Column([
                ft.Text("ЗАГРУЖЕНО", size=14,
                        weight=ft.FontWeight.W_600, color=TEXT),
                ft.Container(height=6), docs_col,
            ], spacing=4, tight=True, scroll=ft.ScrollMode.AUTO),
                radius=22, padding=18, no_blur=True),
                expand=3, height=520),
            ft.Container(width=14),
            ft.Container(content=glass(ft.Column([
                ft.Text("СОЗДАНО СЕГОДНЯ", size=14,
                        weight=ft.FontWeight.W_600, color=TEXT),
                ft.Container(height=6), done_col,
            ], spacing=4, tight=True, scroll=ft.ScrollMode.AUTO),
                radius=22, padding=18, no_blur=True),
                expand=2, height=520),
        ], spacing=0)

        return [
            glass(ft.Column([row1, ft.Container(height=10), row2],
                            spacing=6, tight=True)),
            body,
        ]

    def _receipt_doc_card(self, doc: ReceiptDoc):
        wh = WAREHOUSES.get(doc.wid) if doc.wid else None
        ready = doc.is_ready
        active = [it for it in doc.items if it.enabled]
        matched = sum(1 for it in active if it.has_match)
        header = ft.Row([
            ft.Icon(ft.Icons.DESCRIPTION_ROUNDED, size=18, color=TEXT_DIM),
            ft.Text(doc.path.name, size=12, color=TEXT,
                    weight=ft.FontWeight.W_600, expand=True),
            ft.Text(f"{wh['emoji']} {wh['name']}" if wh else "⚠ склад?",
                    size=11, color=TEXT if wh else ROSE),
            ft.Text(f"{len(doc.items)} поз.", size=11, color=TEXT_DIM),
            ft.Text(f"№{doc.invoice_no}" if doc.invoice_no else "",
                    size=11, color=TEXT_DIM),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        items_col = ft.Column([self._receipt_item_line(doc, it)
                               for it in doc.items],
                              spacing=3, tight=True)

        err_block = ft.Container()
        if doc.errors:
            err_block = ft.Container(
                content=ft.Column([
                    ft.Text(f"⚠ {e}", size=10, color=ROSE)
                    for e in doc.errors], spacing=2, tight=True),
                padding=ft.Padding.only(top=6))

        footer = ft.Row([
            ft.Text(f"готово {matched}/{len(active)}"
                    if active else "нет позиций", size=11,
                    color=EMERALD if ready else TEXT_DIM),
            ft.Container(expand=True),
            glass_btn("Экспорт", ft.Icons.SAVE_ALT_ROUNDED,
                      lambda d=doc: self.on_receipt_export(d)),
        ], spacing=8)

        return ft.Container(
            content=ft.Column([
                header, ft.Container(height=4),
                items_col, err_block,
                ft.Container(height=4), footer,
            ], spacing=4, tight=True),
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            bgcolor=wo(0.04, "white"),
            border=ft.Border.all(1, wo(0.30, EMERALD) if ready
                                 else wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(10))

    def _receipt_item_line(self, doc, it):
        def toggle(v):
            it.enabled = bool(v); self.rebuild()

        def on_id_change(val):
            raw = (val or "").strip()
            if raw == "":
                it.match_id = None; it.match_src = ""; return
            if not raw.isdigit(): return
            it.match_id = int(raw); it.match_src = "ручн"
            set_name_id(self.root_dir, it.name, int(raw))
            self.rebuild()

        if it.match_ambiguous:
            mark_txt, mark_col = "⚠?", AMBER
        elif it.has_match:
            mark_txt = "✓" if it.match_score >= 0.999 \
                       else f"{int(it.match_score*100)}%"
            mark_col = EMERALD
        else:
            mark_txt, mark_col = f"{int(it.match_score*100)}%", ROSE

        id_entry = ft.TextField(
            value=str(it.match_id) if it.match_id is not None else "",
            width=90, height=34, text_size=12,
            text_align=ft.TextAlign.CENTER,
            bgcolor=wo(0.05, "white"),
            border_color=(AMBER if it.match_ambiguous else
                          EMERALD if it.has_match else ROSE),
            color=TEXT,
            content_padding=ft.Padding.symmetric(horizontal=6, vertical=4))
        id_entry.on_blur = lambda e: on_id_change(id_entry.value)
        id_entry.on_submit = lambda e: on_id_change(id_entry.value)

        def open_picker(_e=None):
            self._receipt_catalog_picker(doc.wid, it, id_entry)

        qty_entry = ft.TextField(
            value=str(it.eff_qty), width=70, height=34,
            text_size=12, text_align=ft.TextAlign.CENTER,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.15, "white"), color=TEXT,
            content_padding=ft.Padding.symmetric(horizontal=6, vertical=4))

        def _commit_qty(_e=None):
            try:
                n = int((qty_entry.value or "").strip())
                it.accepted = None if n == it.qty else n
                self.rebuild()
            except Exception:
                pass
        qty_entry.on_blur = _commit_qty
        qty_entry.on_submit = _commit_qty

        return ft.Container(
            content=ft.Row([
                ft.Checkbox(value=it.enabled,
                            fill_color=INDIGO, check_color="#0B0F19",
                            on_change=lambda e: toggle(e.control.value)),
                ft.Text(mark_txt, size=11, color=mark_col, width=42,
                        weight=ft.FontWeight.W_600),
                id_entry,
                ft.Container(
                    content=ft.Icon(ft.Icons.SEARCH_ROUNDED,
                                    size=14, color=TEXT),
                    width=34, height=34, alignment=ALIGN_C,
                    bgcolor=wo(0.10, VIOLET),
                    border_radius=ft.BorderRadius.all(8),
                    on_click=open_picker, ink=True),
                ft.Text(it.name[:80], size=11, color=TEXT, expand=True),
                qty_entry,
                ft.Text(f"из {it.qty}", size=10, color=TEXT_FAINT),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=6, vertical=3),
            bgcolor=(wo(0.03, "white") if it.enabled else wo(0.01, "white")),
            border_radius=ft.BorderRadius.all(8))

    def _receipt_catalog_picker(self, wid, it, id_entry):
        try: catalog = get_catalog(wid) or []
        except Exception: catalog = []
        if not catalog:
            self.set_status("Каталог пуст — нажми «Подтянуть каталоги»",
                            AMBER); return
        query = (it.name or "")[:30].lower()
        words = set(query.split())
        cands = []
        for c in catalog:
            n = (c.get("name") or "").lower()
            score = sum(1 for w in words if len(w) > 2 and w in n)
            if score > 0:
                cands.append((score, c))
        cands.sort(key=lambda x: -x[0])
        rows = []
        for score, c in cands[:80]:
            def pick(_e, cc=c):
                id_entry.value = str(cc["id"])
                try: id_entry.update()
                except Exception: pass
                it.match_id = int(cc["id"]); it.match_src = "ручн"
                set_name_id(self.root_dir, it.name, int(cc["id"]))
                self._pop_dialog(); self.rebuild()
            rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(f"ID {c['id']}", size=11, color=TEXT,
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                        bgcolor=wo(0.18, INDIGO),
                        border_radius=ft.BorderRadius.all(5), width=80),
                    ft.Text(c.get("name", "")[:90], size=11, color=TEXT,
                            expand=True),
                    ft.Text(f"ост. {c.get('amount', 0)}", size=10,
                            color=TEXT_DIM),
                ], spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                bgcolor=wo(0.04, "white"),
                border_radius=ft.BorderRadius.all(6),
                on_click=pick, ink=True))
        if not rows:
            rows = [ft.Text("Совпадений не найдено", size=11, color=TEXT_DIM)]
        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Выбор ID из каталога", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(width=680, height=520,
                content=ft.Column(rows, spacing=4,
                                  scroll=ft.ScrollMode.AUTO)),
            actions=[dark_text_button("Закрыть",
                                      lambda e: self._pop_dialog(),
                                      color=TEXT)])
        self._show_dialog(dlg)

    def _receipt_done_row(self, r):
        wid = r.get("wid")
        wh = WAREHOUSES.get(wid) if wid in WAREHOUSES else None
        return ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED,
                            size=14, color=EMERALD),
                    ft.Text(r.get("invoice") or "?", size=12, color=TEXT,
                            weight=ft.FontWeight.W_600, expand=True),
                ], spacing=6, tight=True),
                ft.Text(f"{wh['emoji']} {wh['name']} · "
                        f"{r.get('total_items',0)} поз / "
                        f"{r.get('total_units',0)} шт · "
                        f"{(r.get('created_at') or '')[11:16]}"
                        if wh else "?", size=10, color=TEXT_DIM),
            ], spacing=2, tight=True),
            padding=ft.Padding.symmetric(horizontal=10, vertical=7),
            bgcolor=wo(0.03, "white"),
            border=ft.Border.all(1, wo(0.06, "white")),
            border_radius=ft.BorderRadius.all(8))

    def on_receipt_browse(self):
        def handler(files):
            if not files: return
            added = 0
            for f in files:
                p = Path(f.path)
                if p.suffix.lower() not in (".pdf", ".xls", ".xlsx"):
                    continue
                try:
                    doc = parse_receipt(p)
                    resolve_doc(doc, threshold=self._receipt_threshold)
                    self._receipt_docs.append(doc); added += 1
                except Exception as e:
                    print(f"[receipt] {p.name}: {e}")
            self.rebuild()
            self.set_status(f"Загружено: {added}", EMERALD)
        self._pick_files_async(["pdf", "xls", "xlsx"], handler)

    def on_receipt_refresh_catalogs(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE); return
        self.set_status("Тяну каталоги...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                res = refresh_all_catalogs(self.session, wids=(9, 7, 8, 5))
                save_catalog_cache(self.root_dir)
            except Exception as e:
                self.page.run_task(self._async_status,
                                   f"Каталог: {e}", ROSE)
                self.page.run_task(self._set_progress, False); return
            for d in self._receipt_docs:
                try: resolve_doc(d, threshold=self._receipt_threshold)
                except Exception: pass
            total = sum(res.values())
            self.page.run_task(self._async_status,
                               f"Каталоги: {total}", EMERALD)
            self.page.run_task(self._after_receipt_refresh)
        threading.Thread(target=worker, daemon=True).start()

    async def _after_receipt_refresh(self):
        self.rebuild()
        await self._set_progress(False)

    def on_receipt_set_counter(self):
        try: cur = peek_next_number()
        except Exception: cur = 1
        field = ft.TextField(label="Следующий номер", value=str(cur),
            text_size=14, bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)

        def save():
            raw = (field.value or "").strip()
            if not raw.isdigit():
                self.set_status("Нужно число", ROSE); return False
            set_counter(self.root_dir, int(raw) - 1)
            self.set_status(f"Следующий № {raw}", EMERALD)
            self.rebuild(); return True

        self._dialog("Счётчик приёмок",
                     ft.Column([field], spacing=10, tight=True), save)

    def on_receipt_clear(self):
        if not self._receipt_docs:
            self.set_status("Список пуст", AMBER); return
        self._receipt_docs = []
        self.rebuild()
        self.set_status("Очищено", EMERALD)

    def on_receipt_history(self):
        try: rows = receipt_scan_all(self.root_dir)
        except Exception as e:
            self.set_status(f"История: {e}", ROSE); return
        if not rows:
            self.set_status("История пуста", TEXT_DIM); return
        ui_rows = []
        for r in rows[:120]:
            wid = r.get("wid")
            wh = WAREHOUSES.get(wid) if wid in WAREHOUSES else None
            ui_rows.append(ft.Container(
                content=ft.Row([
                    ft.Text(r.get("invoice") or "?", size=12, color=TEXT,
                            weight=ft.FontWeight.W_600, expand=True),
                    ft.Text(f"{wh['emoji']} {wh['name']}" if wh else "?",
                            size=11, color=TEXT_DIM),
                    ft.Text(f"{r.get('total_items',0)}/"
                            f"{r.get('total_units',0)}", size=11,
                            color=TEXT_DIM),
                    ft.Text((r.get("created_at") or "")[:16], size=11,
                            color=TEXT_FAINT),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=7),
                bgcolor=wo(0.03, "white"),
                border_radius=ft.BorderRadius.all(8)))
        dlg = dark_dialog(
            modal=True,
            title=ft.Text(f"📜  История приёмок ({len(rows)})", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(width=820, height=560,
                content=ft.Column(ui_rows, spacing=4,
                                  scroll=ft.ScrollMode.AUTO)),
            actions=[dark_text_button("Закрыть",
                                      lambda e: self._pop_dialog(),
                                      color=TEXT)])
        self._show_dialog(dlg)

    def on_receipt_export(self, doc):
        try:
            out = export_receipt_to_xls(doc, self.root_dir / "incoming")
            self.set_status(f"Экспорт: {out.name}", EMERALD)
            try: file_open(out)
            except Exception: pass
        except Exception as e:
            self.set_status(f"Экспорт: {e}", ROSE)

    def on_receipt_send_selected(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE); return
        selected = [d for d in self._receipt_docs if d.is_ready and d.items]
        if not selected:
            self.set_status("Нет готовых документов", AMBER); return
        try:
            preview = preview_numbers(self.root_dir, len(selected))
        except Exception:
            preview = [(peek_next_number() + i, None)
                       for i in range(len(selected))]
        lines = ["Будет оформлено:"]
        for (doc, (num, dup)) in zip(selected, preview):
            wh = WAREHOUSES.get(doc.wid)
            units = sum(it.eff_qty for it in doc.items if it.enabled)
            mark = f"  ⚠ занят: {Path(dup).name}" if dup else ""
            lines.append(f"  · {wh['emoji'] if wh else '?'} "
                         f"№{num} · {units} шт{mark}")

        def go(_e=None):
            self._pop_dialog(); self._receipt_send_run(selected, preview)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Оформить приёмку?", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Text("\n".join(lines), color=TEXT),
            actions=[
                dark_text_button("Отмена", lambda e: self._pop_dialog(),
                                 color=TEXT_DIM),
                dark_text_button("Оформить", go, color=EMERALD)])
        self._show_dialog(dlg)

    def _receipt_send_run(self, docs, preview):
        session = self.session
        self.set_status("Отправляю...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            ok = 0; errs = []; done = set()
            for (doc, (num, _dup)) in zip(docs, preview):
                try:
                    active = [it for it in doc.items if it.enabled]
                    okc, msg, resp, log = send_document(
                        session, self.root_dir, doc, active,
                        force_number=num)
                    if okc:
                        ok += 1; done.add(id(doc))
                    else:
                        errs.append(msg[:80])
                except Exception as e:
                    errs.append(f"{doc.path.name}: {e}")
            self._receipt_docs = [d for d in self._receipt_docs
                                  if id(d) not in done]
            if ok and getattr(self, "_mqtt", None):
                try:
                    self._mqtt.publish("receipt", {
                        "invoice": f"{ok} шт",
                        "items": ok,
                    })
                except Exception:
                    pass                                  
            msg = f"Отправлено: {ok}/{len(docs)}"
            if errs: msg += f" · ошибок {len(errs)} · {errs[0]}"
            self.page.run_task(self._async_status, msg,
                               EMERALD if ok else ROSE)
            self.page.run_task(self._after_receipt_send)
        threading.Thread(target=worker, daemon=True).start()

    async def _after_receipt_send(self):
        self.rebuild()
        await self._set_progress(False)