"""
Списание FBS — точка входа.
Модульная версия (после рефакторинга под PyArmor).
Устанавливает PLAYWRIGHT_BROWSERS_PATH для .exe-сборок.
"""
import os
import sys
from pathlib import Path


def _setup_playwright_path():
    """Устанавливает PLAYWRIGHT_BROWSERS_PATH, если запущено как .exe.
    Ищет папку ms-playwright в нескольких местах:
      1) рядом с .exe
      2) в _internal/ (PyInstaller 6.x, onedir)
      3) во временной папке распаковки (onefile)"""
    if not getattr(sys, "frozen", False):
        return

    candidates = []

    exe = getattr(sys, "executable", None)
    if exe:
        exe_dir = Path(exe).parent
        candidates.append(exe_dir / "ms-playwright")
        candidates.append(exe_dir / "_internal" / "ms-playwright")

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "ms-playwright")

    for c in candidates:
        try:
            if c.exists() and c.is_dir():
                os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(c)
                return
        except Exception:
            continue


def main():
    _setup_playwright_path()
    sys.path.insert(0, str(Path(__file__).parent))
    try:
        from write_off_app import main as app_main
        app_main()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        print(tb)
        try:
            import tkinter.messagebox as mb
            mb.showerror("Ошибка запуска", tb[-1500:])
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main()