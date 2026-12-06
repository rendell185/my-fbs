# -*- coding: utf-8 -*-
"""
Точка входа. Собирает App из миксинов и запускает Flet.
Запуск: python main.py
"""
import asyncio
from pathlib import Path

import flet as ft

from flet_stats import StatsMixin
from flet_audit import AuditMixin
from flet_theme import BG, INDIGO, EMERALD, VIOLET, wo
from flet_core import CoreMixin
from flet_write_off import WriteOffMixin
from flet_receipt import ReceiptMixin
from flet_revision import RevisionMixin
from flet_mapping import MappingMixin


# Абсолютный путь к папке assets рядом с main.py.
import sys

def _bootstrap_bundled_files():
    """Копирует вшитые в exe файлы (session, cookies, credentials)
    в рабочую папку рядом с exe — если их там ещё нет."""
    import sys, shutil
    from pathlib import Path

    if not getattr(sys, "frozen", False):
        return  # запуск из исходников — ничего не делаем

    target_dir = Path(sys.executable).parent

    candidates = [
        target_dir / "bundle",
        target_dir / "_internal" / "bundle",
    ]
    mp = getattr(sys, "_MEIPASS", None)
    if mp:
        candidates.append(Path(mp) / "bundle")

    src_dir = None
    for c in candidates:
        try:
            if c.exists() and c.is_dir():
                src_dir = c
                break
        except Exception:
            continue

    if src_dir is None:
        return

    for f in src_dir.iterdir():
        try:
            if not f.is_file():
                continue
            dst = target_dir / f.name
            if dst.exists():
                continue  # не перезаписываем — у пользователя свежее
            shutil.copy2(str(f), str(dst))
            print(f"[bootstrap] {f.name} → {dst}")
        except Exception as e:
            print(f"[bootstrap] {f.name}: {e}")

def _find_assets_dir():
    """Ищет папку assets и в исходниках, и в собранном .exe."""
    candidates = []
    # 1) из исходников
    try:
        candidates.append(Path(__file__).resolve().parent / "assets")
    except Exception:
        pass
    # 2) рядом с .exe и в _internal (PyInstaller 6.x onedir)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).parent
        candidates.append(exe_dir / "assets")
        candidates.append(exe_dir / "_internal" / "assets")
    # 3) _MEIPASS (PyInstaller onefile)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets")
    for c in candidates:
        try:
            if c.exists() and c.is_dir():
                return str(c)
        except Exception:
            continue
    # fallback — то, что было
    return str(Path(__file__).resolve().parent / "assets")


ASSETS_DIR = _find_assets_dir()


# ── Фон ────────────────────────────────────────────────────

def _glow(left=None, top=None, right=None, bottom=None, size=520,
          color=INDIGO, opacity=0.55):
    return ft.Container(
        left=left, top=top, right=right, bottom=bottom,
        width=size, height=size,
        gradient=ft.RadialGradient(
            colors=[wo(opacity, color), wo(0.0, color)],
            radius=1.0))


def build_background():
    return ft.Stack([
        ft.Container(left=0, top=0, right=0, bottom=0, bgcolor=BG),
        _glow(left=-60, top=-100, size=560, color=INDIGO, opacity=0.55),
        _glow(right=-80, bottom=-120, size=620, color=EMERALD, opacity=0.45),
        _glow(left=380, top=280, size=440, color=VIOLET, opacity=0.35),
    ], expand=True)


# ── main ───────────────────────────────────────────────────

def main(page: ft.Page):
    page.title = "Списание FBS — nowtrack.me"
    page.bgcolor = "#0B0F19"
    page.padding = 0
    page.spacing = 0
    page.theme = ft.Theme(font_family="Inter")
    try:
        page.theme_mode = ft.ThemeMode.DARK
    except Exception:
        pass

    from flet_core import CoreMixin
    from flet_write_off import WriteOffMixin
    from flet_receipt import ReceiptMixin
    from flet_revision import RevisionMixin
    from flet_mapping import MappingMixin
    from flet_stats import StatsMixin
    from flet_audit import AuditMixin

    class _App(CoreMixin, WriteOffMixin, ReceiptMixin, RevisionMixin, MappingMixin, StatsMixin, AuditMixin):
        pass

    app = _App(page)
    app.rebuild()

    # ⬇️ УБРАЛИ ЕБУЧИЙ STACK И ГРАДИЕНТЫ, ДОБАВИЛИ ПРОСТО ROOT ⬇️
    page.add(app.root)

    try:
        from flet_sync import install as mqtt_install
        app._mqtt = mqtt_install(app)
    except Exception as e:
        print(f"[mqtt] не удалось запустить: {e}")

    async def startup():
        import asyncio
        await asyncio.sleep(0.4)
        app._show_profile_dialog()

    page.run_task(startup)

    async def pulse_loop():
        while True:
            d = getattr(app, "_pulse_dot", None)
            if d is not None:
                try:
                    d.opacity = 0.25 if d.opacity > 0.5 else 1.0
                    d.update()
                except Exception:
                    pass
            await asyncio.sleep(0.9)

    page.run_task(pulse_loop)


if __name__ == "__main__":
    try:
        ft.run(main, assets_dir=ASSETS_DIR)
    except AttributeError:
        ft.app(target=main, assets_dir=ASSETS_DIR)