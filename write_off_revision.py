"""Ревизия: парсер и генератор XLSX-файлов ревизии."""
import csv
import io
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, date
from pathlib import Path

from write_off_data import WAREHOUSES, WAREHOUSE_ORDER


@dataclass
class RevisionItem:
    npp: int
    item_id: int
    name: str
    system: int
    fact: int
    diff: int

    @property
    def needs_write_off(self):
        return self.diff < 0

    @property
    def needs_receipt(self):
        return self.diff > 0


@dataclass
class RevisionRow:
    item_id: int
    name: str
    system: int
    fact: int = None
    diff: int = None


@dataclass
class RevisionDoc:
    path: Path
    warehouse_title: str = ""
    wid: int = None
    items: list = field(default_factory=list)
    all_rows: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    file_parsed: bool = False

    @property
    def is_ready(self):
        return self.wid is not None and self.file_parsed and not self.errors

    @property
    def has_items(self):
        return bool(self.items)

    @property
    def write_off_items(self):
        return [it for it in self.items if it.diff < 0]

    @property
    def receipt_items(self):
        return [it for it in self.items if it.diff > 0]

    @property
    def total_write_off(self):
        return sum(abs(it.diff) for it in self.write_off_items)

    @property
    def total_receipt(self):
        return sum(it.diff for it in self.receipt_items)


def revision_title(wid):
    wh = WAREHOUSES.get(wid)
    if not wh:
        return f"Склад {wid}"
    return f"Склад {wh['name']}"


def _detect_wid(title):
    if not title:
        return None
    low = title.lower().replace("склад", "").strip()
    for wid, wh in WAREHOUSES.items():
        key = wh["name"].lower()
        if key and key in low:
            return wid
    return None


def _int_or_0(s):
    if s is None:
        return 0
    s = str(s).strip()
    if not s:
        return 0
    try:
        return int(float(s.replace(",", ".")))
    except (ValueError, TypeError):
        return 0


# ================== парсинг ==================

def _parse_revision_xlsx(path):
    import openpyxl
    doc = RevisionDoc(path=path)
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as e:
        doc.errors.append(f"не открыть xlsx: {e}")
        return doc
    ws = wb.active

    title = ws.cell(row=1, column=1).value
    if title:
        doc.warehouse_title = str(title).strip()
        doc.wid = _detect_wid(doc.warehouse_title)
        if doc.wid is None:
            doc.errors.append(f"не определить склад по «{title}»")

    header_idx = None
    header = None
    for r in range(1, 11):
        row = []
        for c in range(1, 8):
            v = ws.cell(row=r, column=c).value
            row.append(str(v or "").strip().lower())
        if row and row[0] == "id":
            header_idx = r
            header = row
            break
    if header_idx is None:
        doc.errors.append("не найден заголовок «ID | Наименование | Трек | Ревизия»")
        return doc
    doc.file_parsed = True

    def find_col(*names):
        for j, h in enumerate(header):
            for n in names:
                if n == h or n in h:
                    return j
        return None

    i_id = find_col("id")
    i_name = find_col("наименование", "название", "товар")
    i_sys = find_col("трек", "система", "системный")
    i_fact = find_col("ревизия", "факт", "принято", "реальное")

    if None in (i_id, i_name, i_sys, i_fact):
        doc.errors.append(f"не все колонки: {header}")
        return doc

    npp = 0
    for r in range(header_idx + 1, ws.max_row + 1):
        parts = []
        for c in range(1, 8):
            v = ws.cell(row=r, column=c).value
            parts.append("" if v is None else str(v).strip())

        id_raw = parts[i_id]
        if not id_raw:
            continue
        try:
            item_id = int(float(id_raw))
        except (ValueError, TypeError):
            continue

        name = parts[i_name]
        system = _int_or_0(parts[i_sys])
        fact_raw = parts[i_fact] if i_fact is not None else ""

        if fact_raw:
            fact = _int_or_0(fact_raw)
            diff = fact - system
        else:
            fact = None
            diff = None

        doc.all_rows.append(RevisionRow(
            item_id=item_id, name=name, system=system,
            fact=fact, diff=diff))

        if fact is not None and diff != 0:
            npp += 1
            doc.items.append(RevisionItem(
                npp=npp, item_id=item_id, name=name,
                system=system, fact=fact, diff=diff))

    return doc


def _parse_revision_csv(path):
    doc = RevisionDoc(path=path)
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except Exception as e:
        doc.errors.append(f"не прочитать файл: {e}")
        return doc

    lines = text.splitlines()
    if not lines:
        doc.errors.append("файл пустой")
        return doc

    delim = ";"
    for line in lines[:10]:
        s = line.strip().upper()
        if s.startswith("ID;"):
            delim = ";"
            break
        if s.startswith("ID,"):
            delim = ","
            break

    first = lines[0].split(delim)[0].strip()
    if first:
        doc.warehouse_title = first
        doc.wid = _detect_wid(first)
        if doc.wid is None:
            doc.errors.append(f"не определить склад по «{first}»")

    header_idx = -1
    header = None
    for i, line in enumerate(lines[:20]):
        parts = [p.strip().lower() for p in line.split(delim)]
        if parts and parts[0] == "id":
            header_idx = i
            header = parts
            break
    if header_idx < 0:
        doc.errors.append("не найден заголовок")
        return doc
    doc.file_parsed = True

    def _find_col(*names):
        for j, h in enumerate(header):
            for n in names:
                if n == h or n in h:
                    return j
        return None

    i_id = _find_col("id")
    i_name = _find_col("наименование", "название", "товар")
    i_sys = _find_col("трек", "система", "системный")
    i_fact = _find_col("ревизия", "факт", "принято", "реальное")

    if None in (i_id, i_name, i_sys, i_fact):
        doc.errors.append(f"не все колонки: {header}")
        return doc

    npp = 0
    for line in lines[header_idx + 1:]:
        parts = [p.strip() for p in line.split(delim)]
        if len(parts) <= max(i_id, i_name, i_sys, i_fact):
            continue
        if not parts[i_id]:
            continue
        try:
            item_id = int(float(parts[i_id]))
        except (ValueError, TypeError):
            continue
        name = parts[i_name]
        system = _int_or_0(parts[i_sys])
        fact_raw = parts[i_fact].strip() if i_fact is not None else ""

        if fact_raw:
            fact = _int_or_0(fact_raw)
            diff = fact - system
        else:
            fact = None
            diff = None

        doc.all_rows.append(RevisionRow(
            item_id=item_id, name=name, system=system,
            fact=fact, diff=diff))

        if fact is not None and diff != 0:
            npp += 1
            doc.items.append(RevisionItem(
                npp=npp, item_id=item_id, name=name,
                system=system, fact=fact, diff=diff))

    return doc


def parse_revision_file(path):
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return _parse_revision_xlsx(path)
    return _parse_revision_csv(path)


def build_revision_invoice(wid, today=None):
    d = today or datetime.now()
    return f"Выравнивание ревизии {d:%d/%m/%Y} {WAREHOUSES.get(wid, {}).get('name', f'wid{wid}')}"


# ================== пути ==================

def revision_dir(root):
    p = Path(root) / "revision"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        return Path(root)
    return p


def summary_dir(root):
    p = Path(root) / "revision" / "сводные"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        return Path(root)
    return p


def archive_dir(root, date_from, date_to):
    period = (f"{date_from.strftime('%d.%m.%Y')}-"
              f"{date_to.strftime('%d.%m.%Y')}")
    p = revision_dir(root) / "архив" / period
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        return None
    return p


# ================== генерация XLSX ревизии ==================

def save_revision_xlsx(root, catalog, wid):
    import openpyxl
    from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
    from openpyxl.worksheet.properties import PageSetupProperties

    out_dir = revision_dir(root)

    d = datetime.now().strftime("%Y-%m-%d_%H%M")
    safe_name = WAREHOUSES.get(wid, {}).get("name", f"wid{wid}")
    path = out_dir / f"revision_{safe_name}_{d}.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ревизия"

    thin = Side(border_style="thin", color="666666")
    border_all = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left", vertical="center", wrap_text=False)
    soft_red = PatternFill(start_color="FFE4E4", end_color="FFE4E4", fill_type="solid")

    # Объединяем уже 5 колонок (A:E)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=5)
    c = ws.cell(row=1, column=1, value=revision_title(wid))
    c.alignment = center
    c.font = Font(bold=True, size=14)
    c.border = border_all
    for col in range(1, 6):
        ws.cell(row=1, column=col).border = border_all
    ws.row_dimensions[1].height = 30

    ws.row_dimensions[2].height = 8

    # Добавили заголовок "Разница"
    headers = ["ID", "Наименование", "Трек", "Ревизия", "Разница"]
    for i, h in enumerate(headers, 1):
        cc = ws.cell(row=3, column=i, value=h)
        cc.font = Font(bold=True)
        cc.alignment = center
        cc.border = border_all
    ws.row_dimensions[3].height = 22

    seen = set()
    rows = []
    for it in catalog or []:
        try:
            cid = int(it.get("id"))
        except (TypeError, ValueError):
            continue
        if cid in seen:
            continue
        seen.add(cid)
        name = (it.get("name") or "").strip()
        try:
            amount = int(it.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0
        if amount == 0:
            continue
        rows.append((cid, name, amount))

    rows.sort(key=lambda r: (r[2], r[1].lower()))

    start = 4
    for idx, (cid, name, amount) in enumerate(rows):
        r = start + idx
        
        # 1: ID
        c1 = ws.cell(row=r, column=1, value=cid)
        c1.alignment = center; c1.border = border_all
        
        # 2: Наименование
        c2 = ws.cell(row=r, column=2, value=name)
        c2.alignment = left; c2.border = border_all
        
        # 3: Трек (системное количество)
        c3 = ws.cell(row=r, column=3, value=amount)
        c3.alignment = center; c3.border = border_all
        
        # 4: Ревизия (оставляем пустым для заполнения)
        c4 = ws.cell(row=r, column=4)
        c4.alignment = center; c4.border = border_all
        
        # 5: Разница (вставляем формулу, которая сработает, когда вы впишете Ревизию)
        c5 = ws.cell(row=r, column=5)
        c5.value = f'=IF(D{r}="","",D{r}-C{r})'
        if amount < 0:
            for col in range(1, 6):
                ws.cell(row=r, column=col).fill = soft_red


    widths = {"A": 8, "B": 60, "C": 10, "D": 12, "E": 12}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    ws.freeze_panes = "A4"

    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins.left = 0.3
    ws.page_margins.right = 0.3
    ws.page_margins.top = 0.4
    ws.page_margins.bottom = 0.4
    ws.page_margins.header = 0.2
    ws.page_margins.footer = 0.2
    ws.print_options.horizontalCentered = True
    last_row = start + len(rows) - 1 if rows else start
    ws.print_area = f"A1:E{last_row}"
    ws.print_title_rows = "1:3"

    try:
        wb.save(str(path))
        return path
    except Exception as e:
        raise RuntimeError(f"не сохранить xlsx: {e}")


# ================== сканирование файлов по диапазону ==================

_RE_REV_FILE = re.compile(r"^revision_(.+)_(\d{4}-\d{2}-\d{2})_(\d{4})\.xlsx$")


def _parse_rev_file_date(fname):
    """Возвращает (warehouse_name, date). None если формат не подходит."""
    m = _RE_REV_FILE.match(fname)
    if not m:
        return None, None
    wh_name = m.group(1)
    try:
        d = datetime.strptime(m.group(2), "%Y-%m-%d").date()
    except ValueError:
        return None, None
    return wh_name, d


def _scan_revision_files_in_range(root, date_from, date_to):
    """Возвращает {wid: (path, doc)} — самый свежий файл по каждому складу,
    у которого дата из имени попадает в [date_from, date_to]."""
    rev_dir = Path(root) / "revision"
    if not rev_dir.exists():
        return {}
    by_wid = {}
    for f in rev_dir.glob("revision_*.xlsx"):
        # пропускаем подпапки (архив, сводные) — здесь glob не зайдёт в них
        _wh_name, fdate = _parse_rev_file_date(f.name)
        if fdate is None:
            continue
        if fdate < date_from or fdate > date_to:
            continue
        try:
            doc = _parse_revision_xlsx(f)
        except Exception:
            continue
        if doc.wid is None:
            continue
        try:
            mtime = f.stat().st_mtime
        except Exception:
            mtime = 0
        old = by_wid.get(doc.wid)
        if old is None or old[0] < mtime:
            by_wid[doc.wid] = (mtime, f, doc)
    return {wid: (f, doc) for wid, (mt, f, doc) in by_wid.items()}


# ================== сводная ==================

def save_summary_xlsx(root, date_from, date_to):
    """Собирает сводную из revision/*.xlsx за период [date_from, date_to].
    Возвращает (path, stats)."""
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.worksheet.properties import PageSetupProperties

    root = Path(root)

    files_by_wid = _scan_revision_files_in_range(root, date_from, date_to)
    if not files_by_wid:
        return None, {"error":
            "нет файлов ревизии за "
            f"{date_from.strftime('%d.%m.%Y')} — "
            f"{date_to.strftime('%d.%m.%Y')}"}

    grouped = {wid: list(doc.all_rows)
               for wid, (f, doc) in files_by_wid.items()}

    ordered = [w for w in WAREHOUSE_ORDER if w in grouped]
    if not ordered:
        return None, {"error": "нет данных ни по одному складу"}

    out_dir = summary_dir(root)
    fname = (f"ревизия с {date_from.strftime('%d.%m.%Y')} "
             f"по {date_to.strftime('%d.%m.%Y')}.xlsx")
    path = out_dir / fname

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Сводная"

    thin = Side(border_style="thin", color="666666")
    border_all = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left", vertical="center")

    wo_fill = PatternFill(start_color="FFE4E4", end_color="FFE4E4", fill_type="solid")
    rc_fill = PatternFill(start_color="E4FFE4", end_color="E4FFE4", fill_type="solid")
    wh_fill = PatternFill(start_color="E0E7FF", end_color="E0E7FF", fill_type="solid")

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=6)
    c = ws.cell(row=1, column=1,
                value=(f"Ревизия с {date_from.strftime('%d.%m.%Y')} "
                       f"по {date_to.strftime('%d.%m.%Y')}"))
    c.alignment = center
    c.font = Font(bold=True, size=14)
    for col in range(1, 7):
        ws.cell(row=1, column=col).border = border_all
    ws.row_dimensions[1].height = 30
    ws.row_dimensions[2].height = 8

    headers = ["Склад", "ID", "Наименование", "Трек", "Факт", "Выравнено"]
    for i, h in enumerate(headers, 1):
        cc = ws.cell(row=3, column=i, value=h)
        cc.font = Font(bold=True)
        cc.alignment = center
        cc.border = border_all
    ws.row_dimensions[3].height = 22

    r = 4
    totals = {}
    for wid in ordered:
        items = grouped[wid]
        wh = WAREHOUSES.get(wid, {})
        wh_name = wh.get("name", f"wid{wid}")

        wo_n = wo_u = rc_n = rc_u = 0
        for it in items:
            d = getattr(it, "diff", None)
            if d is None:
                continue
            if d < 0:
                wo_n += 1; wo_u += abs(d)
            elif d > 0:
                rc_n += 1; rc_u += d
        totals[wid] = {"wo_n": wo_n, "wo_u": wo_u,
                       "rc_n": rc_n, "rc_u": rc_u}

        cc1 = ws.cell(row=r, column=1, value=wh_name)
        cc1.font = Font(bold=True, size=12)
        cc1.alignment = center
        for col in range(1, 7):
            cell = ws.cell(row=r, column=col)
            cell.fill = wh_fill
            cell.border = border_all
            cell.font = Font(bold=True, size=12)
        r += 1

        if not items:
            cc = ws.cell(row=r, column=2, value="нет строк")
            cc.alignment = center
            cc.font = Font(italic=True)
            for col in range(1, 7):
                ws.cell(row=r, column=col).border = border_all
            r += 1
        else:
            sorted_items = sorted(items, key=lambda x: (x.name or "").lower())
            for it in sorted_items:
                d = getattr(it, "diff", None)
                fact = getattr(it, "fact", None)

                cc1 = ws.cell(row=r, column=1, value="")
                cc1.alignment = center; cc1.border = border_all
                cc2 = ws.cell(row=r, column=2, value=it.item_id)
                cc2.alignment = center; cc2.border = border_all
                cc3 = ws.cell(row=r, column=3, value=it.name)
                cc3.alignment = left; cc3.border = border_all
                cc4 = ws.cell(row=r, column=4, value=it.system)
                cc4.alignment = center; cc4.border = border_all

                if fact is None:
                    cc5 = ws.cell(row=r, column=5, value="")
                    cc5.alignment = center; cc5.border = border_all
                    cc6 = ws.cell(row=r, column=6, value="")
                    cc6.alignment = center; cc6.border = border_all
                else:
                    cc5 = ws.cell(row=r, column=5, value=fact)
                    cc5.alignment = center; cc5.border = border_all
                    if d is None or d == 0:
                        cc6 = ws.cell(row=r, column=6, value="—")
                        cc6.alignment = center; cc6.border = border_all
                    else:
                        txt = f"+{d}" if d > 0 else str(d)
                        cc6 = ws.cell(row=r, column=6, value=txt)
                        cc6.alignment = center; cc6.border = border_all
                        fill = wo_fill if d < 0 else rc_fill
                        for col in (1, 2, 3, 4, 5, 6):
                            ws.cell(row=r, column=col).fill = fill
                r += 1

        r += 1

    cc = ws.cell(row=r, column=1, value="ИТОГИ")
    cc.font = Font(bold=True, size=13)
    cc.alignment = center
    for col in range(1, 7):
        ws.cell(row=r, column=col).border = border_all
        ws.cell(row=r, column=col).fill = wh_fill
    r += 1

    total_wo_n = total_wo_u = total_rc_n = total_rc_u = 0
    for wid in ordered:
        st = totals[wid]
        wh_name = WAREHOUSES.get(wid, {}).get("name", f"wid{wid}")
        total_wo_n += st["wo_n"]; total_wo_u += st["wo_u"]
        total_rc_n += st["rc_n"]; total_rc_u += st["rc_u"]
        cc1 = ws.cell(row=r, column=1, value=wh_name)
        cc1.font = Font(bold=True); cc1.border = border_all
        cc1.alignment = center
        cc4 = ws.cell(row=r, column=4,
                      value=f"списать: {st['wo_n']} / {st['wo_u']}")
        cc4.border = border_all
        cc6 = ws.cell(row=r, column=6,
                      value=f"принять: {st['rc_n']} / {st['rc_u']}")
        cc6.border = border_all
        for col in (2, 3, 5):
            ws.cell(row=r, column=col).border = border_all
        r += 1

    cc1 = ws.cell(row=r, column=1, value="ВСЕГО")
    cc1.font = Font(bold=True); cc1.border = border_all
    cc1.alignment = center
    cc4 = ws.cell(row=r, column=4,
                  value=f"списать: {total_wo_n} / {total_wo_u}")
    cc4.font = Font(bold=True); cc4.border = border_all
    cc6 = ws.cell(row=r, column=6,
                  value=f"принять: {total_rc_n} / {total_rc_u}")
    cc6.font = Font(bold=True); cc6.border = border_all
    for col in (2, 3, 5):
        ws.cell(row=r, column=col).border = border_all
    r += 1

    widths = {"A": 22, "B": 8, "C": 58, "D": 8, "E": 8, "F": 10}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_margins.left = 0.3
    ws.page_margins.right = 0.3
    ws.page_margins.top = 0.4
    ws.page_margins.bottom = 0.4
    ws.print_options.horizontalCentered = True
    ws.print_area = f"A1:F{r - 1}"
    ws.print_title_rows = "1:3"

    try:
        wb.save(str(path))
    except Exception as e:
        return None, {"error": f"не сохранить: {e}"}

    # ====== перемещение использованных файлов в архив ======
    arch = archive_dir(root, date_from, date_to)
    moved = []
    if arch is not None:
        for wid, (f, doc) in files_by_wid.items():
            try:
                target = arch / f.name
                if target.exists():
                    stamp = datetime.now().strftime("%H%M%S")
                    target = arch / f"{f.stem}_{stamp}{f.suffix}"
                shutil.move(str(f), str(target))
                moved.append(f.name)
            except Exception:
                pass

    return path, {"ordered": ordered, "totals": totals,
                  "source": "revision/",
                  "range": (date_from, date_to),
                  "moved": moved}