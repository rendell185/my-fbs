# -*- coding: utf-8 -*-
"""Своё всплывающее окно в правом нижнем углу — как у Telegram.

Маленькое, с плавным появлением (fade + slide) и плавным уходом.

Использование:
    from flet_popup import show
    show("Заголовок", "Текст", kind="success", duration_ms=5000)

kind: "info" | "success" | "warning" | "error"
"""
import queue
import threading
import tkinter as tk
from pathlib import Path


# ── Цвета и иконки ──────────────────────────────────────────
_KINDS = {
    "info":    {"bg": "#131a26", "accent": "#60A5FA", "icon": "ℹ"},
    "success": {"bg": "#131a26", "accent": "#10B981", "icon": "✓"},
    "warning": {"bg": "#131a26", "accent": "#FBBF24", "icon": "⚠"},
    "error":   {"bg": "#131a26", "accent": "#F87171", "icon": "✕"},
}

_TEXT     = "#F1F5F9"
_TEXT_DIM = "#94A3B8"
_CLOSE    = "#64748B"
_CLOSE_H  = "#F87171"

# ── Размеры и отступы ──────────────────────────────────────
_W = 340              # ширина окна (было 420)
_H = 84               # высота окна  (было 118)
_MARGIN = 18          # от краёв экрана
_STACK_GAP = 8        # между тостами

# ── Анимация ────────────────────────────────────────────────
_FADE_STEPS = 18      # больше шагов → плавнее
_FADE_DELAY = 12      # мс между шагами
_SLIDE_PX  = 34       # откуда выезжает (пикселей слева от финальной X)


# ── Очередь + воркер ────────────────────────────────────────
_queue: "queue.Queue" = queue.Queue()
_worker_thread: threading.Thread | None = None
_active_windows: list = []


def _ensure_worker():
    global _worker_thread
    if _worker_thread and _worker_thread.is_alive():
        return
    _worker_thread = threading.Thread(target=_worker_loop, daemon=True)
    _worker_thread.start()


def _worker_loop():
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", False)
    except Exception:
        pass

    def poll():
        try:
            while True:
                item = _queue.get_nowait()
                if item is None:
                    try:
                        root.quit()
                    except Exception:
                        pass
                    return
                title, message, kind, duration_ms, sound = item
                try:
                    _open_popup(root, title, message, kind,
                                duration_ms, sound)
                except Exception as e:
                    print(f"[popup] _open_popup: {e}")
        except queue.Empty:
            pass
        try:
            root.after(80, poll)
        except Exception:
            pass

    root.after(80, poll)
    try:
        root.mainloop()
    except Exception as e:
        print(f"[popup] mainloop: {e}")


# ── Публичное API ───────────────────────────────────────────
def show(title: str, message: str, kind: str = "info",
         duration_ms: int = 5000, sound: bool = True):
    _ensure_worker()
    _queue.put((title or "", message or "", kind or "info",
                int(duration_ms), bool(sound)))


def available() -> bool:
    return True


# ── Easing ──────────────────────────────────────────────────
def _ease_out(t: float) -> float:
    """Cubic ease-out: быстро в начале, мягко в конце."""
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 3 * t * t - 2 * t * t * t


# ── Основная логика ─────────────────────────────────────────
def _open_popup(parent, title, message, kind, duration_ms, sound):
    palette = _KINDS.get(kind, _KINDS["info"])
    bg = palette["bg"]
    accent = palette["accent"]

    if sound:
        _play_sound(kind)

    win = tk.Toplevel(parent)
    win.overrideredirect(True)
    win.attributes("-topmost", True)

    # Позиция — правый нижний угол
    sw = win.winfo_screenwidth()
    sh = win.winfo_screenheight()

    # Стек: поднимаем выше, если снизу уже что-то есть
    _active_windows[:] = [w for w in _active_windows if _alive(w)]
    offset = len(_active_windows) * (_H + _STACK_GAP)

    final_x = sw - _W - _MARGIN
    final_y = sh - _H - _MARGIN - 40 - offset
    start_x = final_x + _SLIDE_PX      # откуда выезжает

    win.geometry(f"{_W}x{_H}+{start_x}+{final_y}")
    win.configure(bg=bg)

    # Акцентная рамка 1px
    outer = tk.Frame(win, bg=accent, bd=0, highlightthickness=0)
    outer.pack(fill="both", expand=True, padx=1, pady=1)

    inner = tk.Frame(outer, bg=bg, bd=0, highlightthickness=0)
    inner.pack(fill="both", expand=True)

    # Иконка-кружок
    icon_lbl = tk.Label(inner, text=palette["icon"],
                        bg=bg, fg=accent,
                        font=("Segoe UI", 18, "bold"))
    icon_lbl.place(x=14, y=22)

    # Заголовок
    title_lbl = tk.Label(inner, text=(title or "")[:60],
                         bg=bg, fg=_TEXT,
                         font=("Segoe UI", 10, "bold"),
                         anchor="w", justify="left")
    title_lbl.place(x=46, y=12)

    # Сообщение
    msg_lbl = tk.Label(inner, text=(message or "")[:200],
                       bg=bg, fg=_TEXT_DIM,
                       font=("Segoe UI", 9),
                       anchor="nw", justify="left",
                       wraplength=_W - 70)
    msg_lbl.place(x=46, y=34)

    # Кнопка ✕
    close_btn = tk.Label(inner, text="✕",
                         bg=bg, fg=_CLOSE,
                         font=("Segoe UI", 11, "bold"),
                         cursor="hand2")
    close_btn.place(x=_W - 26, y=8)

    def _hover_in(_e):
        close_btn.configure(fg=_CLOSE_H)

    def _hover_out(_e):
        close_btn.configure(fg=_CLOSE)

    close_btn.bind("<Enter>", _hover_in)
    close_btn.bind("<Leave>", _hover_out)

    # ── Анимация появления и ухода ─────────────────────────
    state = {"closing": False}

    def _animate_in(step: int = 0):
        if state["closing"]:
            return
        t = step / _FADE_STEPS
        e = _ease_out(t)

        alpha = e * 0.96
        x = int(start_x + (final_x - start_x) * e)
        try:
            win.attributes("-alpha", alpha)
            win.geometry(f"{_W}x{_H}+{x}+{final_y}")
        except Exception:
            return
        if step < _FADE_STEPS:
            win.after(_FADE_DELAY, lambda: _animate_in(step + 1))
        else:
            # финальные значения ровно
            try:
                win.attributes("-alpha", 0.96)
                win.geometry(f"{_W}x{_H}+{final_x}+{final_y}")
            except Exception:
                pass

    def _animate_out(step: int = 0, from_alpha: float = 0.96):
        t = step / _FADE_STEPS
        e = _ease_in_out(t)
        alpha = max(0.0, from_alpha * (1.0 - e))
        # лёгкий уход вправо
        x = int(final_x + _SLIDE_PX * e)
        try:
            win.attributes("-alpha", alpha)
            win.geometry(f"{_W}x{_H}+{x}+{final_y}")
        except Exception:
            pass
        if step < _FADE_STEPS:
            win.after(_FADE_DELAY, lambda: _animate_out(step + 1, from_alpha))
        else:
            _destroy()

    def _destroy():
        try:
            _active_windows.remove(win)
        except ValueError:
            pass
        try:
            win.destroy()
        except Exception:
            pass

    def close(_e=None):
        if state["closing"]:
            return
        state["closing"] = True
        try:
            _animate_out()
        except Exception:
            _destroy()

    close_btn.bind("<Button-1>", close)
    for w in (outer, inner, icon_lbl, title_lbl, msg_lbl):
        try:
            w.bind("<Button-1>", close)
        except Exception:
            pass

    # Старт с alpha=0
    try:
        win.attributes("-alpha", 0.0)
    except Exception:
        pass

    _active_windows.append(win)

    # Запуск появления
    win.after(10, _animate_in)

    # Автозакрытие
    if duration_ms > 0:
        win.after(duration_ms, close)


def _alive(win) -> bool:
    try:
        return bool(win.winfo_exists())
    except Exception:
        return False


# ── Звук ────────────────────────────────────────────────────
def _play_sound(kind: str):
    try:
        here = Path(__file__).parent
        custom = here / "sounds" / "notification.wav"
        if custom.exists():
            import winsound
            winsound.PlaySound(
                str(custom),
                winsound.SND_FILENAME | winsound.SND_ASYNC
                | winsound.SND_NODEFAULT)
            return
    except Exception:
        pass

    try:
        from write_off_sound import success, error, warning, info as snd_info
        if kind == "success":
            success()
        elif kind == "error":
            error()
        elif kind == "warning":
            warning()
        else:
            snd_info()
    except Exception:
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass