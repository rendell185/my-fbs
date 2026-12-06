"""История приёмок: сканирование logs/ + автосинк счётчика номеров."""
import json
import re
from pathlib import Path

import customtkinter as ctk

from write_off_data import WAREHOUSES, get_colors, get_current_theme


_INVOICE_NUM_RE = re.compile(r"№\s*(\d+)\s*$")


def extract_number(invoice):
    """'Поставка Питер 07/10/2026 №1653' → 1653"""
    if not invoice:
        return None
    m = _INVOICE_NUM_RE.search(str(invoice).strip())
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def scan_all(root, max_files=None):
    """Все приёмки из logs/<склад>/<дата>/приёмка/приёмка_*.json.
    Свежие сверху."""
    root = Path(root)
    logs_root = root / "logs"
    if not logs_root.exists():
        return []
    out = []
    for f in logs_root.rglob("приёмка_*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        data["_path"] = str(f)
        data["_number"] = extract_number(data.get("invoice"))
        out.append(data)
    out.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    if max_files:
        out = out[:max_files]
    return out


def max_number(root):
    """Максимальный номер приёмки по всей истории."""
    best = 0
    for r in scan_all(root):
        n = r.get("_number")
        if isinstance(n, int) and n > best:
            best = n
    return best


def sync_counter(root):
    """Если в истории есть номер больше текущего счётчика — поднимаем.
    Возвращает (old_last, new_last, max_found)."""
    from write_off_receipt import peek_next_number, set_counter
    try:
        old_last = peek_next_number() - 1
    except Exception:
        return (0, 0, 0)
    mx = max_number(root)
    if mx > old_last:
        set_counter(root, mx)
        return (old_last, mx, mx)
    return (old_last, old_last, mx)


# ============================================================
#                     ДИАЛОГ ИСТОРИИ
# ============================================================

class ReceiptHistoryDialog(ctk.CTkToplevel):
    """Модальное окно со всеми приёмками из logs/."""

    def __init__(self, master, root_dir):
        super().__init__(master)
        # ВАЖНО: не self._root — этот атрибут занят tkinter'ом,
        # его перезапись валит tkinter в TypeError.
        self._root_dir_path = root_dir

        C = get_colors()
        cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        self.title("История приёмок")
        self.geometry("640x660")
        self.minsize(540, 420)
        self.transient(master)
        self.grab_set()
        self.configure(fg_color=C["page_bg"])

        ctk.CTkLabel(self, text="📜  История приёмок",
                     font=(mono, 16, "bold"),
                     text_color=C["text_main"]
                     ).pack(anchor="w", padx=16, pady=(16, 4))

        self.lbl_info = ctk.CTkLabel(self, text="",
            font=(mono, 10), text_color=C["text_dim"])
        self.lbl_info.pack(anchor="w", padx=16, pady=(0, 10))

        self.scroll = ctk.CTkScrollableFrame(self,
            fg_color=C["scroll_bg"], corner_radius=10)
        self.scroll.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(bottom, text="🔄 Обновить", height=32, width=140,
            corner_radius=8, fg_color="#0ea5e9", hover_color="#0284c7",
            text_color="#ffffff", font=(mono, 11),
            command=self._reload).pack(side="left")
        ctk.CTkButton(bottom, text="Закрыть", height=32, width=110,
            corner_radius=8, fg_color="#64748b", hover_color="#475569",
            text_color="#ffffff", font=(mono, 11),
            command=self.destroy).pack(side="right")

        self._reload()

    def _reload(self):
        for w in self.scroll.winfo_children():
            w.destroy()
        C = get_colors(); cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        rows = scan_all(self._root_dir_path)
        if not rows:
            ctk.CTkLabel(self.scroll,
                text="История пуста.\n\n"
                     "Файлы приёмок появляются в:\n"
                     "logs/<склад>/<дата>/приёмка/приёмка_<дата>_<время>.json",
                font=(mono, 11), justify="left",
                text_color=C["text_dim"]).pack(pady=40, padx=10)
            self.lbl_info.configure(text="— 0 записей")
            return

        groups = {}
        for r in rows:
            d = (r.get("created_at") or "")[:10] or "?"
            groups.setdefault(d, []).append(r)

        total_items = sum(int(r.get("total_items") or 0) for r in rows)
        total_units = sum(int(r.get("total_units") or 0) for r in rows)
        self.lbl_info.configure(
            text=(f"Всего: {len(rows)} приёмок · "
                  f"{total_items} поз / {total_units} шт · "
                  f"дней: {len(groups)}"))

        for d in sorted(groups.keys(), reverse=True):
            hdr = ctk.CTkFrame(self.scroll, fg_color=C["card"],
                               corner_radius=6)
            hdr.pack(fill="x", padx=2, pady=(10, 4))
            ctk.CTkLabel(hdr, text=f"  {d}  ",
                font=(mono, 11, "bold"),
                text_color=C["text_main"]).pack(side="left", padx=4, pady=4)
            ctk.CTkLabel(hdr,
                text=f"{len(groups[d])} шт ",
                font=(mono, 10),
                text_color=C["text_dim"]).pack(side="right", padx=6)

            for r in groups[d]:
                self._row(r, C, cyber, mono)

    def _row(self, r, C, cyber, mono):
        wid = r.get("wid")
        wh = WAREHOUSES.get(wid) if wid in WAREHOUSES else None
        wrap = ctk.CTkFrame(self.scroll,
            fg_color=C["file_bg"], corner_radius=8,
            border_width=1, border_color=C["file_brd"])
        wrap.pack(fill="x", pady=1, padx=2)

        line1 = ctk.CTkFrame(wrap, fg_color="transparent")
        line1.pack(fill="x", padx=8, pady=(6, 2))
        ctk.CTkLabel(line1, text="✓", width=16,
            font=(mono, 11, "bold"),
            text_color=C["text_ok"]).pack(side="left")
        inv = r.get("invoice") or "?"
        ctk.CTkLabel(line1, text=inv, anchor="w", font=(mono, 11, "bold"),
            text_color=C["text_id"]).pack(side="left", padx=(4, 0),
                                             fill="x", expand=True)

        line2 = ctk.CTkFrame(wrap, fg_color="transparent")
        line2.pack(fill="x", padx=8, pady=(0, 6))
        wh_txt = f"{wh['emoji']} {wh['name']}" if wh else "?"
        ctk.CTkLabel(line2, text=wh_txt, font=(mono, 10),
            text_color=C["text_dim"]).pack(side="left")
        items_n = r.get("total_items", 0)
        units_n = r.get("total_units", 0)
        ts = (r.get("created_at") or "")[11:16]
        ctk.CTkLabel(line2,
            text=f"{items_n} поз / {units_n} шт · {ts}",
            font=(mono, 10), text_color=C["text_dim"]).pack(side="right")