"""
Диалог выбора ID из каталога склада с поиском по названию.
Используется в приёмке (вкладка «Приёмка»): кнопка 🔍 рядом с полем ID
открывает это окно и по клику подставляет ID.
"""
import re

import customtkinter as ctk

from write_off_data import WAREHOUSES, get_colors, get_current_theme
from write_off_receipt import get_catalog


# ================================================================
#                      ПОИСК ПО КАТАЛОГУ
# ================================================================

def _norm(s):
    if not s:
        return ""
    return re.sub(r"[^a-zа-я0-9]+", " ",
                  str(s).lower().replace("ё", "е")).strip()


def find_catalog_candidates(wid, query, limit=60):
    """Возвращает [(id, name, amount), ...] из каталога склада.

    Сортировка:
      • при пустом query — по алфавиту;
      • при непустом — по релевантности (общие токены + подстрока).
    """
    cat = get_catalog(wid) or []
    if not cat:
        return []

    q = _norm(query)
    qwords = set(q.split()) if q else set()
    scored = []

    for c in cat:
        try:
            iid = int(c.get("id"))
        except (TypeError, ValueError):
            continue
        name = (c.get("name") or "").strip()
        if not name:
            continue
        try:
            amt = int(c.get("amount") or 0)
        except (TypeError, ValueError):
            amt = 0

        n = _norm(name)
        nwords = set(n.split())

        if not qwords:
            scored.append((0, iid, name, amt))
            continue

        common = qwords & nwords
        score = len(common)
        if q and q in n:
            score += 10
        for w in qwords:
            if len(w) >= 3 and w in n:
                score += 1

        if score > 0:
            scored.append((score, iid, name, amt))

    if not qwords:
        scored.sort(key=lambda x: x[2].lower())
    else:
        scored.sort(key=lambda x: (-x[0], x[2].lower()))

    return [(i, n, a) for _, i, n, a in scored[:limit]]


# ================================================================
#                       ДИАЛОГ ВЫБОРА
# ================================================================

class CatalogPickerDialog(ctk.CTkToplevel):
    """Модальное окно: поиск + список кандидатов из каталога склада.
    Клик по строке → on_pick(id).
    Enter в поиске → выбрать верхний результат.
    """

    def __init__(self, master, wid, default_query, on_pick):
        super().__init__(master)
        self.wid = wid
        self.on_pick = on_pick

        C = get_colors()
        cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        self.title("Выбор ID из каталога")
        self.geometry("640x560")
        self.minsize(520, 400)
        self.transient(master)
        self.grab_set()
        self.configure(fg_color=C["page_bg"])

        # Шапка
        ctk.CTkLabel(self, text="🔍   Поиск ID в каталоге",
                     font=(mono, 15, "bold"),
                     text_color=C["text_main"]
                     ).pack(anchor="w", padx=16, pady=(14, 2))

        wh = WAREHOUSES.get(wid)
        wh_txt = f"{wh['emoji']} {wh['full_name']}" if wh else f"wid={wid}"
        ctk.CTkLabel(self, text=f"Склад: {wh_txt}",
                     font=(mono, 10),
                     text_color=C["text_dim"]
                     ).pack(anchor="w", padx=16, pady=(0, 10))

        # Поле поиска
        self.search = ctk.CTkEntry(self, height=38,
                                    font=(mono, 12), corner_radius=8,
                                    placeholder_text="Поиск по названию или ID...")
        self.search.pack(fill="x", padx=16, pady=(0, 6))
        if default_query:
            self.search.insert(0, default_query)
        self.search.bind("<KeyRelease>", lambda e: self._render())
        self.search.bind("<Return>",   lambda e: self._pick_first())
        self.search.bind("<Escape>",   lambda e: self.destroy())
        self.search.focus_set()
        try:
            self.search.select_range(0, "end")
        except Exception:
            pass

        # Подсказка
        ctk.CTkLabel(self,
            text="Enter — выбрать верхний результат · клик по строке — выбрать",
            font=(mono, 9), text_color=C["text_dim"]
            ).pack(anchor="w", padx=16, pady=(0, 6))

        # Список кандидатов
        self.scroll = ctk.CTkScrollableFrame(self,
            fg_color=C["scroll_bg"], corner_radius=10)
        self.scroll.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        # Низ
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=16, pady=(0, 14))
        self.lbl_status = ctk.CTkLabel(bottom, text="",
            font=(mono, 10), text_color=C["text_dim"])
        self.lbl_status.pack(side="left")
        ctk.CTkButton(bottom, text="Отмена", height=32, width=110,
            corner_radius=8, fg_color="#64748b", hover_color="#475569",
            text_color="#ffffff", font=(mono, 11),
            command=self.destroy).pack(side="right")

        self._render()

    # ---------- рендер ----------

    def _render(self):
        for w in self.scroll.winfo_children():
            w.destroy()
        C = get_colors(); cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        q = (self.search.get() or "").strip()
        rows = find_catalog_candidates(self.wid, q, limit=60)
        self.lbl_status.configure(text=f"Найдено: {len(rows)}")

        if not rows:
            ctk.CTkLabel(self.scroll,
                text=("Ничего не найдено.\n\n"
                      "Если каталог пустой — нажмите на главном экране\n"
                      "«📚 Подтянуть каталоги»."),
                font=(mono, 11), justify="left",
                text_color=C["text_dim"]).pack(pady=30, padx=10)
            return

        for iid, name, amt in rows:
            self._row(iid, name, amt, C, cyber, mono)

    def _row(self, iid, name, amt, C, cyber, mono):
        frame = ctk.CTkFrame(self.scroll, fg_color=C["file_bg"],
                              corner_radius=6, border_width=1,
                              border_color=C["file_brd"])
        frame.pack(fill="x", pady=1, padx=2)

        id_lbl = ctk.CTkLabel(frame, text=f"ID {iid}", width=76, anchor="w",
                              font=(mono, 11, "bold"),
                              text_color=C["text_id"])
        id_lbl.pack(side="left", padx=(8, 4), pady=6)

        amt_lbl = ctk.CTkLabel(frame, text=f"ост. {amt}", width=64, anchor="e",
                                font=(mono, 10),
                                text_color=C["text_dim"])
        amt_lbl.pack(side="right", padx=(4, 8))

        name_lbl = ctk.CTkLabel(frame, text=name, anchor="w",
                                 font=(mono, 11),
                                 text_color=C["text_main"])
        name_lbl.pack(side="left", fill="x", expand=True, padx=4)

        def _click(e, _iid=iid):
            self._pick(_iid)

        for w in (frame, id_lbl, amt_lbl, name_lbl):
            try:
                w.bind("<Button-1>", _click)
            except Exception:
                pass

    # ---------- действия ----------

    def _pick(self, iid):
        try:
            self.on_pick(int(iid))
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    def _pick_first(self):
        q = (self.search.get() or "").strip()
        rows = find_catalog_candidates(self.wid, q, limit=1)
        if rows:
            self._pick(rows[0][0])