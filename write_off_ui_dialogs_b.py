"""
Диалоги (часть 2): остатки, DevMenu, WB-cookie, PIN, cookie, credentials.
"""
import os
import threading
from tkinter import messagebox

import customtkinter as ctk

from write_off_data import (
    WAREHOUSE_ORDER, WAREHOUSES, ZYA_MAPPING_FILE, OZON_MAPPING_FILE,
    WB_COOKIE_FILE, get_colors, get_current_theme, _default_pin,
)
from write_off_mappings import NAME_MAPPING, OZON_MAPPING
from write_off_utils import (
    load_wb_cookie, save_wb_cookie, load_wb_credentials, save_wb_credentials,
    delete_wb_credentials, save_wb_processed, save_settings,
    hash_pin, _load_external_zya_mapping, _load_external_ozon_mapping,
    play_success_sound, play_error_sound,
)
from write_off_api import (
    fetch_wb_cookie_via_browser, wb_fetch_overview, fetch_history,
)
from write_off_ui_base import BaseDialog


class StocksSettingsDialog(BaseDialog):
    def __init__(self, master, app):
        super().__init__(master, "Настройки остатков", "480x560",
                         "📊 Контроль остатков",
                         "LIVE-режим: каждые N секунд запрашиваем каталог nowtrack.\n"
                         "Запрашиваются ВСЕ склады сразу (не только текущий).\n"
                         "Ручные списания в nowtrack тоже видны (обновляют остаток).")
        self.app = app
        C = self.C; cyber = self.cyber; mono = self.mono

        self.auto_var = ctk.BooleanVar(value=self.app.auto_refresh_stocks)
        ctk.CTkCheckBox(self, text="Автообновление остатков (LIVE)",
            variable=self.auto_var, font=(mono, 12, "bold"),
            text_color=C["text_main"],
            fg_color="#7c3aed" if cyber else "#16a34a",
            hover_color="#6d28d9" if cyber else "#15803d",
            border_color="#7c3aed" if cyber else "#16a34a",
            checkmark_color="#ffffff", corner_radius=6
        ).pack(anchor="w", padx=20, pady=(12, 10))

        ctk.CTkLabel(self, text="Период обновления:", font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(anchor="w", padx=20, pady=(0, 4))
        self.period_seg = ctk.CTkSegmentedButton(self,
            values=["15 сек", "30 сек", "60 сек", "2 мин", "5 мин"],
            font=(mono, 11, "bold"), height=34, corner_radius=8,
            selected_color="#7c3aed" if cyber else "#16a34a",
            selected_hover_color="#6d28d9" if cyber else "#15803d")
        self.period_seg.pack(fill="x", padx=20, pady=(0, 12))
        labels = {15: "15 сек", 30: "30 сек", 60: "60 сек", 120: "2 мин", 300: "5 мин"}
        self.period_seg.set(labels.get(self.app.stocks_refresh_sec, "30 сек"))

        ctk.CTkLabel(self, text="Проверка остатков по складам:",
                     font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(anchor="w", padx=20, pady=(0, 4))
        self.wid_vars = {}
        for wid in WAREHOUSE_ORDER:
            wh = WAREHOUSES[wid]
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.pack(fill="x", padx=20, pady=2)
            var = ctk.BooleanVar(value=self.app.stocks_check_by_wid.get(wid, True))
            self.wid_vars[wid] = var
            ctk.CTkCheckBox(row, text=f"{wh['emoji']}  {wh['full_name']}",
                variable=var, font=(mono, 11),
                text_color=C["text_main"],
                fg_color="#7c3aed" if cyber else "#16a34a",
                hover_color="#6d28d9" if cyber else "#15803d",
                border_color="#7c3aed" if cyber else "#16a34a",
                checkmark_color="#ffffff", corner_radius=6
            ).pack(anchor="w")
        ctk.CTkLabel(self,
            text="Галочка «Отключить проверку остатков» в шапке (DevMenu) — глобальная,\n"
                 "перебивает эти галочки.",
            font=(mono, 10), justify="left",
            text_color=C["text_dim"]).pack(anchor="w", padx=20, pady=(12, 0))

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(18, 16))
        ctk.CTkButton(row, text="Обновить сейчас", height=36, width=160,
            corner_radius=8, fg_color="#0ea5e9", hover_color="#0284c7",
            font=(mono, 11, "bold"),
            command=self._refresh_now).pack(side="left")
        ctk.CTkButton(row, text="Отмена", height=36, width=110,
            corner_radius=8, fg_color="#64748b", hover_color="#475569",
            font=(mono, 11, "bold"), command=self.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Сохранить", height=36, width=140,
            corner_radius=8, fg_color="#16a34a", hover_color="#15803d",
            font=(mono, 11, "bold"), command=self._save).pack(side="right")

    def _refresh_now(self):
        self.app._reset_live_stocks()
        self.app.live_stocks_ts = {wid: 0 for wid in WAREHOUSE_ORDER}
        self.app._live_stocks_tick()
        self.app.toast("Запросил остатки всех складов...", "info")

    def _save(self):
        self.app.auto_refresh_stocks = bool(self.auto_var.get())
        self.app.settings["auto_refresh_stocks"] = self.app.auto_refresh_stocks
        label = self.period_seg.get()
        mapping = {"15 сек": 15, "30 сек": 30, "60 сек": 60, "2 мин": 120, "5 мин": 300}
        self.app.stocks_refresh_sec = mapping.get(label, 30)
        self.app.settings["stocks_refresh_sec"] = self.app.stocks_refresh_sec
        by_wid = {str(wid): bool(self.wid_vars[wid].get()) for wid in WAREHOUSE_ORDER}
        self.app.stocks_check_by_wid = {wid: by_wid[str(wid)] for wid in WAREHOUSE_ORDER}
        self.app.settings["stocks_check_by_wid"] = by_wid
        save_settings(self.app.root_dir, self.app.settings)
        self.app.toast("Настройки остатков сохранены", "success")
        self.app._update_live_stocks_label()
        self.app._recompute_positions()
        self.destroy()


class DevMenu(ctk.CTkToplevel):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        cyber = get_current_theme() == "cyber"
        mono = get_colors()["mono"] if cyber else "Segoe UI"
        self.title("Режим разработчика"); self.geometry("500x820")
        self.resizable(False, False); self.transient(master); self.grab_set()
        C = get_colors(); self.configure(fg_color=C["page_bg"])
        ctk.CTkLabel(self, text="⚙ Режим разработчика", font=(mono, 15, "bold"),
                     text_color=C["text_main"]).pack(anchor="w", padx=20, pady=(18, 12))
        btns = [("📂  Открыть incoming", self._open_incoming),
                ("📂  Открыть processed", self._open_processed),
                ("📂  Открыть logs", self._open_logs),
                ("🍪  Cookie и логин WB-прокси", self._edit_wb_cookie),
                ("🗑  Очистить журнал WB", self._clear_wb_log),
                ("🔄  Обновить каталог nowtrack (кэш)", self._refresh_catalog),
                ("📊  Настройки остатков (LIVE)", self._stocks_settings),
                ("📋  Дамп сырого transaction/list", self._dump_history_raw),
                ("📤  Выгрузить ZYA-маппинг в JSON", self._dump_zya_mapping),
                ("📥  Загрузить ZYA-маппинг из JSON", self._reload_zya_mapping),
                ("📤  Выгрузить OZON-маппинг в JSON", self._dump_ozon_mapping),
                ("📥  Загрузить OZON-маппинг из JSON", self._reload_ozon_mapping),
                ("🌗  Сменить тему", self._toggle_theme),
                ("🔑  Сменить PIN", self._change_pin),
                ("🚪  Выйти из режима разработчика", self._exit_dev)]
        for text, cmd in btns:
            ctk.CTkButton(self, text=text, font=(mono, 12), height=32, corner_radius=8,
                          anchor="w", fg_color="#475569", hover_color="#334155",
                          command=cmd).pack(fill="x", padx=20, pady=2)
        ctk.CTkButton(self, text="Закрыть", height=38, corner_radius=8,
                      fg_color="#64748b", hover_color="#475569",
                      command=self.destroy).pack(fill="x", padx=20, pady=(14, 16))

    def _open_folder(self, path):
        try: path.mkdir(parents=True, exist_ok=True); os.startfile(str(path))
        except Exception as e: self.app.toast(f"Не удалось открыть: {e}", "error")
        self.destroy()

    def _open_incoming(self): self._open_folder(self.app.root_dir / "incoming")
    def _open_processed(self): self._open_folder(self.app.root_dir / "incoming" / "processed")
    def _open_logs(self): self._open_folder(self.app.root_dir / "logs")
    def _edit_wb_cookie(self): self.destroy(); WBCookieDialog(self.app, self.app)
    def _stocks_settings(self): self.destroy(); StocksSettingsDialog(self.app, self.app)

    def _clear_wb_log(self):
        if not messagebox.askyesno("Очистить журнал?",
            "Сбросить все записи о скачанных WB-поставках?\n"
            "При следующем «Забрать WB» все поставки будут скачаны заново."):
            return
        save_wb_processed(self.app.root_dir, {})
        self.app.toast("Журнал WB очищен", "success"); self.destroy()

    def _refresh_catalog(self):
        self.app._catalog_cache.clear()
        self.app._catalog_cache_ts.clear()
        self.app.toast("Кэш каталога сброшен", "success"); self.destroy()

    def _dump_history_raw(self):
        import json
        try:
            txs = fetch_history(self.app.session, 2)
            path = self.app.root_dir / "logs" / "history_dump.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(txs[:20], ensure_ascii=False, indent=2),
                            encoding="utf-8")
            self.app.toast(f"Сохранено {min(len(txs), 20)} записей → history_dump.json",
                           "success")
            try: os.startfile(str(path))
            except Exception: os.startfile(str(path.parent))
        except Exception as e:
            self.app.toast(f"Ошибка: {e}", "error")
        self.destroy()

    def _dump_zya_mapping(self):
        import json
        try:
            data = NAME_MAPPING.get(5, {})
            path = self.app.root_dir / ZYA_MAPPING_FILE
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            self.app.toast(f"Выгружено: {len(data)} → {path.name}", "success")
            try: os.startfile(str(path))
            except Exception: os.startfile(str(path.parent))
        except Exception as e:
            self.app.toast(f"Ошибка: {e}", "error")
        self.destroy()

    def _reload_zya_mapping(self):
        try:
            _load_external_zya_mapping(self.app.root_dir)
            n = len(NAME_MAPPING.get(5, {}))
            self.app.toast(f"Загружено: всего {n} позиций", "success")
            self.app._load_files(preserve_selection=True)
            if self.app.selected_file:
                self.app._recompute_positions()
        except Exception as e:
            self.app.toast(f"Ошибка: {e}", "error")
        self.destroy()

    def _dump_ozon_mapping(self):
        """Сохраняет текущий OZON_MAPPING в ozon_mapping.json."""
        import json
        try:
            data = {str(wid): dict(items)
                    for wid, items in OZON_MAPPING.items() if items}
            path = self.app.root_dir / OZON_MAPPING_FILE
            path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8")
            total = sum(len(v) for v in data.values())
            self.app.toast(f"Выгружено: {total} записей → {path.name}", "success")
            try: os.startfile(str(path))
            except Exception: os.startfile(str(path.parent))
        except Exception as e:
            self.app.toast(f"Ошибка: {e}", "error")
        self.destroy()

    def _reload_ozon_mapping(self):
        """Перечитывает ozon_mapping.json и мержит с OZON_MAPPING."""
        try:
            ok = False
            try:
                ok = self.app.reload_ozon_mapping()
            except Exception:
                # Fallback, если метод ещё не добавлен в App
                _load_external_ozon_mapping(self.app.root_dir)
                ok = True
            if ok:
                total = sum(len(v) for v in OZON_MAPPING.values())
                self.app.toast(f"Загружено: всего {total} записей", "success")
                self.app._load_files(preserve_selection=True)
                if self.app.selected_file:
                    self.app._recompute_positions()
            else:
                self.app.toast("Не удалось загрузить Ozon-маппинг", "warn")
        except Exception as e:
            self.app.toast(f"Ошибка: {e}", "error")
        self.destroy()

    def _toggle_theme(self): self.destroy(); self.app.on_toggle_theme()
    def _change_pin(self): self.destroy(); ChangePinDialog(self.app, self.app)
    def _exit_dev(self): self.destroy(); self.app.exit_dev_mode()


class WBCookieDialog(BaseDialog):
    def __init__(self, master, app):
        super().__init__(master, "Cookie и логин WB-прокси", "660x620",
                         "🌐 WB-прокси",
                         "Логин и пароль подставятся в браузере автоматически")
        self.app = app
        self._fetch_thread = None
        C = self.C; cyber = self.cyber; mono = self.mono

        creds_frame = ctk.CTkFrame(self, fg_color=C["scroll_bg"], corner_radius=10,
                                    border_width=1, border_color=C["card_border"])
        creds_frame.pack(fill="x", padx=20, pady=(12, 10))
        inner = ctk.CTkFrame(creds_frame, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=12)
        ctk.CTkLabel(inner, text="Логин:", font=(mono, 12),
                     text_color=C["text_main"]).pack(anchor="w", pady=(0, 2))
        self.entry_login = ctk.CTkEntry(inner, width=580, height=38, font=(mono, 13), corner_radius=8)
        self.entry_login.pack(fill="x")
        ctk.CTkLabel(inner, text="Пароль:", font=(mono, 12),
                     text_color=C["text_main"]).pack(anchor="w", pady=(8, 2))
        pass_row = ctk.CTkFrame(inner, fg_color="transparent"); pass_row.pack(fill="x")
        self.entry_pass = ctk.CTkEntry(pass_row, width=500, height=38,
                                        font=(mono, 13), corner_radius=8, show="●")
        self.entry_pass.pack(side="left", fill="x", expand=True)
        self.show_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(pass_row, text="Показать", variable=self.show_var,
                        command=self.toggle_show, font=(mono, 11),
                        text_color=C["text_dim"], fg_color="#64748b",
                        corner_radius=6).pack(side="left", padx=(8, 0))
        saved_login, saved_pass = load_wb_credentials(app.root_dir)
        if saved_login: self.entry_login.insert(0, saved_login)
        if saved_pass: self.entry_pass.insert(0, saved_pass)

        ctk.CTkButton(self, text="🌐  Войти и забрать cookie автоматически",
                      font=(mono, 13, "bold"), height=46,
                      corner_radius=10, fg_color="#0ea5e9", hover_color="#0284c7",
                      command=self.on_auto_fetch).pack(fill="x", padx=20, pady=(4, 8))
        ctk.CTkLabel(self, text="Или вставь cookie вручную:", font=(mono, 11, "bold"),
                     text_color=C["text_main"]).pack(anchor="w", padx=20, pady=(4, 0))
        ctk.CTkLabel(self,
            text="F12 → Application → Cookies → найди 'wbfbssess' → скопируй значение.",
            font=(mono, 10), justify="left", text_color=C["text_dim"]).pack(anchor="w", padx=20)
        self.entry = ctk.CTkEntry(self, width=580, height=42, font=(mono, 11),
                                   corner_radius=8, placeholder_text="вставь wbfbssess сюда")
        self.entry.pack(padx=20, pady=(6, 6))
        saved_cookie = load_wb_cookie(app.root_dir)
        if saved_cookie: self.entry.insert(0, saved_cookie)
        self.lbl_status = ctk.CTkLabel(self, text="", font=(mono, 10),
                                        text_color=C["text_dim"], wraplength=580, justify="left")
        self.lbl_status.pack(anchor="w", padx=20, pady=(0, 8))

        row = ctk.CTkFrame(self, fg_color="transparent"); row.pack(fill="x", padx=20, pady=(4, 16))
        ctk.CTkButton(row, text="Удалить всё", height=36, width=130, corner_radius=8,
                      fg_color="#ef4444", hover_color="#dc2626",
                      command=self.on_delete).pack(side="left")
        ctk.CTkButton(row, text="Закрыть", height=36, width=110, corner_radius=8,
                      fg_color="#64748b", hover_color="#475569",
                      command=self.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(row, text="Сохранить вручную", height=36, width=180, corner_radius=8,
                      fg_color="#16a34a", hover_color="#15803d",
                      command=self.on_save_manual).pack(side="right")

    def toggle_show(self): self.entry_pass.configure(show="" if self.show_var.get() else "●")
    def _set_status(self, text, color=None):
        self.lbl_status.configure(text=text, text_color=color or self.C["text_dim"])

    def on_auto_fetch(self):
        if self._fetch_thread and self._fetch_thread.is_alive(): return
        login = self.entry_login.get().strip(); password = self.entry_pass.get().strip()
        if not login or not password:
            play_error_sound(); self._set_status("Заполните логин и пароль", "#dc2626"); return
        save_wb_credentials(self.app.root_dir, login, password)
        self._set_status("Открываю браузер... автоматический вход...", "#0ea5e9")
        self._fetch_thread = threading.Thread(
            target=self._auto_fetch_thread, args=(login, password), daemon=True)
        self._fetch_thread.start()

    def _auto_fetch_thread(self, login, password):
        value, msg = fetch_wb_cookie_via_browser(
            on_status=lambda s: self.after(0, lambda: self._set_status(s, "#0ea5e9")),
            credentials=(login, password))
        if value:
            save_wb_cookie(self.app.root_dir, value)
            self.after(0, lambda: self.entry.delete(0, "end"))
            self.after(0, lambda: self.entry.insert(0, value))
            self.after(0, lambda: self._set_status(f"✓ {msg}", "#16a34a"))
            self.after(0, lambda: play_success_sound())
            self.after(0, lambda: self.app.toast("Cookie WB получен", "success"))
            self.after(0, lambda: self.app._update_wb_cookie_label())
            self.after(0, lambda: (self.destroy(), self.app.on_fetch_wb()))
        else:
            self.after(0, lambda: play_error_sound())
            self.after(0, lambda: self._set_status(f"Ошибка: {msg}", "#dc2626"))

    def on_save_manual(self):
        cookie = self.entry.get().strip()
        if not cookie: messagebox.showwarning("Пусто", "Введите значение cookie."); return
        if cookie.startswith("wbfbssess="): cookie = cookie[len("wbfbssess="):]
        try:
            data = wb_fetch_overview(cookie)
            supplies = data.get("supplies", [])
            total = len(supplies)
            in_delivery = len([s for s in supplies if s.get("lifecycle") == "in_delivery"])
        except Exception as e:
            play_error_sound(); messagebox.showerror("Ошибка", f"Cookie не работает:\n{e}"); return
        save_wb_cookie(self.app.root_dir, cookie)
        lg = self.entry_login.get().strip(); pw = self.entry_pass.get().strip()
        if lg and pw: save_wb_credentials(self.app.root_dir, lg, pw)
        self.app.toast(f"OK. Поставок: {total}, в доставке: {in_delivery}", "success")
        self.app._update_wb_cookie_label(); self.destroy()

    def on_delete(self):
        if not messagebox.askyesno("Удалить?", "Удалить сохранённый cookie и логин/пароль?"): return
        f = self.app.root_dir / WB_COOKIE_FILE
        if f.exists():
            try: f.unlink()
            except Exception: pass
        delete_wb_credentials(self.app.root_dir)
        self.app.toast("Cookie и логин WB удалены", "info")
        self.app._update_wb_cookie_label(); self.destroy()


class ChangePinDialog(BaseDialog):
    def __init__(self, master, app):
        super().__init__(master, "Смена PIN-кода", "400x340",
                         "🔑 Смена PIN-кода", "Минимум 4 символа.")
        self.app = app
        self.entry_old = self._pin_entry("Текущий PIN:", first=True)
        self.entry_new = self._pin_entry("Новый PIN:")
        self.entry_new2 = self._pin_entry("Повторите новый PIN:")
        self._btn_row("Сохранить", self.submit, primary_width=160)

    def _pin_entry(self, label, first=False):
        ctk.CTkLabel(self, text=label, font=(self.mono, 11),
                     text_color=self.C["text_main"]
                     ).pack(anchor="w", padx=20, pady=((12 if first else 8), 2))
        e = ctk.CTkEntry(self, width=360, height=38, font=(self.mono, 14),
                         corner_radius=8, show="●", justify="center")
        e.pack(padx=20)
        return e

    def submit(self):
        old = self.entry_old.get().strip()
        new1 = self.entry_new.get().strip()
        new2 = self.entry_new2.get().strip()
        if not old or not new1 or not new2:
            messagebox.showwarning("Пусто", "Заполните все поля."); return
        if new1 != new2:
            messagebox.showwarning("Не совпадает", "PIN и повтор не совпадают."); return
        if len(new1) < 4:
            messagebox.showwarning("Короткий", "Минимум 4 символа."); return
        current_hash = self.app.settings.get("dev_pin_hash", hash_pin(_default_pin()))
        if hash_pin(old) != current_hash:
            play_error_sound(); messagebox.showerror("Ошибка", "Неверный текущий PIN."); return
        self.app.settings["dev_pin_hash"] = hash_pin(new1)
        save_settings(self.app.root_dir, self.app.settings)
        self.app.toast("PIN изменён", "success"); self.destroy()


class CookieDialog(BaseDialog):
    def __init__(self, master, on_save):
        super().__init__(master, "Вставить cookie вручную", "580x340",
                         "Ручной ввод cookie:",
                         "1. Нажмите «Открыть nowtrack.me» и войдите в браузере.\n"
                         "2. F12 → Console → вставьте:\n"
                         "     copy(document.cookie.match(/session=([^;]+)/)[1])\n"
                         "3. Значение скопируется в буфер.\n"
                         "4. Вернитесь сюда → «Вставить из буфера» → «Сохранить».",
                         wrap=540)
        self.on_save = on_save
        self.entry = ctk.CTkEntry(self, width=540, height=42, font=(self.mono, 13),
                                   placeholder_text="значение cookie session...", corner_radius=8)
        self.entry.pack(padx=20, pady=(16, 12))
        row = ctk.CTkFrame(self, fg_color="transparent"); row.pack(fill="x", padx=20, pady=(0, 18))
        ctk.CTkButton(row, text="Открыть nowtrack.me", font=(self.mono, 12), height=38,
                      width=200, corner_radius=8, fg_color="#0ea5e9", hover_color="#0284c7",
                      command=self.on_open_site).pack(side="left")
        ctk.CTkButton(row, text="Вставить из буфера", font=(self.mono, 12), height=38,
                      width=200, corner_radius=8, fg_color="#64748b", hover_color="#475569",
                      command=self.on_paste).pack(side="left", padx=(8, 0))
        ctk.CTkButton(row, text="Сохранить", font=(self.mono, 12, "bold"), height=38,
                      width=140, corner_radius=8, fg_color="#16a34a", hover_color="#15803d",
                      command=self.on_save_click).pack(side="right")

    def on_open_site(self):
        import webbrowser; webbrowser.open("https://nowtrack.me/")

    def on_paste(self):
        try:
            text = self.clipboard_get()
            self.entry.delete(0, "end"); self.entry.insert(0, text.strip())
        except Exception:
            messagebox.showwarning("Буфер обмена", "Не удалось прочитать буфер.")

    def on_save_click(self):
        value = self.entry.get().strip()
        if not value: messagebox.showwarning("Пусто", "Поле пустое."); return
        if value.startswith("session="): value = value[len("session="):]
        value = value.strip().strip('"').strip("'")
        self.on_save(value); self.destroy()


class CredentialsDialog(BaseDialog):
    def __init__(self, master, current_login="", on_save=None):
        super().__init__(master, "Логин и пароль для nowtrack", "520x360",
                         "🔐 Учётные данные nowtrack",
                         "Логин и пароль сохраняются в credentials.txt рядом с программой.",
                         wrap=470)
        self.on_save = on_save
        ctk.CTkLabel(self, text="Логин (Email):", font=(self.mono, 12),
                     text_color=self.C["text_main"]).pack(anchor="w", padx=20, pady=(14, 2))
        self.entry_login = ctk.CTkEntry(self, width=460, height=38,
                                         font=(self.mono, 13), corner_radius=8)
        self.entry_login.pack(padx=20)
        if current_login: self.entry_login.insert(0, current_login)
        ctk.CTkLabel(self, text="Пароль:", font=(self.mono, 12),
                     text_color=self.C["text_main"]).pack(anchor="w", padx=20, pady=(10, 2))
        self.entry_pass = ctk.CTkEntry(self, width=460, height=38,
                                        font=(self.mono, 13),
                                        corner_radius=8, show="●")
        self.entry_pass.pack(padx=20)
        self.show_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(self, text="Показать пароль", variable=self.show_var,
                         command=self.toggle_show, font=(self.mono, 11),
                         text_color=self.C["text_dim"], fg_color="#64748b",
                         corner_radius=6).pack(anchor="w", padx=20, pady=(8, 0))
        self._btn_row("Сохранить", self.on_save_click,
                      danger_text="Удалить", danger_cmd=self.on_delete,
                      primary_width=140)

    def toggle_show(self): self.entry_pass.configure(show="" if self.show_var.get() else "●")

    def on_save_click(self):
        login = self.entry_login.get().strip(); password = self.entry_pass.get().strip()
        if not login or not password:
            messagebox.showwarning("Пусто", "Заполните оба поля."); return
        if self.on_save: self.on_save(login, password)
        self.destroy()

    def on_delete(self):
        if not messagebox.askyesno("Удалить?", "Удалить сохранённые логин и пароль?"): return
        if self.on_save: self.on_save(None, None)
        self.destroy()