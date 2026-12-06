# -*- coding: utf-8 -*-
"""Премиум-палитра и UI-хелперы.

ВАЖНО: никаких ft.Blur, ft.BoxShadow, ft.LinearGradient, ft.RadialGradient
и flet_charts — в Flet 1.0.5 они крашат Flutter-рендерер (серый экран).
Только плотные цвета, тонкие бордеры и безопасные анимации.
"""
import os
import subprocess
from pathlib import Path
import flet as ft

# ── Палитра: обсидиан / графит / индиго / изумруд ──────────
BG          = "#0A0D14"   # обсидиан — глубже, чем было
CARD_BG     = "#11151F"   # графит — плотный, без прозрачности
CARD_BORDER = "#1E2533"   # тонкая рамка, едва видна
DIALOG_BG   = "#0F131C"
TEXT        = "#E8ECF1"   # мягкий белый, не режет глаз
TEXT_DIM    = "#8B95A8"
TEXT_FAINT  = "#5A6478"

INDIGO      = "#5B6CFF"   # глубокий индиго — главный акцент
INDIGO_DK   = "#4453E0"
EMERALD     = "#10B981"   # приглушённый изумруд
TEAL        = "#14B8A6"
TEAL_DK     = "#0F9488"
VIOLET      = "#8B5CF6"
SKY         = "#38BDF8"
AMBER       = "#F59E0B"
ROSE        = "#EF4444"

# ── Анимации ────────────────────────────────────────────────
ANIM = ft.Animation(180, ft.AnimationCurve.EASE_OUT)
ALIGN_TL = ft.Alignment(-1, -1)
ALIGN_BR = ft.Alignment(1, 1)
ALIGN_C  = ft.Alignment(0, 0)


def wo(op, color):
    return ft.Colors.with_opacity(op, color)


# ── Карточка ────────────────────────────────────────────────
def glass(content, radius=24, padding=22, expand=False, width=None,
          no_blur=False):
    """Плотная карточка. no_blur оставлен для совместимости — blur не используется."""
    return ft.Container(
        content=content,
        padding=ft.Padding.all(padding),
        bgcolor=CARD_BG,
        border=ft.Border.all(1, CARD_BORDER),
        border_radius=ft.BorderRadius.all(radius),
        expand=expand, width=width)


# ── Hover: цвет + масштаб (безопасно) ───────────────────────
def attach_hover(c, base_bg, hover_bg, scale=1.012):
    def _hover(e):
        h = (e.data == "true")
        try:
            c.bgcolor = hover_bg if h else base_bg
            c.scale = scale if h else 1.0
            c.update()
        except Exception:
            pass
    c.on_hover = _hover
    c.animate = ANIM
    c.animate_scale = ANIM
    return c


# ── Кнопка с иконкой (стеклянная) ──────────────────────────
def glass_btn(label, icon=None, on_click=None, active=False, width=None):
    row = []
    if icon is not None:
        row.append(ft.Icon(icon, size=16, color=TEXT))
    row.append(ft.Text(label, size=13, color=TEXT,
                       weight=ft.FontWeight.W_500))
    base = "#171D2B" if active else "#141A26"
    hover = "#1F2738"
    c = ft.Container(
        content=ft.Row(row, spacing=8, tight=True,
                       alignment=ft.MainAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=16, vertical=10),
        bgcolor=base,
        border=ft.Border.all(1, CARD_BORDER),
        border_radius=ft.BorderRadius.all(12),
        ink=True, width=width,
        on_click=(lambda e: on_click()) if on_click else None)
    return attach_hover(c, base_bg=base, hover_bg=hover)


# ── Акцентная кнопка (бывш. gradient_btn, без градиента) ───
def gradient_btn(label, icon=None, on_click=None,
                 colors=None, glow=None, size=14, width=None, height=None):
    """Плотная кнопка. Градиент и тень убраны — они крашат Flutter."""
    color = colors[0] if colors else EMERALD
    row = []
    if icon is not None:
        row.append(ft.Icon(icon, size=18, color="white"))
    row.append(ft.Text(label, size=size, color="white",
                       weight=ft.FontWeight.W_600))
    c = ft.Container(
        content=ft.Row(row, spacing=10, tight=True,
                       alignment=ft.MainAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=22, vertical=13),
        bgcolor=color,
        border_radius=ft.BorderRadius.all(14),
        ink=True, width=width, height=height,
        on_click=(lambda e: on_click()) if on_click else None)

    def _hover(e):
        h = (e.data == "true")
        c.scale = 1.02 if h else 1.0
        try:
            c.update()
        except Exception:
            pass
    c.on_hover = _hover
    c.animate_scale = ANIM
    return c


# ── Пилюля ──────────────────────────────────────────────────
def pill(text, dot_color=None, active=False, on_click=None):
    row = []
    if dot_color:
        row.append(ft.Container(
            width=8, height=8, bgcolor=dot_color,
            border_radius=ft.BorderRadius.all(4)))
    row.append(ft.Text(text, size=12.5,
                       color=TEXT if active else TEXT_DIM,
                       weight=ft.FontWeight.W_500))
    base = "#171D2B" if active else "#141A26"
    border_col = CARD_BORDER if not active else "#2A3346"
    c = ft.Container(
        content=ft.Row(row, spacing=8, tight=True),
        padding=ft.Padding.symmetric(horizontal=14, vertical=9),
        bgcolor=base,
        border=ft.Border.all(1, border_col),
        border_radius=ft.BorderRadius.all(20),
        ink=True,
        on_click=(lambda e: on_click()) if on_click else None)
    return attach_hover(c, base_bg=base, hover_bg="#1F2738")


# ── Акцент склада ───────────────────────────────────────────
def wh_accent(wid):
    from write_off_data import WAREHOUSES
    wh = WAREHOUSES.get(wid) or {}
    acc = wh.get("accent")
    if isinstance(acc, tuple) and len(acc) > 1:
        return acc[1]
    return INDIGO


# ── Диалог ──────────────────────────────────────────────────
def dark_dialog(**kwargs):
    kwargs.setdefault("bgcolor", DIALOG_BG)
    kwargs.setdefault("shape",
        ft.RoundedRectangleBorder(radius=18,
            side=ft.BorderSide(1, CARD_BORDER)))
    return ft.AlertDialog(**kwargs)


def dark_text_button(text, on_click, color=None):
    return ft.TextButton(text, on_click=on_click,
        style=ft.ButtonStyle(color=color or TEXT,
                             overlay_color=wo(0.10, "white")))


def file_open(path):
    try:
        if os.name == "nt":
            os.startfile(str(path))
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass