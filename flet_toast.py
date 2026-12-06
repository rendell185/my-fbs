# -*- coding: utf-8 -*-
"""Всплывающие системные уведомления Windows (как у Telegram).

Если winotify нет — fallback на plyer.
Если и его нет — ничего не падает, просто тишина.
"""
import sys
from pathlib import Path

# ── winotify (современный стиль Windows 10/11) ─────────────
try:
    from winotify import Notification, audio
    HAS_WINOTIFY = True
except Exception:
    HAS_WINOTIFY = False

# ── plyer — fallback ───────────────────────────────────────
try:
    from plyer import notification as _plyer_notif
    HAS_PLYER = True
except Exception:
    HAS_PLYER = False


def _find_icon():
    """Ищет .ico рядом с программой."""
    candidates = []
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).parent
    else:
        base = Path(__file__).parent
    for rel in ("assets/icon.ico", "_internal/assets/icon.ico",
                "icon.ico"):
        candidates.append(base / rel)
    mp = getattr(sys, "_MEIPASS", None)
    if mp:
        candidates.append(Path(mp) / "assets" / "icon.ico")
    for c in candidates:
        try:
            if c.exists():
                return str(c)
        except Exception:
            continue
    return None


def notify(title: str, message: str, duration: str = "short"):
    """Показать системное уведомление.

    title:    заголовок (жирный)
    message:  текст
    duration: 'short' (5 сек) или 'long' (25 сек)
    """
    title = (title or "Списание FBS")[:64]
    message = (message or "")[:256]

    # 1) winotify — самый современный
    if HAS_WINOTIFY:
        try:
            icon = _find_icon()
            kwargs = {
                "app_id": "Списание FBS",
                "title": title,
                "msg": message,
                "duration": duration,
            }
            if icon:
                kwargs["icon"] = icon
            toast = Notification(**kwargs)
            try:
                toast.set_audio(audio.Default, loop=False)
            except Exception:
                pass
            toast.show()
            return True
        except Exception as e:
            print(f"[toast] winotify: {e}")

    # 2) plyer — fallback
    if HAS_PLYER:
        try:
            _plyer_notif.notify(
                title=title,
                message=message,
                app_name="Списание FBS",
                timeout=10)
            return True
        except Exception as e:
            print(f"[toast] plyer: {e}")

    return False


def available() -> bool:
    return HAS_WINOTIFY or HAS_PLYER