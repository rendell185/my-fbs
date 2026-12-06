# -*- coding: utf-8 -*-
"""Генератор этикеток «Маркировка ЗЯ» (1 колонка, 6 строк на лист)."""
import re
from pathlib import Path

try:
    from docx import Document
    from docx.shared import Pt, Mm
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False


def _clean(s):
    if not s: 
        return ""
    s = re.sub(r'[\[\]{}|\\]', '', s)
    s = s.replace('underline', '').replace('\u00a0', ' ')
    return s.strip()


def _extract_all_text(doc):
    """Достает текст из параграфов, таблиц и скрытых блоков."""
    text_parts = []
    for p in doc.element.body.iter(qn('w:p')):
        p_text = []
        for r in p.iter(qn('w:r')):
            for child in r:
                if child.tag == qn('w:t'):
                    p_text.append(child.text or "")
                elif child.tag == qn('w:br'):
                    p_text.append("\n")
        if p_text:
            text_parts.append("".join(p_text))
    return "\n".join(text_parts)


def parse_shipments(src_path):
    """Парсит исходный файл и возвращает список отгрузок."""
    if not HAS_DOCX:
        raise RuntimeError("Нужен python-docx: pip install python-docx")

    doc = Document(str(src_path))
    text = _extract_all_text(doc)
    
    parts = re.split(r'(?i)Грузоотправитель\s*:\s*', text)
    shipments = []
    
    for part in parts[1:]:
        lines = [ln.strip() for ln in part.split('\n') if ln.strip()]
        if not lines: 
            continue
        
        sender = _clean(lines[0])
        rec_lines = []
        addr_lines = []
        in_rec = False
        in_addr = False
        upd = ""
        order = ""
        total_boxes = 0
        
        for ln in lines[1:]:
            if "УПД" in ln:
                upd = _clean(ln)
                break
            if "Грузополучатель" in ln:
                in_rec = True
                continue
            
            clean_ln = _clean(ln)
            if not clean_ln:
                continue

            if in_rec:
                # Если начинается адрес (Моск, индекс, г., ул.) - переключаем
                if re.match(r'^(?:Моск|МО|\d{6}|г\.|ул\.|д\.|дом)', clean_ln, re.IGNORECASE):
                    in_rec = False
                    in_addr = True
                    
                if in_rec:
                    rec_lines.append(clean_ln)
                elif in_addr:
                    addr_lines.append(clean_ln)
                    
        for ln in lines:
            if "Заказ" in ln:
                order = _clean(ln)
            m = re.search(r'(\d+)\s+из\s+(\d+)', ln)
            if m:
                total_boxes = int(m.group(2))

        if not addr_lines and len(rec_lines) > 1:
            addr_lines = [rec_lines.pop()]

        shipments.append({
            "sender": sender,
            "recipient": " ".join(rec_lines),
            "address": " ".join(addr_lines),
            "upd": upd,
            "order": order,
            "total_boxes": total_boxes
        })
    return shipments


def _add_label(cell, ship, label_text, font_size=10):
    """Заполняет ячейку абзацами в точности как в шаблоне."""
    cell.text = ""
    cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
    
    # Внутренние отступы ячейки
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', '0'), ('left', '108'), ('bottom', '0'), ('right', '108')]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), val)
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

    def add_para(text, bold=False, italic=False, underline=False):
        p = cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER  # <--- ЦЕНТРИРУЕМ ЗДЕСЬ
        if text:
            r = p.add_run(text)
            r.bold = bold
            r.italic = italic
            r.underline = underline
            r.font.size = Pt(font_size)
            r.font.name = "Arial"
        return p

    # Первый абзац
    p0 = cell.paragraphs[0]
    p0.paragraph_format.space_after = Pt(0)
    p0.paragraph_format.space_before = Pt(0)
    p0.paragraph_format.line_spacing = 1.0
    p0.alignment = WD_ALIGN_PARAGRAPH.CENTER       # <--- ЦЕНТРИРУЕМ ЗДЕСЬ
    
    r0 = p0.add_run(f"Грузоотправитель: {ship['sender']}")
    r0.bold = True
    r0.underline = True
    r0.font.size = Pt(font_size)
    r0.font.name = "Arial"

    # Остальные строки
    add_para("Грузополучатель:", bold=True, underline=True)
    add_para(ship.get("recipient", ""), bold=True, underline=True)
    add_para(ship.get("address", ""), bold=True, underline=False) # Адрес без подчеркивания
    add_para(ship.get("upd", ""), bold=True, italic=True, underline=True)
    add_para(ship.get("order", ""), bold=True, italic=True, underline=True)
    add_para("Количество коробов:", bold=True, italic=True, underline=True)
    add_para(label_text, bold=True, italic=True, underline=True)


def build_document_for_shipment(ship, out_path, per_page=6, cols=1, font_size=10):
    """Генерирует Word-файл (по умолчанию 1 колонка, 6 строк на страницу)."""
    if not HAS_DOCX:
        raise RuntimeError("Нужен python-docx: pip install python-docx")
    
    rows_per_page = per_page // cols
    cell_w_mm = 190 / cols
    row_h_mm = 277 / rows_per_page 

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.top_margin = sec.bottom_margin = Mm(10)
    sec.left_margin = sec.right_margin = Mm(10)

    st = doc.styles["Normal"]
    st.font.size = Pt(font_size)
    st.font.name = "Arial"
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.space_before = Pt(0)

    total = ship["total_boxes"]
    labels = [f"{k} из {total}" for k in range(1, total + 1)]
    pages = [labels[i:i + per_page] for i in range(0, len(labels), per_page)]

    total_pages = 0
    for page_labels in pages:
        if total_pages > 0:
            brk = doc.add_paragraph()
            brk.paragraph_format.space_after = Pt(0)
            brk.paragraph_format.space_before = Pt(0)
            brk.add_run().add_break(WD_BREAK.PAGE)

        table = doc.add_table(rows=rows_per_page, cols=cols)
        table.autofit = False
        table.alignment = WD_TABLE_ALIGNMENT.CENTER

        # --- ЖЕСТКАЯ ФИКСАЦИЯ ТАБЛИЦЫ ---
        tblPr = table._tbl.tblPr
        for el in tblPr.findall(qn('w:tblW')):
            tblPr.remove(el)
        for el in tblPr.findall(qn('w:tblInd')):
            tblPr.remove(el)

        # Устанавливаем ширину 190мм (10773 twips)
        tblW = OxmlElement('w:tblW')
        tblW.set(qn('w:w'), '10773')
        tblW.set(qn('w:type'), 'dxa')
        tblPr.append(tblW)

        # Убираем отступ слева
        tblInd = OxmlElement('w:tblInd')
        tblInd.set(qn('w:w'), '0')
        tblInd.set(qn('w:type'), 'dxa')
        tblPr.append(tblInd)

        # Фиксированный макет
        tblLayout = OxmlElement('w:tblLayout')
        tblLayout.set(qn('w:type'), 'fixed')
        tblPr.append(tblLayout)

        # --- ФИКСАЦИЯ КОЛОНОК И СТРОК ---
        tblGrid = table._tbl.tblGrid
        for gridCol in tblGrid.gridCol_lst:
            gridCol.w = Mm(cell_w_mm) # Используем Mm() для предотвращения TypeError

        for row in table.rows:
            for cell in row.cells:
                cell.width = Mm(cell_w_mm)
            
            trPr = row._tr.get_or_add_trPr()
            trHeight = OxmlElement('w:trHeight')
            trHeight.set(qn('w:val'), str(int(row_h_mm * 56.7))) 
            trHeight.set(qn('w:hRule'), 'atLeast')
            trPr.append(trHeight)

        # Заполняем этикетки
        for i, label in enumerate(page_labels):
            _add_label(table.cell(i // cols, i % cols), ship, label, font_size)

        # Пустые ячейки на последней странице
        for i in range(len(page_labels), rows_per_page * cols):
            cell = table.cell(i // cols, i % cols)
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.space_before = Pt(0)

        total_pages += 1

    doc.add_paragraph()
    doc.save(str(out_path))
    return total_pages

from docx.shared import RGBColor

import copy
import math
import re
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn

def generate_city_labels(city, items, template_path, out_path):
    if not template_path.exists():
        raise FileNotFoundError("Шаблон не найден!")

    doc = Document(str(template_path))
    if not doc.tables:
        raise ValueError("В шаблоне нет таблицы!")

    # 1. УДАЛЯЕМ ВСЕ ЕБУЧИЕ ПУСТЫЕ АБЗАЦЫ (из-за них пустые страницы)
    for p in list(doc.paragraphs):
        if not p.text.strip() and p._element.getparent() is not None:
            p._element.getparent().remove(p._element)

    base_tbl = doc.tables[0]
    base_tbl_element = base_tbl._tbl

    # 2. ЦЕНТРИРУЕМ ТАБЛИЦУ И УБИРАЕМ ОТСТУП СЛЕВА
    base_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tblPr = base_tbl._tbl.tblPr
    for el in tblPr.findall(qn('w:tblInd')):
        tblPr.remove(el) # Удаляем отступ, чтобы не съезжало вправо

    unique_names = list(dict.fromkeys([item["name"] for item in items]))
    cols = 3
    per_page = 12
    pages = [unique_names[i:i + per_page] for i in range(0, len(unique_names), per_page)]

    for page_idx, page_labels in enumerate(pages):
        if page_idx > 0:
            doc.add_page_break()
            new_tbl = copy.deepcopy(base_tbl_element)
            doc.element.body.append(new_tbl)
            current_tbl = doc.tables[-1]
            
            # Центрируем клонированную таблицу и убираем отступ
            current_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            tblPr = current_tbl._tbl.tblPr
            for el in tblPr.findall(qn('w:tblInd')):
                tblPr.remove(el)
        else:
            current_tbl = base_tbl

        # Если товаров мало (например, 2), удаляем лишние строки
        needed_rows = math.ceil(len(page_labels) / cols)
        max_rows = len(current_tbl.rows)
        if needed_rows < max_rows:
            for _ in range(max_rows - needed_rows):
                current_tbl._tbl.remove(current_tbl.rows[-1]._tr)
            max_rows = needed_rows

        for i, label_text in enumerate(page_labels):
            row_idx = i // cols
            col_idx = i % cols
            cell = current_tbl.cell(row_idx, col_idx)

            for p in cell.paragraphs:
                for run in p.runs:
                    # Ищем TEST (в любом регистре) и заменяем на товар
                    run.text = re.sub(r'(?i)test|тест', label_text, run.text)
                    # Заменяем город в квадратных скобках
                    run.text = re.sub(r'\[.*?\]', f'[{city}]', run.text)

        # Очищаем пустые ячейки в последней строке
        total_cells = len(page_labels)
        total_cells_in_table = max_rows * cols
        for i in range(total_cells, total_cells_in_table):
            row_idx = i // cols
            col_idx = i % cols
            cell = current_tbl.cell(row_idx, col_idx)
            for p in cell.paragraphs:
                for run in p.runs:
                    run.text = re.sub(r'(?i)test|тест', '', run.text)
                    run.text = re.sub(r'\[.*?\]', '', run.text)

    # В самом конце (после всех таблиц) снова вычищаем пустые абзацы, чтобы не было пустого листа
    for p in list(doc.paragraphs):
        if not p.text.strip() and p._element.getparent() is not None:
            if len(doc.paragraphs) > 1:
                p._element.getparent().remove(p._element)

    doc.save(str(out_path))
    return True
    
def plan_summary(shipments):
    out = []
    for sh in shipments:
        n = sh["total_boxes"]
        out.append((sh, n, (n + 5) // 6))
    return out