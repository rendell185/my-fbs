# -*- coding: utf-8 -*-
"""MappingEditorDialog: редактор маппинга склада прямо в приложении.

Тянет каталог склада (nowtrack_fetch_catalog) и показывает рядом с
каждым ID полное имя и остаток. Скрывает нулевые остатки по умолчанию.

Возможности:
  • редактирование ID (клик по полю → ввод → Enter/Tab)
  • удаление override (кнопка ↩ появляется, если override есть)
  • удаление пользовательской записи (кнопка ✕ у бейджа ПРАВКА)
  • добавление новой записи (кнопка ＋ Добавить)
  • фильтры: поиск, скрыть нули, показать имена
  • авто-загрузка каталога склада для отображения имени и остатка
"""
import threading
import flet as ft

from write_off_data import WAREHOUSES, WAREHOUSE_ORDER
from write_off_mappings import (
    WAREHOUSE_MAPPING, NAME_MAPPING, SHK_MAPPING, OZON_MAPPING,
)
from write_off_user_mapping import (
    load as um_load,
    add as um_add,
    remove as um_remove,
    get_wid as um_get_wid,
    get_file as um_get_file,
)
from write_off_api import nowtrack_fetch_catalog
from flet_theme import (
    TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, EMERALD, TEAL, SKY, AMBER, ROSE,
    VIOLET, ALIGN_C, wo, gradient_btn, dark_dialog,
    dark_text_button, file_open,
)


# ─── Источники ─────────────────────────────────────────────

SRC_WB_ART   = "wb_art"    # WAREHOUSE_MAPPING — артикулы WB
SRC_OZON_ART = "oz_art"    # OZON_MAPPING — артикулы Ozon
SRC_WB_NAME  = "wb_name"   # NAME_MAPPING — имена
SRC_ZY_SHK   = "zy_shk"    # SHK_MAPPING — ШК (ЗЯ)
SRC_USER     = "user"      # user_mapping.json

_BUCKET_FOR = {
    SRC_WB_ART:   "by_article",
    SRC_OZON_ART: "by_article",
    SRC_WB_NAME:  "by_name",
    SRC_ZY_SHK:   "by_barcode",
}

_SRC_META = {
    SRC_WB_ART:   ("Артикулы WB",   AMBER,   "АРТ WB"),
    SRC_OZON_ART: ("Артикулы Ozon", VIOLET,  "АРТ OZ"),
    SRC_WB_NAME:  ("Имена",         SKY,     "ИМЯ"),
    SRC_ZY_SHK:   ("ШК (ЗЯ)",       TEAL,    "ШК"),
    SRC_USER:     ("Правки",        EMERALD, "ПРАВКА"),
}


class MappingEditorDialog:
    def __init__(self, app, initial_wid=None):
        self.app = app
        self.wid = (initial_wid if initial_wid in WAREHOUSE_ORDER
                    else WAREHOUSE_ORDER[0])
        self.source = SRC_WB_ART
        self.search = ""
        self.dlg = None
        self._list_container = None
        self._status_lbl = None

        # Кэш каталога: {wid: {id: (name, amount)}}
        self._catalog_cache = {}
        self._catalog_loading = set()

        # Настройки отображения
        self._hide_zeros = True
        self._show_names = True

        try:
            um_load(app.root_dir)
        except Exception:
            pass

    # ─── Открытие / перерисовка ─────────────────────────────

    def open(self):
        self.dlg = dark_dialog(
            modal=True,
            title=ft.Text("🗂  Редактор маппинга", size=16,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(
                width=1000, height=720,
                content=self._content()),
            actions=[
                dark_text_button("⟳ Обновить каталог",
                                 lambda e: self._reload_catalog(),
                                 color=EMERALD),
                dark_text_button("Открыть файл",
                                 lambda e: self._open_file(),
                                 color=TEXT_DIM),
                dark_text_button("Закрыть",
                                 lambda e: self.app._pop_dialog(),
                                 color=TEXT),
            ],
        )
        self.app._show_dialog(self.dlg)
        self._ensure_catalog(self.wid)

    def _refresh(self):
        try:
            self.dlg.content.content = self._content()
            self.app.page.update()
        except Exception:
            pass

    def _refresh_list(self):
        if self._list_container is None:
            return
        try:
            self._list_container.content.controls = self._rows()
            if self._status_lbl is not None:
                self._status_lbl.value = self._status_text()
                self._status_lbl.color = TEXT_DIM
            self.app.page.update()
        except Exception:
            pass

    async def _refresh_list_async(self):
        import asyncio
        await asyncio.sleep(0)
        self._refresh_list()

    # ─── Каталог ─────────────────────────────────────────────

    def _reload_catalog(self):
        self._catalog_cache.pop(self.wid, None)
        self._ensure_catalog(self.wid, force=True)

    def _ensure_catalog(self, wid, force=False):
        if not force and (wid in self._catalog_cache
                          or wid in self._catalog_loading):
            return
        if not self.app.session_ok():
            self._status_lbl_set("Нет сессии — имена/остатки не загружены")
            return
        self._catalog_loading.add(wid)
        self._status_lbl_set(f"Тяну каталог {WAREHOUSES[wid]['name']}...")

        def worker():
            try:
                cat = nowtrack_fetch_catalog(self.app.session, wid)
            except Exception:
                cat = []
            m = {}
            for it in cat or []:
                try:
                    iid = int(it["id"])
                except Exception:
                    continue
                name = (it.get("name") or "").strip()
                try:
                    amount = int(it.get("amount") or 0)
                except Exception:
                    amount = 0
                m[iid] = (name, amount)
            self._catalog_cache[wid] = m
            self._catalog_loading.discard(wid)
            try:
                self.app.page.run_task(self._refresh_list_async)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _status_lbl_set(self, text):
        if self._status_lbl is None:
            return
        try:
            self._status_lbl.value = text
            self.app.page.update()
        except Exception:
            pass

    def _catalog_for(self, wid):
        return self._catalog_cache.get(wid) or {}

    def _lookup(self, wid, iid):
        try:
            return self._catalog_for(wid).get(int(iid), (None, None))
        except Exception:
            return None, None

    # ─── Сборка UI ──────────────────────────────────────────

    def _content(self):
        self._status_lbl = ft.Text(self._status_text(),
                                    size=10, color=TEXT_DIM)

        self._list_container = ft.Container(
            content=ft.Column(self._rows(),
                              spacing=2,
                              scroll=ft.ScrollMode.AUTO),
            height=460,
            padding=ft.Padding.all(8),
            bgcolor=wo(0.03, "white"),
            border_radius=ft.BorderRadius.all(8),
            border=ft.Border.all(1, wo(0.08, "white")),
        )
        return ft.Column([
            self._wh_tabs(),
            ft.Container(height=6),
            self._src_tabs(),
            ft.Container(height=6),
            self._toolbar_row(),
            ft.Container(height=4),
            self._list_container,
            ft.Container(height=4),
            self._status_lbl,
        ], spacing=4, tight=True)

    def _wh_tabs(self):
        btns = []
        for w in WAREHOUSE_ORDER:
            wh = WAREHOUSES[w]
            active = (w == self.wid)

            def mk(ww=w):
                self.wid = ww
                self._refresh()
                self._ensure_catalog(ww)

            btns.append(ft.Container(
                content=ft.Text(f"{wh['emoji']} {wh['name']}",
                                size=12,
                                color="white" if active else TEXT_DIM,
                                weight=ft.FontWeight.W_600),
                padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                bgcolor=wo(0.20, INDIGO) if active else wo(0.05, "white"),
                border=ft.Border.all(
                    1, wo(0.30, INDIGO) if active else wo(0.08, "white")),
                border_radius=ft.BorderRadius.all(8),
                on_click=lambda e, f=mk: f(),
                ink=True))
        return ft.Row(btns, spacing=4, wrap=True, run_spacing=4)

    def _src_tabs(self):
        btns = []
        for src, (label, color, _) in _SRC_META.items():
            active = (src == self.source)

            def mk(s=src):
                self.source = s
                self._refresh()

            btns.append(ft.Container(
                content=ft.Text(label, size=12,
                                color="white" if active else TEXT_DIM,
                                weight=ft.FontWeight.W_600),
                padding=ft.Padding.symmetric(horizontal=12, vertical=7),
                bgcolor=wo(0.20, color) if active else wo(0.05, "white"),
                border=ft.Border.all(
                    1, wo(0.30, color) if active else wo(0.08, "white")),
                border_radius=ft.BorderRadius.all(8),
                on_click=lambda e, f=mk: f(),
                ink=True))
        return ft.Row(btns, spacing=4, wrap=True, run_spacing=4)

    def _toolbar_row(self):
        search_f = ft.TextField(
            value=self.search,
            hint_text="Поиск по ключу или ID (например «524»)",
            text_size=12, height=36, expand=True,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"),
            color=TEXT)
        search_f.on_change = lambda e: self._set_search(e.control.value)

        def toggle_zeros(e):
            self._hide_zeros = bool(e.control.value)
            self._refresh_list()

        def toggle_names(e):
            self._show_names = bool(e.control.value)
            self._refresh_list()

        zeros_cb = ft.Checkbox(
            label="Скрыть нули",
            value=self._hide_zeros,
            on_change=toggle_zeros,
            fill_color=EMERALD, check_color="#0B0F19",
            label_style=ft.TextStyle(color=TEXT_DIM, size=12))

        names_cb = ft.Checkbox(
            label="Показать имена",
            value=self._show_names,
            on_change=toggle_names,
            fill_color=INDIGO, check_color="#0B0F19",
            label_style=ft.TextStyle(color=TEXT_DIM, size=12))

        add_btn = gradient_btn(
            "＋ Добавить",
            icon=None,
            on_click=self._add_entry,
            colors=[EMERALD, TEAL], glow=EMERALD, size=12)

        return ft.Row([
            search_f,
            ft.Container(width=4),
            zeros_cb,
            ft.Container(width=4),
            names_cb,
            ft.Container(width=4),
            add_btn,
        ], spacing=6, wrap=False,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _set_search(self, val):
        self.search = (val or "").strip().lower()
        self._refresh_list()

    # ─── Данные ──────────────────────────────────────────────

    def _entries(self):
        wid = self.wid
        src = self.source
        out = []

        try:
            if src == SRC_WB_ART:
                for k, v in (WAREHOUSE_MAPPING.get(wid, {}) or {}).items():
                    out.append((str(k), int(v), _BUCKET_FOR[src], False))
            elif src == SRC_OZON_ART:
                for k, v in (OZON_MAPPING.get(wid, {}) or {}).items():
                    out.append((str(k), int(v), _BUCKET_FOR[src], False))
            elif src == SRC_WB_NAME:
                for k, v in (NAME_MAPPING.get(wid, {}) or {}).items():
                    out.append((str(k), int(v), _BUCKET_FOR[src], False))
            elif src == SRC_ZY_SHK:
                for k, v in (SHK_MAPPING.get(wid, {}) or {}).items():
                    out.append((str(k), int(v), _BUCKET_FOR[src], False))
            elif src == SRC_USER:
                entry = um_get_wid(wid)
                for bucket in ("by_article", "by_name", "by_barcode"):
                    for k, v in (entry.get(bucket, {}) or {}).items():
                        try:
                            out.append((str(k), int(v), bucket, True))
                        except Exception:
                            continue
        except Exception:
            pass

        if self.search:
            q = self.search
            out = [(k, v, b, o) for (k, v, b, o) in out
                   if q in k.lower() or q == str(v)]

        out.sort(key=lambda x: x[0].lower())
        return out

    def _rows(self):
        entries = self._entries()
        if not entries:
            return [ft.Container(
                height=200, alignment=ALIGN_C,
                content=ft.Text("Ничего не найдено",
                                size=12, color=TEXT_FAINT))]

        entry = um_get_wid(self.wid)
        overrides_by_bucket = {
            "by_article": entry.get("by_article", {}) or {},
            "by_name":    entry.get("by_name", {}) or {},
            "by_barcode": entry.get("by_barcode", {}) or {},
        }

        rows = []
        hidden_zero = 0
        for key, val, bucket, is_override in entries:
            name, amount = self._lookup(self.wid, val)

            if self._hide_zeros and name is not None and amount == 0:
                hidden_zero += 1
                continue

            rows.append(self._row(key, val, bucket, is_override,
                                  overrides_by_bucket, name, amount))

        if hidden_zero and not rows:
            rows.append(ft.Container(
                height=120, alignment=ALIGN_C,
                content=ft.Text(
                    f"Все {hidden_zero} позиций имеют остаток 0 "
                    f"(сними фильтр «Скрыть нули»)",
                    size=12, color=TEXT_FAINT)))
        elif hidden_zero:
            rows.append(ft.Container(
                height=30, alignment=ALIGN_C,
                content=ft.Text(f"…скрыто нулевых: {hidden_zero}",
                                size=10, color=TEXT_FAINT)))
        return rows

    def _row(self, key, val, bucket, is_override, overrides_by_bucket,
             name, amount):
        # Бейдж источника
        if is_override:
            badge_txt, badge_col = "ПРАВКА", EMERALD
        else:
            _, badge_col, badge_txt = _SRC_META.get(
                self.source, ("", TEXT_DIM, "?"))

        # Есть ли override для этой code-записи
        override_val = overrides_by_bucket.get(bucket, {}).get(key)
        has_override = (not is_override) and (override_val is not None)

        # ── Редактируемое поле ID ─────────────────────────────
        id_field = ft.TextField(
            value=str(val), width=90, height=34, text_size=13,
            text_align=ft.TextAlign.CENTER,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.06, "white"),
            border_color=wo(0.35, AMBER),
            color=TEXT,
            content_padding=ft.Padding.symmetric(horizontal=8, vertical=4),
            border_radius=ft.BorderRadius.all(8),
            tooltip="Нажми, чтобы изменить ID (Enter или Tab — сохранить)",
        )
        id_field.on_submit = (
            lambda e, k=key, b=bucket, f=id_field:
                self._save_id(k, b, f.value))
        id_field.on_blur = (
            lambda e, k=key, b=bucket, f=id_field:
                self._save_id(k, b, f.value))

        # Иконка-карандаш — визуальная подсказка
        pencil = ft.Container(
            content=ft.Icon(ft.Icons.EDIT_ROUNDED, size=12, color=AMBER),
            width=18, height=30, alignment=ALIGN_C,
            tooltip="Редактируется",
        )

        # ── Сборка строки ─────────────────────────────────────
        left = [
            # бейдж источника
            ft.Container(
                content=ft.Text(badge_txt, size=10, color="white",
                                weight=ft.FontWeight.W_600),
                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                bgcolor=badge_col,
                border_radius=ft.BorderRadius.all(5),
                width=68),

            # ключ
            ft.Text(key[:70], size=12, color=TEXT, width=210),

            # стрелка
            ft.Text("→", size=13, color=TEXT_DIM, width=14),

            # поле ввода ID
            id_field,
            pencil,
        ]

        # Имя из каталога + остаток
        if name is not None:
            amt_color = (EMERALD if amount > 0
                         else (AMBER if amount == 0 else TEXT_DIM))
            if self._show_names:
                left.append(ft.Text(name[:70], size=12, color=TEXT,
                                    expand=True))
            left.append(ft.Container(
                content=ft.Text(f"ост. {amount}", size=11,
                                color=amt_color,
                                weight=ft.FontWeight.W_600),
                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                bgcolor=wo(0.10, amt_color),
                border_radius=ft.BorderRadius.all(5)))
        else:
            left.append(ft.Text("—", size=11, color=TEXT_FAINT,
                                expand=True))
            left.append(ft.Container(
                content=ft.Text("нет в каталоге", size=10,
                                color=TEXT_FAINT),
                padding=ft.Padding.symmetric(horizontal=6, vertical=3),
                bgcolor=wo(0.06, "white"),
                border_radius=ft.BorderRadius.all(4)))

        # Пометка «override: N»
        if has_override:
            left.append(ft.Container(
                content=ft.Text(f"override: {override_val}", size=10,
                                color=EMERALD,
                                weight=ft.FontWeight.W_600),
                padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                bgcolor=wo(0.12, EMERALD),
                border_radius=ft.BorderRadius.all(4),
                tooltip="Текущее значение перекрыто правкой"))

        # ── Правая кнопка ─────────────────────────────────────
        right_buttons = []

        # ↩ Сбросить override (только для code-записей с override)
        if has_override:
            right_buttons.append(ft.Container(
                content=ft.Icon(ft.Icons.RESTORE_ROUNDED,
                                size=14, color="white"),
                width=28, height=28, alignment=ALIGN_C,
                bgcolor=AMBER,
                border_radius=ft.BorderRadius.all(6),
                tooltip="Сбросить override — вернуть код-значение",
                on_click=lambda e, k=key, b=bucket:
                    self._clear_override(k, b),
                ink=True))

        # ✕ Удалить пользовательскую запись (только для override-строк)
        if is_override:
            right_buttons.append(ft.Container(
                content=ft.Text("✕", size=12, color="white",
                                weight=ft.FontWeight.W_600),
                width=28, height=28, alignment=ALIGN_C,
                bgcolor=ROSE,
                border_radius=ft.BorderRadius.all(6),
                tooltip="Удалить запись",
                on_click=lambda e, k=key, b=bucket:
                    self._delete(k, b),
                ink=True))

        if right_buttons:
            left.append(ft.Row(right_buttons, spacing=4, tight=True))
        else:
            left.append(ft.Container(width=60))

        return ft.Container(
            content=ft.Row(left, spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=8, vertical=4),
            bgcolor=wo(0.04, "white"),
            border_radius=ft.BorderRadius.all(6))

    # ─── Действия ────────────────────────────────────────────

    def _status_text(self):
        wid = self.wid
        cat = self._catalog_for(wid)
        if not cat:
            if wid in self._catalog_loading:
                return "Каталог загружается..."
            if not self.app.session_ok():
                return "Нет сессии — имена/остатки недоступны"
            return "Каталог не загружен"
        total = len(cat)
        nonzero = sum(1 for (n, a) in cat.values() if a > 0)
        return f"Каталог: {total} SKU · в наличии: {nonzero}"

    def _save_id(self, key, bucket, raw):
        raw = (raw or "").strip()
        if not raw.isdigit():
            self.app.set_status(f"{key}: ID должен быть числом", ROSE)
            return
        new_id = int(raw)
        try:
            ok = um_add(self.app.root_dir, self.wid,
                        name=(key if bucket == "by_name" else None),
                        barcode=(key if bucket == "by_barcode" else None),
                        article=(key if bucket == "by_article" else None),
                        item_id=new_id)
        except Exception as e:
            self.app.set_status(f"Ошибка: {e}", ROSE)
            return
        if ok:
            self.app.set_status(f"{key} → ID {new_id}", EMERALD)
            self._refresh_list()
        else:
            self.app.set_status(f"Не удалось сохранить {key}", ROSE)

    def _clear_override(self, key, bucket):
        """Удаляет override для code-записи, возвращая код-значение."""
        try:
            ok = um_remove(self.app.root_dir, self.wid, bucket, key)
        except Exception:
            ok = False
        if ok:
            self.app.set_status(f"Override сброшен: {key}", AMBER)
            self._refresh_list()
        else:
            self.app.set_status(f"Не удалось сбросить {key}", ROSE)

    def _delete(self, key, bucket):
        """Удаление пользовательской записи из user_mapping.json."""
        try:
            ok = um_remove(self.app.root_dir, self.wid, bucket, key)
        except Exception:
            ok = False
        if ok:
            self.app.set_status(f"Удалено: {key}", AMBER)
            self._refresh_list()
        else:
            self.app.set_status(f"Не удалось удалить {key}", ROSE)

    def _add_entry(self):
        bucket = _BUCKET_FOR.get(self.source, "by_name")
        if self.source == SRC_USER:
            bucket = "by_name"

        if bucket == "by_article":
            label = "Ключ (артикул)"
            hint = "например G423IN"
        elif bucket == "by_barcode":
            label = "Ключ (ШК)"
            hint = "например 4610030690643"
        else:
            label = "Ключ (имя)"
            hint = "например Дренаж Манго"

        key_f = ft.TextField(
            label=label, hint_text=hint, text_size=12,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        val_f = ft.TextField(
            label="ID", text_size=12,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=wo(0.05, "white"),
            border_color=wo(0.20, "white"), color=TEXT)
        err = ft.Text("", size=11, color=ROSE)

        def do_save(_e=None):
            k = (key_f.value or "").strip()
            v = (val_f.value or "").strip()
            if not k:
                err.value = "Введите ключ"
                try: err.update()
                except Exception: pass
                return
            if not v.isdigit():
                err.value = "ID — целое число"
                try: err.update()
                except Exception: pass
                return
            try:
                um_add(self.app.root_dir, self.wid,
                       name=(k if bucket == "by_name" else None),
                       barcode=(k if bucket == "by_barcode" else None),
                       article=(k if bucket == "by_article" else None),
                       item_id=int(v))
            except Exception as e:
                err.value = f"Ошибка: {e}"
                try: err.update()
                except Exception: pass
                return
            self.app._pop_dialog()
            self._refresh_list()

        dlg = dark_dialog(
            modal=True,
            title=ft.Text("Добавить запись", size=15,
                          weight=ft.FontWeight.W_600, color=TEXT),
            content=ft.Container(width=420,
                content=ft.Column([key_f, val_f, err],
                                  spacing=10, tight=True)),
            actions=[
                dark_text_button("Отмена",
                                 lambda e: self.app._pop_dialog(),
                                 color=TEXT_DIM),
                dark_text_button("Добавить", do_save, color=EMERALD),
            ])
        self.app._show_dialog(dlg)

    def _open_file(self):
        try:
            file_open(um_get_file(self.app.root_dir))
        except Exception:
            pass