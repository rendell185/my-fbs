# -*- coding: utf-8 -*-
"""RevisionMixin: вкладка Ревизия."""
import threading
from datetime import date, datetime, timedelta
import flet as ft

from write_off_data import WAREHOUSES, WAREHOUSE_ORDER
from write_off_revision import (
    parse_revision_file, save_revision_xlsx, save_summary_xlsx,
    build_revision_invoice, revision_dir, summary_dir,
)
from write_off_revision_api import send_revision
from flet_theme import (
    TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, INDIGO_DK, EMERALD, TEAL,
    ROSE, AMBER, ALIGN_C, wo, glass, glass_btn, gradient_btn,
    dark_dialog, dark_text_button, file_open,
)


class RevisionMixin:

    def build_revision_body(self):
        doc = self._revision_doc
        tabs = []
        for wid in WAREHOUSE_ORDER:
            wh = WAREHOUSES[wid]
            active = (wid == self.current_wid)
            def mk(w=wid):
                self.on_switch_warehouse(w)
            c = ft.Container(
                content=ft.Text(f"{wh['emoji']} {wh['name']}", size=12,
                                color=TEXT if active else TEXT_DIM,
                                weight=ft.FontWeight.W_500),
                padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                bgcolor=wo(0.12, "white") if active else "transparent",
                border_radius=ft.BorderRadius.all(8),
                ink=True, on_click=lambda e, f=mk: f())
            tabs.append(c)
        tabs_row = ft.Container(
            content=ft.Row(tabs, spacing=3),
            padding=ft.Padding.all(3),
            bgcolor=wo(0.03, "white"),
            border=ft.Border.all(1, wo(0.06, "white")),
            border_radius=ft.BorderRadius.all(11))

        row1 = ft.Row([
            ft.Text("Склад:", size=12, color=TEXT_DIM), tabs_row,
            ft.Container(width=14),
            gradient_btn("Скачать остатки",
                         ft.Icons.CLOUD_DOWNLOAD_ROUNDED,
                         self.on_revision_download,
                         colors=[INDIGO, INDIGO_DK], glow=INDIGO),
            glass_btn("Сводная", ft.Icons.ASSESSMENT_ROUNDED,
                      self.on_revision_summary),
            glass_btn("Загрузить файл", ft.Icons.UPLOAD_FILE_ROUNDED,
                      self.on_revision_browse),
            glass_btn("Ревизии", ft.Icons.FOLDER_OPEN_ROUNDED,
                      lambda: file_open(revision_dir(self.root_dir))),
            glass_btn("Сводные", ft.Icons.FOLDER_OPEN_ROUNDED,
                      lambda: file_open(summary_dir(self.root_dir))),
        ], spacing=10, wrap=True, run_spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        if doc is None:
            return [
                glass(ft.Column([row1], spacing=6, tight=True)),
                glass(ft.Container(height=280, alignment=ALIGN_C,
                    content=ft.Column([
                        ft.Icon(ft.Icons.RULE_ROUNDED, size=52,
                                color=TEXT_FAINT),
                        ft.Text("Файл ревизии не загружен", size=13,
                                color=TEXT_FAINT),
                    ], spacing=10, tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER)),
                    no_blur=True),
            ]

        wh = WAREHOUSES.get(doc.wid) if doc.wid else None
        title = ft.Text(
            f"📄 {doc.path.name}  ·  "
            f"{wh['emoji'] + ' ' + wh['name'] if wh else '⚠ склад?'}",
            size=13, color=TEXT, weight=ft.FontWeight.W_600)

        rows = []
        for it in doc.items:
            is_off = it.diff < 0
            rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(f"ID {it.item_id}", size=11,
                                        color=TEXT,
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=10,
                                                     vertical=4),
                        bgcolor=wo(0.18, INDIGO),
                        border_radius=ft.BorderRadius.all(6), width=88),
                    ft.Text(it.name[:90], size=11, color=TEXT, expand=True),
                    ft.Text(f"трек: {it.system}", size=10, color=TEXT_DIM),
                    ft.Text(f"факт: {it.fact}", size=10, color=TEXT_DIM),
                    ft.Container(
                        content=ft.Text(f"{it.diff:+d}", size=12,
                                        color="white",
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8,
                                                     vertical=4),
                        bgcolor=ROSE if is_off else EMERALD,
                        border_radius=ft.BorderRadius.all(6), width=64),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                bgcolor=wo(0.03, "white"),
                border_radius=ft.BorderRadius.all(8)))

        summary = ft.Row([
            ft.Text(f"к списанию: {len(doc.write_off_items)} / "
                    f"{doc.total_write_off} шт", size=11, color=ROSE),
            ft.Text(f"к приёму: {len(doc.receipt_items)} / "
                    f"{doc.total_receipt} шт", size=11, color=EMERALD),
            ft.Container(expand=True),
            gradient_btn("ВЫРОВНЯТЬ", ft.Icons.CHECK_CIRCLE_ROUNDED,
                         self.on_revision_send,
                         colors=[EMERALD, TEAL], glow=EMERALD),
        ], spacing=14, wrap=True, run_spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        if doc.items:
            body = ft.Column(rows, spacing=4,
                             scroll=ft.ScrollMode.AUTO, height=420)
        else:
            body = ft.Container(height=200, alignment=ALIGN_C,
                content=ft.Text("Расхождений нет", size=13, color=EMERALD))

        return [
            glass(ft.Column([row1], spacing=6, tight=True)),
            glass(ft.Column([title, ft.Container(height=6),
                             body, ft.Container(height=6), summary],
                            spacing=6, tight=True), no_blur=True),
        ]

    def on_revision_download(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE); return
        wid = self.current_wid
        self.set_status(f"Тяну каталог {WAREHOUSES[wid]['name']}...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                from write_off_api import nowtrack_fetch_catalog
                cat = nowtrack_fetch_catalog(self.session, wid)
                path = save_revision_xlsx(self.root_dir, cat, wid)
            except Exception as e:
                self.page.run_task(self._async_status, f"Ошибка: {e}", ROSE)
                self.page.run_task(self._set_progress, False); return
            self.page.run_task(self._async_status,
                               f"Сохранено: {path.name} · {len(cat)} SKU",
                               EMERALD)
            try: file_open(path)
            except Exception: pass
            self.page.run_task(self._set_progress, False)
        threading.Thread(target=worker, daemon=True).start()

    def on_revision_summary(self):
        today = date.today()
        delta = (today.weekday() - 4) % 7
        d_from = today - timedelta(days=delta)
        delta2 = (6 - today.weekday()) % 7
        d_to = today + timedelta(days=delta2)
        f_from = ft.TextField(label="С даты",
            value=d_from.strftime("%d.%m.%Y"), text_size=13,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        f_to = ft.TextField(label="По дату",
            value=d_to.strftime("%d.%m.%Y"), text_size=13,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)

        def go():
            try:
                df = datetime.strptime((f_from.value or "").strip(),
                                        "%d.%m.%Y").date()
                dt_ = datetime.strptime((f_to.value or "").strip(),
                                         "%d.%m.%Y").date()
            except Exception:
                self.set_status("Даты ДД.ММ.ГГГГ", ROSE); return False
            self._revision_summary_run(df, dt_); return True

        self._dialog("Период сводной",
            ft.Column([f_from, f_to], spacing=10, tight=True),
            go, ok_text="Собрать")

    def _revision_summary_run(self, df, dt_):
        self.set_status(f"Собираю {df}—{dt_}...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                path, stats = save_summary_xlsx(self.root_dir, df, dt_)
            except Exception as e:
                self.page.run_task(self._async_status,
                                   f"Ошибка: {e}", ROSE)
                self.page.run_task(self._set_progress, False); return
            if path is None:
                msg = stats.get("error", "нет данных")
                self.page.run_task(self._async_status, msg, AMBER)
                self.page.run_task(self._set_progress, False); return
            moved = stats.get("moved", [])
            self.page.run_task(self._async_status,
                               f"Сводная: {path.name} · "
                               f"архив: {len(moved)}", EMERALD)
            try: file_open(path)
            except Exception: pass
            self.page.run_task(self._set_progress, False)
        threading.Thread(target=worker, daemon=True).start()

    def on_revision_browse(self):
        def handler(files):
            if not files: return
            try:
                doc = parse_revision_file(__import__("pathlib").Path(files[0].path))
            except Exception as e:
                self.set_status(f"Ошибка: {e}", ROSE); return
            self._revision_doc = doc
            n = len(doc.items)
            if doc.errors:
                self.set_status(f"Проблемы: {doc.errors[0]}", ROSE)
            elif not doc.items:
                self.set_status("Расхождений нет", EMERALD)
            else:
                self.set_status(f"Загружено: {n} поз.", EMERALD)
            self.rebuild()
        self._pick_files_async(["xlsx", "xlsm", "csv"], handler)

    def on_revision_send(self):
        doc = self._revision_doc
        if doc is None:
            self.set_status("Файл ревизии не загружен", AMBER)
            return
        if not doc.is_ready:
            self.set_status(f"Ошибка в файле: {doc.errors}", ROSE)
            return
        if not doc.has_items:
            self.set_status("Нет позиций для выравнивания", AMBER)
            return
            
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return
            
        wh = WAREHOUSES.get(doc.wid)
        invoice = build_revision_invoice(doc.wid)

        def go(_e=None):
            self._pop_dialog()
            self._revision_send_run(doc, invoice)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Отправить выравнивание?", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Text(
                f"Склад: {wh['name'] if wh else '?'}\n"
                f"Накладная: {invoice}\n"
                f"списание: {len(doc.write_off_items)} / "
                f"{doc.total_write_off} шт\n"
                f"приход:   {len(doc.receipt_items)} / "
                f"{doc.total_receipt} шт", color=TEXT),
            actions=[
                dark_text_button("Отмена", lambda e: self._pop_dialog(),
                                 color=TEXT_DIM),
                dark_text_button("Выровнять", go, color=EMERALD)])
        self._show_dialog(dlg)
        
    def _revision_send_run(self, doc, invoice):
        session = self.session
        self.set_status("Отправляю выравнивание...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                ok, msg, log = send_revision(session, self.root_dir, doc)
            except Exception as e:
                ok, msg, log = False, str(e), None
            if ok and getattr(self, "_mqtt", None):
                try:
                    self._mqtt.publish("revision", {
                        "invoice": invoice,
                    })
                except Exception:
                    pass
            if ok:
                self._revision_doc = None
                self.page.run_task(self._async_status, f"Готово: {msg}",
                                   EMERALD)
                self.page.run_task(self._after_revision_send)
            else:
                self.page.run_task(self._async_status, msg, ROSE)
                self.page.run_task(self._set_progress, False)
        threading.Thread(target=worker, daemon=True).start()

    async def _after_revision_send(self):
        self.rebuild()
        await self._set_progress(False)