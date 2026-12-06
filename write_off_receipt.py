"""Приёмка: парсер РУБИН + IDF-матчинг + CSV-каталоги + автонумерация."""
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
import openpyxl


BUYER_TO_WID = {
    "КРАЕР": 7, "АТЛАНТИК": 9, "АРГО": 8,
    "АПОЛЛОН 7": 5, "АПОЛЛОН-7": 5, "АПОЛЛОН7": 5,
}

_INVOICE_RE = re.compile(
    r"(?:Расходная\s+накладная|Накладная)\s+№\s*([A-ZА-Я0-9\-]+)", re.IGNORECASE)
_SUPPLIER_RE = re.compile(
    r'Поставщик\s+(?:Общество[^"]*"([^"]+)"|ООО\s+"([^"]+)")', re.IGNORECASE)
_BUYER_RE = re.compile(r'Покупатель\s+ООО\s+"([^"]+)"', re.IGNORECASE)
_TOTAL_RE = re.compile(
    r'Всего наименований\s+(\d+),\s+на сумму\s+([\d\s\u00a0]+,\d{2})', re.IGNORECASE)
_PDF_ROW_RE = re.compile(
    r"(\d{1,3})[ \t]+"
    r"(\d(?:\s*\d){12})[ \t]+"
    r"([\s\S]+?)[ \t]+"
    r"(\d+)\s*шт[ \t]+"
    r"(\d+,\d{2})[ \t]+"
    r"([\d\s\u00a0]+,\d{2})"
)
_XLS_INVOICE_RE = re.compile(
    r"(?:Товарная\s+накладная|Накладная)\s+№\s*([A-ZА-Я0-9\-\s]*?\d+)",
    re.IGNORECASE)
_XLS_BUYER_RE = re.compile(
    r"Покупатель\s*:?\s*(?:ООО\s+)?[\"«]?\s*([^\"»\n]+?)\s*[\"»]?\s*(?:$|\|)",
    re.IGNORECASE)
_XLS_SUPPLIER_RE = re.compile(
    r"Поставщик\s*:?\s*(?:ООО\s+)?[\"«]?\s*([^\"»\n]+?)\s*[\"»]?\s*(?:$|\|)",
    re.IGNORECASE)

_STOP_WORDS = {
    "и", "с", "со", "в", "во", "на", "по", "из", "для", "от", "до",
    "шт", "г", "гр", "мг", "мл", "упак", "упаковка",
}

_SYNONYMS = {
    "дренирующий": "дрен", "drainage": "дрен", "drain": "дрен",
    "напиток": "", "liquor": "", "drink": "",
    "вейт": "weight", "контрол": "control", "вес": "weight",
    "коллаген": "collagen", "магний": "magnesium", "магне": "magnesium",
    "железо": "iron", "феррум": "ferrum", "цинк": "zinc",
    "биотин": "biotin", "селен": "selenium", "хром": "chromium",
    "пиколинат": "picolinate", "таурин": "taurine", "фолат": "folate",
    "инозитол": "inositol", "серебро": "silver", "карнитин": "carnitine",
    "мультивитамины": "multivitamins", "витамины": "vitamins",
}

_FORMS = {
    "саше": ["саше"],
    "дойпак": ["дойпак", "дой-пак", "дой пак"],
    "стики": ["стики", "стик", "stick"],
    "капсулы": ["капсул", "капс", "caps", "capsule"],
    "таблетки": ["таблет", "таб."],
    "порошок": ["порошок", "порош."],
}

_FLAVORS = [
    "ананас", "апельсин", "манго", "смородина", "мята", "груша",
    "яблоко", "клубника", "киви", "грейпфрут", "дыня", "арбуз",
    "лесные ягоды", "пина колада", "виноград", "персик", "малина",
    "ваниль", "шоколад", "фисташка", "банан", "вишня", "лимон",
    "каркадэ", "бергамот", "имбирь", "матча", "гречишный",
]


def _detect_form(name):
    low = (name or "").lower()
    for form, keys in _FORMS.items():
        for k in keys:
            if k in low:
                return form
    return None


def _detect_flavors(name):
    low = (name or "").lower()
    return {fl for fl in _FLAVORS if fl in low}


@dataclass
class ReceiptItem:
    npp: int
    barcode: str
    name: str
    qty: int
    price: float = 0.0
    total: float = 0.0
    accepted: int = None
    enabled: bool = True
    match_id: int = None
    match_score: float = 0.0
    match_src: str = ""
    match_catalog_name: str = ""
    match_ambiguous: bool = False
    match_alternatives: list = field(default_factory=list)

    @property
    def eff_qty(self):
        return self.accepted if self.accepted is not None else self.qty

    @property
    def is_edited(self):
        return self.accepted is not None and self.accepted != self.qty

    @property
    def has_match(self):
        return self.match_id is not None and not self.match_ambiguous


@dataclass
class ReceiptDoc:
    path: Path
    kind: str = "pdf"
    invoice_no: str = ""
    supplier: str = ""
    buyer: str = ""
    wid: int = None
    items: list = field(default_factory=list)
    total: float = 0.0
    errors: list = field(default_factory=list)

    @property
    def is_ready(self):
        return self.wid is not None and bool(self.items) and not self.errors


# ============================================================
#                        PDF
# ============================================================

def _extract_pdf_text(path):
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return "\n".join((pg.extract_text(layout=True) or "") for pg in pdf.pages)
    except ImportError:
        pass
    from PyPDF2 import PdfReader
    with open(path, "rb") as f:
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(f).pages)


def _amount(s):
    return float(s.replace(" ", "").replace("\u00a0", "").replace(",", "."))


def _preprocess_pdf_text(text):
    text = text.replace("\t", " ")
    text = re.sub(r"[ ]{2,}", " ", text)
    return text


def _norm_barcode(raw):
    return re.sub(r"\s+", "", raw or "")


def _items_from_table(tbl):
    if not tbl or len(tbl) < 2:
        return []
    header_idx = -1
    header = None
    for i, row in enumerate(tbl[:6]):
        cells = [str(c or "").strip().lower() for c in row]
        if any("код" in c for c in cells) and any("товар" in c for c in cells):
            header_idx = i
            header = cells
            break
    if header_idx < 0:
        return []

    def find_col(*names):
        for j, c in enumerate(header):
            for n in names:
                if n in c:
                    return j
        return None

    i_kod = find_col("код")
    i_tov = find_col("товар")
    i_qty = find_col("количество", "кол-во", "колво", "кол.")
    i_price = find_col("цена")
    i_sum = find_col("сумма")
    out = []
    for row in tbl[header_idx + 1:]:
        if not row:
            continue
        npp_raw = str(row[0] or "").strip() if row and row[0] else ""
        if not npp_raw.isdigit():
            continue

        def cell(idx):
            if idx is None or idx >= len(row):
                return ""
            return str(row[idx] or "").strip()

        kod = _norm_barcode(cell(i_kod))
        tov = re.sub(r"\s+", " ", cell(i_tov)).strip()
        qty_s = cell(i_qty)
        price_s = cell(i_price)
        sum_s = cell(i_sum)
        digits = re.sub(r"\D", "", qty_s)
        if not digits:
            continue
        qty = int(digits)
        if qty <= 0 or not tov:
            continue
        try:
            price = _amount(price_s) if price_s else 0.0
        except ValueError:
            price = 0.0
        try:
            total = _amount(sum_s) if sum_s else 0.0
        except ValueError:
            total = 0.0
        out.append(ReceiptItem(npp=int(npp_raw), barcode=kod, name=tov,
                               qty=qty, price=price, total=total))
    return out


def _extract_items_from_tables(path):
    try:
        import pdfplumber
    except ImportError:
        return []
    items = []
    try:
        with pdfplumber.open(path) as pdf:
            for pg in pdf.pages:
                try:
                    tables = pg.extract_tables()
                except Exception:
                    continue
                for tbl in tables:
                    items.extend(_items_from_table(tbl))
    except Exception:
        pass
    return items


def _parse_pdf(path, text):
    text = _preprocess_pdf_text(text)
    doc = ReceiptDoc(path=path, kind="pdf")
    m = _INVOICE_RE.search(text)
    if m:
        doc.invoice_no = m.group(1).strip()
    else:
        doc.errors.append("не найден номер накладной")
    m = _SUPPLIER_RE.search(text)
    if m:
        doc.supplier = (m.group(1) or m.group(2) or "").strip()
    m = _BUYER_RE.search(text)
    if m:
        raw = m.group(1).strip()
        doc.buyer = raw
        doc.wid = BUYER_TO_WID.get(raw.upper())
        if doc.wid is None:
            doc.errors.append("неизвестный покупатель: " + raw)
    else:
        doc.errors.append("не найден покупатель")
    doc.items = _extract_items_from_tables(path)
    if not doc.items:
        for m in _PDF_ROW_RE.finditer(text):
            try:
                doc.items.append(ReceiptItem(
                    npp=int(m.group(1)),
                    barcode=_norm_barcode(m.group(2)),
                    name=m.group(3).strip().rstrip(","),
                    qty=int(m.group(4)),
                    price=_amount(m.group(5)),
                    total=_amount(m.group(6)),
                ))
            except (ValueError, AttributeError) as e:
                doc.errors.append("строка: " + str(e))
    if not doc.items:
        doc.errors.append("не найдено ни одной позиции")
    m = _TOTAL_RE.search(text)
    if m:
        try:
            expected = _amount(m.group(2))
            computed = sum(it.total for it in doc.items)
            if abs(expected - computed) > 0.01:
                doc.errors.append("сумма не сходится: док %.2f / строки %.2f"
                                  % (expected, computed))
            doc.total = expected
        except ValueError:
            doc.total = sum(it.total for it in doc.items)
    else:
        doc.total = sum(it.total for it in doc.items)
    return doc


# ============================================================
#                        XLS / XLSX
# ============================================================

def _read_xls_rows(path, doc):
    """Читает строки xlsx через openpyxl, .xls — через xlrd (fallback).
    Возвращает список кортежей или None (в doc.errors — причина)."""
    path = Path(path)

    # 1) пробуем как xlsx
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        return [tuple(r) for r in ws.iter_rows(values_only=True)]
    except Exception as e_xlsx:
        # 2) fallback — xlrd для настоящих старых .xls
        try:
            import xlrd
        except ImportError:
            doc.errors.append(
                "файл .xls требует модуль xlrd (pip install xlrd==1.2.0)")
            return None
        try:
            # читаем через бинарный open() — обходит проблему с кириллицей
            # в пути на Windows (xlrd.open_workbook(str) не находит файл)
            with open(path, "rb") as fh:
                content = fh.read()
            book = xlrd.open_workbook(file_contents=content)
            sheet = book.sheet_by_index(0)
            out = []
            for r in range(sheet.nrows):
                out.append(tuple(sheet.cell_value(r, c)
                                 for c in range(sheet.ncols)))
            return out
        except Exception as e_xls:
            doc.errors.append(f"не открыть xls: {e_xlsx} / {e_xls}")
            return None


def _as_npp(v):
    """Возвращает int-номер, если ячейка содержит целое число, иначе None.
    Работает и с xlsx (int), и с xlrd (float 1.0)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v > 0 else None
    if isinstance(v, float):
        if v.is_integer() and v > 0:
            return int(v)
        return None
    s = str(v).strip()
    if not s:
        return None
    if s.isdigit():
        try:
            return int(s)
        except ValueError:
            return None
    return None


def _as_qty(v):
    """Возвращает int-количество, если ячейка содержит положительное число."""
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v > 0 else None
    if isinstance(v, float):
        if v > 0:
            try:
                return int(v)
            except (ValueError, OverflowError):
                return None
        return None
    s = str(v).strip().replace("\u00a0", "").replace(" ", "")
    if not s:
        return None
    if s.isdigit():
        try:
            return int(s)
        except ValueError:
            return None
    return None


def _is_text_cell(v):
    """Ячейка похожа на название товара (не число, не пустая)."""
    if v is None:
        return False
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return False
    s = str(v).strip()
    return bool(s)


def _parse_xls(path):
    doc = ReceiptDoc(path=path, kind="xls")
    rows = _read_xls_rows(path, doc)
    if rows is None:
        return doc

    started = False
    qty_col = None   # индекс колонки «Кол-во» из шапки, если нашли

    for row in rows:
        if row is None:
            continue

        # склеиваем всю строку в один текст — метка и значение часто
        # разнесены по разным ячейкам одной строки
        row_text = " ".join(
            str(c).strip() for c in row
            if c is not None and str(c).strip()
        )
        if not row_text:
            continue

        if not started:
            # ---------- метаданные ----------
            if not doc.invoice_no:
                m = _XLS_INVOICE_RE.search(row_text)
                if m:
                    doc.invoice_no = re.sub(r"[^\d]+", "", m.group(1))

            if not doc.supplier:
                m = _XLS_SUPPLIER_RE.search(row_text)
                if m:
                    doc.supplier = m.group(1).strip()

            if doc.wid is None:
                m = _XLS_BUYER_RE.search(row_text)
                if m:
                    raw = m.group(1).strip()
                    doc.buyer = raw
                    doc.wid = BUYER_TO_WID.get(raw.upper())
                    if doc.wid is None:
                        doc.errors.append("неизвестный покупатель: " + raw)

            # ---------- шапка таблицы ----------
            cells_low = [
                str(c).strip().lower() if c is not None else ""
                for c in row
            ]
            is_header = any(
                c.startswith("№ пп")
                or c == "№"
                or c.startswith("n пп")
                or c.startswith("наименование")
                for c in cells_low
            )
            if is_header:
                started = True
                for j, c in enumerate(cells_low):
                    if ("кол-во" in c or "колво" in c
                            or "количество" in c or c == "кол."):
                        qty_col = j
                        break
                continue

        else:
            # ---------- строка с товаром ----------
            cells = list(row)
            if not cells:
                continue

            npp = _as_npp(cells[0])
            if npp is None:
                continue

            # имя — первая непустая НЕ-числовая ячейка после A
            name = None
            for c in cells[1:]:
                if _is_text_cell(c):
                    name = str(c).strip()
                    break
            if not name:
                continue

            # количество — сначала из колонки «Кол-во», иначе последняя цифра
            qty = None
            if qty_col is not None and qty_col < len(cells):
                qty = _as_qty(cells[qty_col])

            if qty is None:
                for c in reversed(cells[1:]):
                    q = _as_qty(c)
                    if q is not None:
                        qty = q
                        break

            if qty is None:
                continue

            doc.items.append(ReceiptItem(
                npp=npp, barcode="", name=name, qty=qty))

    if not doc.items:
        doc.errors.append("не найдено ни одной позиции")
    return doc


def parse_receipt(path):
    path = Path(path)
    suf = path.suffix.lower()
    if suf == ".pdf":
        return _parse_pdf(path, _extract_pdf_text(path))
    if suf in (".xls", ".xlsx"):
        return _parse_xls(path)
    raise ValueError("неизвестный формат: " + suf)


# ============================================================
#                     IDF-МАТЧИНГ
# ============================================================

def _normalize_name(s):
    if not s:
        return ""
    s = s.lower().replace("ё", "е")
    s = re.sub(r"[^a-zа-я0-9]+", " ", s)
    tokens = s.split()
    out = []
    for t in tokens:
        if t in _STOP_WORDS:
            continue
        rep = _SYNONYMS.get(t, t)
        if rep == "":
            continue
        out.append(rep)
    return " ".join(out)


def _tokens(name):
    return [t for t in _normalize_name(name).split() if t]


_CATALOG = {}
_CATALOG_IDF = {}
_CATALOG_FILE = "catalog_cache.json"


def _build_idf(cat):
    df = Counter()
    for c in cat:
        seen = set(_tokens(c.get("name") or ""))
        for t in seen:
            df[t] += 1
    N = max(1, len(cat))
    return {t: math.log((N + 1) / (freq + 1)) + 1.0 for t, freq in df.items()}


def get_catalog(wid):
    return _CATALOG.get(wid, [])


def set_catalog(wid, items):
    _CATALOG[wid] = list(items or [])
    _CATALOG_IDF[wid] = _build_idf(_CATALOG[wid])


def load_catalog_cache(root):
    global _CATALOG, _CATALOG_IDF
    f = Path(root) / _CATALOG_FILE
    if not f.exists():
        return 0
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return 0
    result = {}
    for k, v in (data or {}).items():
        try:
            wid = int(k)
            if isinstance(v, list):
                result[wid] = v
        except (TypeError, ValueError):
            continue
    _CATALOG = result
    _CATALOG_IDF = {wid: _build_idf(items) for wid, items in _CATALOG.items()}
    return sum(len(v) for v in _CATALOG.values())


def save_catalog_cache(root):
    f = Path(root) / _CATALOG_FILE
    try:
        f.write_text(
            json.dumps({str(k): v for k, v in _CATALOG.items()},
                       ensure_ascii=False, indent=2),
            encoding="utf-8")
        return True
    except Exception:
        return False


def load_catalog_from_csvs(root):
    global _CATALOG, _CATALOG_IDF
    root = Path(root)
    result = {}
    for f in root.glob("stock_*_*.csv"):
        m = re.match(r"stock_(\d+)_", f.name)
        if not m:
            continue
        try:
            wid = int(m.group(1))
        except ValueError:
            continue
        items = []
        try:
            text = f.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            continue
        for i, line in enumerate(text.splitlines()):
            if i == 0 and line.lower().startswith("id;"):
                continue
            if not line.strip():
                continue
            parts = line.split(";")
            if len(parts) < 2:
                continue
            try:
                item_id = int(parts[0].strip())
            except ValueError:
                continue
            name = parts[1].strip()
            if not name:
                continue
            try:
                amount = int(parts[2].strip()) if len(parts) > 2 else 0
            except ValueError:
                amount = 0
            items.append({"id": item_id, "name": name, "amount": amount})
        if items:
            result[wid] = len(items)
            if not _CATALOG.get(wid):
                _CATALOG[wid] = items
                _CATALOG_IDF[wid] = _build_idf(items)
    return result


_NAME_MAP = {}
_NAME_FILE = "name_mapping.json"


def get_name_mapping_file(root):
    return Path(root) / _NAME_FILE


def load_name_mapping(root):
    global _NAME_MAP
    f = Path(root) / _NAME_FILE
    if not f.exists():
        _NAME_MAP = {}
        return 0
    try:
        data = json.loads(f.read_text(encoding="utf-8-sig"))
    except Exception:
        return 0
    result = {}
    for k, v in (data or {}).items():
        try:
            result[str(k).strip()] = int(v)
        except (TypeError, ValueError):
            continue
    _NAME_MAP = result
    return len(result)


def save_name_mapping(root):
    f = Path(root) / _NAME_FILE
    try:
        f.write_text(
            json.dumps(_NAME_MAP, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8")
        return True
    except Exception:
        return False


def set_name_id(root, name, item_id):
    key = _normalize_name(name)
    if not key:
        return False
    if item_id is None:
        _NAME_MAP.pop(key, None)
    else:
        try:
            _NAME_MAP[key] = int(item_id)
        except (TypeError, ValueError):
            return False
    return save_name_mapping(root)


def _lookup_name_mapping(name):
    return _NAME_MAP.get(_normalize_name(name))


def name_mapping_count():
    return len(_NAME_MAP)


def _scoring(query_name, cand_name, idf):
    q = _tokens(query_name)
    c = _tokens(cand_name)
    if not q or not c:
        return 0.0
    sq, sc = set(q), set(c)
    common = sq & sc
    if not common:
        return 0.0
    weight_common = sum(idf.get(t, 1.0) for t in common)
    weight_q = sum(idf.get(t, 1.0) for t in sq)
    weight_c = sum(idf.get(t, 1.0) for t in sc)
    if weight_q == 0 or weight_c == 0:
        return 0.0
    base = weight_common / max(weight_q, weight_c)
    seq = SequenceMatcher(None, " ".join(q), " ".join(c)).ratio()
    return max(base, 0.5 * base + 0.5 * seq)


def _hard_ok(query_name, cand_name):
    q_low = (query_name or "").lower()
    c_low = (cand_name or "").lower()
    penalty = 0.0
    q_form = _detect_form(q_low)
    c_form = _detect_form(c_low)
    if q_form and c_form and q_form != c_form:
        return False, 1.0
    if q_form and not c_form:
        penalty += 0.30
    q_bad = ("бад" in q_low) or ("гчб" in q_low) or ("zt" in q_low)
    c_bad = ("бад" in c_low) or ("гчб" in c_low) or ("zt" in c_low)
    if q_bad and not c_bad:
        penalty += 0.35
    if c_bad and not q_bad:
        penalty += 0.15
    q_fl = _detect_flavors(q_low)
    c_fl = _detect_flavors(c_low)
    if q_fl:
        if not c_fl:
            penalty += 0.40
        elif not (q_fl & c_fl):
            return False, 1.0
        elif len(q_fl - c_fl) > 0:
            penalty += 0.20
    return True, min(1.0, penalty)


def resolve_item(item, wid, threshold=0.7, ambiguous_delta=0.10):
    item.match_id = None
    item.match_score = 0.0
    item.match_src = ""
    item.match_catalog_name = ""
    item.match_ambiguous = False
    item.match_alternatives = []
    # единый пользовательский маппинг — приоритет №1
    try:
        from write_off_user_mapping import (
            lookup_by_barcode as _um_bc,
            lookup_by_name as _um_name,
        )
        if item.barcode:
            _uid = _um_bc(wid, item.barcode)
            if _uid is not None:
                item.match_id = int(_uid)
                item.match_score = 1.0
                item.match_src = "user:ШК"
                return
        if item.name:
            _uid = _um_name(wid, item.name)
            if _uid is not None:
                item.match_id = int(_uid)
                item.match_score = 1.0
                item.match_src = "user:имя"
                return
    except Exception:
        pass
    mid = _lookup_name_mapping(item.name)
    if mid is not None:
        item.match_id = int(mid)
        item.match_score = 1.0
        item.match_src = "ручн"
        return
    cat = get_catalog(wid)
    if not cat:
        return
    idf = _CATALOG_IDF.get(wid) or {}
    scored = []
    for c in cat:
        cname = c.get("name") or ""
        if not cname:
            continue
        ok, penalty = _hard_ok(item.name, cname)
        if not ok:
            continue
        base = _scoring(item.name, cname, idf)
        if base <= 0:
            continue
        final = base * (1.0 - penalty)
        if final <= 0:
            continue
        scored.append((final, int(c.get("id")), cname))
    if not scored:
        return
    scored.sort(key=lambda x: (-x[0], x[1]))
    best_score, best_id, best_name = scored[0]
    item.match_score = round(best_score, 3)
    item.match_alternatives = [(i, n, round(s, 3)) for s, i, n in scored[:3]]
    if best_score < threshold:
        return
    if len(scored) >= 2:
        second = scored[1][0]
        if (best_score - second) < ambiguous_delta and second >= threshold - 0.05:
            item.match_id = best_id
            item.match_src = "авто?"
            item.match_catalog_name = best_name
            item.match_ambiguous = True
            return
    item.match_id = best_id
    item.match_src = "авто"
    item.match_catalog_name = best_name


def resolve_doc(doc, threshold=0.7):
    if not doc.wid:
        return
    for it in doc.items:
        resolve_item(it, doc.wid, threshold)


# ============================================================
#                     СЧЁТЧИК ПРИЁМОК
# ============================================================

_COUNTER_FILE = "receipt_counter.json"
_COUNTER_START = 1648
_COUNTER_STATE = {"last_number": _COUNTER_START}


def get_counter_file(root):
    return Path(root) / _COUNTER_FILE


def load_counter(root):
    global _COUNTER_STATE
    f = Path(root) / _COUNTER_FILE
    if not f.exists():
        _COUNTER_STATE = {"last_number": _COUNTER_START}
        save_counter(root)
        return _COUNTER_STATE
    try:
        data = json.loads(f.read_text(encoding="utf-8-sig"))
        n = int(data.get("last_number", _COUNTER_START))
        _COUNTER_STATE = {"last_number": n}
    except Exception:
        _COUNTER_STATE = {"last_number": _COUNTER_START}
    return _COUNTER_STATE


def save_counter(root):
    f = Path(root) / _COUNTER_FILE
    try:
        f.write_text(
            json.dumps(_COUNTER_STATE, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return True
    except Exception:
        return False


def peek_next_number():
    return _COUNTER_STATE.get("last_number", _COUNTER_START) + 1


def take_next_number(root):
    n = _COUNTER_STATE.get("last_number", _COUNTER_START) + 1
    _COUNTER_STATE["last_number"] = n
    save_counter(root)
    return n


def set_counter(root, value):
    try:
        _COUNTER_STATE["last_number"] = int(value)
        return save_counter(root)
    except (TypeError, ValueError):
        return False


def build_receipt_invoice(number, today=None):
    d = today or datetime.now()
    return f"Поставка Питер {d:%d/%m/%Y} №{number}"