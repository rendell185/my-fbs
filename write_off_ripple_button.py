"""
RippleButton — кнопка с волновым эффектом из точки клика.

Работает как обычная CTkButton (те же параметры), но:
  • рисует расходящийся круг при клике,
  • плавно гасит круг за 300 мс,
  • поддерживает hover-подсветку.
"""
import tkinter as tk
import customtkinter as ctk

from write_off_easing import EASE_OUT, cubic_bezier


def _lighten(hex_color, amount=0.4):
    if not (isinstance(hex_color, str)
            and hex_color.startswith("#") and len(hex_color) == 7):
        return hex_color
    r = int(hex_color[1:3], 16)
    g = int(hex_color[3:5], 16)
    b = int(hex_color[5:7], 16)
    r = min(255, int(r + (255 - r) * amount))
    g = min(255, int(g + (255 - g) * amount))
    b = min(255, int(b + (255 - b) * amount))
    return f"#{r:02x}{g:02x}{b:02x}"


def _lerp(c1, c2, t):
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


class RippleButton(ctk.CTkFrame):
    def __init__(self, master, text="", command=None,
                 fg_color="#10B981", hover_color="#059669",
                 text_color="#FFFFFF", ripple_color=None,
                 width=200, height=42, corner_radius=14,
                 font=("Inter", 13, "bold")):
        # fg_color может быть tuple (light, dark) — берём первый для canvas
        super().__init__(master, fg_color=fg_color,
                         corner_radius=corner_radius,
                         width=width, height=height)
        self.pack_propagate(False)

        self._fg_raw = fg_color
        self._fg = fg_color if isinstance(fg_color, str) else fg_color[0]
        self._hover = hover_color if isinstance(hover_color, str) else hover_color[0]
        self._ripple = ripple_color or _lighten(self._fg, 0.5)
        self._command = command

        self._canvas = tk.Canvas(
            self, bd=0, highlightthickness=0,
            bg=self._fg,
            width=width, height=height,
        )
        self._canvas.pack(fill="both", expand=True)
        self._canvas.create_text(
            width // 2, height // 2,
            text=text, fill=text_color, font=font,
            tags="label",
        )

        self._canvas.bind("<Enter>", self._on_enter)
        self._canvas.bind("<Leave>", self._on_leave)
        self._canvas.bind("<Button-1>", self._on_click)
        self._circles = []

    # ---------- hover ----------
    def _on_enter(self, _e):
        self._canvas.configure(bg=self._hover)

    def _on_leave(self, _e):
        self._canvas.configure(bg=self._fg)

    # ---------- click + ripple ----------
    def _on_click(self, e):
        cx, cy = e.x, e.y

        circle = self._canvas.create_oval(
            cx, cy, cx, cy,
            fill=self._ripple, outline="", tags="ripple")
        self._circles.append(circle)

        w = self._canvas.winfo_width() or 200
        h = self._canvas.winfo_height() or 42
        dx = max(cx, w - cx)
        dy = max(cy, h - cy)
        max_r = int((dx * dx + dy * dy) ** 0.5)

        ease = cubic_bezier(0.22, 1.0, 0.36, 1.0)
        steps = 24

        def grow(i=0):
            if i > steps:
                self._fade(circle)
                return
            t = ease(i / steps)
            r = int(max_r * t)
            try:
                self._canvas.coords(circle, cx - r, cy - r, cx + r, cy + r)
                self._canvas.tag_raise("label")
            except Exception:
                return
            self.after(16, lambda: grow(i + 1))
        grow()

        if callable(self._command):
            try:
                self._command()
            except Exception:
                pass

    def _fade(self, circle):
        steps = 12

        def tick(i=0):
            if i > steps:
                try:
                    self._canvas.delete(circle)
                except Exception:
                    pass
                if circle in self._circles:
                    self._circles.remove(circle)
                return
            t = i / steps
            try:
                color = _lerp(self._ripple, self._fg, t)
                self._canvas.itemconfigure(circle, fill=color)
            except Exception:
                return
            self.after(26, lambda: tick(i + 1))
        tick()