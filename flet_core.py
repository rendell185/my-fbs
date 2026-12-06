# -*- coding: utf-8 -*-
"""CoreMixin: init, header, footer, профиль, диалоги, общие обработчики."""
import asyncio
import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
import flet as ft

from write_off_data import (
    WAREHOUSES, WAREHOUSE_ORDER, PLATFORMS, PLATFORM_ORDER,
    PLATFORM_WAREHOUSES,
    APP_MODES, APP_MODE_ORDER, PIN_VERSION, PROFILES, _default_pin,
)
from write_off_utils import (
    app_dir, load_settings, save_settings,
    load_session_from_file, save_session_to_file,
    load_credentials, save_credentials,
    load_wb_cookie, save_wb_cookie,
    hash_pin, save_wb_processed,
)
from write_off_api import (
    check_session_alive, login_via_playwright, nowtrack_fetch_catalog,
)
from write_off_user_mapping import load as um_load
from flet_theme import (
    BG, TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, INDIGO_DK, EMERALD, TEAL,
    SKY, AMBER, ROSE, VIOLET, ALIGN_TL, ALIGN_BR, ALIGN_C,
    wo, glass, attach_hover, glass_btn, gradient_btn, pill,
    wh_accent, dark_dialog, dark_text_button, file_open,
)
from flet_ozon import save_fbs_credentials, load_fbs_credentials
from flet_mapping_editor import MappingEditorDialog


_ALL_PLATFORMS = set(PLATFORMS.keys())


class CoreMixin:
    """Базовые методы. Наследник должен иметь self.page."""

    # ── init ───────────────────────────────────────────────────
    
    def __init__(self, page: ft.Page):
        self.page = page
        self.root_dir = app_dir()
        self.settings = load_settings(self.root_dir)

        if self.settings.get("pin_version", 1) < PIN_VERSION:
            self.settings.pop("dev_pin_hash", None)
            self.settings["pin_version"] = PIN_VERSION
            save_settings(self.root_dir, self.settings)

        self.session = load_session_from_file(self.root_dir)
        self.current_wid = WAREHOUSE_ORDER[0]
        self.current_platform = self.settings.get("platform", "WB")
        if self.current_platform not in _ALL_PLATFORMS:
            self.current_platform = "WB"
        self.current_mode = self.settings.get("app_mode", "WRITE_OFF")
        if self.current_mode not in APP_MODES:
            self.current_mode = "WRITE_OFF"

        self.current_user: str | None = None
        self.dev_mode = False

        self.selected_file: Path | None = None
        self.selected_file_type: str | None = None
        self.contents: list = []
        self.skipped = {"no_mapping": [], "no_article": [],
                        "insufficient": [], "no_csv_row": []}
        self.total_units = 0
        self.locked_wid = None
        self.edits: dict = {}

        self._sess_ok = False
        self._sess_at = 0.0
        self._stocks: dict = {}
        self._mqtt = None

        self._receipt_docs = []
        self._receipt_threshold = 0.7
        self._revision_doc = None
        self._map_wid = WAREHOUSE_ORDER[0]

        try:
            um_load(self.root_dir)
        except Exception:
            pass

        self.root = ft.Container(expand=True)
        self._status_text: ft.Text | None = None
        self._pulse_dot: ft.Container | None = None
        self._filepicker: ft.FilePicker | None = None
        self._progress: ft.ProgressBar | None = None
        self._select_all_var = ft.Ref[ft.Checkbox]()
        self._selected_files: set = set()

    # ── сессия ─────────────────────────────────────────────────

    def session_ok(self) -> bool:
        now = time.time()
        if now - self._sess_at > 60:
            try:
                self._sess_ok = bool(self.session and
                                     check_session_alive(self.session))
            except Exception:
                self._sess_ok = False
            self._sess_at = now
        return self._sess_ok

    def invalidate_session(self):
        self._sess_at = 0.0

    # ── сборка ─────────────────────────────────────────────────

    def rebuild(self):
        self.root.content = self.build_ui()
        try:
            self.page.update()
        except Exception:
            pass

    def on_refresh(self):
        self.invalidate_session()
        self.recompute()
        self.rebuild()
        self.set_status("Обновлено", EMERALD)

    def on_open_history(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE); return
        self.set_status("Загружаю историю...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                from write_off_api import fetch_history
                txs = fetch_history(self.session, 2)
            except Exception as e:
                self.page.run_task(self._async_status, f"История: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return
            self.page.run_task(self._show_history, txs)
        
        import threading
        threading.Thread(target=worker, daemon=True).start()

    async def _show_history(self, txs):
        await self._set_progress(False)
        if not txs:
            self.set_status("История пуста", TEXT_DIM); return
        rows = []
        from write_off_api import _history_tx_to_view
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

    def on_refresh_all(self):
        self.invalidate_session()
        self._stocks = {}
        self.recompute()
        self.rebuild()
        self.set_status("Обновлено всё", EMERALD)

    def build_ui(self):
        if self.current_mode == "WRITE_OFF":
            body = self.build_write_off_body()
        elif self.current_mode == "RECEIPT":
            body = self.build_receipt_body()
        elif self.current_mode == "REVISION":
            body = self.build_revision_body()
        elif self.current_mode == "AUDIT":
            body = self.build_audit_body()          
          
        else:
            body = self.build_mapping_body()

        column = ft.Column([
            self.build_header(),
            self.build_mode_tabs(),
            *body,
            ft.Container(height=8),
        ], spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)

        layout = ft.Column([column, self.build_footer()],
                           spacing=0, expand=True)

        return ft.Container(
            content=layout,
            padding=ft.Padding.only(left=28, right=28, top=22, bottom=14))

    # ── header ─────────────────────────────────────────────────

    def build_header(self):
        logo = ft.Container(
            width=44, height=44,
            bgcolor=INDIGO, # Заменили градиент на сплошной цвет
            border_radius=ft.BorderRadius.all(13),
            alignment=ALIGN_C,
            content=ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, color="white", size=22)
        )
        meta = APP_MODES[self.current_mode]
        user_txt = self.current_user or "— профиль не выбран —"
        title = ft.Column([
            ft.Text(meta["title"], size=20,
                    weight=ft.FontWeight.W_600, color=TEXT),
            ft.Text("nowtrack.me · " + user_txt, size=11, color=TEXT_FAINT),
        ], spacing=2, tight=True)

        wh = WAREHOUSES[self.current_wid]
        wh_chip = ft.Container(
            content=ft.Row([
                ft.Icon(ft.Icons.WAREHOUSE_ROUNDED, size=16, color=TEXT_DIM),
                ft.Text(f"Склад {wh['name']}", size=13, color=TEXT),
                ft.Icon(ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED,
                        size=18, color=TEXT_DIM),
            ], spacing=8, tight=True),
            padding=ft.Padding.symmetric(horizontal=14, vertical=8),
            bgcolor=wo(0.05, "white"), # Убрали blur
            border=ft.Border.all(1, wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(20), ink=True)
        attach_hover(wh_chip, base_bg=wo(0.05, "white"),
                     hover_bg=wo(0.12, "white"))

        avatar_char = (self.current_user or "?")[:1].upper()
        user_chip = ft.Container(
            content=ft.Row([
                ft.Container(
                    width=34, height=34,
                    bgcolor=INDIGO, # Убрали градиент
                    border_radius=ft.BorderRadius.all(17),
                    alignment=ALIGN_C,
                    content=ft.Text(avatar_char, color="white", size=13,
                                    weight=ft.FontWeight.W_600)),
                ft.Column([
                    ft.Text(self.current_user or "—", size=12.5,
                            weight=ft.FontWeight.W_500, color=TEXT),
                    ft.Text("Разработчик" if self.dev_mode else "Пользователь",
                            size=10,
                            color=(AMBER if self.dev_mode else TEXT_DIM)),
                ], spacing=1, tight=True),
            ], spacing=10, tight=True),
            padding=ft.Padding.symmetric(horizontal=12, vertical=6),
            bgcolor=wo(0.05, "white"), # Убрали blur
            border=ft.Border.all(
                1, wo(0.20, AMBER) if self.dev_mode else wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(14),
            on_click=lambda e: self._show_profile_dialog(),
            ink=True, tooltip="Сменить профиль")

        return ft.Row([
            logo, title, ft.Container(width=18), wh_chip,
            ft.Container(expand=True), user_chip,
        ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def build_mode_tabs(self):
        icons = {
            "WRITE_OFF": ft.Icons.LAYERS_ROUNDED,
            "RECEIPT":   ft.Icons.INVENTORY_2_ROUNDED,
            "REVISION":  ft.Icons.RULE_ROUNDED,
            "MAPPING":   ft.Icons.ACCOUNT_TREE_ROUNDED,
            "STATS":     ft.Icons.INSERT_CHART_ROUNDED,
            "AUDIT":     ft.Icons.FACT_CHECK_ROUNDED,
        }
        items = []
        for key in APP_MODE_ORDER:
            meta = APP_MODES[key]
            active = (key == self.current_mode)

            def make_click(k=key):
                self.on_switch_mode(k)

            cell = ft.Container(
                content=ft.Row([
                    ft.Icon(icons[key], size=16,
                            color="white" if active else TEXT_DIM),
                    ft.Text(meta["label"], size=13,
                            color="white" if active else TEXT_DIM,
                            weight=ft.FontWeight.W_500),
                ], spacing=8, tight=True),
                padding=ft.Padding.symmetric(horizontal=18, vertical=10),
                border_radius=ft.BorderRadius.all(11),
                bgcolor=(INDIGO if active else "transparent"), # Убрали градиент и тень
                ink=True, on_click=lambda e, f=make_click: f())
            if not active:
                attach_hover(cell, base_bg="transparent",
                             hover_bg=wo(0.08, "white"), scale=1.02)
            items.append(cell)

        return ft.Container(
            content=ft.Row(items, spacing=6),
            padding=ft.Padding.all(5),
            bgcolor=wo(0.03, "white"), # Убрали blur
            border=ft.Border.all(1, wo(0.08, "white")),
            border_radius=ft.BorderRadius.all(15))

    # ── платформа / склады ─────────────────────────────────────

    def build_platform_row(self):
        ICON_FILES = {
            "WB":       "icons/wb.jpg",
            "OZON":     "icons/ozon.png",
            "WB_FBO":   "icons/wb_fbo.jpg",
            "OZON_FBO": "icons/ozon_fbo.png",
            "ZY":       "icons/zy.png",
        }
        ICON_FBO_FALLBACK = {
            "WB_FBO":   "icons/wb.jpg",
            "OZON_FBO": "icons/ozon.jpg",
        }
        ICON_MATERIAL = {
            "WB":       ft.Icons.SHOPPING_BAG_ROUNDED,
            "OZON":     ft.Icons.STOREFRONT_ROUNDED,
            "WB_FBO":   ft.Icons.WAREHOUSE_ROUNDED,
            "OZON_FBO": ft.Icons.WAREHOUSE_ROUNDED,
            "ZY":       ft.Icons.LOCAL_FLORIST_ROUNDED,
            "OTHER":    ft.Icons.MORE_HORIZ_ROUNDED,
        }

        _contain = getattr(
            getattr(ft, "BoxFit", None), "CONTAIN",
            getattr(getattr(ft, "ImageFit", None), "CONTAIN", None))
        _VIEW    = 36
        _RAW     = 48
        _RADIUS  = 10

        def build_platform_button(key):
            active = (key == self.current_platform)

            def make_click(k=key):
                self.on_platform_change(k)

            icon_widget = None
            icon_rel = ICON_FILES.get(key)

            def _assets_dir():
                import sys
                cands = []
                cands.append(Path(self.root_dir) / "assets")
                cands.append(Path(self.root_dir) / "_internal" / "assets")
                mp = getattr(sys, "_MEIPASS", None)
                if mp:
                    cands.append(Path(mp) / "assets")
                for c in cands:
                    try:
                        if c.exists() and c.is_dir():
                            return c
                    except Exception:
                        continue
                return Path(self.root_dir) / "assets"

            assets_root = _assets_dir()

            if icon_rel:
                full = assets_root / icon_rel
                if not full.exists():
                    fb = ICON_FBO_FALLBACK.get(key)
                    if fb:
                        fb_full = assets_root / fb
                        icon_rel = fb if fb_full.exists() else None
                    else:
                        icon_rel = None
            if icon_rel:
                try:
                    kwargs = dict(src=icon_rel, width=_RAW, height=_RAW)
                    if _contain is not None:
                        kwargs["fit"] = _contain
                    img = ft.Image(**kwargs)
                    icon_widget = ft.Container(
                        content=img, width=_VIEW, height=_VIEW,
                        border_radius=ft.BorderRadius.all(_RADIUS),
                        clip_behavior=ft.ClipBehavior.HARD_EDGE,
                        alignment=ALIGN_C)
                except Exception:
                    icon_widget = None

            if icon_widget is None:
                mat = ICON_MATERIAL.get(key)
                if mat is not None:
                    icon_widget = ft.Icon(
                        mat, size=20,
                        color=TEXT if active else TEXT_DIM)

            row_children = []
            if icon_widget is not None:
                row_children.append(icon_widget)
                row_children.append(ft.Container(width=10))
            row_children.append(ft.Text(
                PLATFORMS[key]["label"], size=14,
                color=TEXT if active else TEXT_DIM,
                weight=ft.FontWeight.W_500))

            c = ft.Container(
                content=ft.Row(
                    row_children, spacing=0, tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=20, vertical=13),
                bgcolor=wo(0.12, "white") if active else "transparent",
                border_radius=ft.BorderRadius.all(10),
                ink=True, on_click=lambda e, f=make_click: f())
            if not active:
                attach_hover(c, base_bg="transparent",
                             hover_bg=wo(0.06, "white"), scale=1.0)
            return c

        main_cells = [build_platform_button(k) for k in PLATFORM_ORDER]
        other_cell = build_platform_button("OTHER")

        seg = ft.Container(
            content=ft.Row(
                [*main_cells, ft.Container(width=18), other_cell],
                spacing=4, tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.all(4),
            bgcolor=wo(0.03, "white"),
            border=ft.Border.all(1, wo(0.06, "white")),
            border_radius=ft.BorderRadius.all(13))

        return glass(ft.Row([
            ft.Text("ПЛАТФОРМА", size=10, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_500),
            ft.Container(width=14), seg,
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            radius=18, padding=14)

    def build_warehouses_row(self):
        visible_wids = PLATFORM_WAREHOUSES.get(
            self.current_platform, WAREHOUSE_ORDER)

        pills = []
        for wid in visible_wids:
            if wid not in WAREHOUSES:
                continue
            wh = WAREHOUSES[wid]
            active = (wid == self.current_wid)
            color = wh_accent(wid)

            def make_click(w=wid):
                self.on_switch_warehouse(w)

            pills.append(pill(wh["name"], dot_color=color, active=active,
                              on_click=make_click))

        return glass(ft.Row([
            ft.Text("СКЛАДЫ", size=10, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_500),
            ft.Container(width=6),
            ft.Row(pills, spacing=8, wrap=True, run_spacing=8),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER,
           wrap=True, run_spacing=8),
            radius=18, padding=14)

    def build_selected_file_card(self):
        fname = self.selected_file.name if self.selected_file else "—"
        title = ft.Text(f"Выбранный файл:  {fname}", size=14,
                        weight=ft.FontWeight.W_600, color=TEXT)
        ok = self.session_ok()
        sess_color = EMERALD if ok else TEXT_FAINT
        sess_txt = "Сессия: активна" if ok else "Сессия: не найдена"
        sess_row = ft.Row([
            ft.Icon(ft.Icons.LINK_ROUNDED, size=14, color=sess_color),
            ft.Text(sess_txt, size=12, color=sess_color),
        ], spacing=6, tight=True)
        stocks_n = len(self._stocks.get(self.current_wid, {}))
        st_color = EMERALD if stocks_n else TEXT_FAINT
        st_txt = (f"Остатки: {stocks_n} SKU" if stocks_n
                  else "Остатки: не загружены")
        st_row = ft.Row([
            ft.Icon(ft.Icons.BAR_CHART_ROUNDED, size=14, color=st_color),
            ft.Text(st_txt, size=12, color=st_color),
        ], spacing=6, tight=True)
        lock_txt = "Склад не зафиксирован"
        if self.locked_wid and self.locked_wid in WAREHOUSES:
            lock_txt = f"Склад: {WAREHOUSES[self.locked_wid]['name']}"
        lock_row = ft.Row([
            ft.Icon(ft.Icons.WAREHOUSE_ROUNDED, size=14, color=TEXT_DIM),
            ft.Text(lock_txt, size=12, color=TEXT_DIM),
        ], spacing=6, tight=True)

        actions_list = [
            glass_btn("Обновить", ft.Icons.REFRESH_ROUNDED, self.on_refresh)]
        if (not ok) or self.dev_mode:
            actions_list.extend([
                gradient_btn("Войти через браузер", ft.Icons.LOGIN_ROUNDED,
                             self.on_login_auto,
                             colors=[INDIGO, INDIGO_DK],
                             glow=INDIGO, size=13),
                glass_btn("Логин/пароль", ft.Icons.KEY_ROUNDED,
                          self.on_set_credentials),
                glass_btn("Cookie nowtrack", ft.Icons.COOKIE_ROUNDED,
                          self.on_manual_cookie),
                glass_btn("WB cookie", ft.Icons.COOKIE_OUTLINED,
                          self.on_wb_cookie_dialog),
                glass_btn("FBS логин", ft.Icons.VPN_KEY_ROUNDED,
                          self.on_fbs_credentials),
            ])
        if self.dev_mode:
            actions_list.append(
                glass_btn("Остатки LIVE", ft.Icons.BAR_CHART_ROUNDED,
                          self.on_load_stocks))
        actions_list.extend([
            glass_btn("История", ft.Icons.HISTORY_ROUNDED,
                      self.on_open_history),
            glass_btn("Сверка", ft.Icons.BALANCE_ROUNDED, self.on_reconcile), # <-- Добавить                      
            glass_btn("Обновить всё", ft.Icons.AUTO_AWESOME_ROUNDED,
                      self.on_refresh_all)])

        return glass(ft.Column([
            title, ft.Container(height=4),
            ft.Row([sess_row, st_row, lock_row], spacing=22,
                   wrap=True, run_spacing=14),
            ft.Container(height=10),
            ft.Row(actions_list, spacing=10, wrap=True, run_spacing=10),
        ], spacing=6, tight=True))

    # ── footer ─────────────────────────────────────────────────

    def build_ui(self):
        if self.current_mode == "WRITE_OFF":
            body = self.build_write_off_body()
        elif self.current_mode == "RECEIPT":
            body = self.build_receipt_body()
        elif self.current_mode == "REVISION":
            body = self.build_revision_body()
        elif self.current_mode == "STATS":            # <-- ПРОВЕРЬ ЧТО ЭТО ЕСТЬ
            body = self.build_stats_body()            # <-- ПРОВЕРЬ ЧТО ЭТО ЕСТЬ
        elif self.current_mode == "AUDIT":            # <-- ВОТ ЭТО САМОЕ ВАЖНОЕ
            body = self.build_audit_body()            # <-- ЧТОБЫ ОН РИСОВАЛ АУДИТ
        else:
            body = self.build_mapping_body()

        column = ft.Column([
            self.build_header(),
            self.build_mode_tabs(),
            *body,
            ft.Container(height=8),
        ], spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)

        # Оборачиваем в контейнер с фоном, чтобы убрать серый блок
        scroll_area = ft.Container(content=column, expand=True, bgcolor=BG)
        layout = ft.Column([scroll_area, self.build_footer()], spacing=0, expand=True)

        return ft.Container(
            content=layout,
            padding=ft.Padding.only(left=28, right=28, top=22, bottom=14))

    def build_footer(self):
        pulse = ft.Container(
            width=10, height=10, bgcolor=EMERALD,
            border_radius=ft.BorderRadius.all(5),
            animate_opacity=ft.Animation(900, ft.AnimationCurve.EASE_IN_OUT),
            opacity=1.0)
        self._pulse_dot = pulse

        init_status = "Готов" if self.session_ok() else "Сессия: войдите"
        self._status_text = ft.Text(init_status, size=13, color=TEXT_DIM)

        self._progress = ft.ProgressBar(
            width=240, height=6, value=None, color=EMERALD,
            bgcolor=wo(0.10, "white"),
            border_radius=ft.BorderRadius.all(3), visible=False)

        status = ft.Column([
            ft.Row([pulse, self._status_text], spacing=10, tight=True),
            self._progress,
        ], spacing=6, tight=True)

        dev_btn = ft.Container(
            content=ft.Icon(
                ft.Icons.DEVELOPER_MODE if self.dev_mode
                else ft.Icons.SETTINGS_ROUNDED,
                size=18, color="#0B0F19" if self.dev_mode else TEXT),
            width=44, height=44, alignment=ALIGN_C,
            bgcolor=AMBER if self.dev_mode else wo(0.10, "white"),
            border=ft.Border.all(
                1, AMBER if self.dev_mode else wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(12),
            on_click=lambda e: self.on_open_dev_menu(),
            ink=True, tooltip="Dev-режим (PIN)")
        attach_hover(
            dev_btn,
            base_bg=AMBER if self.dev_mode else wo(0.10, "white"),
            hover_bg=wo(0.28, AMBER) if self.dev_mode else wo(0.18, "white"),
            scale=1.05)

        avatar_char = (self.current_user or "?")[:1].upper()
        profile_chip = ft.Container(
            content=ft.Row([
                ft.Container(
                    width=32, height=32,
                    border_radius=ft.BorderRadius.all(16),
                    alignment=ALIGN_C,
                    content=ft.Text(avatar_char, color="white", size=12,
                                    weight=ft.FontWeight.W_600)),
                ft.Column([
                    ft.Text("Профиль", size=10, color=TEXT_FAINT),
                    ft.Text(self.current_user or "—", size=12.5, color=TEXT,
                            weight=ft.FontWeight.W_500),
                ], spacing=1, tight=True),
            ], spacing=10, tight=True),
            padding=ft.Padding.symmetric(horizontal=14, vertical=8),
            bgcolor=wo(0.05, "white"), blur=ft.Blur(10, 10),
            border=ft.Border.all(1, wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(14),
            on_click=lambda e: self._show_profile_dialog(),
            ink=True, tooltip="Сменить профиль")

        # Динамическая кнопка в зависимости от вкладки
        if self.current_mode == "WRITE_OFF":
            main_btn = gradient_btn(
                "СОЗДАТЬ СПИСАНИЕ", icon=ft.Icons.PLAY_ARROW_ROUNDED,
                on_click=self.on_send, colors=[EMERALD, TEAL],
                glow=EMERALD, size=15, height=56)
        elif self.current_mode == "REVISION":
            main_btn = gradient_btn(
                "ВЫРОВНЯТЬ РЕВИЗИЮ", icon=ft.Icons.CHECK_CIRCLE_ROUNDED,
                on_click=self.on_revision_send, colors=[EMERALD, TEAL],
                glow=EMERALD, size=15, height=56)
        elif self.current_mode == "RECEIPT":
            main_btn = gradient_btn(
                "ОФОРМИТЬ ПРИЁМКУ", icon=ft.Icons.CHECK_CIRCLE_ROUNDED,
                on_click=self.on_receipt_send_selected, colors=[EMERALD, TEAL],
                glow=EMERALD, size=15, height=56)
        else:
            main_btn = ft.Container(width=260, height=56)

        return ft.Container(
            content=glass(ft.Row([
                main_btn, ft.Container(width=18),
                status, ft.Container(expand=True),
                dev_btn, ft.Container(width=8),
                profile_chip,
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                radius=22, padding=18),
            padding=ft.Padding.only(top=8))

    # ── статус / прогресс / диалоги ────────────────────────────

    def set_status(self, text, color=TEXT_DIM):
        if self._status_text is not None:
            try:
                self._status_text.value = text
                self._status_text.color = color
                self._status_text.update()
            except Exception:
                pass

    async def _async_status(self, text, color=TEXT_DIM):
        self.set_status(text, color)
        await asyncio.sleep(0)

    async def _set_progress(self, on: bool):
        if self._progress is not None:
            try:
                self._progress.visible = bool(on)
                self._progress.update()
            except Exception:
                pass
        await asyncio.sleep(0)

    def _show_dialog(self, dlg):
        try:
            self.page.show_dialog(dlg)
        except AttributeError:
            self.page.open(dlg)

    def _pop_dialog(self):
        try:
            self.page.pop_dialog()
        except Exception:
            pass

    def _dialog(self, title, content, on_ok, ok_text="Сохранить",
                ok_color=EMERALD, width=520):
        def close(_e=None):
            self._pop_dialog()

        def ok(_e=None):
            try:
                if on_ok() is False:
                    return
            except Exception as e:
                print(f"[dialog] on_ok error: {e}")
                return
            close()

        dlg = dark_dialog(
            modal=True,
            title=ft.Text(title, size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=width),
            actions=[
                dark_text_button("Отмена", close, color=TEXT_DIM),
                dark_text_button(ok_text, ok, color=ok_color)],
            actions_alignment=ft.MainAxisAlignment.END)
        self._show_dialog(dlg)
        return dlg

    # ── профиль ────────────────────────────────────────────────

    def _profile_card(self, name, icon, is_dev=False):
        def click(_e, n=name, dev=is_dev):
            self._on_profile_chosen(n, is_dev=dev)
        return ft.Container(
            content=ft.Column([
                ft.Container(
                width=52, height=52,
                bgcolor=AMBER if is_dev else INDIGO,
                border_radius=ft.BorderRadius.all(14),
                alignment=ALIGN_C,
                content=ft.Icon(icon, size=26, color="white")),
                ft.Text(name, size=14, weight=ft.FontWeight.W_600,
                        color=TEXT if not is_dev else AMBER),
                ft.Text("Разработчик" if is_dev else "Пользователь",
                        size=10, color=TEXT_FAINT),
            ], spacing=8, tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=20, vertical=18),
            bgcolor=wo(0.10, AMBER) if is_dev else wo(0.05, "white"),
            border=ft.Border.all(
                1, wo(0.25, AMBER) if is_dev else wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(16),
            on_click=click, ink=True, width=170)

    def _show_profile_dialog(self):
        cards = []
        icons = [ft.Icons.PERSON_ROUNDED,
                 ft.Icons.PERSON_2_ROUNDED,
                 ft.Icons.PERSON_3_ROUNDED]
        for i, name in enumerate(PROFILES):
            cards.append(self._profile_card(name, icons[i % len(icons)]))
        cards.append(self._profile_card(
            "Разработчик", ft.Icons.ADMIN_PANEL_SETTINGS_ROUNDED, is_dev=True))
        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Выбор профиля", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                content=ft.Row(cards, spacing=12, wrap=True, run_spacing=12),
                width=560))
        self._show_dialog(dlg)

    def _on_profile_chosen(self, name, is_dev=False):
        self._pop_dialog()
        if is_dev:
            self._show_pin_dialog()
            return
        self.current_user = name
        self.dev_mode = False
        self.settings["last_profile"] = name
        save_settings(self.root_dir, self.settings)
        self.rebuild()
        self.set_status(f"Профиль: {name}", EMERALD)

    def _show_pin_dialog(self):
        pin_f = ft.TextField(
            label="PIN", password=True, can_reveal_password=True,
            text_size=16, border_radius=10,
            text_align=ft.TextAlign.CENTER, width=220, autofocus=True,
            bgcolor=wo(0.05, "white"), border_color=wo(0.20, "white"),
            color=TEXT)
        err = ft.Text("", color=ROSE, size=11)

        def check():
            pin = (pin_f.value or "").strip()
            cur_hash = self.settings.get("dev_pin_hash",
                                          hash_pin(_default_pin()))
            if hash_pin(pin) == cur_hash:
                self.dev_mode = True
                self.current_user = "Разработчик"
                self.settings["last_profile"] = "Разработчик"
                save_settings(self.root_dir, self.settings)
                self.rebuild()
                self.set_status("Режим разработчика включён", EMERALD)
                return True
            err.value = "Неверный PIN"
            try:
                err.update()
            except Exception:
                pass
            return False

        self._dialog("Введите PIN разработчика",
                     ft.Column([pin_f, err], spacing=12, tight=True),
                     check, ok_text="Войти")

    # ── календарь ──────────────────────────────────────────────

    def _fix_date_local(self, dt):
        if dt is None:
            return None
        try:
            if isinstance(dt, datetime):
                offset = (-time.timezone if not time.localtime().tm_isdst
                          else -time.altzone)
                return dt + timedelta(seconds=offset)
        except Exception:
            pass
        return dt

    def _open_calendar(self, on_pick):
        def _handle(e):
            fixed = self._fix_date_local(e.control.value)
            on_pick(fixed)
        try:
            dp = ft.DatePicker(
                first_date=datetime(2024, 1, 1),
                last_date=datetime(2030, 12, 31),
                on_change=_handle)
        except Exception as e:
            self.set_status(f"Календарь: {e}", ROSE)
            return
        try:
            self.page.show_dialog(dp)
            return
        except Exception:
            pass
        for cname in ("services", "overlay"):
            try:
                getattr(self.page, cname).append(dp)
                self.page.update()
                try:
                    dp.open = True
                except Exception:
                    pass
                self.page.update()
                return
            except Exception:
                continue
        try:
            self.page.open(dp)
            return
        except Exception:
            pass
        self.set_status("Календарь недоступен", ROSE)

    # ── переключения ───────────────────────────────────────────

    def on_switch_mode(self, key):
        if key == self.current_mode:
            return
        self.current_mode = key
        self.settings["app_mode"] = key
        save_settings(self.root_dir, self.settings)
        self.rebuild()

    def on_platform_change(self, key):
        if key == self.current_platform:
            return
        self.current_platform = key
        self.settings["platform"] = key
        save_settings(self.root_dir, self.settings)

        allowed = PLATFORM_WAREHOUSES.get(key, WAREHOUSE_ORDER)
        if allowed and (self.current_wid not in allowed):
            new_wid = allowed[0]
            if new_wid in WAREHOUSES:
                self.current_wid = new_wid
                self.contents = []
                self.skipped = {"no_mapping": [], "no_article": [],
                                "insufficient": [], "no_csv_row": []}
                self.total_units = 0

        self.recompute()
        self.rebuild()

    def on_switch_warehouse(self, wid):
        if wid == self.current_wid:
            return
        self.current_wid = wid
        self.contents = []
        self.skipped = {"no_mapping": [], "no_article": [],
                        "insufficient": [], "no_csv_row": []}
        self.total_units = 0
        self.recompute()
        self.rebuild()

    # ── креды / куки ───────────────────────────────────────────

    def on_set_credentials(self):
        login_cur, pass_cur = load_credentials(self.root_dir)
        f1 = ft.TextField(label="Логин (email)", value=login_cur or "",
            text_size=13, bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        f2 = ft.TextField(label="Пароль", value=pass_cur or "",
            password=True, can_reveal_password=True, text_size=13,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)

        def save():
            l = (f1.value or "").strip()
            p = (f2.value or "").strip()
            if not l or not p:
                self.set_status("Заполни оба поля", ROSE)
                return False
            save_credentials(self.root_dir, l, p)
            self.set_status(f"Сохранено: {l}", EMERALD)
            return True

        self._dialog("Логин и пароль nowtrack",
                     ft.Column([f1, f2], spacing=12, tight=True), save)

    def on_manual_cookie(self):
        f = ft.TextField(label="cookie session", value=self.session or "",
            multiline=True, min_lines=3, max_lines=5, text_size=12,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)

        def save():
            val = (f.value or "").strip()
            if val.startswith("session="):
                val = val[len("session="):]
            val = val.strip().strip('"').strip("'")
            if not val:
                self.set_status("Пусто", ROSE)
                return False
            self.session = val
            save_session_to_file(self.root_dir, val)
            self.invalidate_session()
            if getattr(self, "_mqtt", None):
                try:
                    self._mqtt.publish("session", {"action": "update"})
                except Exception:
                    pass
            self.set_status("Cookie сохранён", EMERALD)
            self.rebuild()
            return True

        self._dialog("Cookie nowtrack",
            ft.Column([f], spacing=10, tight=True), save)

    def on_wb_cookie_dialog(self):
        cur = load_wb_cookie(self.root_dir) or ""
        f = ft.TextField(label="cookie wbfbssess", value=cur,
            multiline=True, min_lines=3, max_lines=5, text_size=12,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)

        def save():
            val = (f.value or "").strip()
            if val.startswith("wbfbssess="):
                val = val[len("wbfbssess="):]
            val = val.strip().strip('"').strip("'")
            if not val:
                self.set_status("Пусто", ROSE)
                return False
            save_wb_cookie(self.root_dir, val)
            self.set_status("WB cookie сохранён", EMERALD)
            return True

        self._dialog("Cookie WB", ft.Column([f], spacing=10, tight=True),
                     save)

    def on_fbs_credentials(self):
        login_cur, pass_cur = load_fbs_credentials()
        f1 = ft.TextField(label="FBS логин", value=login_cur or "",
            text_size=13, bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        f2 = ft.TextField(label="FBS пароль", value=pass_cur or "",
            password=True, can_reveal_password=True, text_size=13,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)

        def save():
            l = (f1.value or "").strip()
            p = (f2.value or "").strip()
            if not l or not p:
                self.set_status("Заполни оба поля", ROSE)
                return False
            if save_fbs_credentials(l, p):
                self.set_status(f"FBS сохранён: {l}", EMERALD)
                return True
            self.set_status("Не удалось сохранить", ROSE)
            return False

        self._dialog(
            "Логин и пароль FBS-прокси",
            ft.Column([
                ft.Text("Используется для автовхода на сайте FBS.",
                        size=11, color=TEXT_DIM),
                f1, f2,
            ], spacing=12, tight=True),
            save)

    # ── Dev-меню ──────────────────────────────────────────────

    def on_open_dev_menu(self):
        if not self.dev_mode:
            self._show_pin_dialog()
            return

        def open_folder(path):
            try:
                path.mkdir(parents=True, exist_ok=True)
                file_open(path)
                self._pop_dialog()
            except Exception as e:
                self.set_status(f"Не открыть: {e}", ROSE)

        def edit_file(name):
            f = self.root_dir / name
            try:
                if not f.exists():
                    f.write_text("", encoding="utf-8")
                file_open(f)
                self._pop_dialog()
            except Exception as e:
                self.set_status(f"Не открыть: {e}", ROSE)

        def clear_wb_log():
            save_wb_processed(self.root_dir, {})
            self.set_status("Журнал WB очищен", AMBER)
            self._pop_dialog()

        def reset_browser_profile():
            try:
                from flet_ozon import browser_profile_dir
                shutil.rmtree(str(browser_profile_dir()), ignore_errors=True)
                self.set_status("Профиль браузера очищен", AMBER)
            except Exception as e:
                self.set_status(f"Ошибка: {e}", ROSE)
            self._pop_dialog()

        def open_mapping_editor():
            self._pop_dialog()
            try:
                MappingEditorDialog(self).open()
            except Exception as e:
                self.set_status(f"Редактор маппинга: {e}", ROSE)

        def send_message_to_peers():
            """Открыть диалог ввода сообщения и разослать через MQTT."""
            text_f = ft.TextField(
                label="Текст сообщения",
                hint_text="например: смотри поставку Краер №123",
                text_size=13, expand=True,
                bgcolor=wo(0.05, "white"),
                border_color=wo(0.20, "white"),
                color=TEXT)

            def send():
                txt = (text_f.value or "").strip()
                if not txt:
                    self.set_status("Пустое сообщение", AMBER)
                    return False
                mqtt = getattr(self, "_mqtt", None)
                if mqtt is None:
                    self.set_status("MQTT не подключён", ROSE)
                    return False
                try:
                    ok = mqtt.publish("message", {"text": txt})
                    if ok:
                        self.set_status(f"Отправлено: {txt[:40]}", EMERALD)
                        return True
                    self.set_status("Не удалось отправить", ROSE)
                    return False
                except Exception as e:
                    self.set_status(f"Ошибка MQTT: {e}", ROSE)
                    return False

            self._pop_dialog()
            self._dialog(
                "Сообщение другим ПК",
                ft.Column([
                    ft.Text("Увидят все, у кого запущена программа "
                            "с тем же префиксом.",
                            size=11, color=TEXT_DIM),
                    text_f,
                ], spacing=10, tight=True),
                send, ok_text="Отправить")

        def exit_dev():
            self.dev_mode = False
            self.current_user = None
            self._pop_dialog()
            self.rebuild()
            self._show_profile_dialog()

        def open_zy_labels():
            self._pop_dialog()
            self.on_zy_labels()

        content = ft.Column([
            ft.Text("Маппинг", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.Button("🗂 Редактор маппинга",
                    on_click=lambda e: open_mapping_editor()),
                ft.Button("user_mapping.json",
                    on_click=lambda e: edit_file("user_mapping.json")),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Text("Папки", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.Button("incoming",
                    on_click=lambda e: open_folder(self.root_dir / "incoming")),
                ft.Button("processed",
                    on_click=lambda e: open_folder(
                        self.root_dir / "incoming" / "processed")),
                ft.Button("logs",
                    on_click=lambda e: open_folder(self.root_dir / "logs")),
                # ▼▼▼ новое
                ft.Button("🏷 Маркировка ЗЯ",
                    on_click=lambda e: open_zy_labels()),
                # ▲▲▲
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Text("Файлы", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.Button("credentials.txt",
                    on_click=lambda e: edit_file("credentials.txt")),
                ft.Button("wb_cookie.txt",
                    on_click=lambda e: edit_file("wb_cookie.txt")),
                ft.Button("fbs_credentials.txt",
                    on_click=lambda e: edit_file("fbs_credentials.txt")),
                ft.Button("settings.json",
                    on_click=lambda e: edit_file("settings.json")),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Text("Браузер / кэш", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.Button("Профиль браузера (очистить)",
                    on_click=lambda e: reset_browser_profile()),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Text("Связь с другими ПК", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.Button("💬  Сообщение другим ПК",
                    on_click=lambda e: send_message_to_peers()),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Text("Сброс", size=12, color=ROSE,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.Button("Кэш сессии",
                    on_click=lambda e: (self.invalidate_session(),
                        self.set_status("Кэш сброшен", AMBER),
                        self._pop_dialog())),
                ft.Button("Кэш остатков",
                    on_click=lambda e: (self._stocks.clear(),
                        self.set_status("Остатки сброшены", AMBER),
                        self._pop_dialog())),
                ft.Button("Журнал WB",
                    on_click=lambda e: clear_wb_log()),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Row([
                ft.Button("Выйти из dev-режима",
                    on_click=lambda e: exit_dev(),
                    style=ft.ButtonStyle(bgcolor=ROSE, color="white")),
            ], spacing=8),
        ], spacing=12, tight=True)

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("⚙  Dev-меню", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=560),
            actions=[dark_text_button("Закрыть",
                                      lambda e: self._pop_dialog(),
                                      color=TEXT)])
        self._show_dialog(dlg)

    # ── вход / остатки ────────────────────────────────────────

    def on_login_auto(self):
        self.set_status("Открываю браузер для входа...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            creds = load_credentials(self.root_dir)
            try:
                value, msg = login_via_playwright(
                    on_status=lambda s: self.page.run_task(
                        self._async_status, s),
                    credentials=creds if (creds and creds[0] and creds[1]) else None)
            except Exception as e:
                value, msg = None, str(e)
            if value:
                self.session = value
                save_session_to_file(self.root_dir, value)
                self.invalidate_session()
                self.page.run_task(self._async_status,
                                   "Сессия получена ✓", EMERALD)
                self.page.run_task(self._refresh_after_login)
            else:
                self.page.run_task(self._async_status, msg, ROSE)
                self.page.run_task(self._set_progress, False)

        import threading
        threading.Thread(target=worker, daemon=True).start()

    async def _refresh_after_login(self):
        self.rebuild()
        await self._set_progress(False)

    def on_load_stocks(self):
        if not self.session_ok():
            self.set_status("Нет активной сессии", ROSE)
            return
        wid = self.current_wid
        self.set_status(f"Тяну каталог {WAREHOUSES[wid]['name']}...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                cat = nowtrack_fetch_catalog(self.session, wid)
            except Exception as e:
                self.page.run_task(self._async_status, f"Каталог: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return
                
            stocks = {}
            for it in cat or []:
                try:
                    stocks[int(it["id"])] = int(it.get("amount") or 0)
                except Exception:
                    continue
            self._stocks[wid] = stocks
            
            # Сохраняем каталог на диск
            try:
                from write_off_receipt import set_catalog, save_catalog_cache
                set_catalog(wid, cat)
                save_catalog_cache(self.root_dir)
            except Exception as e:
                print(f"[catalog save] {e}")
                
            self.page.run_task(self._stocks_loaded, wid, len(stocks))

        import threading
        threading.Thread(target=worker, daemon=True).start()

    async def _stocks_loaded(self, wid, n):
        self.set_status(f"Остатки {WAREHOUSES[wid]['name']}: {n} SKU", EMERALD)
        self.recompute()
        self.rebuild()
        await self._set_progress(False)