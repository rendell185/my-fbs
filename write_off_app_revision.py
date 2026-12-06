"""RevisionMixin: режим ревизии."""
import os
import subprocess
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from write_off_data import WAREHOUSES, WAREHOUSE_ORDER, get_colors, get_current_theme
from write_off_revision import (
    parse_revision_file, save_revision_xlsx,
    save_summary_xlsx, build_revision_invoice,
    revision_dir, summary_dir,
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


def _last_friday(today):
    # понедельник = 0, пятница = 4
    delta = (today.weekday() - 4) % 7
    return today - timedelta(days=delta)


def _next_sunday(today):
    # воскресенье = 6
    delta = (6 - today.weekday()) % 7
    return today + timedelta(days=delta)


class DateRangeDialog(ctk.CTkToplevel):
    """Диалог выбора диапазона дат для сводной."""

    def __init__(self, master, on_ok, default_from, default_to):
        super().__init__(master)
        self.on_ok = on_ok
        C = get_colors(); cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        self.title("Период ревизии")
        self.geometry("460x320")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(fg_color=C["page_bg"])

        ctk.CTkLabel(self, text="Период сводной ревизии",
                     font=(mono, 15, "bold"),
                     text_color=C["text_main"]
                     ).pack(anchor="w", padx=20, pady=(18, 6))
        ctk.CTkLabel(self,
            text="Формат: ДД.ММ.ГГГГ   (например 03.10.2026)",
            font=(mono, 10),
            text_color=C["text_dim"]).pack(anchor="w", padx=20, pady=(0, 14))

        ctk.CTkLabel(self, text="Начало:",
                     font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(anchor="w", padx=20, pady=(4, 2))
        self.e_from = ctk.CTkEntry(self, width=420, height=38,
                                    font=(mono, 13), corner_radius=8,
                                    justify="center")
        self.e_from.pack(padx=20)
        self.e_from.insert(0, default_from)

        ctk.CTkLabel(self, text="Конец:",
                     font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(anchor="w", padx=20, pady=(10, 2))
        self.e_to = ctk.CTkEntry(self, width=420, height=38,
                                  font=(mono, 13), corner_radius=8,
                                  justify="center")
        self.e_to.pack(padx=20)
        self.e_to.insert(0, default_to)

        self.lbl_err = ctk.CTkLabel(self, text="",
                                     font=(mono, 10),
                                     text_color="#dc2626")
        self.lbl_err.pack(anchor="w", padx=20, pady=(6, 0))

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(16, 18))
        ctk.CTkButton(row, text="Отмена", height=36, width=140,
            corner_radius=8, fg_color="#64748b", hover_color="#475569",
            text_color="#ffffff",
            command=self.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Собрать", height=36, width=160,
            corner_radius=8, fg_color="#16a34a", hover_color="#15803d",
            text_color="#ffffff",
            command=self._submit).pack(side="right")

        self.e_from.bind("<Return>", lambda e: self.e_to.focus_set())
        self.e_to.bind("<Return>", lambda e: self._submit())
        self.e_from.focus_set()

    def _submit(self):
        s = self.e_from.get().strip()
        e = self.e_to.get().strip()
        try:
            d_from = datetime.strptime(s, "%d.%m.%Y").date()
        except ValueError:
            self.lbl_err.configure(text="Начало: неверный формат"); return
        try:
            d_to = datetime.strptime(e, "%d.%m.%Y").date()
        except ValueError:
            self.lbl_err.configure(text="Конец: неверный формат"); return
        if d_to < d_from:
            self.lbl_err.configure(text="Конец раньше начала"); return
        try:
            self.on_ok(d_from, d_to)
        except Exception:
            pass
        self.destroy()


class RevisionMixin:

    def _build_revision_ui(self, C, cyber, mono, mono_bold):
        bar = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                           border_width=1 if not cyber else 2,
                           border_color=C["card_border"])
        bar.pack(side="top", fill="x", padx=18, pady=(14, 6))

        row1 = ctk.CTkFrame(bar, fg_color="transparent")
        row1.pack(fill="x", padx=16, pady=(10, 4))

        ctk.CTkLabel(row1, text="Склад:",
                     font=(mono, 11, "bold"),
                     text_color=C["text_dim"]).pack(side="left", padx=(0, 6))

        self.rev_wid = self.current_wid if self.current_wid in WAREHOUSE_ORDER else WAREHOUSE_ORDER[0]
        self.seg_rev_wh = ctk.CTkSegmentedButton(row1,
            values=[WAREHOUSES[w]["name"] for w in WAREHOUSE_ORDER],
            font=(mono, 11, "bold"), height=32, corner_radius=8,
            selected_color="#00f0ff" if cyber else "#16a34a",
            selected_hover_color="#0891b2" if cyber else "#15803d",
            command=self._rev_change_wh)
        try:
            self.seg_rev_wh.set(WAREHOUSES[self.rev_wid]["name"])
        except Exception:
            self.seg_rev_wh.set(WAREHOUSES[WAREHOUSE_ORDER[0]]["name"])
        self.seg_rev_wh.pack(side="left")

        self.btn_rev_download = ctk.CTkButton(row1,
            text="📤  Скачать остатки",
            font=(mono_bold, 12, "bold"), height=34, width=200,
            corner_radius=10, fg_color="#8b5cf6", hover_color="#7c3aed",
            text_color="#ffffff",
            command=self._revision_download)
        self.btn_rev_download.pack(side="left", padx=(10, 0))

        ctk.CTkButton(row1,
            text="📊  Сводная таблица",
            font=(mono_bold, 12, "bold"), height=34, width=200,
            corner_radius=10, fg_color="#0891b2", hover_color="#0e7490",
            text_color="#ffffff",
            command=self._revision_summary).pack(side="left", padx=(8, 0))

        ctk.CTkButton(row1,
            text="📁  Ревизии",
            font=(mono_bold, 12, "bold"), height=34, width=130,
            corner_radius=10, fg_color="#475569", hover_color="#334155",
            text_color="#ffffff",
            command=self._revision_open_revisions).pack(side="left", padx=(8, 0))

        ctk.CTkButton(row1,
            text="📁  Сводные",
            font=(mono_bold, 12, "bold"), height=34, width=130,
            corner_radius=10, fg_color="#475569", hover_color="#334155",
            text_color="#ffffff",
            command=self._revision_open_summaries).pack(side="left", padx=(8, 0))

        if self.dev_mode:
            ctk.CTkButton(row1,
                text="📁  Логи",
                font=(mono_bold, 12, "bold"), height=34, width=110,
                corner_radius=10, fg_color="#7c3aed", hover_color="#6d28d9",
                text_color="#ffffff",
                command=self._revision_open_logs).pack(side="left", padx=(8, 0))

        row2 = ctk.CTkFrame(bar, fg_color="transparent")
        row2.pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkButton(row2, text="📥  Загрузить файл ревизии",
            font=(mono_bold, 12, "bold"), height=36, width=260,
            corner_radius=10, fg_color="#0ea5e9", hover_color="#0284c7",
            text_color="#ffffff",
            command=self._revision_browse).pack(side="left")

        self.btn_revision_send = ctk.CTkButton(row2,
            text="✅  ВЫРОВНЯТЬ",
            font=(mono_bold, 12, "bold"), height=36, width=200,
            corner_radius=10,
            fg_color="#16a34a", hover_color="#15803d", text_color="#ffffff",
            state="disabled",
            command=self._revision_send)
        self.btn_revision_send.pack(side="left", padx=(10, 0))

        ctk.CTkButton(row2, text="↩ Очистить",
            font=(mono, 11, "bold"), height=36, width=120,
            corner_radius=10, fg_color="#64748b", hover_color="#475569",
            text_color="#ffffff",
            command=self._revision_clear).pack(side="left", padx=(8, 0))

        self.lbl_revision_info = ctk.CTkLabel(row2, text="",
            font=(mono, 11), text_color=C["text_dim"])
        self.lbl_revision_info.pack(side="right")

        list_frame = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                                  border_width=1 if not cyber else 2,
                                  border_color=C["card_border"])
        list_frame.pack(side="top", fill="both", expand=True, padx=18, pady=6)

        top = ctk.CTkFrame(list_frame, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(8, 2))
        ctk.CTkLabel(top,
            text="ПОЗИЦИИ ДЛЯ ВЫРАВНИВАНИЯ" if cyber else "Позиции для выравнивания",
            font=(mono_bold, 14, "bold"),
            text_color=C["text_main"]).pack(side="left")
        self.lbl_revision_counts = ctk.CTkLabel(top, text="",
            font=(mono, 11), text_color=C["text_dim"])
        self.lbl_revision_counts.pack(side="right")

        self.revision_scroll = ctk.CTkScrollableFrame(list_frame,
            fg_color=C["scroll_bg"], corner_radius=10)
        self.revision_scroll.pack(fill="both", expand=True,
                                   padx=14, pady=(2, 10))

        bottom = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                              border_width=1 if not cyber else 2,
                              border_color=C["card_border"])
        bottom.pack(side="bottom", fill="x", padx=18, pady=(6, 12))
        self.lbl_revision_status = ctk.CTkLabel(bottom, text="Готов к загрузке",
            font=(mono, 11), anchor="w", text_color=C["text_dim"])
        self.lbl_revision_status.pack(side="left", padx=16, pady=8)

        self._revision_doc = None
        self._revision_sending = False

    # ================== открыть папки ==================

    def _revision_open_revisions(self):
        path = revision_dir(self.root_dir)
        _open_folder(path)
        self._revision_status(f"Открыта папка: {path}", "text_dim")

    def _revision_open_summaries(self):
        path = summary_dir(self.root_dir)
        _open_folder(path)
        self._revision_status(f"Открыта папка: {path}", "text_dim")

    def _revision_open_logs(self):
        path = self.root_dir / "logs"
        _open_folder(path)
        self._revision_status(f"Открыта папка логов: {path}", "text_dim")

    # ================== скачивание ==================

    def _rev_change_wh(self, value):
        for wid, wh in WAREHOUSES.items():
            if wh["name"] == value:
                self.rev_wid = wid
                return

    def _revision_download(self):
        if not getattr(self, "session", None):
            self.toast("Нет сессии — залогиньтесь в списание", "error")
            return
        wid = getattr(self, "rev_wid", None)
        if wid not in WAREHOUSES:
            self.toast("Не выбран склад", "warn")
            return

        self._revision_status(
            f"Скачиваю остатки: {WAREHOUSES[wid]['name']}...", "text_dim")
        self.btn_rev_download.configure(state="disabled", text="⏳ Скачиваю...")

        def worker():
            from write_off_api import nowtrack_fetch_catalog
            try:
                cat = nowtrack_fetch_catalog(self.session, wid)
            except Exception as e:
                self.after(0, lambda: self._rev_download_done(None, str(e)))
                return
            try:
                path = save_revision_xlsx(self.root_dir, cat, wid)
            except Exception as e:
                self.after(0, lambda: self._rev_download_done(None, str(e)))
                return
            self.after(0, lambda: self._rev_download_done(path, None, len(cat)))

        threading.Thread(target=worker, daemon=True).start()

    def _rev_download_done(self, path, err, count=0):
        try:
            self.btn_rev_download.configure(
                state="normal", text="📤  Скачать остатки")
        except Exception:
            pass
        if err or path is None:
            self._revision_status(f"Ошибка: {err}", "text_err")
            self.toast(f"Не удалось скачать: {err}", "error")
            return
        self._revision_status(
            f"Сохранено: {path.name} · позиций: {count}", "text_ok")
        self.toast(f"Файл готов: {path.name}", "success")
        _open_file_default(path)

    # ================== сводная (с диапазоном) ==================

    def _revision_summary(self):
        today = date.today()
        d_from = _last_friday(today)
        d_to = _next_sunday(today)
        default_from = d_from.strftime("%d.%m.%Y")
        default_to = d_to.strftime("%d.%m.%Y")

        def on_range(df, dt):
            self._revision_summary_do(df, dt)

        try:
            DateRangeDialog(self, on_range, default_from, default_to)
        except Exception as e:
            self.toast(f"Ошибка диалога: {e}", "error")

    def _revision_summary_do(self, d_from, d_to):
        self._revision_status(
            f"Собираю сводную {d_from.strftime('%d.%m.%Y')} — "
            f"{d_to.strftime('%d.%m.%Y')}...", "text_dim")
        try:
            path, stats = save_summary_xlsx(self.root_dir, d_from, d_to)
        except Exception as e:
            self._revision_status(f"Ошибка: {e}", "text_err")
            self.toast(f"Ошибка: {e}", "error")
            return
        if path is None:
            msg = stats.get("error", "нет данных")
            self._revision_status(msg, "text_warn")
            self.toast(msg, "warn")
            return
        moved = stats.get("moved", [])
        self._revision_status(
            f"Сводная готова: {path.name} · файлов в архиве: {len(moved)}",
            "text_ok")
        self.toast(f"Сводная: {path.name}", "success")
        _open_file_default(path)

    # ================== загрузка / рендер ==================

    def _revision_browse(self):
        paths = filedialog.askopenfilenames(
            title="Выберите файл ревизии (XLSX или CSV)",
            filetypes=[("Excel", "*.xlsx *.xlsm"),
                       ("CSV", "*.csv"),
                       ("Все файлы", "*.*")],
            initialdir=str(revision_dir(self.root_dir)))
        if not paths:
            return
        path = Path(paths[0])
        self._revision_status(f"Парсю {path.name}...", "text_dim")
        try:
            doc = parse_revision_file(path)
        except Exception as e:
            self._revision_status(f"Ошибка: {e}", "text_err")
            return
        self._revision_doc = doc
        self._revision_render()

        if doc.errors:
            errs = "; ".join(doc.errors)
            self._revision_status(f"Проблемы: {errs}", "text_err")
        elif not doc.file_parsed:
            self._revision_status("Файл не распознан", "text_err")
        elif not doc.has_items:
            self._revision_status(
                f"{doc.warehouse_title} · расхождений нет — "
                f"выравнивание не требуется", "text_ok")
        else:
            n = len(doc.items)
            self._revision_status(
                f"{doc.warehouse_title} · {n} поз. к выравниванию", "text_ok")

    def _revision_clear(self):
        self._revision_doc = None
        self._revision_render()
        self._revision_status("Очищено", "text_dim")

    def _revision_render(self):
        for w in self.revision_scroll.winfo_children():
            w.destroy()
        C = get_colors(); cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        doc = self._revision_doc
        if doc is None:
            ctk.CTkLabel(self.revision_scroll,
                text="Файл не загружен.\n"
                     "Скачайте остатки (📤) или загрузите XLSX.",
                font=(mono, 12), text_color=C["text_dim"]).pack(pady=40)
            self.btn_revision_send.configure(state="disabled",
                text="✅  ВЫРОВНЯТЬ")
            self.lbl_revision_info.configure(text="")
            self.lbl_revision_counts.configure(text="")
            return

        wh = WAREHOUSES.get(doc.wid) if doc.wid else None
        wh_txt = f"{wh['emoji']} {wh['name']}" if wh else "⚠ склад не определён"
        ctk.CTkLabel(self.revision_scroll,
            text=f"📄 {doc.path.name}  ·  {wh_txt}",
            font=(mono, 12, "bold"), anchor="w",
            text_color=C["text_main"]
        ).pack(fill="x", padx=4, pady=(4, 6))

        if doc.errors:
            err = ctk.CTkFrame(self.revision_scroll,
                               fg_color=C["row_bad_bg"], corner_radius=6)
            err.pack(fill="x", padx=4, pady=(0, 6))
            for e in doc.errors:
                ctk.CTkLabel(err, text=f"⚠ {e}", font=(mono, 10),
                             anchor="w",
                             text_color=C["text_err"]
                             ).pack(anchor="w", padx=8, pady=1)

        if not doc.has_items and not doc.errors:
            ctk.CTkLabel(self.revision_scroll,
                text="✓ Расхождений нет.\nВыравнивание не требуется.",
                font=(mono, 13, "bold"),
                text_color=C["text_ok"]).pack(pady=40)

        for it in doc.items:
            is_off = it.diff < 0
            line = ctk.CTkFrame(self.revision_scroll,
                fg_color=C["row_bad_bg"] if is_off else C["row_ok_bg"],
                corner_radius=8, border_width=1,
                border_color=C["row_bad_brd"] if is_off else C["row_ok_brd"])
            line.pack(fill="x", pady=1, padx=2)

            ctk.CTkLabel(line, text=f"ID {it.item_id}", width=70, anchor="w",
                         font=(mono, 10, "bold"),
                         text_color=C["text_id"]
                         ).pack(side="left", padx=(8, 4))

            ctk.CTkLabel(line, text=it.name, anchor="w", font=(mono, 11),
                         text_color=C["text_main"]
                         ).pack(side="left", fill="x", expand=True, padx=4)

            ctk.CTkLabel(line, text=f"трек: {it.system}", width=80, anchor="e",
                         font=(mono, 10), text_color=C["text_dim"]
                         ).pack(side="right", padx=4)
            ctk.CTkLabel(line, text=f"факт: {it.fact}", width=80, anchor="e",
                         font=(mono, 10), text_color=C["text_dim"]
                         ).pack(side="right", padx=4)

            diff_txt = f"{'+' if it.diff > 0 else ''}{it.diff}"
            ctk.CTkLabel(line, text=diff_txt, width=60, anchor="e",
                         font=(mono, 12, "bold"),
                         text_color=(C["text_err"] if is_off else C["text_ok"])
                         ).pack(side="right", padx=(4, 8))

        n_off = len(doc.write_off_items)
        n_on = len(doc.receipt_items)
        sum_off = doc.total_write_off
        sum_on = doc.total_receipt
        can_send = doc.is_ready and doc.has_items
        self.btn_revision_send.configure(
            state=("normal" if can_send else "disabled"),
            text=f"✅  ВЫРОВНЯТЬ ({n_off + n_on})")
        self.lbl_revision_counts.configure(
            text=(f"списать: {n_off} поз / {sum_off} шт  ·  "
                  f"принять: {n_on} поз / {sum_on} шт"))
        self.lbl_revision_info.configure(
            text=f"Склад: {wh['name'] if wh else '?'}")

    def _revision_status(self, text, color_key="text_dim"):
        if not getattr(self, "lbl_revision_status", None):
            return
        C = get_colors()
        self.lbl_revision_status.configure(
            text=text, text_color=C.get(color_key, C["text_dim"]))

    # ================== отправка ==================

    def _revision_send(self):
        doc = self._revision_doc
        if doc is None or not doc.is_ready or not doc.has_items:
            self.toast("Нечего выравнивать", "warn")
            return
        if getattr(self, "_revision_sending", False):
            self.toast("Уже отправляется...", "warn")
            return
        if not getattr(self, "session", None):
            self.toast("Нет сессии — залогиньтесь в списание", "error")
            return

        wh = WAREHOUSES.get(doc.wid)
        n_off = len(doc.write_off_items)
        n_on = len(doc.receipt_items)
        sum_off = doc.total_write_off
        sum_on = doc.total_receipt
        invoice = build_revision_invoice(doc.wid)

        lines = ["Будет отправлено в nowtrack:\n",
                 f"Склад: {wh['name'] if wh else '?'}",
                 f"Накладная: {invoice}",
                 ""]
        if n_off:
            lines.append(f"  • списание: {n_off} поз / {sum_off} шт")
        if n_on:
            lines.append(f"  • приход:   {n_on} поз / {sum_on} шт")
        if not messagebox.askyesno("Отправить выравнивание?",
                                   "\n".join(lines)):
            return

        self._revision_sending = True
        self.btn_revision_send.configure(state="disabled",
                                         text="⏳ Отправляю...")
        self._revision_status("Отправляю в nowtrack...", "text_dim")

        def worker():
            from write_off_revision_api import send_revision
            session = getattr(self, "session", None)
            try:
                ok, msg, log_path = send_revision(session, self.root_dir, doc)
            except Exception as e:
                ok, msg, log_path = False, str(e), None
            self.after(0, lambda: self._revision_send_done(ok, msg, log_path))

        threading.Thread(target=worker, daemon=True).start()

    def _revision_send_done(self, ok, msg, log_path):
        self._revision_sending = False
        if ok:
            self._revision_doc = None
            self._revision_render()
            self._revision_status(msg, "text_ok")
            self.toast("Выравнивание отправлено", "success")
        else:
            self._revision_status(f"Ошибка: {msg}", "text_err")
            self.toast(f"Ошибка: {msg[:140]}", "error")
            try:
                self.btn_revision_send.configure(state="normal")
            except Exception:
                pass