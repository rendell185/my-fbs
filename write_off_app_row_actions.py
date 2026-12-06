"""
RowActionsMixin: добавляет кнопку «➕ ID» к строкам «нет ID» в списке
позиций к списанию. Пользователь вводит ID — он привязывается к товару
через user_mapping.json (это приоритет №1 в compute_positions_for_file),
позиция автоматически пересчитывается.

Особенно полезно для Ozon-файлов: OZON_MAPPING у большинства складов пуст,
а SKU в файле — это article. Мы сохраняем привязку сразу по имени+SKU+ШК,
что даёт максимальную устойчивость к вариациям имён в будущих поставках.
"""
import customtkinter as ctk

from write_off_data import get_colors, get_current_theme
from write_off_utils import play_error_sound, play_success_sound
from write_off_user_mapping import add as um_add


# ================================================================
#                        МИНИ-ДИАЛОГ
# ================================================================

class AddIdDialog(ctk.CTkToplevel):
    """Простой диалог: только поле ID + ОК/Отмена."""

    def __init__(self, master, item, on_confirm):
        super().__init__(master)
        self.on_confirm = on_confirm

        C = get_colors()
        cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        self.title("Привязать ID к товару")
        self.geometry("520x340")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(fg_color=C["page_bg"])

        name = (item.get("name") or "").strip()
        article = (item.get("article") or "").strip()
        shk = (item.get("shk") or "").strip()

        # Заголовок
        ctk.CTkLabel(self, text="➕  Привязать ID",
                     font=(mono, 15, "bold"),
                     text_color=C["text_main"]
                     ).pack(anchor="w", padx=20, pady=(18, 6))

        # Имя товара (может быть длинным — обрежем)
        ctk.CTkLabel(self, text=name[:160] or "(без имени)",
                     font=(mono, 12),
                     text_color=C["text_main"],
                     wraplength=480, justify="left"
                     ).pack(anchor="w", padx=20, pady=(0, 6))

        # Доп. идентификаторы: ШК / SKU (артикул)
        parts = []
        if shk:
            parts.append(f"ШК: {shk}")
        if article:
            parts.append(f"SKU/арт: {article}")
        if parts:
            ctk.CTkLabel(self, text="   ".join(parts),
                         font=(mono, 10),
                         text_color=C["text_dim"],
                         wraplength=480, justify="left"
                         ).pack(anchor="w", padx=20, pady=(0, 14))

        # Поле ID
        ctk.CTkLabel(self, text="ID товара в nowtrack:",
                     font=(mono, 11, "bold"),
                     text_color=C["text_main"]
                     ).pack(anchor="w", padx=20, pady=(4, 2))

        self.entry = ctk.CTkEntry(self, width=480, height=42,
                                   font=(mono, 14), corner_radius=8,
                                   justify="center",
                                   placeholder_text="например: 379")
        self.entry.pack(padx=20)
        self.entry.bind("<Return>", lambda e: self._submit())
        self.entry.focus_set()

        self.lbl_err = ctk.CTkLabel(self, text="", font=(mono, 10),
                                     text_color="#dc2626")
        self.lbl_err.pack(anchor="w", padx=20, pady=(6, 0))

        # Кнопки
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(18, 18))

        ctk.CTkButton(row, text="Отмена", height=38, width=130,
            corner_radius=8, fg_color="#64748b", hover_color="#475569",
            text_color="#ffffff", font=(mono, 12),
            command=self.destroy).pack(side="right", padx=(8, 0))

        ctk.CTkButton(row, text="Привязать", height=38, width=170,
            corner_radius=8, fg_color="#16a34a", hover_color="#15803d",
            text_color="#ffffff", font=(mono, 12, "bold"),
            command=self._submit).pack(side="right")

    def _submit(self):
        raw = (self.entry.get() or "").strip()
        if not raw.isdigit():
            self.lbl_err.configure(text="ID должен быть числом")
            play_error_sound()
            return
        try:
            self.on_confirm(int(raw))
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


# ================================================================
#                          МИКСИН
# ================================================================

class RowActionsMixin:
    """Ставится в MRO перед RenderMixin — перехватывает self._row().

    Базовый рендер строки (обфусцированный RenderMixin._row) не трогаем:
    сначала вызываем super()._row(...), потом дорисовываем кнопку «➕ ID»
    в уже созданный frame строки (он — последний child в self.scroll).

    Почему последний child: в обфусцированном _row frame создаётся как
        f = ctk.CTkFrame(self.scroll, ...)
        f.pack(...)
    и затем все остальные виджеты идут уже внутрь f, не в self.scroll.
    Значит, self.scroll.winfo_children()[-1] — это именно f.
    """

    def _row(self, id_txt, name, qty, article, ok=True, reason="",
             editable=False, item_id=None, row_item=None):

        # 1. Отрисовка «как раньше» — родной метод из RenderMixin.
        super()._row(id_txt, name, qty, article,
                     ok=ok, reason=reason,
                     editable=editable,
                     item_id=item_id,
                     row_item=row_item)

        # 2. Нас интересуют только строки «нет ID».
        if ok or reason != "не найден в mapping":
            return

        # 3. Находим исходный skipped-item (нужен для name/article/shk).
        it = self._find_skipped_item(name, qty, article)
        if it is None:
            return

        # 4. Строка только что была запакована → она последний ребёнок.
        try:
            frame = self.scroll.winfo_children()[-1]
        except Exception:
            return

        # 5. Дорисовываем кнопку «➕ ID».
        C = get_colors()
        cyber = get_current_theme() == "cyber"
        mono = C["mono"] if cyber else "Segoe UI"

        ctk.CTkButton(
            frame,
            text="➕ ID",
            font=(mono, 11, "bold"),
            height=26, width=78, corner_radius=6,
            fg_color="#16a34a" if not cyber else "#00ff85",
            hover_color="#15803d" if cyber else "#00cc66",
            text_color="#ffffff" if not cyber else "#05070d",
            command=lambda item=it: self._on_add_id_from_row(item),
        ).pack(side="right", padx=(0, 10), pady=6)

    # ---------- утилиты ----------

    def _find_skipped_item(self, name, qty_display, article):
        """Ищет элемент в self.skipped['no_mapping'], соответствующий
        отрисованной строке. Сначала по (name + qty), потом по name."""
        try:
            qty_num = abs(int(str(qty_display).lstrip("-").strip()))
        except Exception:
            qty_num = None

        bucket = self.skipped.get("no_mapping", []) or []

        # точное совпадение: имя + количество
        for it in bucket:
            if it.get("name") != name:
                continue
            if qty_num is not None:
                try:
                    if abs(int(it.get("qty", 0))) != qty_num:
                        continue
                except Exception:
                    pass
            return it

        # fallback: только по имени
        for it in bucket:
            if it.get("name") == name:
                return it
        return None

    def _on_add_id_from_row(self, item):
        """Открывает диалог и сохраняет привязку в user_mapping.json."""
        def on_confirm(item_id):
            name = (item.get("name") or "").strip()
            article = (item.get("article") or "").strip()   # для Ozon это SKU
            shk = (item.get("shk") or "").strip()

            if not (name or article or shk):
                play_error_sound()
                self.toast("Нечего привязать: нет ни имени, ни SKU, ни ШК",
                           "warn")
                return

            wid = self.current_wid
            try:
                ok = um_add(
                    self.root_dir, wid,
                    name=name or None,
                    barcode=shk or None,
                    article=article or None,
                    item_id=int(item_id),
                )
            except Exception as e:
                play_error_sound()
                self.toast(f"Ошибка сохранения: {e}", "error")
                return

            if not ok:
                play_error_sound()
                self.toast("Не удалось сохранить привязку", "error")
                return

            play_success_sound()
            if name:
                who = name[:40]
            elif article:
                who = f"SKU {article}"
            else:
                who = f"ШК {shk}"
            self.toast(f"Привязано: {who} → ID {item_id}", "success")

            # Пересчёт: позиция должна уехать из «нет ID» в нормальные строки
            # (или в «недостаточно остатка», если ID есть, но стока мало).
            try:
                self._recompute_positions()
            except Exception:
                pass

        try:
            AddIdDialog(self, item, on_confirm)
        except Exception as e:
            self.toast(f"Ошибка диалога: {e}", "error")