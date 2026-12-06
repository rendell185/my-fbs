"""
App — объединяет все миксины.
Устанавливает анимации, звуки и glass-эффекты.
"""
import threading
import customtkinter as ctk

from write_off_utils import (
    app_dir, load_settings, save_settings, load_session_from_file,
    _load_external_zya_mapping, _load_external_ozon_mapping,
)
from write_off_data import PIN_VERSION, WAREHOUSE_ORDER, set_current_theme

from write_off_app_core import CoreMixin
from write_off_app_live import LiveMixin
from write_off_app_ui import UIMixin
from write_off_app_files import FilesMixin
from write_off_app_row_actions import RowActionsMixin
from write_off_app_render import RenderMixin
from write_off_app_send import SendMixin
from write_off_app_receipt import ReceiptMixin
from write_off_app_revision import RevisionMixin


class App(CoreMixin, LiveMixin, UIMixin, FilesMixin,
          RowActionsMixin, RenderMixin, SendMixin,
          ReceiptMixin, RevisionMixin, ctk.CTk):
    def __init__(self):
        ctk.CTk.__init__(self)

        self.root_dir = app_dir()
        self.settings = load_settings(self.root_dir)
        _load_external_zya_mapping(self.root_dir)
        _load_external_ozon_mapping(self.root_dir)

        # единый пользовательский маппинг
        try:
            from write_off_user_mapping import load as _um_load
            _um_load(self.root_dir)
        except Exception:
            pass

        if self.settings.get("pin_version", 1) < PIN_VERSION:
            self.settings.pop("dev_pin_hash", None)
            self.settings["pin_version"] = PIN_VERSION
            save_settings(self.root_dir, self.settings)

        self.current_wid = WAREHOUSE_ORDER[0]
        self.current_platform = self.settings.get("platform", "WB")
        if self.current_platform not in ("WB", "OZON", "ZY"):
            self.current_platform = "WB"

        self.current_mode = self.settings.get("app_mode", "WRITE_OFF")
        if self.current_mode not in ("WRITE_OFF", "RECEIPT", "REVISION", "MAPPING"):
            self.current_mode = "WRITE_OFF"

        self.theme = self.settings.get("theme", "dark")
        if self.theme not in ("light", "dark", "cyber"):
            self.theme = "dark"
        self.dev_mode = False
        self.current_user = None
        self.session = load_session_from_file(self.root_dir)
        self.skip_all_check = bool(self.settings.get("skip_all_check", False))

        self.file_rows = []
        self.selected_file = None
        self.selected_file_type = None
        self.contents = []
        self.skipped = {"no_mapping": [], "no_article": [],
                        "insufficient": [], "no_csv_row": []}
        self.total_units = 0
        self._login_thread = None
        self._login_thread_silent = None
        self.btn_login_auto = None
        self._wb_fetch_thread = None
        self._wb_login_thread = None
        self._batch_thread = None
        self.lbl_wb_cookie = None
        self.locked_wid = None
        self._sending = False
        self._orders_dialog_open = False
        self.edits = {}
        self._pulse_step = 0
        self.lbl_pulse = None
        self._catalog_cache = {}
        self._catalog_cache_ts = {}

        self.live_stocks = {wid: {} for wid in WAREHOUSE_ORDER}
        self.live_stock_names = {wid: {} for wid in WAREHOUSE_ORDER}
        self.live_stocks_ts = {wid: 0 for wid in WAREHOUSE_ORDER}
        self.session_written_off = {wid: {} for wid in WAREHOUSE_ORDER}
        self.auto_refresh_stocks = bool(self.settings.get("auto_refresh_stocks", True))
        self.stocks_refresh_sec = int(self.settings.get("stocks_refresh_sec", 30))
        if self.stocks_refresh_sec not in (15, 30, 60, 120, 300):
            self.stocks_refresh_sec = 30
        saved_wids = self.settings.get("stocks_check_by_wid", {})
        self.stocks_check_by_wid = {
            wid: bool(saved_wids.get(str(wid), True)) for wid in WAREHOUSE_ORDER
        }
        self._live_refresh_busy = {wid: False for wid in WAREHOUSE_ORDER}
        self.lbl_stocks_live = None

        self._overlay_frame = None
        self._history_cache = []
        self._history_cache_ts = 0

        self.lbl_drafts_badge = None
        self._draft_count = 0
        self._last_draft_ids = set()
        self._draft_check_busy = False

        ctk_mode = "dark" if self.theme in ("dark", "cyber") else "light"
        ctk.set_appearance_mode(ctk_mode)
        set_current_theme(self.theme)
        ctk.set_default_color_theme("blue")
        self.title("Списание FBS — nowtrack.me")
        self.minsize(1000, 900)
        self._center_window()
        self._build_ui()

        threading.Thread(target=self._resolve_session, daemon=True).start()
        self.after(300, self._show_profile_picker)
        self.after(5000, self._live_stocks_tick)
        self.after(8000, self._check_drafts_silent)


# ============================================================
#                          MAIN
# ============================================================

def _install_animations(app):
    """Подключает звуки и ripple-вспышки при клике на кнопках."""
    try:
        from write_off_anim import install_animations
        install_animations(app)
        return True
    except Exception as e:
        print(f"[anim] не удалось установить анимации: {e}")
        return False


def _install_glass(app):
    """Подключает плавный hover на всех кнопках."""
    try:
        from write_off_glass import install_glass
        install_glass(app)
        return True
    except Exception as e:
        print(f"[glass] не удалось установить glass-эффекты: {e}")
        return False


def _install_sounds(app):
    """Синхронизирует глобальный флаг звука с настройками."""
    try:
        from write_off_sound import set_enabled
        set_enabled(bool(app.settings.get("sounds_enabled", True)))
    except Exception as e:
        print(f"[sound] не удалось инициализировать звуки: {e}")


def main():
    app = App()

    # 1) Звуки — сначала, чтобы сразу знали, включены ли они
    _install_sounds(app)

    # 2) Анимации клика (звук + короткая вспышка)
    _install_animations(app)

    # 3) Плавный hover-эффект на всех кнопках
    _install_glass(app)

    app.mainloop()


if __name__ == "__main__":
    main()