"""
Стеклянный визуал + плавные hover-эффекты на кнопках.

Что даёт:
  • glass_panel(parent, radius, accent) — 3-слойная «стеклянная» панель
  • install_glass(root) — автоматически навешивает плавный hover на
    все CTkButton, найденные в дереве виджетов (обновляется каждые 0.8с).
"""
import customtkinter as ctk

from write_off_data import get_colors
from write_off_easing import EASE_OUT


# ============================================================
#             СМЕШИВАНИЕ ЦВЕТОВ (имитация alpha)
# ============================================================

def blend(fg_hex, bg_hex, alpha):
    """alpha=0 → только bg; alpha=1 → только fg."""
    if not (isinstance(fg_hex, str) and fg_hex.startswith("#") and len(fg_hex) == 7):
        return bg_hex
    if not (isinstance(bg_hex, str) and bg_hex.startswith("#") and len(bg_hex) == 7):
        return fg_hex
    fr, fgn, fb = int(fg_hex[1:3], 16), int(fg_hex[3:5], 16), int(fg_hex[5:7], 16)
    br, bgn, bb = int(bg_hex[1:3], 16), int(bg_hex[3:5], 16), int(bg_hex[5:7], 16)
    r = int(fr * alpha + br * (1 - alpha))
    g = int(fgn * alpha + bgn * (1 - alpha))
    b = int(fb * alpha + bb * (1 - alpha))
    return f"#{r:02x}{g:02x}{b:02x}"


def lerp(c1, c2, t):
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


# ============================================================
#              GLASS-ПАНЕЛЬ (3-слойная)
# ============================================================

def glass_panel(parent, radius=20, accent=None):
    """
    Возвращает (outer, inner):
        outer — снаружи (тень + свечение), можно .pack()/.grid()
        inner — сюда кладите контент
    """
    C = get_colors()
    bg = C.get("page_bg", "#070A14")
    if not accent:
        accent = C.get("glow_inner", "#7CC7FF")

    halo = ctk.CTkFrame(
        parent,
        fg_color=blend("#000000", bg, 0.35),
        corner_radius=radius + 2,
    )
    border = ctk.CTkFrame(
        halo,
        fg_color=blend(accent, bg, 0.14),
        corner_radius=radius,
    )
    border.pack(fill="both", expand=True, padx=1, pady=1)

    inner = ctk.CTkFrame(
        border,
        fg_color=C.get("card", "#0F1526"),
        corner_radius=radius - 2,
    )
    inner.pack(fill="both", expand=True, padx=1, pady=1)

    return halo, inner


# ============================================================
#              ПЛАВНЫЙ HOVER НА ВСЕХ КНОПКАХ
# ============================================================

def _animate_color(widget, prop, from_hex, to_hex, duration=180, ease=None):
    ease = ease or EASE_OUT
    if isinstance(from_hex, tuple): from_hex = from_hex[0]
    if isinstance(to_hex, tuple):   to_hex   = to_hex[0]
    if not (isinstance(from_hex, str) and from_hex.startswith("#")
            and isinstance(to_hex, str) and to_hex.startswith("#")
            and len(from_hex) == 7 and len(to_hex) == 7):
        return
    if from_hex == to_hex:
        return
    steps = max(1, duration // 16)

    def tick(i=0):
        if i > steps:
            return
        t = ease(i / steps)
        try:
            widget.configure(**{prop: lerp(from_hex, to_hex, t)})
        except Exception:
            return
        widget.after(16, lambda: tick(i + 1))
    tick()


def _attach_hover(btn):
    if getattr(btn, "_glass_hover", False):
        return
    btn._glass_hover = True
    try:
        base = btn.cget("fg_color")
        hover = btn.cget("hover_color")
    except Exception:
        return

    def enter(_e):
        _animate_color(btn, "fg_color", base, hover, duration=180)

    def leave(_e):
        _animate_color(btn, "fg_color", hover, base, duration=220)

    try:
        btn.bind("<Enter>", enter, add="+")
        btn.bind("<Leave>", leave, add="+")
    except Exception:
        pass


def install_glass(root):
    """Сканирует дерево виджетов, находит все CTkButton и оживляет их."""
    def walk(w):
        try:
            children = w.winfo_children()
        except Exception:
            return
        for c in children:
            try:
                if isinstance(c, ctk.CTkButton):
                    _attach_hover(c)
            except Exception:
                pass
            walk(c)

    def tick():
        try:
            walk(root)
        except Exception:
            pass
        try:
            root.after(800, tick)
        except Exception:
            pass

    try:
        root.after(400, tick)
    except Exception:
        pass