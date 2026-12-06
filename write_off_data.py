"""
Константы, конфигурация, склады, темы (Soft Aurora).
"""
import sys
from pathlib import Path

API_URL = "https://nowtrack.me/assets/transaction/create"
TRANSACTIONS_URL = "https://nowtrack.me/assets/transaction/list"
APPROVE_URL = "https://nowtrack.me/assets/transaction/approve"
CATALOG_URL = "https://nowtrack.me/assets/currents/list"
LOGIN_URL = "https://nowtrack.me/"
HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json;charset=UTF-8",
    "Origin": "https://nowtrack.me",
    "Referer": "https://nowtrack.me/assets/",
    "X-Requested-With": "XMLHttpRequest",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/150.0.0.0 Safari/537.36"),
}

WB_BASE = "https://138.124.54.180.sslip.io"
WB_COOKIE_FILE = "wb_cookie.txt"
WB_CREDENTIALS_FILE = "wb_credentials.txt"
WB_PROCESSED_FILE = "processed_wb.json"
WB_STORES = {
    "36041":  {"label": "GUARCHIBAO",  "our_wid": 7},
    "41685":  {"label": "Атлантик",    "our_wid": 9},
    "686359": {"label": "Zolten Tabs", "our_wid": 8},
}

OZON_API_BASE = "https://api-seller.ozon.ru"
OZON_CREDENTIALS_FILE = "ozon_credentials.txt"
OZON_MAPPING_FILE = "ozon_mapping.json"
OZON_PROCESSED_FILE = "processed_ozon.json"
OZON_STORES = {}

MANUAL_ORDERS_FILE = "manual_orders.json"
ZYA_MAPPING_FILE = "zya_mapping.json"
CREDENTIALS_FILE = "credentials.txt"

APP_TITLE = "Списание FBS — nowtrack.me"

APP_MODES = {
    "WRITE_OFF": {"label": "Списание", "title": "СПИСАНИЕ ТОВАРОВ", "badge": "FBS", "switch_txt": "Списание"},
    "RECEIPT":   {"label": "Приёмка",  "title": "ПРИЁМКА ТОВАРОВ",   "badge": "PRD", "switch_txt": "Приёмка"},
    "REVISION":  {"label": "Ревизия",  "title": "ВЫРАВНИВАНИЕ РЕВИЗИИ", "badge": "REV", "switch_txt": "Ревизия"},
    "MAPPING":   {"label": "Маппинг",  "title": "МАППИНГ ТОВАРОВ",   "badge": "MAP", "switch_txt": "Маппинг"},
    "STATS":     {"label": "Статистика", "title": "СТАТИСТИКА", "badge": "ANL", "switch_txt": "Статистика"},
    "AUDIT":     {"label": "Аудит",      "title": "АУДИТ ОСТАТКОВ", "badge": "AUD", "switch_txt": "Аудит"},
    
}
APP_MODE_ORDER = ["WRITE_OFF", "RECEIPT", "REVISION", "MAPPING", "STATS", "AUDIT"]

HISTORY_DAYS = 2
HISTORY_CACHE_TTL = 120

_PIN_KEY = (49, 52, 56, 53)
def _default_pin(): return "".join(chr(c) for c in _PIN_KEY)
PIN_VERSION = 6

PROFILES = ["Валерий", "Съездбек"]

# ============================================================
#                       ПЛАТФОРМЫ
# ============================================================
#
#  Порядок кнопок:
#    WB, OZON, WB_FBO, OZON_FBO, ZY, [отступ] OTHER
#
#  OTHER рисуется отдельной кнопкой с отступом — визуально
#  отделён от частотных. ZY — рядом с FBO, тоже часто используется.
#
#  PLATFORM_WAREHOUSES — какие склады показывать в блоке «СКЛАДЫ»
#  при выборе конкретной платформы.
#

PLATFORMS = {
    "WB":       {"label": "Wildberries FBS", "invoice_prefix": "ВБ ФБС"},
    "OZON":     {"label": "Ozon FBS",        "invoice_prefix": "Озон ФБС"},
    "WB_FBO":   {"label": "Wildberries FBO", "invoice_prefix": "ВБ ФБО"},
    "OZON_FBO": {"label": "Ozon FBO",        "invoice_prefix": "Озон ФБО"},
    "ZY":       {"label": "ЗЯ",              "invoice_prefix": "ЗЯ"},
    "OTHER":    {"label": "Другое",          "invoice_prefix": "Прочее"},
}

# Основные кнопки в ряду «ПЛАТФОРМА» (без OTHER — он отдельно).
# ZY ставим сразу после FBO-кнопок, перед «Другое».
PLATFORM_ORDER = ["WB", "OZON", "WB_FBO", "OZON_FBO", "ZY"]

PLATFORM_WAREHOUSES = {
    "WB":       [9, 7, 8],   # Атлантик, Краер, Арго
    "OZON":     [9, 7, 8],
    "WB_FBO":   [9, 7, 8],
    "OZON_FBO": [9, 7, 8],
    "ZY":       [5],         # только Аполлон 7
    "OTHER":    [5, 1, 4],   # Аполлон 7, Основное, Расходные
}

RU_MONTHS = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
             "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
RU_WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

# ============================================================
#                   СКЛАДЫ (мягкие цвета)
# ============================================================

WAREHOUSES = {
    9: {"name": "Атлантик", "full_name": "Склад Атлантик", "folder": "атлантик", "emoji": "⚫",
        "accent":       ("#334155", "#94A3B8"),
        "accent_hover": ("#1E293B", "#CBD5E1"),
        "accent_text":  ("#E2E8F0", "#0F172A")},
    7: {"name": "Краер", "full_name": "Краер", "folder": "краер", "emoji": "🔵",
        "accent":       ("#3B6FB8", "#93C5FD"),
        "accent_hover": ("#2C5A99", "#BFDBFE"),
        "accent_text":  ("#EFF6FF", "#0F172A")},
    8: {"name": "Арго", "full_name": "Склад Арго", "folder": "арго", "emoji": "🟡",
        "accent":       ("#B58433", "#FCD34D"),
        "accent_hover": ("#996A24", "#FDE68A"),
        "accent_text":  ("#1F1300", "#1F1300")},
    5: {"name": "Аполлон 7", "full_name": "Склад Аполлон 7", "folder": "аполлон7", "emoji": "🔴",
        "accent":       ("#B04A4A", "#FCA5A5"),
        "accent_hover": ("#92393A", "#FECACA"),
        "accent_text":  ("#FEF2F2", "#1F0A0A")},
    1: {"name": "Основное подразделение", "full_name": "Основное подразделение", "folder": "основное", "emoji": "🟢",
        "accent":       ("#3F8B6C", "#86EFAC"),
        "accent_hover": ("#2F6B52", "#BBF7D0"),
        "accent_text":  ("#F0FDF4", "#052E16")},
    4: {"name": "Расходные материалы", "full_name": "Расходные материалы", "folder": "расходные", "emoji": "🟣",
        "accent":       ("#7B5FB0", "#C4B5FD"),
        "accent_hover": ("#624A92", "#DDD6FE"),
        "accent_text":  ("#F5F3FF", "#1E1B4B")},
}
WAREHOUSE_ORDER = [9, 7, 8, 5, 1, 4]

WAREHOUSE_CYBER = {
    9: {"accent": ("#4A5568", "#A0AEC0"), "accent_hover": ("#2D3748", "#CBD5E0"), "accent_text": ("#E2E8F0", "#0F172A")},
    7: {"accent": ("#3B6FB8", "#93C5FD"), "accent_hover": ("#2C5A99", "#BFDBFE"), "accent_text": ("#EFF6FF", "#0F172A")},
    8: {"accent": ("#B58433", "#FCD34D"), "accent_hover": ("#996A24", "#FDE68A"), "accent_text": ("#1F1300", "#1F1300")},
    5: {"accent": ("#B04A4A", "#FCA5A5"), "accent_hover": ("#92393A", "#FECACA"), "accent_text": ("#FEF2F2", "#1F0A0A")},
    1: {"accent": ("#3F8B6C", "#86EFAC"), "accent_hover": ("#2F6B52", "#BBF7D0"), "accent_text": ("#F0FDF4", "#052E16")},
    4: {"accent": ("#7B5FB0", "#C4B5FD"), "accent_hover": ("#624A92", "#DDD6FE"), "accent_text": ("#F5F3FF", "#1E1B4B")},
}

_NOWTRACK_WH_BY_NAME = [
    ("краер", 7), ("арго", 8), ("атлантик", 9), ("аполлон", 5),
    ("основное", 1), ("расходные", 4),
]

# ============================================================
#                 ТЕМЫ — SOFT AURORA
# ============================================================

THEMES = {
    "light": {
        "header_bg":      "#FFFFFF",
        "header_text":    "#0F172A",
        "header_sub":     "#64748B",
        "header_line":    "#E5E7EB",
        "page_bg":        "#F5F7FB",
        "card":           "#FFFFFF",
        "card_border":    "#E5E7EB",
        "scroll_bg":      "#F8FAFC",
        "row_ok_bg":      "#F0FDF4",
        "row_ok_brd":     "#BBF7D0",
        "row_bad_bg":     "#FEF2F2",
        "row_bad_brd":    "#FECACA",
        "file_bg":        "#FFFFFF",
        "file_brd":       "#E5E7EB",
        "file_hover":     "#F1F5F9",
        "file_sel_bg":    "#EEF2FF",
        "file_sel_brd":   "#A5B4FC",
        "text_main":      "#0F172A",
        "text_dim":       "#64748B",
        "text_id":        "#4F46E5",
        "text_qty_ok":    "#047857",
        "text_qty_bad":   "#B91C1C",
        "text_warn":      "#B45309",
        "text_err":       "#B91C1C",
        "text_ok":        "#047857",
        "text_reason":    "#7C2D12",
        "settings_bg":    "#FFFBEB",
        "settings_brd":   "#FDE68A",
        "settings_text":  "#78350F",
        "hud_border":     "#CBD5E1",
        "hud_border_dim": "#E5E7EB",
        "hud_line":       "#E5E7EB",
        "hud_scanline":   "#F1F5F9",
        "glow_inner":     "#818CF8",
        "glow_outer":     "#E0E7FF",
        "glow_hot":       "#EF4444",
        "glow_cold":      "#6366F1",
        "terminal_bg":    "#0F172A",
        "terminal_fg":    "#34D399",
        "terminal_dim":   "#64748B",
        "terminal_alert": "#F87171",
        "sep":            "#E5E7EB",
        "mono":           "Inter",
        "mono_bold":      "Inter",
    },
    "dark": {
        "header_bg":      "#0E1320",
        "header_text":    "#E2E8F5",
        "header_sub":     "#7C8AA8",
        "header_line":    "#1E2740",
        "page_bg":        "#0A0F1C",
        "card":           "#121829",
        "card_border":    "#1F2941",
        "scroll_bg":      "#0A0F1C",
        "row_ok_bg":      "#0F2018",
        "row_ok_brd":     "#2F6B48",
        "row_bad_bg":     "#251018",
        "row_bad_brd":    "#B04A5C",
        "file_bg":        "#121829",
        "file_brd":       "#1F2941",
        "file_hover":     "#1A2138",
        "file_sel_bg":    "#172035",
        "file_sel_brd":   "#4F6FBC",
        "text_main":      "#E2E8F5",
        "text_dim":       "#7C8AA8",
        "text_id":        "#8CA5E8",
        "text_qty_ok":    "#6EE7B7",
        "text_qty_bad":   "#FCA5A5",
        "text_warn":      "#FCD34D",
        "text_err":       "#FCA5A5",
        "text_ok":        "#6EE7B7",
        "text_reason":    "#FDBA74",
        "settings_bg":    "#1A1F35",
        "settings_brd":   "#6D5FB8",
        "settings_text":  "#C7D2FE",
        "hud_border":     "#4F6FBC",
        "hud_border_dim": "#1F2941",
        "hud_line":       "#1F2941",
        "hud_scanline":   "#0A0F1C",
        "glow_inner":     "#8CA5E8",
        "glow_outer":     "#1F2941",
        "glow_hot":       "#F0A0A8",
        "glow_cold":      "#7DD3E8",
        "terminal_bg":    "#050810",
        "terminal_fg":    "#6EE7B7",
        "terminal_dim":   "#475569",
        "terminal_alert": "#FCA5A5",
        "sep":            "#1F2941",
        "mono":           "Inter",
        "mono_bold":      "Inter",
    },
    "cyber": {
        "header_bg":      "#0B1118",
        "header_text":    "#DCF2F5",
        "header_sub":     "#6E8896",
        "header_line":    "#18303A",
        "page_bg":        "#080E15",
        "card":           "#0F1820",
        "card_border":    "#18303A",
        "scroll_bg":      "#080E15",
        "row_ok_bg":      "#0C201C",
        "row_ok_brd":     "#2F6B5E",
        "row_bad_bg":     "#231017",
        "row_bad_brd":    "#A85068",
        "file_bg":        "#0F1820",
        "file_brd":       "#18303A",
        "file_hover":     "#15222C",
        "file_sel_bg":    "#122A33",
        "file_sel_brd":   "#4F98A8",
        "text_main":      "#DCF2F5",
        "text_dim":       "#6E8896",
        "text_id":        "#7DD3E8",
        "text_qty_ok":    "#6EE7B7",
        "text_qty_bad":   "#FCA5A5",
        "text_warn":      "#FCD34D",
        "text_err":       "#FCA5A5",
        "text_ok":        "#6EE7B7",
        "text_reason":    "#FDBA74",
        "settings_bg":    "#14262E",
        "settings_brd":   "#4F98A8",
        "settings_text":  "#A5E4EE",
        "hud_border":     "#4F98A8",
        "hud_border_dim": "#18303A",
        "hud_line":       "#18303A",
        "hud_scanline":   "#080E15",
        "glow_inner":     "#7DD3E8",
        "glow_outer":     "#18303A",
        "glow_hot":       "#E8A0C0",
        "glow_cold":      "#7DD3E8",
        "terminal_bg":    "#04080C",
        "terminal_fg":    "#6EE7B7",
        "terminal_dim":   "#3E5560",
        "terminal_alert": "#FCA5A5",
        "sep":            "#18303A",
        "mono":           "Inter",
        "mono_bold":      "Inter",
    },
}

_CURRENT_THEME = "dark"

def set_current_theme(name):
    global _CURRENT_THEME
    if name in ("light", "dark", "cyber"): _CURRENT_THEME = name

def get_current_theme(): return _CURRENT_THEME
def get_colors(): return THEMES.get(_CURRENT_THEME, THEMES["light"])

def theme_cycle():
    order = ["light", "dark", "cyber"]
    cur = _CURRENT_THEME
    if cur not in order: cur = "dark"
    return order[(order.index(cur) + 1) % len(order)]

def wh_accent(wid, idx):
    if _CURRENT_THEME == "cyber": return WAREHOUSE_CYBER[wid]["accent"][idx]
    return WAREHOUSES[wid]["accent"][idx]

def wh_accent_hover(wid, idx):
    if _CURRENT_THEME == "cyber": return WAREHOUSE_CYBER[wid]["accent_hover"][idx]
    return WAREHOUSES[wid]["accent_hover"][idx]

def wh_accent_text(wid, idx):
    if _CURRENT_THEME == "cyber": return WAREHOUSE_CYBER[wid]["accent_text"][idx]
    return WAREHOUSES[wid]["accent_text"][idx]