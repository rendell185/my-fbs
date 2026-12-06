# -*- coding: utf-8 -*-
"""MappingMixin: вкладка Маппинг."""
import flet as ft

from write_off_data import (
    WAREHOUSES, WAREHOUSE_ORDER, get_colors,
)
from write_off_user_mapping import (
    load as um_load, get_file as um_get_file,
    add as um_add, remove as um_remove,
    all_entries as um_all, count as um_count,
)
from flet_theme import (
    TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, EMERALD, TEAL, SKY, AMBER, ROSE,
    VIOLET, ALIGN_C, wo, glass, glass_btn, gradient_btn,
    dark_text_button, file_open, CARD_BG, CARD_BORDER,
)


_INPUT_BG = "#1A2138"
_INPUT_BDR = "#2F3B57"


class MappingMixin:

    def build_mapping_body(self):
        C = get_colors()

        try:
            um_load(self.root_dir)
        except Exception:
            pass

        tabs = []
        for wid in WAREHOUSE_ORDER:
            wh = WAREHOUSES[wid]
            active = (wid == self._map_wid)

            def mk(w=wid):
                self._map_wid = w
                self.rebuild()

            c = ft.Container(
                content=ft.Text(f"{wh['emoji']} {wh['name']}", size=12,
                                color=TEXT if active else TEXT_DIM,
                                weight=ft.FontWeight.W_500),
                padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                bgcolor="#232C45" if active else "transparent",
                border_radius=ft.BorderRadius.all(8),
                ink=True, on_click=lambda e, f=mk: f())
            tabs.append(c)

        head = ft.Row([
            ft.Text("Склад:", size=12, color=TEXT_DIM),
            ft.Container(content=ft.Row(tabs, spacing=3),
                padding=ft.Padding.all(3),
                bgcolor="#0F1626",
                border=ft.Border.all(1, CARD_BORDER),
                border_radius=ft.BorderRadius.all(11)),
            ft.Container(width=20),    # ← бывш. expand=True
            glass_btn("user_mapping.json", ft.Icons.DATA_OBJECT_ROUNDED,
                      lambda: file_open(um_get_file(self.root_dir))),
            glass_btn("Перечитать", ft.Icons.REFRESH_ROUNDED,
                      self.on_mapping_reload),
        ], spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)

        f_id = ft.TextField(label="ID", width=100, text_size=13,
            keyboard_type=ft.KeyboardType.NUMBER,
            bgcolor=_INPUT_BG, border_color=_INPUT_BDR, color=TEXT,
            label_style=ft.TextStyle(color=TEXT_DIM, size=11),
            border_radius=ft.BorderRadius.all(8))
        f_name = ft.TextField(label="Имя товара", expand=True, text_size=13,
            bgcolor=_INPUT_BG, border_color=_INPUT_BDR, color=TEXT,
            label_style=ft.TextStyle(color=TEXT_DIM, size=11),
            border_radius=ft.BorderRadius.all(8))
        f_shk = ft.TextField(label="ШК", width=180, text_size=13,
            bgcolor=_INPUT_BG, border_color=_INPUT_BDR, color=TEXT,
            label_style=ft.TextStyle(color=TEXT_DIM, size=11),
            border_radius=ft.BorderRadius.all(8))
        f_art = ft.TextField(label="Артикул", width=180, text_size=13,
            bgcolor=_INPUT_BG, border_color=_INPUT_BDR, color=TEXT,
            label_style=ft.TextStyle(color=TEXT_DIM, size=11),
            border_radius=ft.BorderRadius.all(8))
        err_lbl = ft.Text("", size=11, color=ROSE)

        def add():
            raw_id = (f_id.value or "").strip()
            name = (f_name.value or "").strip()
            shk = (f_shk.value or "").strip()
            art = (f_art.value or "").strip()
            if not raw_id.isdigit():
                err_lbl.value = "ID должен быть числом"
                try: err_lbl.update()
                except Exception: pass
                return False
            if not (name or shk or art):
                err_lbl.value = "Заполни имя/ШК/артикул"
                try: err_lbl.update()
                except Exception: pass
                return False
            iid = int(raw_id)
            try:
                ok = um_add(self.root_dir, self._map_wid,
                            name=name or None, barcode=shk or None,
                            article=art or None, item_id=iid)
            except Exception as e:
                err_lbl.value = f"Ошибка: {e}"
                try: err_lbl.update()
                except Exception: pass
                return False
            if not ok:
                err_lbl.value = "Не удалось сохранить"
                try: err_lbl.update()
                except Exception: pass
                return False
            self.set_status(f"Добавлено → ID {iid}", EMERALD)
            self.rebuild()
            return True

        form = ft.Row([f_id, f_name, f_shk, f_art,
                       gradient_btn("Добавить", ft.Icons.ADD_ROUNDED, add,
                                    colors=[EMERALD, TEAL], glow=EMERALD,
                                    size=13)],
                      spacing=8,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

        try: entries = um_all(self._map_wid)
        except Exception: entries = []
        entries.sort(key=lambda e: (e[0], e[1].lower()))

        list_rows = []
        for kind, key, iid in entries[:300]:
            tag_col = {"by_name": SKY, "by_barcode": VIOLET,
                       "by_article": AMBER}.get(kind, TEXT_DIM)
            tag_lbl = {"by_name": "ИМЯ", "by_barcode": "ШК",
                       "by_article": "АРТ"}.get(kind, kind)

            def rm(_e, k=kind, key_=key):
                if um_remove(self.root_dir, self._map_wid, k, key_):
                    self.set_status(f"Удалено: {key_}", EMERALD)
                    self.rebuild()

            list_rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(tag_lbl, size=10, color="white",
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8,
                                                     vertical=3),
                        bgcolor=tag_col,
                        border_radius=ft.BorderRadius.all(5), width=52),
                    ft.Text(f"ID {iid}", size=11, color=TEXT, width=70,
                            weight=ft.FontWeight.W_600),
                    ft.Text(key, size=11, color=TEXT, expand=True),
                    ft.Container(
                        content=ft.Text("✕", size=12, color="white",
                                        weight=ft.FontWeight.W_600),
                        width=32, height=26, alignment=ALIGN_C,
                        bgcolor=ROSE,
                        border_radius=ft.BorderRadius.all(6),
                        on_click=rm, ink=True),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                bgcolor="#0F1626",
                border=ft.Border.all(1, CARD_BORDER),
                border_radius=ft.BorderRadius.all(8)))

        if not list_rows:
            list_rows = [ft.Container(
                height=120, alignment=ALIGN_C,
                content=ft.Text("Записей нет", size=12, color=TEXT_FAINT))]

        total = um_count() if callable(um_count) else 0
        list_card = ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text(f"ЗАПИСИ · {WAREHOUSES[self._map_wid]['name']}",
                            size=14, weight=ft.FontWeight.W_600, color=TEXT),
                    ft.Container(expand=True),
                    ft.Text(f"{len(entries)} здесь · {total} всего",
                            size=11, color=TEXT_DIM),
                ], spacing=8),
                ft.Container(height=6),
                ft.Column(list_rows, spacing=3,
                          scroll=ft.ScrollMode.AUTO, height=440),
            ], spacing=4, tight=True),
            padding=ft.Padding.all(18),
            bgcolor=CARD_BG,
            border=ft.Border.all(1, CARD_BORDER),
            border_radius=ft.BorderRadius.all(22),
        )

        form_card = ft.Container(
            content=ft.Column([head, ft.Container(height=12), form,
                               ft.Container(height=4), err_lbl],
                              spacing=6, tight=True),
            padding=ft.Padding.all(22),
            bgcolor=CARD_BG,
            border=ft.Border.all(1, CARD_BORDER),
            border_radius=ft.BorderRadius.all(24),
        )

        return [form_card, list_card]

    def on_mapping_reload(self):
        try:
            um_load(self.root_dir)
            self.set_status("Маппинг перечитан", EMERALD)
        except Exception as e:
            self.set_status(f"Ошибка: {e}", ROSE)
        self.rebuild()
        def add():
            raw_id = (f_id.value or "").strip()
            name = (f_name.value or "").strip()
            shk = (f_shk.value or "").strip()
            art = (f_art.value or "").strip()
            if not raw_id.isdigit():
                err_lbl.value = "ID должен быть числом"
                try: err_lbl.update()
                except Exception: pass
                return False
            if not (name or shk or art):
                err_lbl.value = "Заполни имя/ШК/артикул"
                try: err_lbl.update()
                except Exception: pass
                return False
            iid = int(raw_id)
            try:
                ok = um_add(self.root_dir, self._map_wid,
                            name=name or None, barcode=shk or None,
                            article=art or None, item_id=iid)
            except Exception as e:
                err_lbl.value = f"Ошибка: {e}"
                try: err_lbl.update()
                except Exception: pass
                return False
            if not ok:
                err_lbl.value = "Не удалось сохранить"
                try: err_lbl.update()
                except Exception: pass
                return False
            if getattr(self, "_mqtt", None):
                try:
                    self._mqtt.publish("mapping", {
                        "wid": self._map_wid,
                        "action": "add",
                        "id": iid,
                    })
                except Exception:
                    pass
            self.set_status(f"Добавлено → ID {iid}", EMERALD)
            self.rebuild()
            return True

        form = ft.Row([f_id, f_name, f_shk, f_art,
                       gradient_btn("Добавить", ft.Icons.ADD_ROUNDED, add,
                                    colors=[EMERALD, TEAL], glow=EMERALD,
                                    size=13)],
                      spacing=8, wrap=True, run_spacing=8,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

        try: entries = um_all(self._map_wid)
        except Exception: entries = []
        entries.sort(key=lambda e: (e[0], e[1].lower()))

        list_rows = []
        for kind, key, iid in entries[:300]:
            tag_col = {"by_name": SKY, "by_barcode": VIOLET,
                       "by_article": AMBER}.get(kind, TEXT_DIM)
            tag_lbl = {"by_name": "ИМЯ", "by_barcode": "ШК",
                       "by_article": "АРТ"}.get(kind, kind)

            def rm(_e, k=kind, key_=key):
                if um_remove(self.root_dir, self._map_wid, k, key_):
                    if getattr(self, "_mqtt", None):
                        try:
                            self._mqtt.publish("mapping", {
                                "wid": self._map_wid,
                                "action": "remove",
                                "key": key_,
                            })
                        except Exception:
                            pass
                    self.set_status(f"Удалено: {key_}", EMERALD)
                    self.rebuild()

            list_rows.append(ft.Container(
                content=ft.Row([
                    ft.Container(
                        content=ft.Text(tag_lbl, size=10, color="white",
                                        weight=ft.FontWeight.W_600),
                        padding=ft.Padding.symmetric(horizontal=8,
                                                     vertical=3),
                        bgcolor=tag_col,
                        border_radius=ft.BorderRadius.all(5), width=52),
                    ft.Text(f"ID {iid}", size=11, color=TEXT, width=70,
                            weight=ft.FontWeight.W_600),
                    ft.Text(key, size=11, color=TEXT, expand=True),
                    ft.Container(
                        content=ft.Text("✕", size=12, color="white",
                                        weight=ft.FontWeight.W_600),
                        width=32, height=26, alignment=ALIGN_C,
                        bgcolor=ROSE,
                        border_radius=ft.BorderRadius.all(6),
                        on_click=rm, ink=True),
                ], spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                bgcolor="#0F1626",
                border=ft.Border.all(1, CARD_BORDER),
                border_radius=ft.BorderRadius.all(8)))

        if not list_rows:
            list_rows = [ft.Container(
                height=120, alignment=ALIGN_C,
                content=ft.Text("Записей нет", size=12, color=TEXT_FAINT))]

        total = um_count() if callable(um_count) else 0
        list_card = ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Text(f"ЗАПИСИ · {WAREHOUSES[self._map_wid]['name']}",
                            size=14, weight=ft.FontWeight.W_600, color=TEXT),
                    ft.Container(expand=True),
                    ft.Text(f"{len(entries)} здесь · {total} всего",
                            size=11, color=TEXT_DIM),
                ], spacing=8),
                ft.Container(height=6),
                ft.Column(list_rows, spacing=3,
                          scroll=ft.ScrollMode.AUTO, height=440),
            ], spacing=4, tight=True),
            padding=ft.Padding.all(18),
            bgcolor=CARD_BG,
            border=ft.Border.all(1, CARD_BORDER),
            border_radius=ft.BorderRadius.all(22),
        )

        form_card = ft.Container(
            content=ft.Column([head, ft.Container(height=12), form,
                               ft.Container(height=4), err_lbl],
                              spacing=6, tight=True),
            padding=ft.Padding.all(22),
            bgcolor=CARD_BG,
            border=ft.Border.all(1, CARD_BORDER),
            border_radius=ft.BorderRadius.all(24),
        )

        return [form_card, list_card]

    def on_mapping_reload(self):
        try:
            um_load(self.root_dir)
            self.set_status("Маппинг перечитан", EMERALD)
        except Exception as e:
            self.set_status(f"Ошибка: {e}", ROSE)
        self.rebuild()