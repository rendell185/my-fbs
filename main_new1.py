# -*- coding: utf-8 -*-
"""
Premium Glassmorphism UI на Flet — Списание / Приёмка / Ревизия / Маппинг.
v7:
  • серый блок устранён (glass(..., no_blur=True))
  • Ozon: чтение страницы прямо из открытого Яндекс.Браузера (CDP)
  • Разворот наборов на компоненты
  • Отправка списания без выбора файла (для Ozon-парсера)
"""
import asyncio
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, date
from pathlib import Path

import flet as ft

from write_off_data import (
    WAREHOUSES, WAREHOUSE_ORDER, PLATFORMS, PLATFORM_ORDER,
    APP_MODES, APP_MODE_ORDER, PIN_VERSION, WB_STORES,
    PROFILES, _default_pin,
)
from write_off_utils import (
    app_dir, load_settings, save_settings,
    load_session_from_file, save_session_to_file,
    load_credentials, save_credentials,
    detect_file_type,
    compute_positions_for_file,
    load_wb_processed, save_wb_processed,
    load_manual_orders, get_orders_count,
    detect_ozon_warehouse,
    _invoice_base_from_filename,
    update_summary, sanitize_filename, get_next_number,
    load_wb_cookie, save_wb_cookie,
    hash_pin,
    load_supply_file, load_ozon_txt_file, load_zy_file,
)
from write_off_api import (
    check_session_alive, login_via_playwright,
    nowtrack_fetch_catalog,
    wb_fetch_overview, wb_fetch_supply_detail,
    wb_download_supply, wb_format_filename,
    _do_post_transaction,
    fetch_history,
    _history_tx_to_view,
)
from write_off_user_mapping import (
    load as um_load, get_file as um_get_file,
    add as um_add, remove as um_remove,
    all_entries as um_all, count as um_count,
    lookup_by_name as um_lookup_name,
    lookup_by_article as um_lookup_art,
)

from write_off_receipt import (
    parse_receipt, resolve_doc, ReceiptDoc,
    load_catalog_cache, save_catalog_cache,
    load_catalog_from_csvs,
    load_name_mapping, set_name_id, name_mapping_count,
    get_name_mapping_file, get_catalog,
    load_counter, set_counter, peek_next_number, get_counter_file,
)
from write_off_receipt_api import (
    send_document, load_today_receipts, refresh_all_catalogs,
    preview_numbers,
)
from write_off_receipt_export import (
    export_receipt_to_xls, WAREHOUSE_FULL_NAMES,
    DEFAULT_PREFIX, DEFAULT_SUPPLIER,
)
from write_off_receipt_history import (
    sync_counter as _history_sync_counter,
    scan_all as receipt_scan_all,
)

from write_off_revision import (
    parse_revision_file, save_revision_xlsx,
    save_summary_xlsx, build_revision_invoice,
    revision_dir, summary_dir,
)
from write_off_revision_api import send_revision


# ════════════════════════════════════════════════════════════════
#                       ПАЛИТРА
# ════════════════════════════════════════════════════════════════

BG          = "#0B0F19"
DIALOG_BG   = "#131a26"
TEXT        = "#F1F5F9"
TEXT_DIM    = "#94A3B8"
TEXT_FAINT  = "#64748B"
INDIGO      = "#6366F1"
INDIGO_DK   = "#4F46E5"
EMERALD     = "#10B981"
TEAL        = "#2DD4BF"
TEAL_DK     = "#0d9488"
VIOLET      = "#A78BFA"
SKY         = "#60A5FA"
AMBER       = "#FBBF24"
ROSE        = "#F87171"

EXCLUDED_LIFECYCLES = {"canceled", "cancelled", "closed", "archived",
                        "rejected", "declined"}
WB_PARALLEL_WORKERS = 5

ANIM = ft.Animation(180, ft.AnimationCurve.EASE_OUT)
ALIGN_TL = ft.Alignment(-1, -1)
ALIGN_BR = ft.Alignment(1, 1)
ALIGN_C  = ft.Alignment(0, 0)


def wo(op, color):
    return ft.Colors.with_opacity(op, color)


# ════════════════════════════════════════════════════════════════
#                        ХЕЛПЕРЫ
# ════════════════════════════════════════════════════════════════

def glass(content, radius=24, padding=22, expand=False, width=None,
          no_blur=False):
    if no_blur:
        return ft.Container(
            content=content,
            padding=ft.Padding.all(padding),
            bgcolor="#131a26",
            border=ft.Border.all(1, wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(radius),
            shadow=ft.BoxShadow(blur_radius=22, offset=ft.Offset(0, 6),
                                color=wo(0.45, "black")),
            expand=expand, width=width)
    return ft.Container(
        content=content,
        padding=ft.Padding.all(padding),
        bgcolor=wo(0.06, "white"),
        blur=ft.Blur(20, 20),
        border=ft.Border.all(1, wo(0.12, "white")),
        border_radius=ft.BorderRadius.all(radius),
        shadow=ft.BoxShadow(blur_radius=30, offset=ft.Offset(0, 8),
                            color=wo(0.35, "black")),
        expand=expand, width=width)


def attach_hover(c, base_bg, hover_bg, scale=1.012):
    def _hover(e):
        hovered = (e.data == "true")
        try:
            c.bgcolor = hover_bg if hovered else base_bg
            c.scale = scale if hovered else 1.0
            c.update()
        except Exception:
            pass
    c.on_hover = _hover
    c.animate = ANIM
    c.animate_scale = ANIM
    return c


def glass_btn(label, icon=None, on_click=None, active=False, width=None):
    row = []
    if icon is not None:
        row.append(ft.Icon(icon, size=16, color=TEXT))
    row.append(ft.Text(label, size=13, color=TEXT,
                       weight=ft.FontWeight.W_500))
    base = wo(0.10, "white") if active else wo(0.06, "white")
    hover = wo(0.16, "white")
    c = ft.Container(
        content=ft.Row(row, spacing=8, tight=True,
                       alignment=ft.MainAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=16, vertical=10),
        bgcolor=base, blur=ft.Blur(10, 10),
        border=ft.Border.all(1, wo(0.10, "white")),
        border_radius=ft.BorderRadius.all(12),
        ink=True, width=width,
        on_click=(lambda e: on_click()) if on_click else None)
    return attach_hover(c, base_bg=base, hover_bg=hover)


def gradient_btn(label, icon=None, on_click=None,
                 colors=None, glow=None, size=14, width=None, height=None):
    colors = colors or [EMERALD, TEAL]
    glow = glow or EMERALD
    row = []
    if icon is not None:
        row.append(ft.Icon(icon, size=18, color="white"))
    row.append(ft.Text(label, size=size, color="white",
                       weight=ft.FontWeight.W_600))
    c = ft.Container(
        content=ft.Row(row, spacing=10, tight=True,
                       alignment=ft.MainAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=22, vertical=13),
        gradient=ft.LinearGradient(begin=ALIGN_TL, end=ALIGN_BR, colors=colors),
        border_radius=ft.BorderRadius.all(14),
        shadow=ft.BoxShadow(blur_radius=24, offset=ft.Offset(0, 6),
                            color=wo(0.50, glow)),
        ink=True, width=width, height=height,
        on_click=(lambda e: on_click()) if on_click else None)

    def _hover(e):
        h = (e.data == "true")
        c.scale = 1.02 if h else 1.0
        c.shadow = ft.BoxShadow(
            blur_radius=36 if h else 24,
            offset=ft.Offset(0, 6),
            color=wo(0.70 if h else 0.50, glow))
        try:
            c.update()
        except Exception:
            pass
    c.on_hover = _hover
    c.animate_scale = ANIM
    return c


def pill(text, dot_color=None, active=False, on_click=None):
    row = []
    if dot_color:
        row.append(ft.Container(
            width=8, height=8, bgcolor=dot_color,
            border_radius=ft.BorderRadius.all(4)))
    row.append(ft.Text(text, size=12.5,
                       color=TEXT if active else TEXT_DIM,
                       weight=ft.FontWeight.W_500))
    base = wo(0.10, "white") if active else wo(0.04, "white")
    border_col = wo(0.22, "white") if active else wo(0.08, "white")
    c = ft.Container(
        content=ft.Row(row, spacing=8, tight=True),
        padding=ft.Padding.symmetric(horizontal=14, vertical=9),
        bgcolor=base, blur=ft.Blur(10, 10),
        border=ft.Border.all(1, border_col),
        border_radius=ft.BorderRadius.all(20),
        ink=True,
        on_click=(lambda e: on_click()) if on_click else None)
    return attach_hover(c, base_bg=base, hover_bg=wo(0.16, "white"))


def _wh_accent(wid):
    wh = WAREHOUSES.get(wid) or {}
    acc = wh.get("accent")
    if isinstance(acc, tuple) and len(acc) > 1:
        return acc[1]
    return INDIGO


def _dark_dialog(**kwargs):
    kwargs.setdefault("bgcolor", DIALOG_BG)
    kwargs.setdefault("shape",
        ft.RoundedRectangleBorder(radius=18,
            side=ft.BorderSide(1, wo(0.12, "white"))))
    return ft.AlertDialog(**kwargs)


def _dark_text_button(text, on_click, color=None):
    return ft.TextButton(text, on_click=on_click,
        style=ft.ButtonStyle(color=color or TEXT,
                             overlay_color=wo(0.10, "white")))


def _file_open(path):
    try:
        if os.name == "nt":
            os.startfile(str(path))
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


# ════════════════════════════════════════════════════════════════
#              ЧТЕНИЕ СТРАНИЦЫ FBS ИЗ ОТКРЫТОГО БРАУЗЕРА
# ════════════════════════════════════════════════════════════════

FBS_HOST = "138.124.54.180.sslip.io"
CDP_URL = "http://127.0.0.1:9222"


def _find_yandex_exe():
    la = os.environ.get("LOCALAPPDATA", "")
    pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    pf64 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    candidates = [
        Path(la) / "Yandex" / "YandexBrowser" / "Application" / "browser.exe",
        Path(pf86) / "Yandex" / "YandexBrowser" / "Application" / "browser.exe",
        Path(pf64) / "Yandex" / "YandexBrowser" / "Application" / "browser.exe",
    ]
    for c in candidates:
        try:
            if c.exists():
                return c
        except Exception:
            continue
    return None


def _cdp_alive(timeout=0.8):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 9222), timeout=timeout):
            return True
    except Exception:
        return False


def _start_browser_with_cdp():
    exe = _find_yandex_exe()
    if not exe:
        return False, "Яндекс.Браузер не найден"
    try:
        subprocess.Popen(
            [str(exe), "--remote-debugging-port=9222"],
            creationflags=getattr(subprocess,
                                  "CREATE_NEW_PROCESS_GROUP", 0))
        return True, ""
    except Exception as e:
        return False, str(e)


def read_fbs_page_from_browser(on_status=None, wait_port=25):
    def st(msg):
        if on_status:
            try: on_status(msg)
            except Exception: pass

    if not _cdp_alive():
        st("Запускаю Яндекс.Браузер с отладкой...")
        ok, err = _start_browser_with_cdp()
        if not ok:
            return None, err
        t0 = time.time()
        while time.time() - t0 < wait_port:
            if _cdp_alive():
                break
            time.sleep(0.5)
        else:
            return None, ("Порт 9222 не поднялся.\n"
                          "Если Яндекс уже открыт — закрой ВСЕ его окна "
                          "и нажми снова.")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "Playwright не установлен (pip install playwright)"

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            return None, f"CDP: {e}"

        page = None
        try:
            for ctx in browser.contexts:
                for pg in ctx.pages:
                    try:
                        if FBS_HOST in (pg.url or ""):
                            page = pg
                            break
                    except Exception:
                        continue
                if page:
                    break
        except Exception as e:
            return None, f"Не найти вкладку: {e}"

        if page is None:
            return None, ("Не нашёл вкладку FBS.\n"
                          "Открой сайт FBS в браузере, зайди в нужную "
                          "поставку и нажми «Прочитать» снова.")

        st("Раскрываю блоки «Показать»...")
        try:
            for _ in range(200):
                loc = page.locator("text=Показать")
                if loc.count() == 0:
                    break
                try:
                    loc.first.click(timeout=800)
                    time.sleep(0.15)
                except Exception:
                    break
        except Exception:
            pass

        st("Читаю текст страницы...")
        try:
            txt = page.inner_text("body")
        except Exception as e:
            return None, f"Не прочитать текст: {e}"

        try:
            browser.close()
        except Exception:
            pass

        return txt or "", None


# ════════════════════════════════════════════════════════════════
#                       ПРИЛОЖЕНИЕ
# ════════════════════════════════════════════════════════════════

class App:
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
        if self.current_platform not in ("WB", "OZON", "ZY"):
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

    def build_ui(self):
        if self.current_mode == "WRITE_OFF":
            body = self.build_write_off_body()
        elif self.current_mode == "RECEIPT":
            body = self.build_receipt_body()
        elif self.current_mode == "REVISION":
            body = self.build_revision_body()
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

    def build_write_off_body(self):
        return [
            self.build_platform_row(),
            self.build_warehouses_row(),
            self.build_selected_file_card(),
            self.build_files_card(),
            self.build_positions_card(),
        ]

    # ── header ─────────────────────────────────────────────────

    def build_header(self):
        logo = ft.Container(
            width=44, height=44,
            gradient=ft.LinearGradient(begin=ALIGN_TL, end=ALIGN_BR,
                                       colors=[INDIGO, EMERALD]),
            border_radius=ft.BorderRadius.all(13),
            alignment=ALIGN_C,
            content=ft.Icon(ft.Icons.INVENTORY_2_ROUNDED,
                            color="white", size=22),
            shadow=ft.BoxShadow(blur_radius=20, color=wo(0.55, INDIGO)))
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
            bgcolor=wo(0.05, "white"), blur=ft.Blur(10, 10),
            border=ft.Border.all(1, wo(0.10, "white")),
            border_radius=ft.BorderRadius.all(20), ink=True)
        attach_hover(wh_chip, base_bg=wo(0.05, "white"),
                     hover_bg=wo(0.12, "white"))

        avatar_char = (self.current_user or "?")[:1].upper()
        user_chip = ft.Container(
            content=ft.Row([
                ft.Container(
                    width=34, height=34,
                    gradient=ft.LinearGradient(colors=[INDIGO, EMERALD]),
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
            bgcolor=wo(0.05, "white"), blur=ft.Blur(10, 10),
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
                gradient=(ft.LinearGradient(begin=ALIGN_TL, end=ALIGN_BR,
                                            colors=[INDIGO, INDIGO_DK])
                          if active else None),
                shadow=(ft.BoxShadow(blur_radius=18, color=wo(0.45, INDIGO))
                        if active else None),
                ink=True, on_click=lambda e, f=make_click: f())
            if not active:
                attach_hover(cell, base_bg="transparent",
                             hover_bg=wo(0.08, "white"), scale=1.02)
            items.append(cell)

        return ft.Container(
            content=ft.Row(items, spacing=6),
            padding=ft.Padding.all(5),
            bgcolor=wo(0.03, "white"), blur=ft.Blur(14, 14),
            border=ft.Border.all(1, wo(0.08, "white")),
            border_radius=ft.BorderRadius.all(15))

    # ── платформа + склады ─────────────────────────────────────

    def build_platform_row(self):
        cells = []
        for key in PLATFORM_ORDER:
            active = (key == self.current_platform)

            def make_click(k=key):
                self.on_platform_change(k)

            c = ft.Container(
                content=ft.Text(PLATFORMS[key]["label"], size=12.5,
                                color=TEXT if active else TEXT_DIM,
                                weight=ft.FontWeight.W_500),
                padding=ft.Padding.symmetric(horizontal=16, vertical=9),
                bgcolor=wo(0.12, "white") if active else "transparent",
                border_radius=ft.BorderRadius.all(10),
                ink=True, on_click=lambda e, f=make_click: f())
            if not active:
                attach_hover(c, base_bg="transparent",
                             hover_bg=wo(0.06, "white"), scale=1.0)
            cells.append(c)

        seg = ft.Container(
            content=ft.Row(cells, spacing=4),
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
        pills = []
        for wid in WAREHOUSE_ORDER:
            wh = WAREHOUSES[wid]
            active = (wid == self.current_wid)
            color = _wh_accent(wid)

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

    # ── «Выбранный файл» ───────────────────────────────────────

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
            ])
        if self.dev_mode:
            actions_list.append(
                glass_btn("Остатки LIVE", ft.Icons.BAR_CHART_ROUNDED,
                          self.on_load_stocks))
        actions_list.extend([
            glass_btn("История", ft.Icons.HISTORY_ROUNDED,
                      self.on_open_history),
            glass_btn("Обновить всё", ft.Icons.AUTO_AWESOME_ROUNDED,
                      self.on_refresh_all)])

        return glass(ft.Column([
            title, ft.Container(height=4),
            ft.Row([sess_row, st_row, lock_row], spacing=22,
                   wrap=True, run_spacing=14),
            ft.Container(height=10),
            ft.Row(actions_list, spacing=10, wrap=True, run_spacing=10),
        ], spacing=6, tight=True))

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
                "ZY": "[ЗЯ]"}.get(ftype, "[FBS]")

        orders_n, orders_src, orders_tip = self._orders_info_for_file(p, ftype)
        mark_errors = 0
        try:
            processed = load_wb_processed(self.root_dir)
            for info in processed.values():
                if info.get("file") == p.name:
                    me = info.get("marking_errors")
                    if isinstance(me, int) and me > 0:
                        mark_errors = me
                    break
        except Exception:
            pass

        selected = (self.selected_file == p)
        base_bg = wo(0.12, "white") if selected else wo(0.04, "white")
        hover_bg = wo(0.16, "white")

        def click(_e, path=p):
            self.on_select_file(path)

        def delete(_e, path=p):
            self.on_delete_file(path)

        wh_badge = ft.Container()
        if wh:
            accent = _wh_accent(fwid)
            wh_badge = ft.Container(
                content=ft.Text(f"{wh['emoji']} {wh['name']}",
                                size=11, weight=ft.FontWeight.W_600,
                                color=TEXT),
                padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                bgcolor=wo(0.18, accent),
                border_radius=ft.BorderRadius.all(6))

        mark_badge = ft.Container()
        if mark_errors > 0:
            mark_badge = ft.Container(
                content=ft.Text(f"⚠ {mark_errors}", size=11,
                                weight=ft.FontWeight.W_600, color="white"),
                padding=ft.Padding.symmetric(horizontal=7, vertical=4),
                bgcolor=ROSE,
                border_radius=ft.BorderRadius.all(6),
                tooltip=f"Маркировка: ошибок {mark_errors}")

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
                on_click=delete, ink=True, tooltip="Удалить файл"),
        ], spacing=8, tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        c = ft.Container(
            content=ft.Row([
                file_chk,
                ft.Icon(ft.Icons.DESCRIPTION_ROUNDED, size=18, color=TEXT_DIM),
                wh_badge, mark_badge,
                ft.Text(f"{icon}  {p.name}", size=12, color=TEXT, expand=True),
                right_group,
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=14, vertical=10),
            bgcolor=base_bg, blur=ft.Blur(8, 8),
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
                return wid
            except Exception:
                return None
        processed = load_wb_processed(self.root_dir)
        for info in processed.values():
            if info.get("file") == path.name:
                wid = info.get("our_wid")
                if wid in WAREHOUSES:
                    return wid
        return None

    def build_positions_card(self):
        n = len(self.contents)
        total = self.total_units
        skipped = sum(len(v) for v in self.skipped.values())
        header = ft.Row([
            ft.Column([
                ft.Text("ПОЗИЦИИ К СПИСАНИЮ", size=14,
                        weight=ft.FontWeight.W_600, color=TEXT),
                ft.Text(f"{n} поз. · {total} шт. · пропущено {skipped}",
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

    def _build_skipped_block(self):
        def group(title, items, color):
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

        parts = []
        for title, key, color in [
            ("Нет ID (не в маппинге)", "no_mapping", AMBER),
            ("Нет строки в остатках", "no_csv_row", AMBER),
            ("Недостаточно остатка", "insufficient", ROSE)]:
            block = group(title, self.skipped.get(key, []), color)
            if block is not None:
                parts.append(block)
        if not parts:
            return ft.Container()
        return ft.Container(
            content=ft.Column([
                ft.Text("ПРОПУЩЕНО", size=11, color=TEXT_FAINT,
                        weight=ft.FontWeight.W_600), *parts,
            ], spacing=6, tight=True),
            padding=ft.Padding.only(top=10))

    def _pos_row(self, c):
        src = c.get("_src") or {}
        name = src.get("name", "—")
        qty = abs(c["amount"])
        item_id = c["id"]
        have = c.get("_have")
        have_txt = "" if have is None else f"ост. {have} → {c.get('_have_after', '?')}"
        return ft.Container(
            content=ft.Row([
                ft.Container(
                    content=ft.Text(str(item_id), size=11,
                                    color=TEXT, weight=ft.FontWeight.W_600),
                    padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                    bgcolor=wo(0.18, INDIGO),
                    border_radius=ft.BorderRadius.all(6), width=72),
                ft.Text(name, size=12, color=TEXT, expand=True),
                ft.Text(have_txt, size=11, color=TEXT_DIM),
                ft.Text(f"−{qty}", size=13, color=ROSE,
                        weight=ft.FontWeight.W_600, width=60),
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            bgcolor=wo(0.04, "white"),
            border_radius=ft.BorderRadius.all(8))

    # ── footer ─────────────────────────────────────────────────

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
            blur=ft.Blur(10, 10),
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
                    gradient=ft.LinearGradient(colors=[INDIGO, EMERALD]),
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

        send = gradient_btn(
            "СОЗДАТЬ СПИСАНИЕ",
            icon=ft.Icons.PLAY_ARROW_ROUNDED,
            on_click=self.on_send,
            colors=[EMERALD, TEAL], glow=EMERALD, size=15, height=56)

        return ft.Container(
            content=glass(ft.Row([
                send, ft.Container(width=18),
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

        dlg = _dark_dialog(
            modal=True,
            title=ft.Text(title, size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=width),
            actions=[
                _dark_text_button("Отмена", close, color=TEXT_DIM),
                _dark_text_button(ok_text, ok, color=ok_color)],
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
                    gradient=ft.LinearGradient(
                        colors=([INDIGO, EMERALD] if not is_dev
                                else [AMBER, "#F97316"])),
                    border_radius=ft.BorderRadius.all(14),
                    alignment=ALIGN_C,
                    content=ft.Icon(icon, size=26, color="white"),
                    shadow=ft.BoxShadow(blur_radius=18,
                        color=wo(0.45, AMBER if is_dev else INDIGO))),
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
        dlg = _dark_dialog(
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

    # ── обработчики общие ──────────────────────────────────────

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

    def on_refresh(self):
        self.invalidate_session()
        self.recompute()
        self.rebuild()
        self.set_status("Обновлено", EMERALD)

    def on_refresh_all(self):
        self.invalidate_session()
        self._stocks = {}
        self.recompute()
        self.rebuild()
        self.set_status("Обновлено всё", EMERALD)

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

    def _pick_files_async(self, extensions, on_result,
                          allow_multiple=True):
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

    def on_open_dev_menu(self):
        if not self.dev_mode:
            self._show_pin_dialog()
            return

        def open_folder(path):
            try:
                path.mkdir(parents=True, exist_ok=True)
                _file_open(path)
                self._pop_dialog()
            except Exception as e:
                self.set_status(f"Не открыть: {e}", ROSE)

        def edit_file(name):
            f = self.root_dir / name
            try:
                if not f.exists():
                    f.write_text("", encoding="utf-8")
                _file_open(f)
                self._pop_dialog()
            except Exception as e:
                self.set_status(f"Не открыть: {e}", ROSE)

        def clear_wb_log():
            save_wb_processed(self.root_dir, {})
            self.set_status("Журнал WB очищен", AMBER)
            self._pop_dialog()

        def exit_dev():
            self.dev_mode = False
            self.current_user = None
            self._pop_dialog()
            self.rebuild()
            self._show_profile_dialog()

        content = ft.Column([
            ft.Text("Папки", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.ElevatedButton("incoming",
                    on_click=lambda e: open_folder(self.root_dir / "incoming")),
                ft.ElevatedButton("processed",
                    on_click=lambda e: open_folder(
                        self.root_dir / "incoming" / "processed")),
                ft.ElevatedButton("logs",
                    on_click=lambda e: open_folder(self.root_dir / "logs")),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Text("Файлы", size=12, color=TEXT_FAINT,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.ElevatedButton("credentials.txt",
                    on_click=lambda e: edit_file("credentials.txt")),
                ft.ElevatedButton("wb_cookie.txt",
                    on_click=lambda e: edit_file("wb_cookie.txt")),
                ft.ElevatedButton("user_mapping.json",
                    on_click=lambda e: edit_file("user_mapping.json")),
                ft.ElevatedButton("settings.json",
                    on_click=lambda e: edit_file("settings.json")),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Text("Сброс", size=12, color=ROSE,
                    weight=ft.FontWeight.W_600),
            ft.Row([
                ft.ElevatedButton("Кэш сессии",
                    on_click=lambda e: (self.invalidate_session(),
                        self.set_status("Кэш сброшен", AMBER),
                        self._pop_dialog())),
                ft.ElevatedButton("Кэш остатков",
                    on_click=lambda e: (self._stocks.clear(),
                        self.set_status("Остатки сброшены", AMBER),
                        self._pop_dialog())),
                ft.ElevatedButton("Журнал WB",
                    on_click=lambda e: clear_wb_log()),
            ], spacing=8, wrap=True, run_spacing=8),
            ft.Divider(height=1, color=wo(0.10, "white")),
            ft.Row([
                ft.ElevatedButton("Выйти из dev-режима",
                    on_click=lambda e: exit_dev(),
                    style=ft.ButtonStyle(bgcolor=ROSE, color="white")),
            ], spacing=8),
        ], spacing=12, tight=True)

        dlg = _dark_dialog(
            modal=True,
            title=ft.Text("⚙  Dev-меню", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(content=content, width=540),
            actions=[_dark_text_button("Закрыть",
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
                self.page.run_task(self._async_status,
                                   f"Каталог: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return
            stocks = {}
            for it in cat or []:
                try:
                    stocks[int(it["id"])] = int(it.get("amount") or 0)
                except Exception:
                    continue
            self._stocks[wid] = stocks
            self.page.run_task(self._stocks_loaded, wid, len(stocks))

        threading.Thread(target=worker, daemon=True).start()

    async def _stocks_loaded(self, wid, n):
        self.set_status(f"Остатки {WAREHOUSES[wid]['name']}: {n} SKU",
                        EMERALD)
        self.recompute()
        self.rebuild()
        await self._set_progress(False)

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
        if self.current_platform == "OZON":
            self.set_status("Забор WB недоступен на Ozon", AMBER)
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
            border_radius=ft.BorderRadius.all(10),
            ink=True,
            on_click=lambda e: self._open_calendar(
                lambda dt: self._set_date_field(date_f, dt)),
            tooltip="Календарь")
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
        title = "Забрать WB поставки" + (f" · {store_label}" if store_label else "")

        self._dialog(title,
            ft.Column([
                ft.Text("Пусто — все активные поставки.\n"
                        "Параллельно, 5 потоков.",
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
            active = [s for s in supplies
                      if (s.get("lifecycle") or "").lower()
                      not in EXCLUDED_LIFECYCLES]
            if date_filter != "all":
                active = [s for s in active
                          if (s.get("createdAt") or "")[:10] == date_filter]
            if store_filter:
                active = [s for s in active
                          if str(s.get("storeOid", "")) == str(store_filter)]

            processed = load_wb_processed(self.root_dir)
            new_supplies = ([s for s in active if s.get("id") not in processed]
                            if only_new else active)

            if not new_supplies:
                self.page.run_task(self._async_status,
                                   f"Поставок нет (активных: {len(active)})",
                                   AMBER)
                self.page.run_task(self._set_progress, False)
                return

            self.page.run_task(self._async_status,
                               f"Скачиваю {len(new_supplies)} шт...", INDIGO)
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
                    return None, f"{sid}: магазин {store_oid}", sid
                fname = wb_format_filename(s)
                target = incoming / fname
                try:
                    wb_download_supply(cookie, store_oid, sid, target)
                except Exception as e:
                    return None, f"{sid}: {str(e)[:80]}", sid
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
                        errs.append(f"future: {e}")
                        continue
                    with lock:
                        counter["done"] += 1
                        done = counter["done"]
                    if result is None:
                        errs.append(err)
                    else:
                        d = result["detail"]
                        processed[result["sid"]] = {
                            "downloaded_at": datetime.now().strftime(
                                "%Y-%m-%d %H:%M:%S"),
                            "store": result["store"],
                            "our_wid": result["our_wid"],
                            "file": result["file"],
                            "orders_count": d.get("orders_count"),
                            "assembled_count": d.get("assembled_count"),
                            "marking_required": d.get("marking_required"),
                            "marking_ready": d.get("marking_ready"),
                            "marking_errors": int(
                                d.get("marking_errors") or 0),
                            "problem_orders": d.get("problem_orders") or [],
                        }
                        ok += 1
                        self.page.run_task(self._async_status,
                            f"Скачано {done}/{len(new_supplies)}: "
                            f"{result['file']}", INDIGO)

            save_wb_processed(self.root_dir, processed)
            msg = f"Забрано: {ok}/{len(new_supplies)}"
            if errs:
                msg += f" · ошибок {len(errs)} · {errs[0]}"
            self.page.run_task(self._async_status, msg,
                               EMERALD if ok else ROSE)
            self.page.run_task(self._after_fetch)

        threading.Thread(target=worker, daemon=True).start()

    async def _after_fetch(self):
        self.rebuild()
        await self._set_progress(False)

    # ═══════════════════════════════════════════════════════════
    #       ЗАБОР OZON ИЗ БРАУЗЕРА / БУФЕРА + РАЗВОРОТ НАБОРОВ
    # ═══════════════════════════════════════════════════════════

    def on_fetch_ozon(self):
        paste_f = ft.TextField(
            label="Текст со страницы поставки",
            multiline=True, min_lines=10, max_lines=16,
            text_size=11,
            hint_text="Можно Ctrl+V вручную, но проще — кнопка ниже.",
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        err_lbl = ft.Text("", size=11, color=ROSE)
        preview_lbl = ft.Text("", size=11, color=TEXT_DIM)
        status_lbl = ft.Text("", size=11, color=SKY)

        def do_read_browser():
            status_lbl.value = "Подключаюсь к браузеру..."
            err_lbl.value = ""
            try:
                status_lbl.update()
                err_lbl.update()
            except Exception:
                pass

            def worker():
                def on_st(s):
                    self.page.run_task(self._ozon_read_status,
                                       status_lbl, s)
                try:
                    txt, err = read_fbs_page_from_browser(on_status=on_st)
                except Exception as e:
                    txt, err = None, str(e)
                if err:
                    self.page.run_task(self._ozon_read_status,
                                       status_lbl, f"Ошибка: {err}",
                                       ROSE)
                    return
                self.page.run_task(self._ozon_read_done,
                                   paste_f, txt, status_lbl,
                                   err_lbl, preview_lbl)

            threading.Thread(target=worker, daemon=True).start()

        def do_parse():
            text = paste_f.value or ""
            if not text.strip():
                err_lbl.value = "Поле пустое"
                try: err_lbl.update()
                except Exception: pass
                return
            items = self._parse_ozon_page_text(text)
            if not items:
                err_lbl.value = ("Не нашёл позиций. Убедись, что текст "
                                 "содержит блок «Мой склад».")
                try: err_lbl.update()
                except Exception: pass
                return
            self._ozon_show_preview(items, preview_lbl)
            self._ozon_apply_parsed(items)
            return True

        def go(_e=None):
            if paste_f.value and paste_f.value.strip():
                do_parse()
                return True
            err_lbl.value = ("Нажми «Прочитать из браузера» "
                             "или вставь текст вручную")
            try: err_lbl.update()
            except Exception: pass
            return False

        self._dialog(
            "Забрать Ozon",
            ft.Column([
                ft.Text("1. Открой поставку Ozon на сайте FBS в браузере\n"
                        "2. Нажми «Прочитать из браузера»\n"
                        "Программа сама раскроет составы и прочитает "
                        "страницу.",
                        size=11, color=TEXT_DIM),
                ft.Row([
                    gradient_btn("📥  Прочитать из браузера",
                                 ft.Icons.DOWNLOAD_ROUNDED,
                                 do_read_browser,
                                 colors=[SKY, "#0ea5e9"],
                                 glow=SKY, size=13),
                    ft.Container(expand=True),
                ], spacing=10),
                status_lbl,
                paste_f,
                err_lbl,
                preview_lbl,
            ], spacing=10, tight=True),
            go, ok_text="Распарсить", ok_color=SKY, width=900)

    async def _ozon_read_status(self, lbl, text, color=SKY):
        try:
            lbl.value = text
            lbl.color = color
            lbl.update()
        except Exception:
            pass
        await asyncio.sleep(0)

    async def _ozon_read_done(self, paste_f, text, status_lbl,
                               err_lbl, preview_lbl):
        try:
            paste_f.value = text
            paste_f.update()
        except Exception:
            pass
        items = self._parse_ozon_page_text(text)
        if not items:
            try:
                status_lbl.value = ("Прочитал, но позиций не нашёл. "
                                    "Похоже, вкладка не та.")
                status_lbl.color = AMBER
                status_lbl.update()
            except Exception:
                pass
            return
        self._ozon_show_preview(items, preview_lbl)
        try:
            status_lbl.value = ("Прочитано. Нажми «Распарсить», "
                                "чтобы применить к позициям.")
            status_lbl.color = EMERALD
            status_lbl.update()
        except Exception:
            pass

    def _ozon_show_preview(self, items, preview_lbl):
        bundles = [it for it in items
                   if it.get("is_bundle") and it.get("components")]
        bundles_empty = [it for it in items
                         if it.get("is_bundle")
                         and not it.get("components")]
        total = sum(it["qty"] for it in items
                    if not it.get("cancelled"))
        preview_lines = []
        for it in items[:6]:
            if it.get("cancelled"):
                preview_lines.append(
                    f"· {it['name'][:52]} × {it['qty']} (отменён)")
            elif it.get("is_bundle") and it.get("components"):
                preview_lines.append(
                    f"· {it['name'][:52]} × {it['qty']} "
                    f"→ {len(it['components'])} комп.")
            elif it.get("is_bundle"):
                preview_lines.append(
                    f"· {it['name'][:52]} × {it['qty']} "
                    f"(состав НЕ раскрыт)")
            else:
                preview_lines.append(
                    f"· {it['name'][:52]} × {it['qty']}")
        if len(items) > 6:
            preview_lines.append(f"· … и ещё {len(items)-6}")
        preview_lbl.value = (
            f"Найдено: {len(items)} шт · {total} ед."
            + (f" · наборов: {len(bundles)}" if bundles else "")
            + (f" · не раскрыто: {len(bundles_empty)}"
               if bundles_empty else "")
            + "\n\n" + "\n".join(preview_lines))
        try: preview_lbl.update()
        except Exception: pass

    # ─────────────────────────────────────────────────────────

    def _parse_ozon_page_text(self, text: str) -> list:
        import re
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        markers = [m.start() for m in
                   re.finditer(r"(?m)^\s*Мой\s+склад\s*$", text)]
        if not markers:
            return []

        items = []
        for i, start in enumerate(markers):
            end = markers[i + 1] if i + 1 < len(markers) else len(text)
            block = text[start:end]
            lines = [ln.strip() for ln in block.split("\n")]

            name = None
            for ln in lines[1:]:
                if ln:
                    name = ln
                    break
            if not name:
                continue

            cancelled = bool(re.search(r"(?mi)^\s*Отменён\s*$", block))

            qty = None
            for j in range(len(lines) - 1):
                if re.fullmatch(r"\d+", lines[j]) and \
                   re.fullmatch(r"шт\.?", lines[j + 1]):
                    qty = int(lines[j])
                    break
            if qty is None:
                m = re.search(r"(?m)^\s*(\d+)\s*шт\.?", block)
                if m:
                    qty = int(m.group(1))
            if qty is None or qty <= 0:
                qty = 1

            art = ""
            for ln in lines:
                m = re.match(r"^([A-ZА-Я0-9\-_]+)\s*·\s*EAN-?13", ln)
                if m:
                    art = m.group(1).strip()
                    break

            is_bundle = bool(re.search(
                r"Как\s+собрать\s*·\s*\d+\s*компонент",
                block, re.IGNORECASE))
            components = self._parse_bundle_components(block) if is_bundle else []

            items.append({
                "name": name, "qty": qty, "article": art,
                "cancelled": cancelled,
                "is_bundle": is_bundle, "components": components})

        return items

    def _parse_bundle_components(self, block: str) -> list:
        import re
        m = re.search(r"состав\s+списания\s*\n\s*(?:Показать\s*\n\s*)?"
                      r"Как\s+собрать\s*\n\s*(?:Зафиксировано\s+при\s+"
                      r"списании\s*\n)?",
                      block, re.IGNORECASE)
        if not m:
            m = re.search(
                r"Как\s+собрать\s*\n\s*"
                r"(?:Зафиксировано\s+при\s+списании\s*\n)?",
                block, re.IGNORECASE)
        if not m:
            return []

        tail = block[m.end():]
        stop = re.search(
            r"(?m)^\s*(?:Показать|Печатать|Проверить|КИЗ\s+не|Убрать|"
            r"Отгрузить\s+до|Склад\s+отгрузки|Доставка)\b",
            tail)
        if stop:
            tail = tail[:stop.start()]

        comps = []
        pattern = re.compile(
            r"(?m)^([^\n]+?)\s*\n"
            r"([A-ZА-Я0-9\-_]+)\s*·\s*(\d+)\s+на\s+набор\s*\n"
            r"(\d+)\s*шт\.?"
        )
        for mm in pattern.finditer(tail):
            cname = mm.group(1).strip()
            cart = mm.group(2).strip()
            per_set = int(mm.group(3))
            cqty = int(mm.group(4))
            if len(cname) < 2:
                continue
            comps.append({
                "name": cname,
                "qty": cqty * per_set,
                "article": cart,
            })
        return comps

    def _match_ozon_item(self, wid: int, name: str, art: str):
        from write_off_mappings import (
            NAME_MAPPING, OZON_MAPPING, WAREHOUSE_MAPPING,
        )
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
        name_map = NAME_MAPPING.get(wid, {}) or {}
        v = name_map.get(name)
        if v is not None:
            try:
                return int(v), "NAME_MAPPING"
            except Exception:
                pass
        if art:
            if self.current_platform == "OZON":
                art_map = OZON_MAPPING.get(wid, {}) or {}
            else:
                art_map = WAREHOUSE_MAPPING.get(wid, {}) or {}
            v = art_map.get(art)
            if v is not None:
                try:
                    return int(v), "арт-маппинг"
                except Exception:
                    pass
        return None, ""

    def _ozon_apply_parsed(self, items: list):
        wid = self.current_wid
        matched = []
        unmatched = []
        skipped = []
        bundles_empty = []

        for it in items:
            name = it["name"]
            qty = it["qty"]
            art = it.get("article") or ""
            if it.get("cancelled"):
                skipped.append(name)
                continue
            if it.get("is_bundle"):
                comps = it.get("components") or []
                if not comps:
                    bundles_empty.append(name)
                    iid, src = self._match_ozon_item(wid, name, art)
                    if iid is None:
                        unmatched.append((name, qty, art))
                    else:
                        matched.append((name, qty, iid, src))
                    continue
                for c in comps:
                    cname = c["name"]
                    cqty = c["qty"] * qty
                    cart = c.get("article") or ""
                    cid, csrc = self._match_ozon_item(wid, cname, cart)
                    if cid is None:
                        unmatched.append((cname, cqty, cart))
                    else:
                        matched.append((cname, cqty, cid, csrc))
            else:
                iid, src = self._match_ozon_item(wid, name, art)
                if iid is None:
                    unmatched.append((name, qty, art))
                else:
                    matched.append((name, qty, iid, src))

        by_id = {c["id"]: c for c in self.contents}
        for name, qty, iid, _src in matched:
            if iid in by_id:
                cur = by_id[iid]
                cur["amount"] = cur["amount"] - qty
                cur["_src"]["name"] = name
            else:
                new_c = {
                    "id": iid, "amount": -qty,
                    "_src": {"name": name, "qty": qty,
                             "article": "", "shk": ""},
                    "_have": None, "_have_after": None,
                }
                self.contents.append(new_c)
                by_id[iid] = new_c

        self.total_units = sum(abs(x["amount"]) for x in self.contents)
        try:
            self._save_current_edits()
        except Exception:
            pass
        self.rebuild()

        parts = [f"Ozon: {len(matched)}/{len(matched)+len(unmatched)}"]
        if bundles_empty:
            parts.append(f"наборов без состава: {len(bundles_empty)}")
        if skipped:
            parts.append(f"отменённых: {len(skipped)}")
        self.set_status(" · ".join(parts),
                        EMERALD if not unmatched else AMBER)

        if unmatched or bundles_empty:
            preview_lines = []
            if unmatched:
                preview_lines.append("Без ID (добавь во вкладке Маппинг):")
                for n, q, a in unmatched[:25]:
                    preview_lines.append(
                        f"  · {n[:60]}  × {q}  ({a or '—'})")
                if len(unmatched) > 25:
                    preview_lines.append(f"  · … и ещё {len(unmatched)-25}")
            if bundles_empty:
                if preview_lines:
                    preview_lines.append("")
                preview_lines.append("Не раскрыт состав набора:")
                for n in bundles_empty[:10]:
                    preview_lines.append(f"  · {n[:70]}")

            self._dialog("Ozon: есть замечания",
                ft.Column([
                    ft.Text(f"Распознано: {len(matched)}",
                            size=12, color=EMERALD),
                    ft.Text(f"Без ID: {len(unmatched)}",
                            size=12, color=AMBER),
                    (ft.Text(f"Наборов без состава: {len(bundles_empty)}",
                             size=12, color=AMBER)
                     if bundles_empty else ft.Container()),
                    ft.Text(f"Отменённых (пропущено): {len(skipped)}",
                            size=12, color=TEXT_DIM),
                    ft.Container(height=6),
                    ft.Container(
                        content=ft.Column([
                            ft.Text(line, size=11, color=TEXT,
                                    selectable=True)
                            for line in preview_lines
                        ], spacing=2, tight=True),
                        padding=10, bgcolor=wo(0.04, "white"),
                        border_radius=ft.BorderRadius.all(8),
                        height=300),
                ], spacing=6, tight=True),
                on_ok=lambda: True,
                ok_text="Понятно", ok_color=INDIGO, width=720)

    # ── история / добавить / батч / send ──────────────────────

    def on_open_history(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return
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
            self.set_status("История пуста", TEXT_DIM)
            return
        rows = []
        for raw in txs[:60]:
            try:
                v = _history_tx_to_view(raw)
            except Exception:
                continue
            badge_color = EMERALD if v["done"] else AMBER
            rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(f"#{v['id']}", size=11, color=TEXT,
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                        bgcolor=wo(0.22, INDIGO),
                        border_radius=ft.BorderRadius.all(5), width=72),
                    ft.Text(v["invoice"][:40], size=12, color=TEXT,
                            expand=True),
                    ft.Text(v["warehouse"], size=11, color=TEXT_DIM),
                    ft.Text(f"{v['total_items']} поз / {v['total_units']} шт",
                            size=11, color=TEXT_DIM),
                    ft.Text(v["dt"].strftime("%d.%m %H:%M"),
                            size=11, color=TEXT_FAINT),
                    ft.Container(
                        content=ft.Text(v["state_str"], size=10,
                                        color="#0B0F19",
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(
                            horizontal=6, vertical=2),
                        bgcolor=badge_color,
                        border_radius=ft.BorderRadius.all(4)),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                bgcolor=wo(0.05, "white"),
                border=ft.Border.all(1, wo(0.06, "white")),
                border_radius=ft.BorderRadius.all(8)))

        dlg = _dark_dialog(
            modal=True,
            title=ft.Text(f"📜  История транзакций ({len(txs)})",
                          size=16, weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                width=820, height=560,
                content=ft.Column(rows, spacing=4,
                                  scroll=ft.ScrollMode.AUTO)),
            actions=[_dark_text_button("Закрыть",
                                       lambda e: self._pop_dialog(),
                                       color=TEXT)])
        self._show_dialog(dlg)

    def on_add_item(self):
        if not self.selected_file and self.current_platform != "OZON":
            self.set_status("Сначала выбери файл", AMBER)
            return
        id_f = ft.TextField(label="ID", hint_text="379",
            text_size=14, keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        qty_f = ft.TextField(label="Кол-во", value="1",
            text_size=14, keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)

        def add():
            raw_id = (id_f.value or "").strip()
            raw_qty = (qty_f.value or "").strip()
            if not raw_id.isdigit():
                self.set_status("ID должен быть числом", ROSE)
                return False
            try:
                qty = int(raw_qty)
                if qty <= 0:
                    raise ValueError
            except Exception:
                self.set_status("Количество > 0", ROSE)
                return False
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
                "_manual": True, "_have": None, "_have_after": None})
            self.total_units = sum(abs(x["amount"]) for x in self.contents)
            self.rebuild()
            self.set_status(f"Добавлено ID {iid} × {qty}", EMERALD)
            return True

        self._dialog("Добавить позицию",
                     ft.Column([id_f, qty_f], spacing=12, tight=True),
                     add, ok_text="Добавить")

    def on_batch_send(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return
        if not self._selected_files:
            self.set_status("Ни один файл не выбран", AMBER)
            return
        incoming = self.root_dir / "incoming"
        selected_paths = [incoming / n for n in self._selected_files
                          if (incoming / n).exists()]
        if not selected_paths:
            self.set_status("Файлы не найдены", ROSE)
            return

        def go(_e=None):
            self._pop_dialog()
            self._batch_send_run(selected_paths)

        dlg = _dark_dialog(
            modal=True,
            title=ft.Text("Списать выбранные?", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Text(
                f"Файлов: {len(selected_paths)}\n"
                f"Склад: {WAREHOUSES[self.current_wid]['name']}",
                color=TEXT),
            actions=[
                _dark_text_button("Отмена",
                                  lambda e: self._pop_dialog(),
                                  color=TEXT_DIM),
                _dark_text_button("Списать", go, color=EMERALD)])
        self._show_dialog(dlg)

    def _batch_send_run(self, paths):
        wid = self.current_wid
        wh = WAREHOUSES[wid]
        session = self.session
        platform = self.current_platform
        self.set_status(f"Пакет: 0/{len(paths)}", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            ok_count = 0
            errs = []
            for i, p in enumerate(paths, 1):
                try:
                    ftype = detect_file_type(p)
                    contents, _, _ = compute_positions_for_file(
                        p, ftype, wid, stocks=None,
                        platform=platform, catalog=None)
                    if not contents:
                        errs.append(f"{p.name}: нет позиций")
                        continue
                    invoice = _invoice_base_from_filename(p.stem)
                    payload = [{"id": int(c["id"]),
                                "amount": int(c["amount"])} for c in contents]
                    ok, err, _ = _do_post_transaction(
                        session, self.root_dir, wid,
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
                        base = sanitize_filename(p.stem)
                        target = (proc /
                                  f"N{n} - "
                                  f"{datetime.now().strftime('%d.%m.%Y')} "
                                  f"{base} ({invoice}){p.suffix}")
                        shutil.move(str(p), str(target))
                    except Exception as e:
                        print(f"[batch archive] {e}")
                    ok_count += 1
                    self.page.run_task(self._async_status,
                        f"Пакет: {i}/{len(paths)} — {p.name}", INDIGO)
                except Exception as e:
                    errs.append(f"{p.name}: {e}")
            msg = f"Готово: {ok_count}/{len(paths)}"
            if errs:
                msg += f" · ошибок {len(errs)}"
            self.page.run_task(self._async_status, msg,
                               EMERALD if ok_count else ROSE)
            self.page.run_task(self._after_batch)

        threading.Thread(target=worker, daemon=True).start()

    async def _after_batch(self):
        self._selected_files.clear()
        self.rebuild()
        await self._set_progress(False)

    def recompute(self):
        if not self.selected_file:
            self.contents = []
            self.total_units = 0
            return
        stocks = self._stocks.get(self.current_wid)
        try:
            contents, skipped, total = compute_positions_for_file(
                self.selected_file,
                self.selected_file_type or detect_file_type(self.selected_file),
                self.current_wid, stocks=stocks,
                platform=self.current_platform, catalog=None)
        except Exception as e:
            self.set_status(f"Ошибка разбора: {e}", ROSE)
            return
        if contents is None:
            self.contents = []
            self.total_units = 0
            return
        self.contents = contents
        self.skipped = skipped
        self.total_units = total

    def _current_invoice_label(self):
        if self.selected_file:
            try:
                return _invoice_base_from_filename(self.selected_file.stem)
            except Exception:
                pass
        if self.current_platform == "OZON":
            return f"Ozon {datetime.now().strftime('%d.%m.%Y %H:%M')}"
        return "manual"

    def on_send(self):
        if not self.session_ok():
            self.set_status("Нет активной сессии. Войдите.", ROSE)
            return
        if not self.contents:
            self.set_status("Нет позиций к списанию", AMBER)
            return
        if not self.selected_file and self.current_platform != "OZON":
            self.set_status("Не выбран файл", AMBER)
            return

        def do_send(_e=None):
            self._pop_dialog()
            self._send_thread()

        confirm_dlg = _dark_dialog(
            modal=True,
            title=ft.Text("Создать списание?", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Text(
                f"Склад: {WAREHOUSES[self.current_wid]['name']}\n"
                f"Позиций: {len(self.contents)}\n"
                f"Единиц: {self.total_units}\n"
                f"Накладная: {self._current_invoice_label()}",
                color=TEXT),
            actions=[
                _dark_text_button("Отмена",
                                  lambda e: self._pop_dialog(),
                                  color=TEXT_DIM),
                _dark_text_button("Создать", do_send, color=EMERALD)])
        self._show_dialog(confirm_dlg)

    def _send_thread(self):
        wid = self.current_wid
        wh = WAREHOUSES[wid]
        if self.selected_file:
            invoice = _invoice_base_from_filename(self.selected_file.stem)
        elif self.current_platform == "OZON":
            invoice = f"Ozon {datetime.now().strftime('%d.%m.%Y %H:%M')}"
        else:
            invoice = "manual"

        contents_payload = [{"id": int(c["id"]), "amount": int(c["amount"])}
                            for c in self.contents]
        self.set_status("Отправляю списание...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                ok, err, payload = _do_post_transaction(
                    self.session, self.root_dir, wid,
                    contents_payload, invoice, self.current_platform)
            except Exception as e:
                ok, err, payload = False, str(e), None
            if not ok:
                self.page.run_task(self._async_status,
                                   err or "Ошибка", ROSE)
                self.page.run_task(self._set_progress, False)
                return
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
                        "total_items": len(self.contents),
                        "total_units": self.total_units,
                    }, ensure_ascii=False, indent=2), encoding="utf-8")
                if self.selected_file and self.selected_file.exists():
                    processed_dir = (self.root_dir / "incoming" / "processed"
                                     / wh["folder"] / today)
                    processed_dir.mkdir(parents=True, exist_ok=True)
                    n = get_next_number(processed_dir)
                    base = sanitize_filename(self.selected_file.stem)
                    target = (processed_dir /
                              f"N{n} - "
                              f"{datetime.now().strftime('%d.%m.%Y')} "
                              f"{base} ({invoice}){self.selected_file.suffix}")
                    shutil.move(str(self.selected_file), str(target))
                update_summary(
                    self.root_dir, wh, wid, invoice,
                    self.selected_file, invoice,
                    self.contents, self.current_platform)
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

    # ═══════════════════════════════════════════════════════════
    #                        ПРИЁМКА
    # ═══════════════════════════════════════════════════════════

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
                      lambda: _file_open(get_name_mapping_file(self.root_dir))),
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
                    ft.Text("Нет загруженных накладных",
                            size=13, color=TEXT_FAINT),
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
                content=ft.Text("За сегодня приёмок нет",
                                size=12, color=TEXT_FAINT))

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
        active_items = [it for it in doc.items if it.enabled]
        matched = sum(1 for it in active_items if it.has_match)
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

        items_col = ft.Column([
            self._receipt_item_line(doc, it) for it in doc.items
        ], spacing=3, tight=True)

        err_block = ft.Container()
        if doc.errors:
            err_block = ft.Container(
                content=ft.Column([
                    ft.Text(f"⚠ {e}", size=10, color=ROSE)
                    for e in doc.errors], spacing=2, tight=True),
                padding=ft.Padding.only(top=6))

        footer = ft.Row([
            ft.Text(f"готово {matched}/{len(active_items)}"
                    if active_items else "нет позиций", size=11,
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
            it.enabled = bool(v)
            self.rebuild()

        def on_id_change(val):
            raw = (val or "").strip()
            if raw == "":
                it.match_id = None
                it.match_src = ""
                return
            if not raw.isdigit():
                return
            it.match_id = int(raw)
            it.match_src = "ручн"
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
                ft.Text(mark_txt, size=11, color=mark_col,
                        width=42, weight=ft.FontWeight.W_600),
                id_entry,
                ft.Container(
                    content=ft.Icon(ft.Icons.SEARCH_ROUNDED,
                                    size=14, color=TEXT),
                    width=34, height=34, alignment=ALIGN_C,
                    bgcolor=wo(0.10, VIOLET),
                    border_radius=ft.BorderRadius.all(8),
                    on_click=open_picker, ink=True, tooltip="Каталог"),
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
                            AMBER)
            return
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
                it.match_id = int(cc["id"])
                it.match_src = "ручн"
                set_name_id(self.root_dir, it.name, int(cc["id"]))
                self._pop_dialog()
                self.rebuild()
            rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(f"ID {c['id']}", size=11,
                                        color=TEXT,
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8,
                                                     vertical=3),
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
            rows = [ft.Text("Совпадений не найдено", size=11,
                            color=TEXT_DIM)]
        dlg = _dark_dialog(
            modal=True,
            title=ft.Text("Выбор ID из каталога", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(width=680, height=520,
                content=ft.Column(rows, spacing=4,
                                  scroll=ft.ScrollMode.AUTO)),
            actions=[_dark_text_button("Закрыть",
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
            if not files:
                return
            added = 0
            for f in files:
                p = Path(f.path)
                if p.suffix.lower() not in (".pdf", ".xls", ".xlsx"):
                    continue
                try:
                    doc = parse_receipt(p)
                    resolve_doc(doc, threshold=self._receipt_threshold)
                    self._receipt_docs.append(doc)
                    added += 1
                except Exception as e:
                    print(f"[receipt] {p.name}: {e}")
            self.rebuild()
            self.set_status(f"Загружено: {added}", EMERALD)
        self._pick_files_async(["pdf", "xls", "xlsx"], handler)

    def on_receipt_refresh_catalogs(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return
        self.set_status("Тяну каталоги...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                res = refresh_all_catalogs(self.session, wids=(9, 7, 8, 5))
                save_catalog_cache(self.root_dir)
            except Exception as e:
                self.page.run_task(self._async_status,
                                   f"Каталог: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return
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
                self.set_status("Нужно число", ROSE)
                return False
            set_counter(self.root_dir, int(raw) - 1)
            self.set_status(f"Следующий № {raw}", EMERALD)
            self.rebuild()
            return True

        self._dialog("Счётчик приёмок",
                     ft.Column([field], spacing=10, tight=True), save)

    def on_receipt_clear(self):
        if not self._receipt_docs:
            self.set_status("Список пуст", AMBER)
            return
        self._receipt_docs = []
        self.rebuild()
        self.set_status("Очищено", EMERALD)

    def on_receipt_history(self):
        try: rows = receipt_scan_all(self.root_dir)
        except Exception as e:
            self.set_status(f"История: {e}", ROSE)
            return
        if not rows:
            self.set_status("История пуста", TEXT_DIM)
            return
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
        dlg = _dark_dialog(
            modal=True,
            title=ft.Text(f"📜  История приёмок ({len(rows)})",
                          size=16, weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(width=820, height=560,
                content=ft.Column(ui_rows, spacing=4,
                                  scroll=ft.ScrollMode.AUTO)),
            actions=[_dark_text_button("Закрыть",
                                       lambda e: self._pop_dialog(),
                                       color=TEXT)])
        self._show_dialog(dlg)

    def on_receipt_export(self, doc):
        try:
            out = export_receipt_to_xls(doc, self.root_dir / "incoming")
            self.set_status(f"Экспорт: {out.name}", EMERALD)
            try: _file_open(out)
            except Exception: pass
        except Exception as e:
            self.set_status(f"Экспорт: {e}", ROSE)

    def on_receipt_send_selected(self):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return
        selected = [d for d in self._receipt_docs if d.is_ready and d.items]
        if not selected:
            self.set_status("Нет готовых документов", AMBER)
            return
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
            self._pop_dialog()
            self._receipt_send_run(selected, preview)

        dlg = _dark_dialog(
            modal=True,
            title=ft.Text("Оформить приёмку?", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Text("\n".join(lines), color=TEXT),
            actions=[
                _dark_text_button("Отмена",
                                  lambda e: self._pop_dialog(),
                                  color=TEXT_DIM),
                _dark_text_button("Оформить", go, color=EMERALD)])
        self._show_dialog(dlg)

    def _receipt_send_run(self, docs, preview):
        session = self.session
        self.set_status("Отправляю...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            ok = 0
            errs = []
            done = set()
            for (doc, (num, _dup)) in zip(docs, preview):
                try:
                    active = [it for it in doc.items if it.enabled]
                    okc, msg, resp, log = send_document(
                        session, self.root_dir, doc, active,
                        force_number=num)
                    if okc:
                        ok += 1
                        done.add(id(doc))
                    else:
                        errs.append(msg[:80])
                except Exception as e:
                    errs.append(f"{doc.path.name}: {e}")
            self._receipt_docs = [d for d in self._receipt_docs
                                  if id(d) not in done]
            msg = f"Отправлено: {ok}/{len(docs)}"
            if errs:
                msg += f" · ошибок {len(errs)} · {errs[0]}"
            self.page.run_task(self._async_status, msg,
                               EMERALD if ok else ROSE)
            self.page.run_task(self._after_receipt_send)

        threading.Thread(target=worker, daemon=True).start()

    async def _after_receipt_send(self):
        self.rebuild()
        await self._set_progress(False)

    # ═══════════════════════════════════════════════════════════
    #                        РЕВИЗИЯ
    # ═══════════════════════════════════════════════════════════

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
                      lambda: _file_open(revision_dir(self.root_dir))),
            glass_btn("Сводные", ft.Icons.FOLDER_OPEN_ROUNDED,
                      lambda: _file_open(summary_dir(self.root_dir))),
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
            self.set_status("Нет сессии", ROSE)
            return
        wid = self.current_wid
        self.set_status(f"Тяну каталог {WAREHOUSES[wid]['name']}...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            try:
                cat = nowtrack_fetch_catalog(self.session, wid)
                path = save_revision_xlsx(self.root_dir, cat, wid)
            except Exception as e:
                self.page.run_task(self._async_status, f"Ошибка: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return
            self.page.run_task(self._async_status,
                               f"Сохранено: {path.name} · {len(cat)} SKU",
                               EMERALD)
            try: _file_open(path)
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
                self.set_status("Даты ДД.ММ.ГГГГ", ROSE)
                return False
            self._revision_summary_run(df, dt_)
            return True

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
                self.page.run_task(self._set_progress, False)
                return
            if path is None:
                msg = stats.get("error", "нет данных")
                self.page.run_task(self._async_status, msg, AMBER)
                self.page.run_task(self._set_progress, False)
                return
            moved = stats.get("moved", [])
            self.page.run_task(self._async_status,
                               f"Сводная: {path.name} · "
                               f"архив: {len(moved)}", EMERALD)
            try: _file_open(path)
            except Exception: pass
            self.page.run_task(self._set_progress, False)

        threading.Thread(target=worker, daemon=True).start()

    def on_revision_browse(self):
        def handler(files):
            if not files:
                return
            try:
                doc = parse_revision_file(Path(files[0].path))
            except Exception as e:
                self.set_status(f"Ошибка: {e}", ROSE)
                return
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
        if doc is None or not doc.is_ready or not doc.has_items:
            self.set_status("Нечего выравнивать", AMBER)
            return
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return
        wh = WAREHOUSES.get(doc.wid)
        invoice = build_revision_invoice(doc.wid)

        def go(_e=None):
            self._pop_dialog()
            self._revision_send_run(doc, invoice)

        dlg = _dark_dialog(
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
                _dark_text_button("Отмена",
                                  lambda e: self._pop_dialog(),
                                  color=TEXT_DIM),
                _dark_text_button("Выровнять", go, color=EMERALD)])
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

    # ═══════════════════════════════════════════════════════════
    #                        МАППИНГ
    # ═══════════════════════════════════════════════════════════

    def build_mapping_body(self):
        try: um_load(self.root_dir)
        except Exception: pass

        tabs = []
        for wid in WAREHOUSE_ORDER:
            wh = WAREHOUSES[wid]
            active = (wid == self._map_wid)
            def mk(w=wid):
                self._map_wid = w
                self.rebuild()
            c = ft.Container(
                content=ft.Text(f"{wh['emoji']} {wh['name']}", size=12,
                                color=TEXT if active else TEXT_DIM,
                                weight=ft.FontWeight.W_500),
                padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                bgcolor=wo(0.12, "white") if active else "transparent",
                border_radius=ft.BorderRadius.all(8),
                ink=True, on_click=lambda e, f=mk: f())
            tabs.append(c)

        head = ft.Row([
            ft.Text("Склад:", size=12, color=TEXT_DIM),
            ft.Container(content=ft.Row(tabs, spacing=3),
                padding=ft.Padding.all(3),
                bgcolor=wo(0.03, "white"),
                border=ft.Border.all(1, wo(0.06, "white")),
                border_radius=ft.BorderRadius.all(11)),
            ft.Container(expand=True),
            glass_btn("user_mapping.json", ft.Icons.DATA_OBJECT_ROUNDED,
                      lambda: _file_open(um_get_file(self.root_dir))),
            glass_btn("Перечитать", ft.Icons.REFRESH_ROUNDED,
                      self.on_mapping_reload),
        ], spacing=10, wrap=True, run_spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        f_id = ft.TextField(label="ID", width=90, text_size=13,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        f_name = ft.TextField(label="Имя товара", expand=True, text_size=13,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        f_shk = ft.TextField(label="ШК", width=170, text_size=13,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        f_art = ft.TextField(label="Артикул", width=170, text_size=13,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        err_lbl = ft.Text("", size=11, color=ROSE)

        def add():
            raw_id = (f_id.value or "").strip()
            name = (f_name.value or "").strip()
            shk = (f_shk.value or "").strip()
            art = (f_art.value or "").strip()
            if not raw_id.isdigit():
                err_lbl.value = "ID должен быть числом"
                try: err_lbl.update()
                except Exception: pass
                return False
            if not (name or shk or art):
                err_lbl.value = "Заполни имя/ШК/артикул"
                try: err_lbl.update()
                except Exception: pass
                return False
            iid = int(raw_id)
            try:
                ok = um_add(self.root_dir, self._map_wid,
                            name=name or None, barcode=shk or None,
                            article=art or None, item_id=iid)
            except Exception as e:
                err_lbl.value = f"Ошибка: {e}"
                try: err_lbl.update()
                except Exception: pass
                return False
            if not ok:
                err_lbl.value = "Не удалось сохранить"
                try: err_lbl.update()
                except Exception: pass
                return False
            self.set_status(f"Добавлено → ID {iid}", EMERALD)
            self.rebuild()
            return True

        form = ft.Row([f_id, f_name, f_shk, f_art,
                       gradient_btn("Добавить", ft.Icons.ADD_ROUNDED, add,
                                    colors=[EMERALD, TEAL], glow=EMERALD,
                                    size=13)],
                      spacing=8, wrap=True, run_spacing=8,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

        try: entries = um_all(self._map_wid)
        except Exception: entries = []
        entries.sort(key=lambda e: (e[0], e[1].lower()))

        list_rows = []
        for kind, key, iid in entries[:300]:
            tag_col = {"by_name": SKY, "by_barcode": VIOLET,
                       "by_article": AMBER}.get(kind, TEXT_DIM)
            tag_lbl = {"by_name": "ИМЯ", "by_barcode": "ШК",
                       "by_article": "АРТ"}.get(kind, kind)
            def rm(_e, k=kind, key_=key):
                if um_remove(self.root_dir, self._map_wid, k, key_):
                    self.set_status(f"Удалено: {key_}", EMERALD)
                    self.rebuild()
            list_rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(tag_lbl, size=10, color="white",
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8,
                                                     vertical=3),
                        bgcolor=tag_col,
                        border_radius=ft.BorderRadius.all(5), width=52),
                    ft.Text(f"ID {iid}", size=11, color=TEXT, width=70,
                            weight=ft.FontWeight.W_600),
                    ft.Text(key, size=11, color=TEXT, expand=True),
                    ft.Container(
                        content=ft.Text("✕", size=12, color="white",
                                        weight=ft.FontWeight.W_600),
                        width=32, height=26, alignment=ALIGN_C,
                        bgcolor=ROSE,
                        border_radius=ft.BorderRadius.all(6),
                        on_click=rm, ink=True),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                bgcolor=wo(0.03, "white"),
                border_radius=ft.BorderRadius.all(8)))

        if not list_rows:
            list_rows = [ft.Container(height=120, alignment=ALIGN_C,
                content=ft.Text("Записей нет", size=12, color=TEXT_FAINT))]

        total = um_count() if callable(um_count) else 0
        list_card = glass(ft.Column([
            ft.Row([
                ft.Text(f"ЗАПИСИ · {WAREHOUSES[self._map_wid]['name']}",
                        size=14, weight=ft.FontWeight.W_600, color=TEXT),
                ft.Container(expand=True),
                ft.Text(f"{len(entries)} здесь · {total} всего",
                        size=11, color=TEXT_DIM),
            ], spacing=8),
            ft.Container(height=6),
            ft.Column(list_rows, spacing=3,
                      scroll=ft.ScrollMode.AUTO, height=460),
        ], spacing=4, tight=True),
            radius=22, padding=18, no_blur=True)

        return [
            glass(ft.Column([head, ft.Container(height=10), form,
                             ft.Container(height=4), err_lbl],
                            spacing=6, tight=True)),
            list_card,
        ]

    def on_mapping_reload(self):
        try:
            um_load(self.root_dir)
            self.set_status("Маппинг перечитан", EMERALD)
        except Exception as e:
            self.set_status(f"Ошибка: {e}", ROSE)
        self.rebuild()


# ════════════════════════════════════════════════════════════════
#                     ФОН + MAIN
# ════════════════════════════════════════════════════════════════

def _glow(left=None, top=None, right=None, bottom=None, size=520,
          color=INDIGO, opacity=0.55):
    return ft.Container(
        left=left, top=top, right=right, bottom=bottom,
        width=size, height=size,
        gradient=ft.RadialGradient(
            colors=[wo(opacity, color), wo(0.0, color)],
            radius=1.0))


def build_background():
    return ft.Stack([
        ft.Container(left=0, top=0, right=0, bottom=0, bgcolor=BG),
        _glow(left=-60, top=-100, size=560, color=INDIGO, opacity=0.55),
        _glow(right=-80, bottom=-120, size=620, color=EMERALD, opacity=0.45),
        _glow(left=380, top=280, size=440, color=VIOLET, opacity=0.35),
    ], expand=True)


def main(page: ft.Page):
    page.title = "Списание FBS — nowtrack.me"
    page.bgcolor = BG
    page.padding = 0
    page.spacing = 0
    page.theme = ft.Theme(font_family="Inter")
    try: page.theme_mode = ft.ThemeMode.DARK
    except Exception: pass
    try:
        page.window.width = 1440
        page.window.height = 920
        page.window.min_width = 1100
        page.window.min_height = 720
    except Exception:
        pass

    app = App(page)
    app.rebuild()

    layer_bg = build_background()
    layer_ui = ft.Container(left=0, top=0, right=0, bottom=0,
                            content=app.root)
    page.add(ft.Stack([layer_bg, layer_ui], expand=True))

    async def startup():
        await asyncio.sleep(0.4)
        app._show_profile_dialog()

    page.run_task(startup)

    async def pulse_loop():
        while True:
            d = getattr(app, "_pulse_dot", None)
            if d is not None:
                try:
                    d.opacity = 0.25 if d.opacity > 0.5 else 1.0
                    d.update()
                except Exception:
                    pass
            await asyncio.sleep(0.9)

    page.run_task(pulse_loop)


if __name__ == "__main__":
    try:
        ft.run(main)
    except AttributeError:
        ft.app(target=main)