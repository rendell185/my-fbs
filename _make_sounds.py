# -*- coding: utf-8 -*-
"""
Генератор мягких UI-звуков (WAV) в папку sounds/.
Каждый звук — сумма синусоид с плавным затуханием (fade).
Не требует ни интернета, ни winsound.Beep.
"""
import wave
import struct
import math
from pathlib import Path

SR = 44100        # частота дискретизации
OUT = Path(__file__).parent / "sounds"
OUT.mkdir(exist_ok=True)


def _tone(freq, dur_ms, vol=0.30, fade_ms=15):
    """Синусоида с плавным нарастанием и затуханием.
    vol: 0..1 (не громко). fade_ms: мягкое начало/конец."""
    n = int(SR * dur_ms / 1000)
    fade = max(1, int(SR * fade_ms / 1000))
    out = []
    for i in range(n):
        t = i / SR
        # Основная частота + обертоны для «теплоты»
        v = math.sin(2 * math.pi * freq * t)
        v += 0.20 * math.sin(2 * math.pi * freq * 2 * t)
        v += 0.08 * math.sin(2 * math.pi * freq * 3 * t)
        v /= 1.28  # нормировка
        # Огибающая
        if i < fade:
            env = (i / fade) ** 0.6
        elif i > n - fade:
            env = ((n - i) / fade) ** 0.6
        else:
            env = 1.0
        out.append(int(32767 * vol * v * env))
    return out


def _mix(*tracks):
    """Микширует несколько дорожек параллельно (по длине самой короткой)."""
    length = min(len(t) for t in tracks)
    return [sum(t[i] for t in tracks) for i in range(length)]


def _concat(*tracks):
    """Склеивает дорожки последовательно."""
    out = []
    for t in tracks:
        out.extend(t)
    return out


def _save(name, samples):
    path = OUT / name
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        for s in samples:
            w.writeframes(struct.pack("<h", max(-32768, min(32767, s))))
    print(f"  {path}")


def main():
    print("Генерирую звуки в", OUT)

    # --- click: очень короткий, высокий, мягкий ---
    click = _tone(1320, 35, vol=0.22, fade_ms=6)
    _save("click.wav", click)

    # --- tap: чуть длиннее, два тона подряд (для клика по кнопке) ---
    tap = _concat(
        _tone(880, 25, vol=0.20, fade_ms=5),
        _tone(1320, 35, vol=0.22, fade_ms=8),
    )
    _save("tap.wav", tap)

    # --- success: две восходящие ноты, мягко ---
    success = _concat(
        _tone(659.25, 120, vol=0.28, fade_ms=14),   # E5
        _tone(987.77, 260, vol=0.28, fade_ms=22),   # B5
    )
    _save("success.wav", success)

    # --- error: две нисходящие ноты, приглушённо ---
    error = _concat(
        _tone(493.88, 130, vol=0.26, fade_ms=15),   # B4
        _tone(329.63, 240, vol=0.26, fade_ms=25),   # E4
    )
    _save("error.wav", error)

    # --- warning: одна средняя нота ---
    warning = _tone(659.25, 200, vol=0.26, fade_ms=20)
    _save("warning.wav", warning)

    # --- info: два тона вверх ---
    info = _concat(
        _tone(880, 60, vol=0.22, fade_ms=8),
        _tone(1175, 90, vol=0.22, fade_ms=10),
    )
    _save("info.wav", info)

    # --- process: три ноты вверх, для начала операции ---
    process = _concat(
        _tone(587.33, 70, vol=0.22, fade_ms=10),   # D5
        _tone(739.99, 70, vol=0.22, fade_ms=10),   # F#5
        _tone(880.00, 110, vol=0.22, fade_ms=14),  # A5
    )
    _save("process.wav", process)

    print("Готово. 7 файлов создано.")


if __name__ == "__main__":
    main()