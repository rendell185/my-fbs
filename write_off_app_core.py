"""
Core-миксин: базовые методы (сессия, склад, шапка, тема, ID, прогресс,
переключение платформы WB/OZON).
"""
import threading
import traceback
from tkinter import messagebox

import customtkinter as ctk

from write_off_data import (
    WAREHOUSE_ORDER, WAREHOUSES, PLATFORMS,
    PIN_VERSION, CREDENTIALS_FILE,
    get_colors, get_current_theme, set_current_theme, theme_cycle,
    _default_pin,
)
from write_off_utils import (
    save_settings, hash_pin, load_credentials, save_credentials,
    load_wb_cookie, load_wb_credentials, play_error_sound,
    _load_external_ozon_mapping,
)
from write_off_api import check_session_alive, login_via_playwright
from write_off_ui_base import Toast
from write_off_ui_dialogs_a import ProfileDialog, PinDialog
from write_off_ui_dialogs_b import (
    ChangePinDialog, CookieDialog, CredentialsDialog, DevMenu,
)


class CoreMixin:
    """Базовые методы. Требует, чтобы класс-наследник уже был ctk.CTk."""

    def _center_window(self):
        sw = self.winfo_screenwidth(); sh = self.winfo_screenheight()
        h = min(920, int(sh * 0.92)); w = min(1180, int(sw * 0.92))
        self.geometry(f"{w}x{h}+{(sw - w)//2}+{max(20, (sh - h)//2)}")

    def _show_profile_picker(self):
        try: ProfileDialog(self, self._on_profile_chosen)
        except Exception: traceback.print_exc()

    def _on_profile_chosen(self, name):
        if name == "__dev__":
            PinDialog(self, self._try_enter_dev); return
        self.current_user = name
        self.dev_mode = False
        self.settings["last_profile"] = name
        save_settings(self.root_dir, self.settings)
        self._rebuild_ui()
        self.toast(f"Профиль: {name}", "info")
        self.after(400, self._auto_login_silent)

    def _try_enter_dev(self, pin):
        current_hash = self.settings.get("dev_pin_hash", hash_pin(_default_pin()))
        if hash_pin(pin) == current_hash:
            self.current_user = "Разработчик"
            self.dev_mode = True
            self._rebuild_ui()
            self.toast("Режим разработчика включён", "success")
            return True
        play_error_sound(); self.toast("Неверный PIN", "error"); return False

    def exit_dev_mode(self):
        self.dev_mode = False; self.current_user = None
        self._rebuild_ui()
        self.toast("Режим разработчика выключен", "info")
        self.after(200, self._show_profile_picker)

    def change_user(self):
        if self.dev_mode:
            if not messagebox.askyesno("Сменить пользователя?",
                "Вы выйдете из режима разработчика и вернётесь к выбору профиля."):
                return
            self.dev_mode = False
        self.current_user = None
        self._rebuild_ui()
        self.after(200, self._show_profile_picker)

    def _require_profile(self):
        if self.current_user: return True
        play_error_sound(); self.toast("Сначала выберите профиль", "error")
        self.after(100, self._show_profile_picker); return False

    def _rebuild_ui(self):
        sel = self.selected_file
        for w in list(self.winfo_children()):
            try: w.destroy()
            except Exception: pass
        self.btn_login_auto = None
        self._overlay_frame = None
        self.lbl_drafts_badge = None
        self._build_ui()
        if self.current_mode == "WRITE_OFF":
            self._load_files()
            if sel:
                for r in self.file_rows:
                    if r["path"] == sel:
                        self._select_file(sel); break
            self._update_live_stocks_label()
            self._recompute_positions()
            self._update_draft_badge()

    def _pulse_tick(self):
        if get_current_theme() != "cyber": return
        if not getattr(self, "lbl_pulse", None): return
        try:
            patterns = ["▮", "▮▮", "▮▮▮", "▮▮", "▮", "▯"]
            self.lbl_pulse.configure(text=patterns[self._pulse_step % len(patterns)])
            self._pulse_step += 1
            self.after(220, self._pulse_tick)
        except Exception: pass

    def _get_catalog(self, wid, force=False):
        import time
        now = time.time()
        last = self._catalog_cache_ts.get(wid, 0)
        if not force and wid in self._catalog_cache and (now - last < 300):
            return self._catalog_cache[wid]
        if not self.session: return []
        from write_off_api import nowtrack_fetch_catalog
        cat = nowtrack_fetch_catalog(self.session, wid)
        self._catalog_cache[wid] = cat
        self._catalog_cache_ts[wid] = now
        return cat

    # ============ ПЛАТФОРМА ============

    def on_platform_change(self, value):
        new_key = None
        for key, pl in PLATFORMS.items():
            if pl["label"] == value:
                new_key = key
                break
        if new_key is None: return
        if new_key == self.current_platform: return

        self.current_platform = new_key
        self.settings["platform"] = new_key
        save_settings(self.root_dir, self.settings)

        try: self._apply_platform_visibility()
        except Exception: pass
        try: self._recompute_positions()
        except Exception: pass

        plat_label = PLATFORMS[new_key]["label"]
        self.toast(f"Платформа: {plat_label}", "info")

    def reload_ozon_mapping(self):
        try:
            _load_external_ozon_mapping(self.root_dir)
            if self.selected_file:
                self._recompute_positions()
            return True
        except Exception:
            return False

    # ============ РЕЖИМ ============

    def switch_mode(self):
        self.current_mode = "RECEIPT" if self.current_mode == "WRITE_OFF" else "WRITE_OFF"
        self.settings["app_mode"] = self.current_mode
        save_settings(self.root_dir, self.settings)
        self.selected_file = None
        self.selected_file_type = None
        self.locked_wid = None
        self._reset_state()
        self._rebuild_ui()
        from write_off_data import APP_MODES
        self.toast(f"Режим: {APP_MODES[self.current_mode]['label']}", "info")

    def switch_mode_to(self, target):
        """Переключение в конкретный режим (WRITE_OFF / RECEIPT / REVISION)."""
        from write_off_data import APP_MODES
        if target not in APP_MODES:
            return
        if target == self.current_mode:
            return
        self.current_mode = target
        self.settings["app_mode"] = target
        save_settings(self.root_dir, self.settings)
        self.selected_file = None
        self.selected_file_type = None
        self.locked_wid = None
        self._reset_state()
        self._rebuild_ui()
        self.toast(f"Режим: {APP_MODES[target]['label']}", "info")

    # ============ СЕССИЯ ============

    def _set_session_label(self, text, color):
        """Безопасно ставит текст в lbl_session. Если метки нет (режим приёмки) — молча пропускает."""
        lbl = getattr(self, "lbl_session", None)
        if lbl is None:
            return
        try:
            lbl.configure(text=text, text_color=color)
        except Exception:
            pass

    def _resolve_session(self):
        C = get_colors(); cyber = get_current_theme() == "cyber"
        if self.session and check_session_alive(self.session):
            txt = "◈ Сессия: активна" if cyber else "Сессия: активна"
            col = C["text_ok"]
        else:
            txt = "◈ Сессия: не найдена" if cyber else "Сессия: не найдена"
            col = C["text_warn"]
        self.after(0, lambda: self._set_session_label(txt, col))
        if self.current_mode == "WRITE_OFF":
            self.after(0, self._load_files)
            self.after(0, self._update_live_stocks_label)

    def _auto_login_silent(self):
        if not self.current_user: return
        if self._login_thread_silent and self._login_thread_silent.is_alive(): return
        self._set_status("Проверяю сессию...", "text_dim")
        self._login_thread_silent = threading.Thread(
            target=self._auto_login_silent_thread, daemon=True)
        self._login_thread_silent.start()

    def _auto_login_silent_thread(self):
        C = get_colors(); cyber = get_current_theme() == "cyber"
        if self.session and check_session_alive(self.session):
            self.after(0, lambda: self._set_session_label(
                "◈ Сессия: активна" if cyber else "Сессия: активна", C["text_ok"]))
            self.after(0, lambda: self._set_status("Сессия активна", "text_ok"))
            self.after(0, lambda: self._check_drafts_silent())
            return
        creds = load_credentials(self.root_dir)
        self.after(0, lambda: self._set_status("Автологин...", "text_dim"))
        value, msg = login_via_playwright(
            on_status=lambda s: self.after(0, lambda: self._set_status(s, "text_dim")),
            credentials=creds if (creds and creds[0] and creds[1]) else None)
        if value:
            from write_off_utils import save_session_to_file
            self.session = value; save_session_to_file(self.root_dir, value)
            self.after(0, lambda: self._set_session_label(
                "◈ Сессия: активна" if cyber else "Сессия: активна", C["text_ok"]))
            self.after(0, lambda: self.toast("Сессия получена", "success"))
            self._reset_live_stocks()
            self.after(0, lambda: self._load_files(preserve_selection=True))
            self.after(1500, self._check_drafts_silent)
        else:
            self.after(0, lambda: play_error_sound())
            self.after(0, lambda: self.toast(msg, "warn"))

    def on_login_auto(self):
        if self._login_thread and self._login_thread.is_alive(): return
        if self.btn_login_auto:
            self.btn_login_auto.configure(state="disabled", text="Открываю...")
        creds = load_credentials(self.root_dir)
        if creds[0] and creds[1]:
            self._set_status(f"Автологин: {creds[0]}...", "text_dim")
        else:
            self._set_status("Учётные данные не заданы — войдите вручную", "text_warn")
        self._login_thread = threading.Thread(
            target=self._login_auto_thread, args=(creds,), daemon=True)
        self._login_thread.start()

    def _login_auto_thread(self, creds):
        value, msg = login_via_playwright(
            on_status=lambda s: self.after(0, lambda: self._set_status(s, "text_dim")),
            credentials=creds if (creds and creds[0] and creds[1]) else None)
        C = get_colors(); cyber = get_current_theme() == "cyber"
        if value:
            from write_off_utils import save_session_to_file
            self.session = value; save_session_to_file(self.root_dir, value)
            self.after(0, lambda: self._set_session_label(
                "◈ Сессия: активна" if cyber else "Сессия: активна", C["text_ok"]))
            self.after(0, lambda: self.toast("Сессия получена", "success"))
            self._reset_live_stocks()
            self.after(0, lambda: self._load_files(preserve_selection=True))
            self.after(1500, self._check_drafts_silent)
        else:
            self.after(0, lambda: play_error_sound())
            self.after(0, lambda: self.toast(msg, "warn"))
        def restore():
            if self.btn_login_auto:
                self.btn_login_auto.configure(state="normal", text="Войти через браузер")
        self.after(0, restore)

    def on_login_manual(self): CookieDialog(self, self._on_cookie_saved)

    def _on_cookie_saved(self, value):
        from write_off_utils import save_session_to_file
        save_session_to_file(self.root_dir, value); self.session = value
        C = get_colors(); cyber = get_current_theme() == "cyber"
        if check_session_alive(value):
            self._set_session_label(
                "◈ Сессия: активна" if cyber else "Сессия: активна", C["text_ok"])
            self.toast("Сессия активна", "success")
            self._reset_live_stocks()
            self._load_files(preserve_selection=True)
            self.after(1500, self._check_drafts_silent)
        else:
            play_error_sound()
            self._set_session_label(
                "◈ Сессия: не работает" if cyber else "Сессия: не работает",
                C["text_warn"])
            self.toast("Cookie не принимается", "error")

    def switch_warehouse(self, wid):
        locked = getattr(self, "locked_wid", None)
        if locked is not None and wid != locked:
            wl = WAREHOUSES[locked]; wt = WAREHOUSES[wid]
            if not messagebox.askyesno("🔒 Склад привязан к файлу",
                f"Текущий файл привязан к складу «{wl['full_name']}».\n\n"
                f"Если переключишься на «{wt['full_name']}», можно случайно списать "
                f"товары не на тот склад.\n\nВсё равно переключиться?"):
                return
            self.locked_wid = None
        if wid == self.current_wid:
            self._update_header(); return
        self.current_wid = wid
        self._update_header()
        self._reset_state()
        self._update_live_stocks_label()
        self._live_stocks_tick()
        self._recompute_positions()
        self.toast(WAREHOUSES[wid]["full_name"], "info")

    def on_refresh(self):
        self._reset_state()
        self._load_files(preserve_selection=True)
        self._reset_live_stocks()
        self.live_stocks_ts = {wid: 0 for wid in WAREHOUSE_ORDER}
        self._live_stocks_tick()
        self._update_live_stocks_label()
        self._recompute_positions()
        self.toast("Обновлено", "info")

    def on_refresh_all(self):
        if not self._require_profile(): return
        self._reset_state()
        self._load_files(preserve_selection=True)
        self._reset_live_stocks()
        self.live_stocks_ts = {wid: 0 for wid in WAREHOUSE_ORDER}
        self._live_stocks_tick()
        self._update_live_stocks_label()
        self._recompute_positions()
        self._check_drafts_silent()
        self.toast("Обновляю всё: файлы + остатки + черновики", "info")

    def _reset_state(self):
        self.contents = []
        self.skipped = {"no_mapping": [], "no_article": [], "insufficient": [], "no_csv_row": []}
        self.total_units = 0

    def _update_header(self):
        from write_off_data import wh_accent, wh_accent_hover, wh_accent_text
        C = get_colors(); cyber = get_current_theme() == "cyber"
        idx = 0 if get_current_theme() == "light" else 1
        wh = WAREHOUSES[self.current_wid]
        locked = getattr(self, "locked_wid", None)

        lbl_title = getattr(self, "lbl_title", None)
        lbl_mission = getattr(self, "lbl_mission", None)
        if lbl_title is None or lbl_mission is None:
            return

        if locked is not None:
            lbl_title.configure(
                text=f"🔒 {wh['emoji']} {wh['full_name']}" if not cyber
                     else f"◈ {wh['emoji']} {wh['full_name']}",
                text_color=C["header_text"])
            lbl_mission.configure(
                text=(f"mission_id = {self.current_wid}  ·  ЗАФИКСИРОВАН ФАЙЛОМ" if not cyber
                      else f"LOCKED → m_id={self.current_wid}"),
                text_color="#dc2626" if not cyber else "#ff00e5")
        else:
            lbl_title.configure(text=f"{wh['emoji']} {wh['full_name']}",
                                 text_color=C["header_text"])
            lbl_mission.configure(
                text=(f"mission_id = {self.current_wid}" if not cyber
                      else f"m_id = {self.current_wid}"),
                text_color=C["header_sub"])

        if not getattr(self, "tab_buttons", None):
            return
        for wid, btn in self.tab_buttons.items():
            accent = wh_accent(wid, idx); accent_hover = wh_accent_hover(wid, idx)
            accent_text = wh_accent_text(wid, idx)
            w_data = WAREHOUSES[wid]
            if cyber:
                is_active = (wid == self.current_wid)
                text = (f"  ‹  {w_data['emoji']}  {w_data['name']}  ›  " if is_active
                        else f"   {w_data['emoji']}  {w_data['name']}   ")
            else:
                text = f"{w_data['emoji']}  {w_data['name']}"
            if locked is not None and wid != locked:
                btn.configure(state="disabled", text=text,
                              fg_color=C["header_bg"], hover_color=C["header_bg"],
                              text_color=C["text_dim"], border_color=C["text_dim"],
                              border_width=2)
            elif wid == self.current_wid:
                bw = 3 if cyber else 2
                btn.configure(state="normal", text=text,
                              fg_color=accent, hover_color=accent_hover,
                              text_color=accent_text, border_color=accent,
                              border_width=bw)
            else:
                btn.configure(state="normal", text=text,
                              fg_color=C["header_bg"], hover_color=C["header_bg"],
                              text_color=accent, border_color=accent,
                              border_width=2)

    def _set_status(self, text, color_key="text_dim"):
        if not getattr(self, "lbl_status", None): return
        C = get_colors(); cyber = get_current_theme() == "cyber"
        if cyber and text and text[0] not in "▸◆✓✕⚠◈⛔⏳▶":
            text = f"▸ {text}"
        self.lbl_status.configure(text=text, text_color=C.get(color_key, C["text_dim"]))

    def toast(self, message, kind="info"):
        try: Toast(self, message, kind=kind)
        except Exception: print(f"[toast/{kind}] {message}")

    def _show_progress(self):
        try:
            self.progress_bar.pack(fill="x", padx=18, pady=(2, 6), before=self.lbl_status.master)
            self.progress_bar.set(0)
            self._progress_anim = 0; self._progress_running = True
            self._progress_tick()
        except Exception: pass

    def _progress_tick(self):
        if not getattr(self, "_progress_running", False): return
        self._progress_anim = (self._progress_anim + 0.03) % 1.0
        try: self.progress_bar.set(self._progress_anim)
        except Exception: return
        self.after(40, self._progress_tick)

    def _hide_progress(self):
        self._progress_running = False
        try: self.progress_bar.pack_forget()
        except Exception: pass

    def on_toggle_dev(self):
        if self.dev_mode: DevMenu(self, self)
        else: PinDialog(self, self._try_enter_dev)

    def on_toggle_theme(self):
        nxt = theme_cycle()
        self.theme = nxt
        self.settings["theme"] = nxt
        save_settings(self.root_dir, self.settings)
        ctk_mode = "dark" if nxt in ("dark", "cyber") else "light"
        ctk.set_appearance_mode(ctk_mode)
        set_current_theme(nxt)
        self._rebuild_ui()
        labels = {"light": "☀ Светлая", "dark": "🌙 Тёмная", "cyber": "⚡ Кибер"}
        self.toast(f"Тема: {labels.get(nxt, nxt)}", "info")

    def _update_creds_label(self):
        if not self.dev_mode or not getattr(self, "lbl_creds", None): return
        C = get_colors(); cyber = get_current_theme() == "cyber"
        login, password = load_credentials(self.root_dir)
        if login and password:
            self.lbl_creds.configure(text=f"◈ CRED: {login}" if cyber else f"🔐 {login}",
                                      text_color=C["text_ok"])
        else:
            self.lbl_creds.configure(text="◈ CRED: —" if cyber else "🔐 не сохранены",
                                      text_color=C["text_dim"])

    def _update_wb_cookie_label(self):
        if not self.dev_mode or not getattr(self, "lbl_wb_cookie", None): return
        C = get_colors(); cyber = get_current_theme() == "cyber"
        cookie = load_wb_cookie(self.root_dir)
        wb_login, _ = load_wb_credentials(self.root_dir)
        parts = []
        if cookie: parts.append(f"cookie ({cookie[:10]}…)")
        if wb_login: parts.append(f"логин ({wb_login})")
        if parts:
            self.lbl_wb_cookie.configure(
                text=("◈ WB: " if cyber else "🍪 WB: ") + ", ".join(parts),
                text_color=C["text_ok"])
        else:
            self.lbl_wb_cookie.configure(
                text="◈ WB: —" if cyber else "🍪 WB: не настроено",
                text_color=C["text_dim"])

    def on_set_credentials(self):
        login, _ = load_credentials(self.root_dir)
        CredentialsDialog(self, current_login=login or "", on_save=self._on_credentials_saved)

    def _on_credentials_saved(self, login, password):
        if login is None and password is None:
            f = self.root_dir / CREDENTIALS_FILE
            if f.exists():
                try: f.unlink()
                except Exception: pass
            self.toast("Учётные данные удалены", "info")
        else:
            if save_credentials(self.root_dir, login, password):
                self.toast(f"Сохранено: {login}", "success")
            else: self.toast("Не удалось сохранить", "error")
        self._update_creds_label()

    def on_toggle_skip_all(self):
        self.skip_all_check = bool(self.skip_var.get())
        self.settings["skip_all_check"] = self.skip_all_check
        save_settings(self.root_dir, self.settings)
        self.toast("Проверка отключена" if self.skip_all_check else "Проверка включена",
                   "warn" if self.skip_all_check else "info")
        self._update_live_stocks_label(); self._recompute_positions()

    def _copy_id(self, aid):
        try:
            s = str(aid)
            self.clipboard_clear(); self.clipboard_append(s); self.update()
            self.toast(f"ID {s} скопирован", "success")
        except Exception:
            pass

    def _copy_id_from_label(self, id_txt):
        import re
        m = re.search(r"ID\s*(\d+)", str(id_txt))
        if m: self._copy_id(m.group(1))