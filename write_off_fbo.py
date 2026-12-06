# -*- coding: utf-8 -*-
"""Парсер FBO-файлов расчёта поставок (XLSX) — универсальный.

Поддерживает разные форматы, в т.ч.:
    ШК | Номенклатура | СЦ Обухово | ...
    Артикул | ШК | Номенклатура | МСК | СПБ | Казань | ЕКБ

Логика:
  • Значение в ячейке-складе = количество ШТУК для этого склада.
  • Итог по строке = СУММА по всем складам × множитель упаковок.
  • «N уп» / «N упаковок» / «N шт» в имени → × N (базово × 1).
  • «(A+B+C)» в имени → раскрываем на компоненты.
  • «Тройка / трёшка / N вкуса» → needs_review=True, UI спросит состав.
  • Фильтрация по цвету ячейки (жёлтый, синий, белый).
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl


# ── Ключи заголовков (регистронезависимо, подстрокой) ────────

_ARTICLE_KEYS = ("артикул", "sku")
_BARCODE_KEYS = ("шк", "штрихкод", "barcode", "ean")
_NAME_KEYS    = ("номенклатура", "наименование", "название",
                 "товар", "продукт")
_QTY_KEYS     = ("кол-во", "колво", "количество", "qty")

# Города/склады
_CITY_KEYS    = ("мск", "спб", "казань", "екб", "екатеринбург",
                 "новосибирск", "нск", "обухово", "сц", "сочи",
                 "краснодар", "ростов", "самара", "уфа", "нижний",
                 "пермь", "челябинск", "воронеж", "волгоград",
                 "тюмень", "питер", "сп-б", "ярославль",
                 "краер", "атлантик", "арго", "аполлон")

# Заголовки, которые НЕ надо складывать в qty.
_EXCLUDE_HEADER_PARTS = ("всего", "итого", "план", "факт",
                          "коммент", "примеч", "цена", "сумм",
                          "стоим", "артикул", "штрих", "номенкл",
                          "наимен", "назван", "товар", "продукт",
                          "штрихкод", "barcode", "ean", "sku")

# Разумный лимит на "количество"
_QTY_MAX_SANE = 100000

# Метаданные последнего парсинга — для диагностики
LAST_META = {}


@dataclass
class FboRow:
    article: str = ""
    barcode: str = ""
    name: str = ""
    raw_qty: int = 0
    packs: int = 1
    qty: int = 0
    bundle_parts: list = field(default_factory=list)
    is_bundle: bool = False
    needs_review: bool = False
    review_kind: str = ""       # "troika" | "unknown"


# ── Утилиты ─────────────────────────────────────────────────

_MULT_RE = re.compile(
    r"(\d+)\s*"
    r"(?:"
    r"упаков(?:ка|ки|ок)?|"
    r"уп\.?|уп\b|"
    r"шт\.?|"
    r"саше|"
    r"стик(?:ов|а)?|"
    r"капсул(?:а|ы)?|"
    r"таблет(?:ка|ки|ок)?|"
    r"пачк(?:а|и|ек)?|"
    r"дой[\s\-]?пак(?:а|ов|и|)?|"
    r"дой[\s\-]?паков|"
    r"пакет(?:а|ов|и)?|"
    r"банк(?:а|и|ок)?|"
    r"бутыл(?:ка|ки|ок)?|"
    r"флакон(?:а|ов)?"
    r")",
    re.IGNORECASE)

_PAREN_RE = re.compile(r"\(([^)]+)\)")

_TROIKA_RE = re.compile(
    r"\b(?:тройка|трёшка|трешка|тройной|тройная|"
    r"три\s+вкуса|3\s+вкуса|3-?ка)\b",
    re.IGNORECASE)

_BASE_STOP = {
    "вкуса", "вкус", "вкусы", "коктейль", "случайные",
    "состав", "микс", "mix", "шт", "упак", "набор",
    "тройка", "трёшка", "трешка", "тройной",
}


def _to_int(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        try:
            return int(v)
        except (ValueError, TypeError):
            return None
    s = str(v).strip().replace("\u00a0", "").replace(" ", "")
    if not s:
        return None
    if s.lstrip("-").isdigit():
        try:
            return int(s)
        except ValueError:
            return None
    try:
        return int(float(s.replace(",", ".")))
    except (ValueError, TypeError):
        return None


def _norm_header(v):
    if v is None:
        return ""
    return str(v).strip().lower()


def _extract_packs(name: str) -> int:
    m = _MULT_RE.search(name or "")
    if not m:
        return 1
    try:
        v = int(m.group(1))
        if 2 <= v <= 20:
            return v
    except (ValueError, TypeError):
        pass
    return 1


def _is_troika(name: str) -> bool:
    return bool(_TROIKA_RE.search(name or ""))


def _split_bundle_components(name: str):
    if not name:
        return []

    # 1) Скобки: «Дренаж 3 вкуса (Груша+Клубника-киви+Пинаколада)»
    m = _PAREN_RE.search(name)
    if m:
        inner = m.group(1)
        parts = [p.strip() for p in inner.split("+") if p.strip()]
        if len(parts) >= 2:
            base = name[:m.start()].strip()
            base = re.sub(
                r"\s*\d+\s*(?:вкус(?:а|ов)?|ка)\s*$",
                "", base, flags=re.IGNORECASE).strip()
            base = re.sub(r"\s+", " ", base)
            if base:
                return [f"{base} {p}".strip() for p in parts]
            return parts

    # 2) Без скобок: «Набор дренаж Кл.киви+Жж ночь+чай яблоко-корица»
    if "+" in name:
        stem = re.sub(r"^\s*набор\s+", "", name,
                      flags=re.IGNORECASE).strip()
        parts = [p.strip() for p in stem.split("+") if p.strip()]
        if len(parts) >= 2:
            return parts

    return []


def _base_words_from_name(name: str):
    stem = re.split(r"\(", name, 1)[0]
    words = re.findall(r"[A-Za-zА-Яа-я]{3,}", stem.lower())
    return [w for w in words if w not in _BASE_STOP]


# ── Цвета ───────────────────────────────────────────────────

def _get_cell_color(cell) -> str:
    """Определяет цвет заливки: 'yellow', 'blue', 'white' или 'other'."""
    try:
        fill = cell.fill
        if not fill or not fill.patternType or fill.patternType == 'none':
            return "white"
            
        for color in (fill.fgColor, fill.bgColor):
            if not color:
                continue
            
            if color.type == 'rgb' and color.rgb:
                rgb = str(color.rgb).upper()
                if rgb in ("FFFFFF00", "FFFF00", "00FFFF00"):
                    return "yellow"
                if rgb.startswith("FF0000") or rgb.startswith("FF0070") or rgb.startswith("FF00B0") or rgb.startswith("FF5B9B") or rgb.startswith("FF4472"):
                    return "blue"
                if rgb in ("FFFFFFFF", "FFFFFF", "00000000"):
                    return "white"
                    
            if color.type == 'indexed':
                if color.indexed in (5, 13): return "yellow"
                if color.indexed in (9, 12, 44): return "blue"
                
            if color.type == 'theme':
                if color.theme in (7, 5): return "yellow"
                if color.theme in (4, 6): return "blue"
                
        return "other"
    except Exception:
        return "white"


# ── Поиск колонок ───────────────────────────────────────────

def _find_columns(ws, max_scan_rows=20):
    top = min(max_scan_rows, ws.max_row or 1)
    max_col = ws.max_column or 1

    for r in range(1, top + 1):
        headers = [_norm_header(ws.cell(row=r, column=c).value)
                   for c in range(1, max_col + 1)]

        article_col = None
        barcode_col = None
        name_col = None
        qty_cols = []

        for idx, h in enumerate(headers, start=1):
            if not h:
                continue

            if article_col is None and any(k in h for k in _ARTICLE_KEYS):
                article_col = idx
                continue
            if barcode_col is None and any(k in h for k in _BARCODE_KEYS):
                barcode_col = idx
                continue
            if name_col is None and any(k in h for k in _NAME_KEYS):
                name_col = idx
                continue

            if any(x in h for x in _EXCLUDE_HEADER_PARTS):
                continue
            if any(k in h for k in _QTY_KEYS) or \
               any(k in h for k in _CITY_KEYS):
                qty_cols.append(idx)

        if name_col is not None and qty_cols:
            return {
                "article_col": article_col,
                "barcode_col": barcode_col,
                "name_col": name_col,
                "qty_cols": sorted(set(qty_cols)),
                "header_row": r,
            }
    return None


# ── Основной парсер ─────────────────────────────────────────

def parse_fbo_xlsx(path, color_filter="all") -> list:
    path = Path(path)
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.active

    cols = _find_columns(ws)
    if cols is None:
        return []

    article_col = cols["article_col"]
    barcode_col = cols["barcode_col"]
    name_col = cols["name_col"]
    qty_cols = cols["qty_cols"]
    header_row = cols["header_row"]

    rows = []
    for r in range(header_row + 1, (ws.max_row or 0) + 1):
        name_raw = ws.cell(row=r, column=name_col).value
        name = str(name_raw).strip() if name_raw is not None else ""
        if not name:
            continue

        article = ""
        if article_col is not None:
            a_raw = ws.cell(row=r, column=article_col).value
            article = str(a_raw).strip() if a_raw is not None else ""

        barcode = ""
        if barcode_col is not None:
            b_raw = ws.cell(row=r, column=barcode_col).value
            barcode = str(b_raw).strip() if b_raw is not None else ""

        raw_qty = 0
        for c in qty_cols:
            cell = ws.cell(row=r, column=c)
            
            if color_filter != "all":
                color = _get_cell_color(cell)
                if color != color_filter:
                    continue
                
            v = _to_int(cell.value)
            if v is None or v <= 0:
                continue
            if v > _QTY_MAX_SANE:
                continue
            raw_qty += v
            
        if raw_qty <= 0:
            continue

        packs = _extract_packs(name)
        total_qty = raw_qty * packs

        parts = _split_bundle_components(name)
        troika = _is_troika(name)
        is_bundle = bool(parts) or troika

        needs_review = False
        review_kind = ""
        if troika and not parts:
            needs_review = True
            review_kind = "troika"
        elif parts and len(parts) < 2:
            needs_review = True
            review_kind = "unknown"

        rows.append(FboRow(
            article=article,
            barcode=barcode,
            name=name,
            raw_qty=raw_qty,
            packs=packs,
            qty=total_qty,
            bundle_parts=parts,
            is_bundle=is_bundle,
            needs_review=needs_review,
            review_kind=review_kind,
        ))

    # ── Диагностика ──
    global LAST_META
    headers_by_col = {}
    for c in qty_cols:
        try:
            headers_by_col[c] = str(ws.cell(row=header_row, column=c).value or "")
        except Exception:
            headers_by_col[c] = "?"

    sample_rows = []
    for r in range(header_row + 1, min(header_row + 6, (ws.max_row or 0) + 1)):
        nm_raw = ws.cell(row=r, column=name_col).value
        if not nm_raw:
            continue
        nm_str = str(nm_raw)

        cells = {}
        raw_sum = 0
        for c in qty_cols:
            cell = ws.cell(row=r, column=c)
            
            # Учитываем цвет в диагностике
            if color_filter != "all" and _get_cell_color(cell) != color_filter:
                continue
                
            try:
                v = _to_int(cell.value)
            except Exception:
                v = None
            cells[c] = v
            if v and v > 0:
                raw_sum += v

        p = _extract_packs(nm_str)
        final_qty = raw_sum * p

        sample_rows.append({
            "name": nm_str,
            "cells": cells,
            "raw_sum": raw_sum,
            "packs": p,
            "qty": final_qty,
        })

    LAST_META = {
        "file": str(path),
        "header_row": header_row,
        "article_col": article_col,
        "barcode_col": barcode_col,
        "name_col": name_col,
        "qty_cols": list(qty_cols),
        "headers_by_col": headers_by_col,
        "sample_rows": sample_rows,
        "color_filter": color_filter,
    }
    return rows