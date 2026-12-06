# -*- coding: utf-8 -*-
"""Экспорт отчёта сверки FBS↔Nowtrack в отдельный Excel с 3 листами."""
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side


WH_NAMES = {9: "Атлантик", 7: "Краер", 8: "Арго"}

_HDR_FILL = "3B6FB8"
_FILL_OK   = "C6EFCE"
_FILL_OVER = "FFC7CE"     # недосписано (WB > трек)
_FILL_UNDER= "FFEB9C"     # пересписано (трек > WB)
_FILL_ONLY_WB    = "D9C2F0"
_FILL_ONLY_TRACK = "BDD7EE"


def _thin():
    t = Side(border_style="thin", color="A0A0A0")
    return Border(left=t, right=t, top=t, bottom=t)


def _hdr(cell):
    cell.font = Font(bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor=_HDR_FILL)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = _thin()


def _classify(wb_qty, track_qty):
    if wb_qty == 0 and track_qty == 0:
        return None
    if wb_qty == 0:
        return "Только в Треке"
    if track_qty == 0:
        return "Только в WB"
    if wb_qty == track_qty:
        return "ОК"
    if wb_qty > track_qty:
        return "Недосписано"
    return "Пересписано"


def _fill_for(status):
    return {
        "ОК":           _FILL_OK,
        "Недосписано":  _FILL_OVER,
        "Пересписано":  _FILL_UNDER,
        "Только в WB":  _FILL_ONLY_WB,
        "Только в Треке": _FILL_ONLY_TRACK,
    }.get(status)


def export_reconcile_report(root, combined, date_str):
    """Сохраняет отчёт в сверка_excel/{date_str}/Сверка_{date_str}.xlsx."""
    root = Path(root)
    out_dir = root / "сверка_excel" / date_str
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"Сверка_{date_str}.xlsx"

    wb = openpyxl.Workbook()

    # ── Лист 1: Сводка ────────────────────────────────────────
    ws = wb.active
    ws.title = "Сводка"

    ws["A1"] = "Сверка FBS (Wildberries) и Nowtrack"
    ws["A1"].font = Font(bold=True, size=16)
    ws.merge_cells("A1:D1")
    ws["A2"] = f"Дата: {date_str}"
    ws["A2"].font = Font(italic=True, size=12)
    ws.merge_cells("A2:D2")

    supplies_total = len(combined)
    supplies_ok = sum(
        1 for s in combined
        if all(it["wb_qty"] == it["track_qty"] for it in s["items"]))
    supplies_diff = supplies_total - supplies_ok
    wb_total = sum(s["total_wb"] for s in combined)
    track_total = sum(s["total_track"] for s in combined)

    ws["A4"] = "Показатель"
    ws["B4"] = "Значение"
    _hdr(ws["A4"]); _hdr(ws["B4"])

    rows = [
        ("Поставок всего",            supplies_total),
        ("Идеальных (всё сошлось)",   supplies_ok),
        ("С расхождениями",            supplies_diff),
        ("Единиц по WB",               wb_total),
        ("Единиц по Треку",            track_total),
        ("Общее расхождение (шт.)",    abs(wb_total - track_total)),
    ]
    for i, (k, v) in enumerate(rows, start=5):
        kc = ws.cell(row=i, column=1, value=k)
        kc.border = _thin()
        vc = ws.cell(row=i, column=2, value=v)
        vc.border = _thin()
        vc.alignment = Alignment(horizontal="right")

    r = 13
    ws.cell(row=r, column=1, value="По складам").font = Font(bold=True, size=13)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    r += 1
    headers = ["Склад", "Поставок", "WB шт.", "Трек шт.", "Расхождение", "Статус"]
    for j, h in enumerate(headers, start=1):
        _hdr(ws.cell(row=r, column=j, value=h))
    r += 1
    for wid in (9, 7, 8):
        s_items = [s for s in combined if s["wid"] == wid]
        if not s_items:
            continue
        ok_n = sum(1 for s in s_items
                   if all(it["wb_qty"] == it["track_qty"] for it in s["items"]))
        wb_s = sum(s["total_wb"] for s in s_items)
        tk_s = sum(s["total_track"] for s in s_items)
        status = "ВСЁ ОК" if ok_n == len(s_items) else "Есть расхождения"
        vals = [WH_NAMES[wid], len(s_items), wb_s, tk_s,
                abs(wb_s - tk_s), status]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(row=r, column=j, value=v)
            c.border = _thin()
            if j == 6:
                c.fill = PatternFill(
                    "solid", fgColor=_FILL_OK if status == "ВСЁ ОК" else _FILL_UNDER)
        r += 1

    ws.column_dimensions["A"].width = 28
    for col in "BCDEF":
        ws.column_dimensions[col].width = 16

    # ── Лист 2: Расхождения ───────────────────────────────────
    ws2 = wb.create_sheet("Расхождения")
    h2 = ["Склад", "Поставка", "ID", "Артикул", "Наименование",
          "WB, шт.", "Трек, шт.", "Разница", "Статус"]
    for j, h in enumerate(h2, start=1):
        _hdr(ws2.cell(row=1, column=j, value=h))

    r = 2
    for supp in combined:
        wid = supp["wid"]
        for it in supp["items"]:
            wb_q = it["wb_qty"]
            tk_q = it["track_qty"]
            status = _classify(wb_q, tk_q)
            if status is None or status == "ОК":
                continue
            diff = wb_q - tk_q
            vals = [WH_NAMES[wid], supp["sid"],
                    it.get("id") or "", it.get("art") or "",
                    it.get("name") or "",
                    wb_q, tk_q, f"{diff:+d}", status]
            for j, v in enumerate(vals, start=1):
                c = ws2.cell(row=r, column=j, value=v)
                c.border = _thin()
            col = _fill_for(status)
            if col:
                for j in range(1, len(h2) + 1):
                    ws2.cell(row=r, column=j).fill = PatternFill("solid", fgColor=col)
            r += 1

    if r == 2:
        ws2.cell(row=2, column=1,
                 value="Расхождений нет — всё сошлось.").font = Font(italic=True)

    widths2 = {"A": 12, "B": 14, "C": 8, "D": 16, "E": 60,
               "F": 10, "G": 10, "H": 10, "I": 18}
    for col, w in widths2.items():
        ws2.column_dimensions[col].width = w
    ws2.freeze_panes = "A2"

    # ── Лист 3: Все позиции ───────────────────────────────────
    ws3 = wb.create_sheet("Все позиции")
    for j, h in enumerate(h2, start=1):
        _hdr(ws3.cell(row=1, column=j, value=h))
    r = 2
    for supp in combined:
        wid = supp["wid"]
        for it in supp["items"]:
            wb_q = it["wb_qty"]
            tk_q = it["track_qty"]
            status = _classify(wb_q, tk_q)
            if status is None:
                continue
            diff = wb_q - tk_q
            vals = [WH_NAMES[wid], supp["sid"],
                    it.get("id") or "", it.get("art") or "",
                    it.get("name") or "",
                    wb_q, tk_q, f"{diff:+d}", status]
            for j, v in enumerate(vals, start=1):
                c = ws3.cell(row=r, column=j, value=v)
                c.border = _thin()
            if status != "ОК":
                col = _fill_for(status)
                if col:
                    for j in range(1, len(h2) + 1):
                        ws3.cell(row=r, column=j).fill = PatternFill(
                            "solid", fgColor=col)
            r += 1
    for col, w in widths2.items():
        ws3.column_dimensions[col].width = w
    ws3.freeze_panes = "A2"

    wb.save(str(out_path))
    return out_path