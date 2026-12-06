"""ReceiptMixin: приёмка с IDF-матчингом + CSV-каталог + автонумерация,
автосинк счётчика из истории logs/, окно истории приёмок,
экспорт в формат «Товарная накладная»."""
import os
import subprocess
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from write_off_data import WAREHOUSES, get_colors, get_current_theme
from write_off_receipt import (
    parse_receipt, resolve_doc,
    load_catalog_cache, save_catalog_cache,
    load_catalog_from_csvs,
    load_name_mapping, set_name_id, name_mapping_count,
    get_name_mapping_file,
    get_catalog,
    load_counter, set_counter, peek_next_number, get_counter_file,
)
from write_off_receipt_api import (
    send_document, load_today_receipts, refresh_all_catalogs,
    preview_numbers,
)
from write_off_receipt_picker import CatalogPickerDialog
from write_off_receipt_export import (
    export_receipt_to_xls,
    WAREHOUSE_FULL_NAMES,
    DEFAULT_PREFIX, DEFAULT_SUPPLIER,
)
from write_off_receipt_history import (
    sync_counter as _history_sync_counter,
    ReceiptHistoryDialog,
)


def _open_file_default(path):
    try:
        if os.name == "nt":
            os.startfile(str(path))
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


def _open_folder(path):
    try:
        p = Path(path)
        p.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(p))
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass


# ============================================================
#              ДИАЛОГ ЭКСПОРТА НАКЛАДНОЙ
# ============================================================

class ExportDialog(ctk.CTkToplevel):
    def __init__(self, master, doc, on_confirm):
        super().__init__(master)
        self.doc = doc
        self.on_confirm = on_confirm

        C = get_colors()
        cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        self.title("Экспорт накладной")
        self.geometry("540x460")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(fg_color=C["page_bg"])

        ctk.CTkLabel(self, text="📤  Экспорт накладной",
                     font=(mono, 15, "bold"),
                     text_color=C["text_main"]
                     ).pack(anchor="w", padx=20, pady=(18, 4))

        ctk.CTkLabel(self,
            text="Создаст xlsx-файл по шаблону receipt_template.xlsx\n"
                 "с листом «Компоненты» для вкладки Списание.",
            font=(mono, 10), justify="left",
            text_color=C["text_dim"]
            ).pack(anchor="w", padx=20, pady=(0, 12))

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(0, 4))
        ctk.CTkLabel(row, text="Префикс:", font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(side="left", padx=(0, 4))
        self.entry_prefix = ctk.CTkEntry(row, width=100, height=36,
                                          font=(mono, 12), corner_radius=8,
                                          justify="center")
        self.entry_prefix.pack(side="left", padx=(0, 12))
        ctk.CTkLabel(row, text="Номер:", font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(side="left", padx=(0, 4))
        self.entry_number = ctk.CTkEntry(row, height=36,
                                          font=(mono, 12), corner_radius=8,
                                          justify="center")
        self.entry_number.pack(side="left", fill="x", expand=True)

        row2 = ctk.CTkFrame(self, fg_color="transparent")
        row2.pack(fill="x", padx=20, pady=(10, 4))
        ctk.CTkLabel(row2, text="Дата (ДД.ММ.ГГГГ):",
                     font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(side="left", padx=(0, 8))
        self.entry_date = ctk.CTkEntry(row2, width=180, height=36,
                                        font=(mono, 12), corner_radius=8,
                                        justify="center")
        self.entry_date.pack(side="left")

        row3 = ctk.CTkFrame(self, fg_color="transparent")
        row3.pack(fill="x", padx=20, pady=(10, 4))
        ctk.CTkLabel(row3, text="Покупатель (ООО):",
                     font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(side="left", padx=(0, 8))
        self.entry_buyer = ctk.CTkEntry(row3, height=36,
                                         font=(mono, 12), corner_radius=8)
        self.entry_buyer.pack(side="left", fill="x", expand=True)

        row4 = ctk.CTkFrame(self, fg_color="transparent")
        row4.pack(fill="x", padx=20, pady=(10, 4))
        ctk.CTkLabel(row4, text="Поставщик (ООО):",
                     font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(side="left", padx=(0, 8))
        self.entry_supplier = ctk.CTkEntry(row4, height=36,
                                            font=(mono, 12), corner_radius=8)
        self.entry_supplier.pack(side="left", fill="x", expand=True)

        from datetime import datetime as _dt
        self.entry_date.insert(0, _dt.now().strftime("%d.%m.%Y"))
        self.entry_prefix.insert(0, DEFAULT_PREFIX)

        num = str(getattr(doc, "invoice_no", "") or "").strip()
        if not num:
            try:
                num = str(peek_next_number())
            except Exception:
                num = ""
        if num:
            self.entry_number.insert(0, num)

        buyer = WAREHOUSE_FULL_NAMES.get(getattr(doc, "wid", None), "")
        if not buyer:
            buyer = (getattr(doc, "buyer", "") or "").upper()
        if buyer:
            self.entry_buyer.insert(0, buyer)

        supplier = (getattr(doc, "supplier", "") or "").upper() or DEFAULT_SUPPLIER
        self.entry_supplier.insert(0, supplier)

        self.lbl_err = ctk.CTkLabel(self, text="", font=(mono, 10),
                                     text_color="#dc2626")
        self.lbl_err.pack(anchor="w", padx=20, pady=(6, 0))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=(14, 18))
        ctk.CTkButton(btns, text="Отмена", height=38, width=130,
            corner_radius=8, fg_color="#64748b", hover_color="#475569",
            text_color="#ffffff", font=(mono, 12),
            command=self.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btns, text="Создать xlsx", height=38, width=180,
            corner_radius=8, fg_color="#16a34a", hover_color="#15803d",
            text_color="#ffffff", font=(mono, 12, "bold"),
            command=self._submit).pack(side="right")

        self.entry_number.bind("<Return>", lambda e: self._submit())
        self.entry_number.focus_set()

    def _submit(self):
        from datetime import datetime as _dt
        prefix = (self.entry_prefix.get() or "").strip() or DEFAULT_PREFIX
        number = (self.entry_number.get() or "").strip()
        if not number:
            self.lbl_err.configure(text="Укажите номер накладной")
            return
        date_s = (self.entry_date.get() or "").strip()
        try:
            d = _dt.strptime(date_s, "%d.%m.%Y").date()
        except Exception:
            self.lbl_err.configure(text="Дата должна быть в формате ДД.ММ.ГГГГ")
            return
        buyer = (self.entry_buyer.get() or "").strip()
        supplier = (self.entry_supplier.get() or "").strip()
        try:
            self.on_confirm({
                "prefix": prefix,
                "number": number,
                "date": d,
                "buyer": buyer or None,
                "supplier": supplier or None,
            })
        except Exception as e:
            self.lbl_err.configure(text=f"Ошибка: {e}")
            return
        try:
            self.destroy()
        except Exception:
            pass


# ============================================================
#                       МИКСИН
# ============================================================

class ReceiptMixin:

    def _build_receipt_ui(self, C, cyber, mono, mono_bold):
        bar = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                           border_width=1 if not cyber else 2,
                           border_color=C["card_border"])
        bar.pack(side="top", fill="x", padx=18, pady=(14, 6))

        row = ctk.CTkFrame(bar, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(10, 4))

        ctk.CTkButton(row, text="📥  Загрузить накладные",
            font=(mono_bold, 12, "bold"), height=36, width=210,
            corner_radius=10, fg_color="#0ea5e9", hover_color="#0284c7",
            text_color="#ffffff",
            command=self._receipt_browse).pack(side="left")

        ctk.CTkButton(row, text="📚  Подтянуть каталоги",
            font=(mono_bold, 12, "bold"), height=36, width=210,
            corner_radius=10, fg_color="#8b5cf6", hover_color="#7c3aed",
            text_color="#ffffff",
            command=self._receipt_refresh_catalogs).pack(side="left", padx=(8, 0))

        self.btn_receipt_send = ctk.CTkButton(row,
            text="✅  ОФОРМИТЬ ВЫБРАННЫЕ",
            font=(mono_bold, 12, "bold"), height=36, width=240,
            corner_radius=10,
            fg_color="#16a34a", hover_color="#15803d", text_color="#ffffff",
            state="disabled",
            command=self._receipt_send_selected)
        self.btn_receipt_send.pack(side="left", padx=(8, 0))

        ctk.CTkButton(row, text="↩ Очистить",
            font=(mono, 11, "bold"), height=36, width=110,
            corner_radius=10, fg_color="#64748b", hover_color="#475569",
            text_color="#ffffff",
            command=self._receipt_clear_docs).pack(side="left", padx=(8, 0))

        ctk.CTkButton(row, text="📂  Готовые",
            font=(mono, 11, "bold"), height=36, width=130,
            corner_radius=10, fg_color="#0891b2", hover_color="#0e7490",
            text_color="#ffffff",
            command=self._receipt_open_ready_folder).pack(side="left", padx=(8, 0))

        ctk.CTkButton(row, text="📜  История",
            font=(mono, 11, "bold"), height=36, width=130,
            corner_radius=10, fg_color="#7c3aed", hover_color="#6d28d9",
            text_color="#ffffff",
            command=self._receipt_open_history).pack(side="left", padx=(8, 0))

        row2 = ctk.CTkFrame(bar, fg_color="transparent")
        row2.pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkLabel(row2, text="Порог:",
                     font=(mono, 11, "bold"),
                     text_color=C["text_dim"]).pack(side="left", padx=(0, 6))

        self.receipt_threshold = 0.7
        self.seg_threshold = ctk.CTkSegmentedButton(row2,
            values=["50%", "60%", "70%", "80%", "90%"],
            font=(mono, 11, "bold"), height=30, corner_radius=8,
            selected_color="#00f0ff" if cyber else "#16a34a",
            selected_hover_color="#0891b2" if cyber else "#15803d",
            command=self._receipt_change_threshold)
        self.seg_threshold.set("70%")
        self.seg_threshold.pack(side="left")

        self.lbl_next_number = ctk.CTkLabel(row2, text="",
            font=(mono, 11, "bold"),
            text_color=C["text_warn"])
        self.lbl_next_number.pack(side="left", padx=(16, 0))

        ctk.CTkButton(row2, text="🔢",
            font=(mono, 13, "bold"), height=30, width=40,
            corner_radius=8, fg_color="#0d9488", hover_color="#0f766e",
            text_color="#ffffff",
            command=self._receipt_set_counter).pack(side="left", padx=(6, 0))

        ctk.CTkButton(row2, text="📂 name_mapping",
            font=(mono, 11, "bold"), height=30, width=160,
            corner_radius=8, fg_color="#0d9488", hover_color="#0f766e",
            text_color="#ffffff",
            command=self._receipt_open_name_mapping).pack(side="left", padx=(8, 0))

        ctk.CTkButton(row2, text="📂 счётчик",
            font=(mono, 11, "bold"), height=30, width=120,
            corner_radius=8, fg_color="#0d9488", hover_color="#0f766e",
            text_color="#ffffff",
            command=self._receipt_open_counter).pack(side="left", padx=(6, 0))

        self.lbl_receipt_mapping = ctk.CTkLabel(row2, text="",
            font=(mono, 11), text_color=C["text_dim"])
        self.lbl_receipt_mapping.pack(side="right")

        cols = ctk.CTkFrame(self, fg_color="transparent")
        cols.pack(side="top", fill="both", expand=True, padx=18, pady=(0, 6))
        cols.grid_columnconfigure(0, weight=3, uniform="cols")
        cols.grid_columnconfigure(1, weight=2, uniform="cols")
        cols.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(cols, corner_radius=12, fg_color=C["card"],
                            border_width=1 if not cyber else 2,
                            border_color=C["card_border"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ctk.CTkLabel(left, text="ЗАГРУЖЕНО" if cyber else "Загружено",
                     font=(mono_bold, 14, "bold"),
                     text_color=C["text_main"]).pack(anchor="w", padx=14, pady=(10, 4))
        self.receipt_docs_container = ctk.CTkScrollableFrame(left,
            fg_color=C["scroll_bg"], corner_radius=10)
        self.receipt_docs_container.pack(fill="both", expand=True,
                                          padx=14, pady=(0, 12))

        right = ctk.CTkFrame(cols, corner_radius=12, fg_color=C["card"],
                             border_width=1 if not cyber else 2,
                             border_color=C["card_border"])
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        rh = ctk.CTkFrame(right, fg_color="transparent")
        rh.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(rh, text="СОЗДАНО СЕГОДНЯ" if cyber else "Создано сегодня",
                     font=(mono_bold, 14, "bold"),
                     text_color=C["text_main"]).pack(side="left")
        ctk.CTkButton(rh, text="🔄", width=32, height=26,
            font=(mono, 12, "bold"),
            fg_color="#0d9488", hover_color="#0f766e",
            text_color="#ffffff",
            command=self._receipt_reload_done).pack(side="right")
        self.receipt_done_container = ctk.CTkScrollableFrame(right,
            fg_color=C["scroll_bg"], corner_radius=10)
        self.receipt_done_container.pack(fill="both", expand=True,
                                          padx=14, pady=(0, 12))

        bottom = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                              border_width=1 if not cyber else 2,
                              border_color=C["card_border"])
        bottom.pack(side="bottom", fill="x", padx=18, pady=(6, 12))
        self.lbl_receipt_status = ctk.CTkLabel(bottom, text="Готов к загрузке",
            font=(mono, 11), anchor="w", text_color=C["text_dim"])
        self.lbl_receipt_status.pack(side="left", padx=16, pady=8)

        self._receipt_docs: list = []
        self._receipt_cards: dict = {}
        self._receipt_summaries: dict = {}
        self._receipt_item_entries: dict = {}
        self._receipt_expanded: set = set()
        self._receipt_sending: bool = False

        load_catalog_cache(self.root_dir)
        try:
            csv_stats = load_catalog_from_csvs(self.root_dir)
        except Exception:
            csv_stats = {}
        load_name_mapping(self.root_dir)
        load_counter(self.root_dir)

        # --- Автосинк счётчика с историей logs/ ---
        try:
            old_last, new_last, found = _history_sync_counter(self.root_dir)
            if new_last > old_last:
                self.after(500, lambda o=old_last, n=new_last:
                    self.toast(
                        f"Счётчик поднят по истории: {o} → {n}", "info"))
        except Exception as e:
            print(f"[receipt] sync_counter: {e}")

        self._receipt_refresh_mapping_label()
        self._receipt_refresh_next_number()
        if csv_stats:
            parts = " ".join(
                f"{WAREHOUSES[w]['emoji']}:{n}" for w, n in csv_stats.items()
                if w in WAREHOUSES)
            self.after(300, lambda p=parts: self._receipt_status(
                f"Каталог из CSV: {p}", "text_ok"))
        self.after(100, self._receipt_render)
        self.after(200, self._receipt_reload_done)

    def _receipt_refresh_next_number(self):
        if not getattr(self, "lbl_next_number", None):
            return
        try:
            n = peek_next_number()
        except Exception:
            n = 0
        self.lbl_next_number.configure(text=f"Следующий №: {n}")

    def _receipt_refresh_mapping_label(self):
        if not getattr(self, "lbl_receipt_mapping", None):
            return
        try:
            cat_total = sum(len(get_catalog(w)) for w in (5, 7, 8, 9))
        except Exception:
            cat_total = 0
        self.lbl_receipt_mapping.configure(
            text=f"Каталог: {cat_total} · ручных: {name_mapping_count()}")

    def _receipt_status(self, text, color_key="text_dim"):
        if not getattr(self, "lbl_receipt_status", None):
            return
        C = get_colors()
        self.lbl_receipt_status.configure(
            text=text, text_color=C.get(color_key, C["text_dim"]))

    def _receipt_change_threshold(self, value):
        try:
            self.receipt_threshold = int(value.replace("%", "")) / 100.0
        except ValueError:
            self.receipt_threshold = 0.7
        self._receipt_reresolve()
        self._receipt_render()
        self._receipt_status(
            f"Порог: {int(self.receipt_threshold*100)}%", "text_dim")

    def _receipt_refresh_catalogs(self):
        if not getattr(self, "session", None):
            self.toast("Сессия не найдена — залогиньтесь в списание", "error")
            return
        self._receipt_status("Тяну каталоги с nowtrack...", "text_dim")

        def worker():
            try:
                res = refresh_all_catalogs(self.session, wids=(9, 7, 8, 5))
            except Exception as e:
                self.after(0, lambda: self._receipt_status(
                    f"Ошибка: {e}", "text_err"))
                return
            save_catalog_cache(self.root_dir)

            def done():
                total = sum(res.values())
                parts = " ".join(
                    f"{WAREHOUSES[w]['emoji']}:{n}" for w, n in res.items()
                    if w in WAREHOUSES)
                self._receipt_status(
                    f"Каталоги: {total} · {parts}", "text_ok")
                self.toast(f"Каталоги загружены: {total}", "success")
                self._receipt_reresolve()
                self._receipt_render()
            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    # ---------- открытие папок / диалогов ----------

    def _receipt_open_ready_folder(self):
        path = self.root_dir / "incoming"
        _open_folder(path)
        self._receipt_status(f"Открыта папка: {path}", "text_dim")

    def _receipt_open_history(self):
        """Открывает окно со всей историей приёмок."""
        try:
            ReceiptHistoryDialog(self, self.root_dir)
        except Exception as e:
            self.toast(f"Ошибка окна истории: {e}", "error")

    def _receipt_open_name_mapping(self):
        path = get_name_mapping_file(self.root_dir)
        if not path.exists():
            try:
                path.write_text("{}\n", encoding="utf-8")
            except Exception as e:
                self.toast(f"Не создать файл: {e}", "error"); return
        _open_file_default(path)
        self._receipt_status(f"Открыт: {path.name}", "text_dim")

    def _receipt_open_counter(self):
        path = get_counter_file(self.root_dir)
        if not path.exists():
            load_counter(self.root_dir)
        _open_file_default(path)
        self._receipt_status(f"Открыт: {path.name}", "text_dim")

    def _receipt_set_counter(self):
        from tkinter import simpledialog
        cur = peek_next_number()
        raw = simpledialog.askstring(
            "Счётчик приёмок",
            f"Текущий следующий номер: {cur}\n\n"
            f"Введите число, ПОСЛЕ которого нумеровать.\n"
            f"Например: 1655 → следующая приёмка будет №1656.\n"
            f"(Пусто = отмена)",
            initialvalue=str(cur - 1))
        if raw is None:
            return
        raw = raw.strip()
        if not raw:
            return
        if not raw.isdigit():
            self.toast("Нужно число", "warn"); return
        if set_counter(self.root_dir, int(raw)):
            self._receipt_refresh_next_number()
            self._receipt_status(
                f"Следующий номер: {peek_next_number()}", "text_ok")
        else:
            self.toast("Не удалось сохранить", "error")

    # =============================================================
    #  ЗАГРУЗКА НАКЛАДНЫХ
    # =============================================================
    def _receipt_browse(self):
        paths = filedialog.askopenfilenames(
            title="Выберите накладные (PDF / XLS)",
            filetypes=[("PDF и Excel", "*.pdf *.xls *.xlsx"),
                       ("PDF", "*.pdf"), ("Excel", "*.xls *.xlsx"),
                       ("Все файлы", "*.*")],
            initialdir=str(Path.home() / "Downloads"))
        if not paths:
            return
        self._receipt_status(f"Парсю {len(paths)} файл(ов)...", "text_dim")

        incoming = self.root_dir / "incoming"
        try:
            incoming.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

        added = 0
        exported = []
        export_errors = []

        for p in paths:
            p = Path(p)
            try:
                doc = parse_receipt(p)
                self._receipt_docs.append(doc)
                added += 1
            except Exception as e:
                self._receipt_status(f"Ошибка {p.name}: {e}", "text_err")
                continue
            try:
                out_path = export_receipt_to_xls(doc, incoming)
                exported.append(out_path.name)
            except Exception as e:
                export_errors.append(f"{p.name}: {e}")

        self._receipt_reresolve()
        ok = sum(1 for d in self._receipt_docs if d.is_ready)
        self._receipt_status(
            f"Загружено: {added} новых, всего {len(self._receipt_docs)} "
            f"(готовы: {ok})", "text_ok")

        if exported:
            self.toast("Готовые накладные: " + ", ".join(exported[:3]) +
                       (" …" if len(exported) > 3 else ""), "success")
        if export_errors:
            self.toast("Ошибка экспорта: " + "; ".join(export_errors[:2]),
                       "error")

        self._receipt_render()

    def _receipt_clear_docs(self):
        if not self._receipt_docs:
            self.toast("Список уже пуст", "info"); return
        if not messagebox.askyesno("Очистить список?",
                f"Убрать {len(self._receipt_docs)} документ(ов)?"):
            return
        self._receipt_docs = []
        self._receipt_expanded.clear()
        self._receipt_render()

    def _receipt_reresolve(self):
        th = getattr(self, "receipt_threshold", 0.7)
        for doc in self._receipt_docs:
            try:
                resolve_doc(doc, threshold=th)
            except Exception:
                pass

    def _receipt_render(self):
        for w in self.receipt_docs_container.winfo_children():
            w.destroy()
        self._receipt_cards = {}
        self._receipt_summaries = {}
        self._receipt_item_entries = {}
        C = get_colors(); cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        if not self._receipt_docs:
            ctk.CTkLabel(self.receipt_docs_container,
                text="Нет загруженных накладных.\n"
                     "Нажмите «📥 Загрузить накладные».",
                font=(mono, 12), text_color=C["text_dim"]).pack(pady=40)
            self._receipt_update_send_button()
            self._receipt_refresh_next_number()
            return

        for doc in self._receipt_docs:
            self._receipt_doc_card(doc, C, cyber, mono)
        self._receipt_update_send_button()
        self._receipt_refresh_next_number()

    def _receipt_doc_card(self, doc, C, cyber, mono):
        wh = WAREHOUSES.get(doc.wid) if doc.wid else None
        ready = doc.is_ready
        doc_key = id(doc)
        was_expanded = doc_key in self._receipt_expanded

        active = [it for it in doc.items if it.enabled]
        matched = sum(1 for it in active
                      if it.has_match and not it.match_ambiguous)
        total_active = len(active)
        all_matched = (total_active > 0 and matched == total_active)

        card = ctk.CTkFrame(self.receipt_docs_container,
                            fg_color=C["file_bg"], corner_radius=10,
                            border_width=2,
                            border_color=(C["row_ok_brd"]
                                          if (ready and all_matched)
                                          else C["row_bad_brd"]))
        card.pack(fill="x", pady=4, padx=2)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=10, pady=(8, 2))

        ctk.CTkLabel(head, text=f"📄 {doc.path.name}", font=(mono, 12, "bold"),
                     anchor="w", text_color=C["text_main"]).pack(side="left")

        wh_txt = f"{wh['emoji']} {wh['name']}" if wh else "⚠ склад не определён"
        ctk.CTkLabel(head, text=wh_txt, font=(mono, 11, "bold"),
                     text_color=(C["text_ok"] if wh else C["text_err"])
                     ).pack(side="left", padx=(10, 0))

        ctk.CTkLabel(head, text=f"{len(doc.items)} поз.", font=(mono, 11),
                     text_color=C["text_dim"]).pack(side="left", padx=(10, 0))

        if doc.invoice_no:
            ctk.CTkLabel(head, text=f"из файла: №{doc.invoice_no}",
                         font=(mono, 10), text_color=C["text_dim"]
                         ).pack(side="left", padx=(10, 0))

        var = ctk.BooleanVar(value=ready)
        ctk.CTkCheckBox(head, text="", variable=var, width=22,
                        state=("normal" if ready else "disabled"),
                        command=self._receipt_update_send_button
                        ).pack(side="right")

        if doc.errors:
            err = ctk.CTkFrame(card, fg_color=C["row_bad_bg"], corner_radius=6)
            err.pack(fill="x", padx=10, pady=(2, 4))
            for e in doc.errors:
                ctk.CTkLabel(err, text=f"⚠ {e}", font=(mono, 10), anchor="w",
                             text_color=C["text_err"]
                             ).pack(anchor="w", padx=8, pady=1)

        details = ctk.CTkFrame(card, fg_color="transparent")
        expanded = {"v": was_expanded}

        foot = ctk.CTkFrame(card, fg_color="transparent")
        foot.pack(fill="x", padx=10, pady=(2, 8))

        ctk.CTkButton(foot, text="📤 Экспорт",
            font=(mono, 10, "bold"), height=24, width=120, corner_radius=6,
            fg_color="#8b5cf6", hover_color="#7c3aed",
            text_color="#ffffff",
            command=lambda d=doc: self._receipt_export_dialog(d),
        ).pack(side="right", padx=(6, 0))

        foot_lbl = ctk.CTkLabel(foot, text="", font=(mono, 10),
                                anchor="w", text_color=C["text_dim"])
        foot_lbl.pack(side="left", fill="x", expand=True)
        self._receipt_summaries[doc_key] = foot_lbl

        def toggle():
            if expanded["v"]:
                details.pack_forget(); btn_det.configure(text="▼")
                self._receipt_expanded.discard(doc_key)
            else:
                details.pack(fill="x", padx=10, pady=(0, 4))
                btn_det.configure(text="▲")
                self._receipt_expanded.add(doc_key)
            expanded["v"] = not expanded["v"]

        btn_det = ctk.CTkButton(head, text=("▲" if was_expanded else "▼"),
            width=30, height=24,
            corner_radius=6, fg_color="#64748b", hover_color="#475569",
            font=(mono, 10, "bold"), command=toggle)
        btn_det.pack(side="right", padx=(6, 6))

        self._receipt_item_entries[doc_key] = {}
        for it in doc.items:
            self._receipt_item_line(doc, it, details, C, cyber, mono)

        if was_expanded:
            details.pack(fill="x", padx=10, pady=(0, 4))

        self._receipt_recalc_summary(doc)

        self._receipt_cards[doc_key] = {
            "card": card, "check_var": var,
            "head": head, "details": details, "foot": foot,
        }

    def _receipt_item_line(self, doc, it, parent, C, cyber, mono):
        doc_key = id(doc)
        line = ctk.CTkFrame(parent, fg_color="transparent")
        line.pack(fill="x", pady=1)

        check_var = ctk.BooleanVar(value=it.enabled)
        ctk.CTkCheckBox(line, text="", width=20, variable=check_var,
            font=(mono, 10),
            fg_color="#16a34a" if not cyber else "#00ff85",
            hover_color="#15803d" if not cyber else "#00cc66",
            border_color="#64748b",
            checkmark_color="#ffffff" if not cyber else "#05070d",
            corner_radius=4,
            command=lambda d=doc, i=it, v=check_var:
                self._receipt_toggle_item(d, i, v.get())
        ).pack(side="left", padx=(2, 4))

        if it.match_ambiguous:
            mark_txt = "⚠?"
            mark_col = C["text_warn"]
        elif it.has_match:
            mark_txt = "✓" if it.match_score >= 0.999 else f"{int(it.match_score*100)}%"
            mark_col = C["text_ok"]
        else:
            mark_txt = f"{int(it.match_score*100)}%"
            mark_col = C["text_err"]
        mark_lbl = ctk.CTkLabel(line, text=mark_txt, width=42,
                                font=(mono, 10, "bold"),
                                text_color=mark_col)
        mark_lbl.pack(side="left")

        id_entry = ctk.CTkEntry(line, width=70, height=26, justify="center",
                                font=(mono, 11, "bold"), corner_radius=6)
        if it.match_id is not None:
            id_entry.insert(0, str(it.match_id))
        if it.match_ambiguous:
            id_border = C["text_warn"]
        elif it.has_match:
            id_border = C["text_ok"]
        else:
            id_border = C["text_err"]
        id_entry.configure(placeholder_text="ID", border_color=id_border)
        id_entry.pack(side="left", padx=(2, 2))

        pick_btn = ctk.CTkButton(line, text="🔍", width=30, height=26,
            corner_radius=6,
            fg_color="#8b5cf6" if not cyber else "#a78bfa",
            hover_color="#7c3aed" if not cyber else "#8b5cf6",
            text_color="#ffffff" if not cyber else "#05070d",
            font=("Segoe UI", 11, "bold"),
            command=lambda d=doc, i=it, en=id_entry:
                self._receipt_open_catalog_picker(d, i, en))
        pick_btn.pack(side="left", padx=(0, 4))

        save_btn = ctk.CTkButton(line, text="💾", width=30, height=26,
            corner_radius=6,
            fg_color="#0d9488" if not cyber else "#00f0ff",
            hover_color="#0f766e" if not cyber else "#0891b2",
            text_color="#ffffff" if not cyber else "#05070d",
            font=("Segoe UI", 11, "bold"),
            command=lambda d=doc, i=it, en=id_entry:
                self._receipt_save_name_id(d, i, en))
        save_btn.pack(side="left", padx=(0, 6))
        id_entry.bind("<Return>",
            lambda e, d=doc, i=it, en=id_entry:
                self._receipt_save_name_id(d, i, en))

        name_col = ctk.CTkFrame(line, fg_color="transparent")
        name_col.pack(side="left", fill="x", expand=True, padx=6)
        name_lbl = ctk.CTkLabel(name_col, text=it.name, anchor="w",
                                font=(mono, 11), text_color=C["text_main"])
        name_lbl.pack(anchor="w", fill="x")

        sub_txt = ""
        sub_color = C["text_dim"]
        if it.match_ambiguous and it.match_catalog_name:
            sub_txt = (f"⚠? → {it.match_catalog_name} "
                       f"· есть другие ({len(it.match_alternatives)} варианта)")
            sub_color = C["text_warn"]
        elif it.match_catalog_name and it.match_src == "авто":
            sub_txt = f"→ {it.match_catalog_name}"
        elif it.match_src == "ручн":
            sub_txt = "→ (сохранено вручную)"
            sub_color = C["text_ok"]
        sub_lbl = ctk.CTkLabel(name_col, text=sub_txt, anchor="w",
                               font=(mono, 9), text_color=sub_color)
        sub_lbl.pack(anchor="w", fill="x")

        edited_lbl = ctk.CTkLabel(line, text="", width=80, anchor="e",
                                  font=(mono, 10, "bold"),
                                  text_color="#d97706")
        edited_lbl.pack(side="right", padx=(4, 6))

        ctk.CTkLabel(line, text=f"док: {it.qty}", width=70, anchor="e",
                     font=(mono, 10), text_color=C["text_dim"]
                     ).pack(side="right", padx=(4, 6))

        ent = ctk.CTkEntry(line, width=64, height=26, justify="center",
                           font=(mono, 12, "bold"), corner_radius=6)
        ent.insert(0, str(it.eff_qty))
        ent.pack(side="right")
        ent.bind("<KeyRelease>",
                 lambda e, d=doc, i=it, en=ent:
                     self._receipt_change_qty(d, i, en.get()))
        ent.bind("<FocusOut>",
                 lambda e, d=doc, i=it, en=ent:
                     self._receipt_change_qty(d, i, en.get()))

        self._receipt_item_entries[doc_key][it.npp] = {
            "check_var": check_var, "entry": ent,
            "id_entry": id_entry, "save_btn": save_btn,
            "pick_btn": pick_btn,
            "edited_lbl": edited_lbl, "line": line,
            "name_lbl": name_lbl, "mark_lbl": mark_lbl,
        }

        self._receipt_style_line(doc, it, C)

    # =============================================================
    #  ЭКСПОРТ
    # =============================================================
    def _receipt_export_dialog(self, doc):
        def on_confirm(params):
            self._receipt_do_export(
                doc,
                prefix=params.get("prefix"),
                number=params.get("number"),
                date_=params.get("date"),
                buyer=params.get("buyer"),
                supplier=params.get("supplier"),
            )
        try:
            ExportDialog(self, doc, on_confirm)
        except Exception as e:
            self.toast(f"Ошибка диалога: {e}", "error")

    def _receipt_do_export(self, doc, prefix=None, number=None,
                            date_=None, buyer=None, supplier=None,
                            silent=False):
        incoming = self.root_dir / "incoming"
        try:
            incoming.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            if not silent:
                self.toast(f"Не создать incoming: {e}", "error")
            return None
        if not doc.items:
            if not silent:
                self.toast("В накладной нет позиций", "warn")
            return None
        try:
            out_path = export_receipt_to_xls(
                doc, incoming,
                invoice_number=number,
                invoice_prefix=prefix,
                invoice_date=date_,
                buyer_name=buyer,
                supplier_name=supplier,
            )
        except Exception as e:
            if not silent:
                self.toast(f"Ошибка экспорта: {e}", "error")
            return None
        if not silent:
            self.toast(f"Готово: {out_path.name}", "success")
            try:
                _open_file_default(out_path)
            except Exception:
                pass
        try:
            loader = getattr(self, "_load_files", None)
            if callable(loader) and getattr(self, "files_container", None):
                loader(preserve_selection=True)
        except Exception:
            pass
        return out_path

    # =============================================================
    #  ВЫБОР ID ИЗ КАТАЛОГА
    # =============================================================
    def _receipt_open_catalog_picker(self, doc, it, id_entry):
        wid = doc.wid
        if not wid:
            self.toast("У документа не определён склад", "warn")
            return
        try:
            if not get_catalog(wid):
                self.toast(
                    "Каталог склада пуст — нажмите «📚 Подтянуть каталоги»",
                    "warn")
                return
        except Exception:
            pass

        def on_pick(new_id):
            try:
                id_entry.delete(0, "end")
                id_entry.insert(0, str(new_id))
            except Exception:
                pass
            self._receipt_save_name_id(doc, it, id_entry)

        try:
            CatalogPickerDialog(self, wid, it.name, on_pick)
        except Exception as e:
            self.toast(f"Ошибка диалога: {e}", "error")

    def _receipt_save_name_id(self, doc, it, id_entry):
        C = get_colors()
        raw = (id_entry.get() or "").strip()
        if raw == "":
            if not messagebox.askyesno("Отвязать имя?",
                    f"Удалить ручную привязку для:\n«{it.name[:70]}»?"):
                return
            if set_name_id(self.root_dir, it.name, None):
                self.toast("Привязка удалена", "info")
                self._receipt_refresh_mapping_label()
                self._receipt_reresolve()
                self._receipt_render()
            return
        if not raw.isdigit():
            id_entry.configure(border_color=C["text_err"])
            self.toast("ID должен быть числом", "warn"); return
        new_id = int(raw)
        if not set_name_id(self.root_dir, it.name, new_id):
            self.toast("Не удалось сохранить", "error"); return
        id_entry.configure(border_color=C["text_ok"])
        self._receipt_refresh_mapping_label()
        self.toast(f"Сохранено: «{it.name[:40]}…» → {new_id}", "success")
        self._receipt_reresolve()
        self._receipt_render()

    def _receipt_toggle_item(self, doc, it, enabled):
        it.enabled = bool(enabled)
        C = get_colors()
        self._receipt_style_line(doc, it, C)
        self._receipt_recalc_summary(doc)
        self._receipt_update_send_button()

    def _receipt_change_qty(self, doc, it, raw):
        raw = (raw or "").strip()
        C = get_colors()
        info = self._receipt_item_entries.get(id(doc), {}).get(it.npp)
        if info is None:
            return
        try:
            n = int(raw) if raw else it.qty
            if n < 0:
                n = 0
        except ValueError:
            info["entry"].configure(border_color=C["text_err"])
            return
        info["entry"].configure(border_color="#475569")
        if n == it.qty:
            it.accepted = None
        else:
            it.accepted = n
        info["edited_lbl"].configure(
            text=("✏ изменено" if it.is_edited else ""))
        self._receipt_recalc_summary(doc)
        self._receipt_update_send_button()

    def _receipt_style_line(self, doc, it, C):
        info = self._receipt_item_entries.get(id(doc), {}).get(it.npp)
        if not info:
            return
        enabled = it.enabled
        info["line"].configure(fg_color=("transparent" if enabled
                                         else C["row_bad_bg"]))
        info["name_lbl"].configure(
            text_color=(C["text_main"] if enabled else C["text_dim"]))
        info["entry"].configure(state=("normal" if enabled else "disabled"))
        if not enabled:
            info["edited_lbl"].configure(text="выкл")
        else:
            info["edited_lbl"].configure(
                text=("✏ изменено" if it.is_edited else ""))

    def _receipt_recalc_summary(self, doc):
        lbl = self._receipt_summaries.get(id(doc))
        if lbl is None:
            return
        C = get_colors()
        active = [it for it in doc.items if it.enabled]
        n_active = len(active)
        n_total = len(doc.items)
        doc_units = sum(it.qty for it in active)
        acc_units = sum(it.eff_qty for it in active)
        no_id = sum(1 for it in active
                    if (not it.has_match) or it.match_ambiguous)
        card_info = self._receipt_cards.get(id(doc))
        if card_info is not None:
            ready = doc.is_ready and n_active > 0 and no_id == 0
            border = (C["row_ok_brd"] if ready else C["row_bad_brd"])
            card_info["card"].configure(border_color=border)
        txt = (f"Принято: {n_active}/{n_total} поз · {acc_units} шт "
               f"(по док.: {doc_units})")
        if no_id:
            txt += f" · ⚠ требуют внимания: {no_id}"
        lbl.configure(text=txt, text_color=(
            "#d97706" if acc_units != doc_units or no_id
            else C["text_ok"]))

    def _receipt_update_send_button(self):
        n_docs = 0
        n_items_total = 0
        for doc in self._receipt_docs:
            info = self._receipt_cards.get(id(doc))
            if not (info and info["check_var"].get()):
                continue
            active = [it for it in doc.items if it.enabled]
            if not active:
                continue
            if any((not it.has_match) or it.match_ambiguous for it in active):
                continue
            n_docs += 1
            n_items_total += len(active)
        if getattr(self, "btn_receipt_send", None):
            if n_docs:
                self.btn_receipt_send.configure(
                    state="normal",
                    text=f"✅  ОФОРМИТЬ ВЫБРАННЫЕ ({n_docs} док · {n_items_total} поз)")
            else:
                self.btn_receipt_send.configure(
                    state="disabled", text="✅  ОФОРМИТЬ ВЫБРАННЫЕ")
        self._receipt_refresh_mapping_label()

    def _receipt_reload_done(self):
        for w in self.receipt_done_container.winfo_children():
            w.destroy()
        C = get_colors(); cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"
        try:
            rows = load_today_receipts(self.root_dir)
        except Exception:
            rows = []
        if not rows:
            ctk.CTkLabel(self.receipt_done_container,
                text="За сегодня приёмок нет.",
                font=(mono, 11), text_color=C["text_dim"]).pack(pady=30)
            return
        for r in rows:
            self._receipt_done_row(r, C, cyber, mono)

    def _receipt_done_row(self, r, C, cyber, mono):
        wid = r.get("wid")
        wh = WAREHOUSES.get(wid) if wid in WAREHOUSES else None
        wrap = ctk.CTkFrame(self.receipt_done_container,
                            fg_color=C["row_ok_bg"], corner_radius=8,
                            border_width=1, border_color=C["row_ok_brd"])
        wrap.pack(fill="x", pady=2, padx=2)
        row1 = ctk.CTkFrame(wrap, fg_color="transparent")
        row1.pack(fill="x", padx=8, pady=(6, 2))
        ctk.CTkLabel(row1, text="✓", width=16,
                     font=(mono, 11, "bold"),
                     text_color=C["text_ok"]).pack(side="left")
        inv = r.get("invoice") or "?"
        ctk.CTkLabel(row1, text=inv, anchor="w", font=(mono, 11, "bold"),
                     text_color=C["text_id"]).pack(side="left", padx=(4, 0),
                                                   fill="x", expand=True)
        row2 = ctk.CTkFrame(wrap, fg_color="transparent")
        row2.pack(fill="x", padx=8, pady=(0, 6))
        wh_txt = f"{wh['emoji']} {wh['name']}" if wh else "?"
        ctk.CTkLabel(row2, text=wh_txt, font=(mono, 10),
                     text_color=C["text_dim"]).pack(side="left")
        items_n = r.get("total_items", 0)
        units_n = r.get("total_units", 0)
        ts = (r.get("created_at") or "")[11:16]
        ctk.CTkLabel(row2, text=f"{items_n} поз / {units_n} шт · {ts}",
                     font=(mono, 10), text_color=C["text_dim"]
                     ).pack(side="right")

    # =============================================================
    #  ОТПРАВКА ПРИЁМКИ
    # =============================================================
    def _receipt_send_selected(self):
        selected = []
        for doc in self._receipt_docs:
            info = self._receipt_cards.get(id(doc))
            if not (info and info["check_var"].get()):
                continue
            active = [it for it in doc.items if it.enabled]
            if not active:
                continue
            if any((not it.has_match) or it.match_ambiguous for it in active):
                continue
            selected.append((doc, active))
        if not selected:
            self.toast("Нет полностью готовых к отправке документов", "warn")
            return

        try:
            preview = preview_numbers(self.root_dir, len(selected))
        except Exception:
            preview = [(peek_next_number() + i, None)
                       for i in range(len(selected))]

        preview_lines = ["Будет оформлено в nowtrack:\n"]
        has_dups = False
        for (doc, active), (num, dup) in zip(selected, preview):
            wh = WAREHOUSES.get(doc.wid)
            units = sum(it.eff_qty for it in active)
            mark = ""
            if dup:
                has_dups = True
                mark = f"   ⚠ занят: {Path(dup).name}"
            preview_lines.append(
                f"  {wh['emoji']} {wh['name']} · №{num} · "
                f"{len(active)} поз / {units} шт{mark}")

        if preview:
            preview_lines.append(
                f"\nНумерация с №{preview[0][0]} по №{preview[-1][0]}")
        if has_dups:
            preview_lines.append(
                "\n⚠ Некоторые номера уже использовались ранее.\n"
                "История прошлых приёмок сохранена (в logs/).\n"
                "Продолжить с этими номерами?")

        if not messagebox.askyesno("Отправить приёмку?",
                                   "\n".join(preview_lines)):
            return

        if getattr(self, "_receipt_sending", False):
            self.toast("Уже отправляется...", "warn"); return
        self._receipt_sending = True
        self.btn_receipt_send.configure(state="disabled",
                                        text="⏳ Отправляю...")

        numbers_by_doc = {id(doc): num
                          for (doc, _), (num, _) in zip(selected, preview)}

        def worker():
            session = getattr(self, "session", None)
            results = []
            for doc, active in selected:
                force_num = numbers_by_doc.get(id(doc))
                try:
                    ok, msg, resp, log_path = send_document(
                        session, self.root_dir, doc, active,
                        force_number=force_num)
                except Exception as e:
                    ok, msg, resp, log_path = False, str(e), None, None
                results.append((doc, ok, msg))

            def done():
                self._receipt_sending = False
                ok_cnt = sum(1 for _, ok, _ in results if ok)
                for doc, ok, _ in results:
                    if ok and doc in self._receipt_docs:
                        self._receipt_docs.remove(doc)
                        self._receipt_expanded.discard(id(doc))
                self._receipt_render()
                self._receipt_reload_done()
                self._receipt_refresh_next_number()
                if ok_cnt:
                    self.toast(f"Отправлено: {ok_cnt}", "success")
                bad = len(results) - ok_cnt
                if bad:
                    msgs = "; ".join(m for _, ok, m in results if not ok)
                    self.toast(f"Ошибок: {bad} · {msgs[:120]}", "error")
                    self._receipt_status(msgs[:200], "text_err")
                else:
                    self._receipt_status(
                        f"Готово. Отправлено: {ok_cnt}", "text_ok")
            self.after(0, done)
        threading.Thread(target=worker, daemon=True).start()