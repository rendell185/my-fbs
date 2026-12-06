"""
Приятные UI-звуки: играем WAV из папки sounds/ через winsound.PlaySound.
Никакого winsound.Beep (он резкий). Никаких pip-зависимостей.
"""
import threading
from pathlib import Path

try:
    import winsound
    _HAS_WINSOUND = True
except Exception:
    winsound = None
    _HAS_WINSOUND = False

_SOUNDS_DIR = Path(__file__).parent / "sounds"

_FILES = {
    "click":   _SOUNDS_DIR / "click.wav",
    "tap":     _SOUNDS_DIR / "tap.wav",
    "success": _SOUNDS_DIR / "success.wav",
    "error":   _SOUNDS_DIR / "error.wav",
    "warning": _SOUNDS_DIR / "warning.wav",
    "info":    _SOUNDS_DIR / "info.wav",
    "process": _SOUNDS_DIR / "process.wav",
}

_ENABLED = True


def set_enabled(flag):
    global _ENABLED
    _ENABLED = bool(flag)


def is_enabled():
    return _ENABLED


def _play(key):
    if not _ENABLED or not _HAS_WINSOUND:
        return
    path = _FILES.get(key)
    if not path or not path.exists():
        return
    try:
        # SND_ASYNC — играем в фоне, не блокируем UI
        # SND_FILENAME — указываем, что это путь к файлу
        # SND_NODEFAULT — если файл не найден — не играть системный звук
        winsound.PlaySound(
            str(path),
            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
        )
    except Exception:
        pass


# ---- Удобные обёртки ----

def click():    _play("click")
def tap():      _play("tap")
def success():  _play("success")
def error():    _play("error")
def warning():  _play("warning")
def info():     _play("info")
def process():  _play("process")

# Совместимость: если код где-то вызывал play(PATTERN), оставим no-op
def play(_pattern=None):
    return