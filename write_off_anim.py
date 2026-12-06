"""
Плавные анимации для UI:
  • короткая вспышка при клике на любой CTkButton;
  • приятный звук клика;
  • звук «обработка» при старте операций;
  • «info» звук при toast сообщениях вида info.
"""
import customtkinter as ctk

from write_off_sound import (
    click as _snd_click,
    process as _snd_process,
    info as _snd_info,
    set_enabled as _snd_set_enabled,
)


def _hex_to_rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _rgb_to_hex(r, g, b):
    return f"#{r:02x}{g:02x}{b:02x}"


def _lighten(color, amount=0.45):
    def _one(c):
        if not isinstance(c, str) or not c.startswith("#") or len(c) != 7:
            return c
        try:
            r, g, b = _hex_to_rgb(c)
        except Exception:
            return c
        r = min(255, int(r + (255 - r) * amount))
        g = min(255, int(g + (255 - g) * amount))
        b = min(255, int(b + (255 - b) * amount))
        return _rgb_to_hex(r, g, b)
    if isinstance(color, tuple):
        return tuple(_one(x) for x in color)
    return _one(color)


def _attach_button(btn):
    if getattr(btn, "_anim_attached", False):
        return
    btn._anim_attached = True

    def on_press(_e=None):
        try:
            _snd_click()
        except Exception:
            pass
        try:
            base = btn.cget("fg_color")
            light = _lighten(base, 0.45)
            btn.configure(fg_color=light)

            def restore():
                try:
                    btn.configure(fg_color=base)
                except Exception:
                    pass
            btn.after(95, restore)
        except Exception:
            pass

    try:
        btn.bind("<Button-1>", on_press, add="+")
    except Exception:
        pass


def _walk_and_attach(widget):
    try:
        children = widget.winfo_children()
    except Exception:
        return
    for child in children:
        try:
            if isinstance(child, ctk.CTkButton):
                _attach_button(child)
        except Exception:
            pass
        _walk_and_attach(child)


def _wrap_progress_sound(app):
    orig = getattr(app, "_show_progress", None)
    if orig is None or getattr(orig, "_anim_wrapped", False):
        return

    def wrapped(*a, **kw):
        try:
            _snd_process()
        except Exception:
            pass
        return orig(*a, **kw)

    wrapped._anim_wrapped = True
    try:
        app._show_progress = wrapped
    except Exception:
        pass


def _wrap_toast_info_sound(app):
    orig = getattr(app, "toast", None)
    if orig is None or getattr(orig, "_anim_wrapped", False):
        return

    def wrapped(message, kind="info"):
        if kind == "info":
            try:
                _snd_info()
            except Exception:
                pass
        return orig(message, kind=kind)

    wrapped._anim_wrapped = True
    try:
        app.toast = wrapped
    except Exception:
        pass


def install_animations(root):
    try:
        snd_on = bool(root.settings.get("sounds_enabled", True))
        _snd_set_enabled(snd_on)
    except Exception:
        pass

    _wrap_progress_sound(root)
    _wrap_toast_info_sound(root)

    def tick():
        try:
            _walk_and_attach(root)
        except Exception:
            pass
        try:
            root.after(700, tick)
        except Exception:
            pass

    try:
        root.after(400, tick)
    except Exception:
        pass