"""Экспорт накладной приёмки в xlsx формата «Товарная накладная».

Работает по шаблону: файл `receipt_template.xlsx` рядом с программой.
Все ширины, объединения, рамки, стили берутся из шаблона — программа
только подставляет значения (номер, дата, поставщик, покупатель, товары).
Если шаблона нет — генерирует книгу с нуля.

Дополнительно создаёт лист «Компоненты» — рабочий формат для вкладки
«Списание».
"""

import re
from datetime import datetime, date
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter


# ============================================================
#                       КОНСТАНТЫ
# ============================================================

WAREHOUSE_FULL_NAMES = {
    7: "КРАЕР",
    9: "АТЛАНТИК",
    8: "АРГО",
    5: "АПОЛЛОН 7",
}

DEFAULT_PREFIX = "ЦПКЗ"
DEFAULT_SUPPLIER = "РУБИН"

TEMPLATE_NAME = "receipt_template.xlsx"

N_COLS = 13
COL_LABEL = 1
COL_VALUE = 4
COL_NAME_FIRST = 2
COL_NAME_LAST = 12
COL_QTY = 13


# ============================================================
#                    ВСПОМОГАТЕЛЬНОЕ
# ============================================================

def _safe_name(s, max_len=180):
    if not s:
        return "receipt"
    s = re.sub(r'[\\/:*?"<>|]+', "_", s).strip()
    return s[:max_len] or "receipt"


def _pick_target(out_dir, base_name):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{base_name}.xlsx"
    if not target.exists():
        return target
    i = 2
    while True:
        cand = out_dir / f"{base_name} ({i}).xlsx"
        if not cand.exists():
            return cand
        i += 1


def _thin_border():
    thin = Side(border_style="thin", color="666666")
    return Border(left=thin, right=thin, top=thin, bottom=thin)


def _find_template(out_dir=None):
    candidates = []
    try:
        candidates.append(Path(__file__).parent / TEMPLATE_NAME)
    except Exception:
        pass
    if out_dir is not None:
        try:
            out_dir = Path(out_dir)
            candidates.append(out_dir / TEMPLATE_NAME)
            candidates.append(out_dir.parent / TEMPLATE_NAME)
        except Exception:
            pass
    for c in candidates:
        try:
            if c.exists() and c.is_file():
                return c
        except Exception:
            continue
    return None


def _find_row_with_prefix(ws, prefix, col=1, max_row=None):
    pref = str(prefix).strip().lower()
    if not pref:
        return None
    top = max_row if max_row is not None else (ws.max_row or 1)
    for r in range(1, top + 1):
        v = ws.cell(row=r, column=col).value
        if v is None:
            continue
        s = str(v).strip().lower()
        if s.startswith(pref):
            return r
    return None


def _find_title_row(ws):
    top = min(ws.max_row or 1, 15)
    left = min(ws.max_column or 1, 5)
    for r in range(1, top + 1):
        for c in range(1, left + 1):
            v = ws.cell(row=r, column=c).value
            if v and isinstance(v, str):
                low = v.lower()
                if "товарная" in low and "накладная" in low:
                    return r, c
    return 1, 1


def _set_value(ws, row, col, value):
    for mr in list(ws.merged_cells.ranges):
        if (mr.min_row <= row <= mr.max_row
                and mr.min_col <= col <= mr.max_col):
            ws.cell(row=mr.min_row, column=mr.min_col).value = value
            return
    ws.cell(row=row, column=col).value = value


def _collect_items(doc):
    out = []
    for it in (doc.items or []):
        name = (getattr(it, "name", "") or "").strip()
        if not name:
            continue
        try:
            qty = int(getattr(it, "qty", 0) or 0)
        except (TypeError, ValueError):
            qty = 0
        if qty <= 0:
            continue
        out.append((name, qty))
    return out


# ============================================================
#            ЭКСПОРТ ПО ШАБЛОНУ (основной путь)
# ============================================================

def _export_via_template(template_path, doc, out_path,
                          invoice_number, invoice_prefix, invoice_date,
                          buyer_name, supplier_name):
    wb = openpyxl.load_workbook(template_path)
    ws = wb.active

    t_row, t_col = _find_title_row(ws)
    title = (f"Товарная накладная № {invoice_prefix} {invoice_number}"
             f"            {invoice_date.strftime('%d.%m.%Y')}")
    _set_value(ws, t_row, t_col, title)

    s_row = _find_row_with_prefix(ws, "Поставщик", col=1)
    if s_row is not None:
        _set_value(ws, s_row, COL_VALUE, f'ООО "{supplier_name}"')

    b_row = _find_row_with_prefix(ws, "Покупатель", col=1)
    if b_row is not None:
        _set_value(ws, b_row, COL_VALUE, f'ООО "{buyer_name}"')

    h_row = _find_row_with_prefix(ws, "№ пп", col=1)
    if h_row is None:
        h_row = _find_row_with_prefix(ws, "наименование", col=2)
    if h_row is None:
        h_row = t_row + 5

    sign_row = _find_row_with_prefix(ws, "Груз сдал", col=1)
    if sign_row is None:
        sign_row = _find_row_with_prefix(ws, "Груз", col=8)
    if sign_row is None:
        sign_row = ws.max_row or (h_row + 20)

    data_start = h_row + 1
    data_end = sign_row - 1
    if data_end < data_start:
        data_end = data_start

    for r in range(data_start, data_end + 1):
        _set_value(ws, r, COL_LABEL, None)
        _set_value(ws, r, COL_NAME_FIRST, None)
        _set_value(ws, r, COL_QTY, None)

    items = _collect_items(doc)
    avail = data_end - data_start + 1
    for i, (name, qty) in enumerate(items[:avail], start=1):
        r = data_start + i - 1
        _set_value(ws, r, COL_LABEL, i)
        _set_value(ws, r, COL_NAME_FIRST, name)
        _set_value(ws, r, COL_QTY, qty)

    if "Компоненты" in wb.sheetnames:
        del wb["Компоненты"]
    ws2 = wb.create_sheet("Компоненты")
    _fill_components_sheet(ws2, doc)

    wb.save(str(out_path))
    return out_path


def _fill_components_sheet(ws, doc):
    thin = _thin_border()
    center = Alignment(horizontal="center", vertical="center")
    headers = ["Компонент", "Списать, шт.", "Артикул компонента", "ШК"]
    ws.append(headers)
    for col in range(1, 5):
        cc = ws.cell(row=1, column=col)
        cc.font = Font(bold=True)
        cc.alignment = center
        cc.border = thin
        cc.fill = PatternFill("solid", fgColor="DDEBF7")

    for name, qty in _collect_items(doc):
        ws.append([name, qty, "", ""])
        r = ws.max_row
        for col in range(1, 5):
            ws.cell(row=r, column=col).border = thin

    ws.column_dimensions["A"].width = 60
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 22
    ws.column_dimensions["D"].width = 18
    ws.freeze_panes = "A2"


# ============================================================
#         ЭКСПОРТ С НУЛЯ (fallback, если нет шаблона)
# ============================================================

def _export_generate(doc, out_path,
                      invoice_number, invoice_prefix, invoice_date,
                      buyer_name, supplier_name):
    wb = openpyxl.Workbook()
    border_all = _thin_border()
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center")

    ws = wb.active
    ws.title = "Накладная"

    ws.merge_cells(start_row=1, start_column=1,
                   end_row=1, end_column=N_COLS)
    ws.cell(row=1, column=1,
            value=(f"Товарная накладная № {invoice_prefix} {invoice_number}"
                   f"            {invoice_date.strftime('%d.%m.%Y')}")
            ).font = Font(bold=True, size=14)
    ws.cell(row=1, column=1).alignment = center
    for col in range(1, N_COLS + 1):
        ws.cell(row=1, column=col).border = border_all
    ws.row_dimensions[1].height = 34
    ws.row_dimensions[2].height = 10

    ws.cell(row=3, column=COL_LABEL, value="Поставщик:").font = Font(bold=True)
    ws.cell(row=3, column=COL_LABEL).alignment = left
    ws.cell(row=3, column=COL_VALUE,
            value=f'ООО "{supplier_name}"').font = Font(bold=True)
    for col in range(1, N_COLS + 1):
        ws.cell(row=3, column=col).border = border_all
    ws.row_dimensions[3].height = 22

    ws.cell(row=4, column=COL_LABEL, value="Покупатель:").font = Font(bold=True)
    ws.cell(row=4, column=COL_LABEL).alignment = left
    ws.cell(row=4, column=COL_VALUE,
            value=f'ООО "{buyer_name}"').font = Font(bold=True)
    for col in range(1, N_COLS + 1):
        ws.cell(row=4, column=col).border = border_all
    ws.row_dimensions[4].height = 22
    ws.row_dimensions[5].height = 8

    ws.cell(row=6, column=COL_LABEL, value="№ пп").font = Font(bold=True)
    ws.cell(row=6, column=COL_LABEL).alignment = center
    ws.merge_cells(start_row=6, start_column=COL_NAME_FIRST,
                   end_row=6, end_column=COL_NAME_LAST)
    ws.cell(row=6, column=COL_NAME_FIRST,
            value="Наименование товара").font = Font(bold=True)
    ws.cell(row=6, column=COL_NAME_FIRST).alignment = center
    ws.cell(row=6, column=COL_QTY, value="Кол-во").font = Font(bold=True)
    ws.cell(row=6, column=COL_QTY).alignment = center
    for col in range(1, N_COLS + 1):
        ws.cell(row=6, column=col).border = border_all
    ws.row_dimensions[6].height = 22

    row = 7
    items = _collect_items(doc)
    for i, (name, qty) in enumerate(items, start=1):
        ws.cell(row=row, column=COL_LABEL, value=i).alignment = center
        ws.merge_cells(start_row=row, start_column=COL_NAME_FIRST,
                       end_row=row, end_column=COL_NAME_LAST)
        ws.cell(row=row, column=COL_NAME_FIRST, value=name).alignment = left
        ws.cell(row=row, column=COL_QTY, value=qty).alignment = center
        for col in range(1, N_COLS + 1):
            ws.cell(row=row, column=col).border = border_all
        ws.row_dimensions[row].height = 20
        row += 1

    target_last = 6 + max(15, len(items))
    while row <= target_last:
        for col in range(1, N_COLS + 1):
            ws.cell(row=row, column=col).border = border_all
        ws.row_dimensions[row].height = 16
        row += 1
    row += 1

    ws.cell(row=row, column=COL_LABEL, value="Груз сдал:").font = Font(bold=True)
    for col in range(1, 8):
        ws.cell(row=row, column=col).border = border_all
    ws.cell(row=row, column=8, value="Груз принял:").font = Font(bold=True)
    for col in range(8, N_COLS + 1):
        ws.cell(row=row, column=col).border = border_all
    ws.row_dimensions[row].height = 26
    row += 2
    ws.cell(row=row, column=COL_LABEL, value="М.П.").font = Font(bold=True)

    ws.column_dimensions["A"].width = 16
    for col in range(COL_NAME_FIRST, COL_NAME_LAST + 1):
        ws.column_dimensions[get_column_letter(col)].width = 9
    ws.column_dimensions["M"].width = 12

    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    try:
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    except Exception:
        pass
    ws.print_options.horizontalCentered = True

    ws2 = wb.create_sheet("Компоненты")
    _fill_components_sheet(ws2, doc)

    wb.save(str(out_path))
    return out_path


# ============================================================
#                     ГЛАВНАЯ ФУНКЦИЯ
# ============================================================

def export_receipt_to_xls(doc, out_dir,
                          invoice_number=None,
                          invoice_prefix=None,
                          invoice_date=None,
                          buyer_name=None,
                          supplier_name=None,
                          template_path=None):
    if invoice_prefix is None:
        invoice_prefix = DEFAULT_PREFIX
    invoice_prefix = str(invoice_prefix).strip() or DEFAULT_PREFIX

    if invoice_number is None:
        invoice_number = getattr(doc, "invoice_no", "") or ""
    invoice_number = str(invoice_number).strip()
    if not invoice_number:
        invoice_number = datetime.now().strftime("%H%M%S")

    if invoice_date is None:
        invoice_date = datetime.now().date()

    if buyer_name is None:
        wid = getattr(doc, "wid", None)
        buyer_name = WAREHOUSE_FULL_NAMES.get(wid) \
            or (getattr(doc, "buyer", "") or "").upper() \
            or "КРАЕР"

    if supplier_name is None:
        supplier_name = (getattr(doc, "supplier", "") or "").upper() \
            or DEFAULT_SUPPLIER

    src = Path(doc.path)
    base = _safe_name(src.stem)
    target = _pick_target(out_dir, base)

    tpl = Path(template_path) if template_path else _find_template(out_dir)

    if tpl is not None and tpl.exists() and tpl.is_file():
        try:
            return _export_via_template(
                tpl, doc, target,
                invoice_number=invoice_number,
                invoice_prefix=invoice_prefix,
                invoice_date=invoice_date,
                buyer_name=buyer_name,
                supplier_name=supplier_name,
            )
        except Exception as e:
            print(f"[receipt_export] шаблон не сработал: {e}, генерация с нуля")

    return _export_generate(
        doc, target,
        invoice_number=invoice_number,
        invoice_prefix=invoice_prefix,
        invoice_date=invoice_date,
        buyer_name=buyer_name,
        supplier_name=supplier_name,
    )


export_receipt_to_fbs = export_receipt_to_xls