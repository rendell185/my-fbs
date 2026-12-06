"""UIMixin: построение главного интерфейса (_build_ui)."""
import customtkinter as ctk

from write_off_data import (
    WAREHOUSE_ORDER, WAREHOUSES, PLATFORMS, PLATFORM_ORDER,
    APP_MODES, APP_MODE_ORDER,
    get_colors, get_current_theme,
    wh_accent, wh_accent_hover, wh_accent_text,
)
from write_off_ui_dialogs_b import StocksSettingsDialog


class UIMixin:

    def _build_ui(self):
        C = get_colors()
        cyber = get_current_theme() == "cyber"
        idx = 0 if get_current_theme() == "light" else 1
        mono = C["mono"] if cyber else "Segoe UI"
        mono_bold = C["mono_bold"] if cyber else "Segoe UI"
        self.configure(fg_color=C["page_bg"])

        mode_meta = APP_MODES[self.current_mode]

        header = ctk.CTkFrame(self, height=190, corner_radius=0, fg_color=C["header_bg"])
        header.pack(side="top", fill="x"); header.pack_propagate(False)
        ctk.CTkFrame(self, height=1 if not cyber else 2,
                     fg_color=C["header_line"]).pack(side="top", fill="x")

        top_row = ctk.CTkFrame(header, fg_color="transparent")
        top_row.pack(fill="x", padx=24, pady=(10, 0))

        if cyber:
            badge_color = "#00f0ff" if self.current_mode == "WRITE_OFF" else (
                "#00ff85" if self.current_mode == "RECEIPT" else "#ffcc00")
        elif self.current_mode == "WRITE_OFF":
            badge_color = "#7c3aed"
        elif self.current_mode == "RECEIPT":
            badge_color = "#0d9488"
        else:
            badge_color = "#ca8a04"
        badge_txt_color = "#05070d" if cyber else "#ffffff"
        badge = ctk.CTkFrame(top_row, fg_color=badge_color, corner_radius=8,
                             border_width=1 if cyber else 0,
                             border_color="#00f0ff" if cyber else badge_color)
        badge.pack(side="left")
        ctk.CTkLabel(badge, text=f" {mode_meta['badge']} ",
                     font=(mono_bold, 12, "bold"),
                     text_color=badge_txt_color).pack(padx=6, pady=4)
        ctk.CTkLabel(top_row,
                     text=mode_meta["title"] if cyber
                          else mode_meta["title"].capitalize(),
                     font=(mono_bold, 20, "bold"),
                     text_color=C["header_text"]).pack(side="left", padx=(10, 0))
        self.lbl_title = ctk.CTkLabel(top_row, text="", font=(mono, 14, "bold"),
                                      text_color=C["header_text"])
        self.lbl_title.pack(side="left", padx=(24, 0))
        self.lbl_mission = ctk.CTkLabel(top_row, text="", font=(mono, 11),
                                        text_color=C["header_sub"])
        self.lbl_mission.pack(side="left", padx=(10, 0))
        if cyber:
            self.lbl_pulse = ctk.CTkLabel(top_row, text="▮",
                font=(mono_bold, 12, "bold"), text_color="#00f0ff")
            self.lbl_pulse.pack(side="left", padx=(14, 0))
            self._pulse_step = 0; self.after(400, self._pulse_tick)
        else: self.lbl_pulse = None

        right_col = ctk.CTkFrame(top_row, fg_color="transparent")
        right_col.pack(side="right", padx=(8, 8))

        if self.current_user:
            mark = "◈" if cyber else ("🛠" if self.dev_mode else "👤")
            chip_color = "#7c3aed" if self.dev_mode else ("#00f0ff" if cyber else "#2563eb")
            chip_hover = "#6d28d9" if self.dev_mode else ("#0891b2" if cyber else "#1d4ed8")
            chip_text = "#05070d" if (cyber and not self.dev_mode) else "#ffffff"
            self.btn_user = ctk.CTkButton(right_col,
                text=f"  {mark} {self.current_user}  ⇄  ",
                font=(mono, 11, "bold"), height=32, width=320, corner_radius=8,
                fg_color=chip_color, hover_color=chip_hover, text_color=chip_text,
                command=self.change_user)
            self.btn_user.pack(side="top", fill="x")

        modes_row = ctk.CTkFrame(right_col, fg_color="transparent")
        modes_row.pack(side="top", fill="x", pady=(6, 0))

        self.tab_mode_buttons = {}
        for mkey in APP_MODE_ORDER:
            meta = APP_MODES[mkey]
            is_active = (mkey == self.current_mode)
            btn = ctk.CTkButton(modes_row,
                text=meta["label"],
                font=(mono, 11, "bold"), height=32, width=100,
                corner_radius=8,
                fg_color="#16a34a" if is_active else "#475569",
                hover_color="#15803d" if is_active else "#334155",
                text_color="#ffffff",
                command=lambda k=mkey: self.switch_mode_to(k))
            btn.pack(side="left", padx=(0, 4))
            self.tab_mode_buttons[mkey] = btn

        if self.dev_mode:
            ctk.CTkButton(right_col,
                text="🌗" if not cyber else "☀",
                font=("Segoe UI", 15, "bold"), height=32, width=320, corner_radius=8,
                fg_color="#64748b" if not cyber else "#7c3aed",
                hover_color="#475569" if not cyber else "#6d28d9",
                command=self.on_toggle_theme).pack(side="top", fill="x", pady=(6, 0))

        # ============ Приёмка ============
        if self.current_mode == "RECEIPT":
            self._build_receipt_ui(C, cyber, mono, mono_bold)
            return

        # ============ Ревизия ============
        if self.current_mode == "REVISION":
            self._build_revision_ui(C, cyber, mono, mono_bold)
            return
                     
        if self.current_mode == "MAPPING":
            self._build_mapping_ui(C, cyber, mono, mono_bold)
            return
        # ============ Списание ============
        if cyber:
            ctk.CTkFrame(header, height=1, fg_color=C["hud_border"]).pack(fill="x", padx=24, pady=(6, 0))
            ctk.CTkFrame(header, height=1, fg_color=C["hud_border_dim"]).pack(fill="x", padx=24, pady=(1, 0))

        plat_row = ctk.CTkFrame(header, fg_color="transparent")
        plat_row.pack(fill="x", padx=24, pady=(8, 0))
        ctk.CTkLabel(plat_row, text="Платформа:", font=(mono, 12, "bold"),
                     text_color=C["header_sub"]).pack(side="left", padx=(0, 10))
        plat_values = [PLATFORMS[k]["label"] for k in PLATFORM_ORDER]
        self.platform_seg = ctk.CTkSegmentedButton(plat_row,
            values=plat_values,
            font=(mono, 11, "bold"), height=32, corner_radius=8,
            selected_color="#00f0ff" if cyber else "#7c3aed",
            selected_hover_color="#0891b2" if cyber else "#6d28d9",
            command=self.on_platform_change)
        try:
            self.platform_seg.set(PLATFORMS[self.current_platform]["label"])
        except Exception:
            self.platform_seg.set(plat_values[0])
        self.platform_seg.pack(side="left")

        if cyber:
            ctk.CTkFrame(header, height=1, fg_color=C["hud_border_dim"]).pack(fill="x", padx=24, pady=(6, 0))

        tabs_row = ctk.CTkFrame(header, fg_color="transparent")
        tabs_row.pack(fill="x", padx=24, pady=(10, 14))
        self.tab_buttons = {}
        for wid in WAREHOUSE_ORDER:
            wh = WAREHOUSES[wid]
            accent = wh_accent(wid, idx)
            text = f"{wh['emoji']}  {wh['name']}"
            btn = ctk.CTkButton(tabs_row, text=text,
                font=(mono, 13, "bold"), height=42, width=190, corner_radius=10,
                border_width=2, fg_color=C["header_bg"], hover_color=C["header_bg"],
                text_color=accent, border_color=accent,
                command=lambda w=wid: self.switch_warehouse(w))
            btn.pack(side="left", padx=(0, 8))
            self.tab_buttons[wid] = btn

        if self.dev_mode:
            settings_bar = ctk.CTkFrame(self, corner_radius=10,
                fg_color=C["settings_bg"], border_width=1, border_color=C["settings_brd"])
            settings_bar.pack(side="top", fill="x", padx=18, pady=(10, 4))
            ctk.CTkButton(settings_bar, text="Настройки остатков", font=(mono, 12, "bold"),
                          height=34, width=200, corner_radius=8,
                          fg_color="#ca8a04" if not cyber else "#7c3aed",
                          hover_color="#a16207" if not cyber else "#6d28d9",
                          command=lambda: StocksSettingsDialog(self, self)).pack(side="left", padx=10, pady=6)
            self.skip_var = ctk.BooleanVar(value=self.skip_all_check)
            ctk.CTkCheckBox(settings_bar, text="Отключить проверку остатков",
                variable=self.skip_var, command=self.on_toggle_skip_all,
                font=(mono, 12, "bold"), text_color=C["settings_text"],
                fg_color="#ca8a04" if not cyber else "#7c3aed",
                hover_color="#a16207" if not cyber else "#6d28d9",
                border_color="#ca8a04" if not cyber else "#7c3aed",
                checkmark_color="#ffffff", corner_radius=6).pack(side="right", padx=12, pady=6)

        if cyber:
            sep_row = ctk.CTkFrame(self, fg_color="transparent"); sep_row.pack(fill="x", padx=18, pady=(0, 0))
            ctk.CTkLabel(sep_row, text="─" * 60, font=(mono, 8),
                         text_color=C["hud_border_dim"]).pack(side="left", padx=(0, 6))
            ctk.CTkLabel(sep_row, text="◈", font=(mono_bold, 12, "bold"),
                         text_color=C["hud_border"]).pack(side="left")
            ctk.CTkLabel(sep_row, text="─" * 60, font=(mono, 8),
                         text_color=C["hud_border_dim"]).pack(side="left", padx=(6, 0))

        info = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                            border_width=1 if not cyber else 2, border_color=C["card_border"])
        info.pack(side="top", fill="x", padx=18, pady=(4, 6))
        self.lbl_wb = ctk.CTkLabel(info, text="Выбранный файл: —",
            font=(mono, 12, "bold"), anchor="w", text_color=C["text_main"])
        self.lbl_wb.pack(fill="x", padx=18, pady=(10, 2))
        if cyber:
            hud = ctk.CTkFrame(info, fg_color="transparent"); hud.pack(fill="x", padx=18, pady=(2, 2))
            self.lbl_session = ctk.CTkLabel(hud, text="◈ Сессия: —", font=(mono, 10),
                                            anchor="w", text_color=C["text_dim"])
            self.lbl_session.pack(side="left", padx=(0, 18))
            self.lbl_stocks = ctk.CTkLabel(hud, text="◈ Остатки: —", font=(mono, 10),
                                            anchor="w", text_color=C["text_dim"])
            self.lbl_stocks.pack(side="left", padx=(0, 18))
            self.lbl_mark = ctk.CTkLabel(hud, text="", font=(mono, 10),
                                          anchor="w", text_color=C["text_dim"])
            self.lbl_mark.pack(side="left", padx=(0, 18))
            if self.dev_mode:
                self.lbl_creds = ctk.CTkLabel(hud, text="", font=(mono, 10),
                                              anchor="w", text_color=C["text_dim"])
                self.lbl_creds.pack(side="left", padx=(0, 18))
                self.lbl_wb_cookie = ctk.CTkLabel(hud, text="", font=(mono, 10),
                                                  anchor="w", text_color=C["text_dim"])
                self.lbl_wb_cookie.pack(side="left")
        else:
            self.lbl_stocks = ctk.CTkLabel(info, text="Остатки: загрузка...",
                font=(mono, 10), anchor="w", text_color=C["text_dim"])
            self.lbl_stocks.pack(fill="x", padx=18, pady=1)
            self.lbl_mark = ctk.CTkLabel(info, text="", font=(mono, 10),
                                          anchor="w", text_color=C["text_dim"])
            self.lbl_mark.pack(fill="x", padx=18, pady=1)
            self.lbl_session = ctk.CTkLabel(info, text="Сессия: проверка...",
                font=(mono, 10), anchor="w", text_color=C["text_dim"])
            self.lbl_session.pack(fill="x", padx=18, pady=(1, 2))
            if self.dev_mode:
                self.lbl_creds = ctk.CTkLabel(info, text="", font=(mono, 10),
                                              anchor="w", text_color=C["text_dim"])
                self.lbl_creds.pack(fill="x", padx=18, pady=(1, 2))
                self.lbl_wb_cookie = ctk.CTkLabel(info, text="", font=(mono, 10),
                                                  anchor="w", text_color=C["text_dim"])
                self.lbl_wb_cookie.pack(fill="x", padx=18, pady=(1, 2))

        sbtn_row = ctk.CTkFrame(info, fg_color="transparent")
        sbtn_row.pack(fill="x", padx=18, pady=(4, 10))
        if self.dev_mode:
            self.btn_login_auto = ctk.CTkButton(sbtn_row,
                text="Войти через браузер", font=(mono, 12, "bold"),
                height=34, width=190, corner_radius=10,
                fg_color="#0ea5e9", hover_color="#0284c7",
                command=self.on_login_auto)
            self.btn_login_auto.pack(side="left", padx=(0, 8))
            ctk.CTkButton(sbtn_row, text="Логин/пароль", font=(mono, 12, "bold"),
                height=34, width=140, corner_radius=10, fg_color="#8b5cf6",
                hover_color="#7c3aed", command=self.on_set_credentials).pack(side="left", padx=(0, 8))
            ctk.CTkButton(sbtn_row, text="Cookie вручную", font=(mono, 12),
                height=34, width=140, corner_radius=10, fg_color="#64748b",
                hover_color="#475569", command=self.on_login_manual).pack(side="left", padx=(0, 8))
        ctk.CTkButton(sbtn_row, text="Обновить", font=(mono, 12, "bold"),
            height=34, width=110, corner_radius=10, fg_color="#0d9488",
            hover_color="#0f766e", command=self.on_refresh).pack(side="left")
        ctk.CTkButton(sbtn_row, text="📊 Остатки LIVE",
            font=(mono, 12, "bold"),
            height=34, width=160, corner_radius=10,
            fg_color="#0ea5e9", hover_color="#0284c7",
            command=self.on_open_stocks_overlay).pack(side="left", padx=(8, 0))
        ctk.CTkButton(sbtn_row, text="📜 История",
            font=(mono, 12, "bold"),
            height=34, width=130, corner_radius=10,
            fg_color="#8b5cf6", hover_color="#7c3aed",
            command=self.on_open_history_overlay).pack(side="left", padx=(8, 0))

        self.lbl_drafts_badge = ctk.CTkLabel(sbtn_row, text="",
            font=(mono, 11, "bold"),
            fg_color="#dc2626" if not cyber else "#ff00e5",
            text_color="#ffffff" if not cyber else "#05070d",
            corner_radius=10, width=28, height=24)

        ctk.CTkButton(sbtn_row, text="🔄  Обновить всё",
            font=(mono, 12, "bold"),
            height=34, width=160, corner_radius=10,
            fg_color="#0ea5e9" if not cyber else "#00f0ff",
            hover_color="#0284c7" if not cyber else "#0891b2",
            text_color="#ffffff" if not cyber else "#05070d",
            command=self.on_refresh_all).pack(side="left", padx=(8, 0))

        if cyber:
            sep_row2 = ctk.CTkFrame(self, fg_color="transparent"); sep_row2.pack(fill="x", padx=18, pady=(2, 0))
            ctk.CTkLabel(sep_row2, text="═" * 60, font=(mono, 8),
                         text_color=C["hud_border_dim"]).pack(side="left", padx=(0, 6))
            ctk.CTkLabel(sep_row2, text="⬢", font=(mono_bold, 12, "bold"),
                         text_color=C["hud_border"]).pack(side="left")
            ctk.CTkLabel(sep_row2, text="═" * 60, font=(mono, 8),
                         text_color=C["hud_border_dim"]).pack(side="left", padx=(6, 0))

        files_frame = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                                    border_width=1 if not cyber else 2, border_color=C["card_border"])
        files_frame.pack(side="top", fill="x", padx=18, pady=6)
        fheader = ctk.CTkFrame(files_frame, fg_color="transparent")
        fheader.pack(fill="x", padx=14, pady=(8, 2))
        ctk.CTkLabel(fheader, text="ФАЙЛЫ" if cyber else "Файлы",
                     font=(mono_bold, 14, "bold"),
                     text_color=C["text_main"]).pack(side="left")
        self.lbl_files_count = ctk.CTkLabel(fheader, text="", font=(mono, 11),
                                             text_color=C["text_dim"])
        self.lbl_files_count.pack(side="left", padx=(10, 0))

        self.var_select_all = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(fheader, text="Все", variable=self.var_select_all,
                        command=self.on_toggle_select_all, font=(mono, 11),
                        text_color=C["text_dim"],
                        fg_color="#00f0ff" if cyber else "#2563eb",
                        hover_color="#0891b2" if cyber else "#1d4ed8",
                        border_color="#00f0ff" if cyber else "#2563eb",
                        checkmark_color="#05070d" if cyber else "#ffffff",
                        corner_radius=6).pack(side="left", padx=(14, 0))

        self.btn_batch = ctk.CTkButton(fheader, text="⚡  СПИСАТЬ ВЫБРАННЫЕ",
            font=(mono, 12, "bold"), height=30, width=210, corner_radius=10,
            fg_color="#00ff85" if cyber else "#16a34a",
            hover_color="#00cc66" if cyber else "#15803d",
            text_color="#05070d" if cyber else "#ffffff",
            command=self.on_batch_send)
        self.btn_batch.pack(side="right", padx=(8, 0))

        self.wb_btn_row = ctk.CTkFrame(fheader, fg_color="transparent")
        self.wb_btn_row.pack(side="right", padx=(8, 0))

        ctk.CTkButton(self.wb_btn_row, text="📥 Все",
            font=(mono, 11, "bold"), height=30, width=90, corner_radius=10,
            fg_color="#dc2626" if not cyber else "#ff00e5",
            hover_color="#b91c1c" if not cyber else "#be185d",
            text_color="#ffffff" if not cyber else "#05070d",
            command=lambda: self.on_fetch_wb(None)
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(self.wb_btn_row, text="⚫ Атлантик",
            font=(mono, 11, "bold"), height=30, width=110, corner_radius=10,
            fg_color=wh_accent(9, idx),
            hover_color=wh_accent_hover(9, idx),
            text_color=wh_accent_text(9, idx),
            border_width=1, border_color="#475569",
            command=lambda: self.on_fetch_wb("41685")
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(self.wb_btn_row, text="🔵 Краер",
            font=(mono, 11, "bold"), height=30, width=100, corner_radius=10,
            fg_color=wh_accent(7, idx),
            hover_color=wh_accent_hover(7, idx),
            text_color=wh_accent_text(7, idx),
            command=lambda: self.on_fetch_wb("36041")
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(self.wb_btn_row, text="🟡 Арго",
            font=(mono, 11, "bold"), height=30, width=90, corner_radius=10,
            fg_color=wh_accent(8, idx),
            hover_color=wh_accent_hover(8, idx),
            text_color=wh_accent_text(8, idx),
            command=lambda: self.on_fetch_wb("686359")
        ).pack(side="left")

        self.ozon_btn_row = ctk.CTkFrame(fheader, fg_color="transparent")
        ctk.CTkLabel(self.ozon_btn_row,
            text="📦 Ozon: файлы загружайте через «Обзор...»",
            font=(mono, 10), text_color=C["text_dim"]).pack(side="left", padx=(0, 4))

        ctk.CTkButton(fheader, text="🗑  Очистить",
            font=(mono, 12, "bold"), height=30, width=130, corner_radius=10,
            fg_color="#f97316" if not cyber else "#ff9900",
            hover_color="#ea580c" if not cyber else "#ca8a04",
            text_color="#ffffff" if not cyber else "#05070d",
            command=self.on_clear_files).pack(side="right", padx=(8, 0))
        ctk.CTkButton(fheader, text="Обзор...",
            font=(mono, 12, "bold"), height=30, width=110, corner_radius=10,
            fg_color="#7c3aed", hover_color="#6d28d9",
            command=self.on_browse_files).pack(side="right")

        self._apply_platform_visibility()

        self.files_container = ctk.CTkScrollableFrame(files_frame,
            fg_color=C["scroll_bg"], corner_radius=10, height=180)
        self.files_container.pack(fill="x", padx=14, pady=(4, 10))

        bottom = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                              border_width=1 if not cyber else 2, border_color=C["card_border"])
        bottom.pack(side="bottom", fill="x", padx=18, pady=(6, 12))
        row = ctk.CTkFrame(bottom, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(10, 2))
        if cyber:
            glow_outer = ctk.CTkFrame(row, fg_color="#003a4d", corner_radius=14)
            glow_outer.pack(side="left")
            self.btn_send = ctk.CTkButton(glow_outer, text="  ▶  СОЗДАТЬ СПИСАНИЕ  ",
                font=(mono_bold, 15, "bold"), height=42, width=304, corner_radius=12,
                fg_color="#00ff85", hover_color="#00cc66",
                text_color="#05070d", border_width=2, border_color="#00f0ff",
                command=self.on_send)
            self.btn_send.pack(padx=2, pady=2)
        else:
            self.btn_send = ctk.CTkButton(row, text="  СОЗДАТЬ СПИСАНИЕ  ",
                font=("Segoe UI", 15, "bold"), height=42, width=300, corner_radius=12,
                fg_color="#16a34a", hover_color="#15803d", text_color="#ffffff",
                command=self.on_send)
            self.btn_send.pack(side="left")
        self.lbl_status = ctk.CTkLabel(row, text="", font=(mono, 11),
                                        anchor="w", justify="left", text_color=C["text_dim"])
        self.lbl_status.pack(side="left", padx=(14, 0), fill="x", expand=True)
        self.btn_dev = ctk.CTkButton(row, text="⚙", font=("Segoe UI", 18),
            height=42, width=48, corner_radius=10,
            fg_color="#f59e0b" if self.dev_mode else "#94a3b8",
            hover_color="#d97706" if self.dev_mode else "#64748b",
            text_color="#ffffff", command=self.on_toggle_dev)
        self.btn_dev.pack(side="right")
        self.progress_bar = ctk.CTkProgressBar(bottom, height=6, corner_radius=3,
                                                progress_color="#16a34a" if not cyber else "#00ff85")
        self.progress_bar.set(0)

        list_frame = ctk.CTkFrame(self, corner_radius=12, fg_color=C["card"],
                                  border_width=1 if not cyber else 2, border_color=C["card_border"])
        list_frame.pack(side="top", fill="both", expand=True, padx=18, pady=6)
        top = ctk.CTkFrame(list_frame, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(8, 2))
        self.lbl_positions_title = ctk.CTkLabel(top,
            text="ПОЗИЦИИ К СПИСАНИЮ" if cyber else "Позиции к списанию",
            font=(mono_bold, 14, "bold"), text_color=C["text_main"])
        self.lbl_positions_title.pack(side="left")
        self.btn_add_pos = ctk.CTkButton(top, text="➕ Добавить",
            font=(mono, 11, "bold"), height=28, width=110, corner_radius=8,
            fg_color="#16a34a" if not cyber else "#00ff85",
            hover_color="#15803d" if not cyber else "#00cc66",
            text_color="#ffffff" if not cyber else "#05070d",
            command=self.on_add_item)
        self.btn_add_pos.pack(side="left", padx=(12, 0))
        self.btn_reset_edits = ctk.CTkButton(top, text="↩ Сбросить",
            font=(mono, 11, "bold"), height=28, width=100, corner_radius=8,
            fg_color="#64748b", hover_color="#475569",
            command=self.on_reset_edits)
        self.btn_reset_edits.pack(side="left", padx=(6, 0))
        self.lbl_edited_mark = ctk.CTkLabel(top, text="",
            font=(mono, 11, "bold"), text_color="#d97706")
        self.lbl_edited_mark.pack(side="left", padx=(10, 0))
        self.lbl_counts = ctk.CTkLabel(top, text="", font=(mono, 11),
                                        text_color=C["text_dim"])
        self.lbl_counts.pack(side="right")
        self.scroll = ctk.CTkScrollableFrame(list_frame, fg_color=C["scroll_bg"],
                                              corner_radius=10)
        self.scroll.pack(fill="both", expand=True, padx=14, pady=(2, 10))

        self._update_header()
        if self.dev_mode:
            self._update_creds_label()
            self._update_wb_cookie_label()

        self.bind("<F5>", lambda e: self.on_refresh_all())
        self.bind("<Control-h>", lambda e: self.on_open_history_overlay())
        self.bind("<Control-H>", lambda e: self.on_open_history_overlay())
        self.bind("<Control-l>", lambda e: self.on_open_stocks_overlay())
        self.bind("<Control-L>", lambda e: self.on_open_stocks_overlay())
        self.bind("<Escape>", lambda e: self._close_overlay())

    def _apply_platform_visibility(self):
        try:
            if self.current_platform == "WB":
                if not self.wb_btn_row.winfo_ismapped():
                    self.wb_btn_row.pack(side="right", padx=(8, 0),
                                         before=self.btn_batch)
                if self.ozon_btn_row.winfo_ismapped():
                    self.ozon_btn_row.pack_forget()
            else:
                if self.wb_btn_row.winfo_ismapped():
                    self.wb_btn_row.pack_forget()
                if not self.ozon_btn_row.winfo_ismapped():
                    self.ozon_btn_row.pack(side="right", padx=(8, 0),
                                            before=self.btn_batch)
        except Exception:
            pass