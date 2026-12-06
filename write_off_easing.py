"""
Easing-кривые Безье (как cubic-bezier в CSS) для плавных анимаций в tkinter.
"""


def _bezier_1d(t, p1, p2):
    mt = 1.0 - t
    return (3.0 * mt * mt * t * p1
            + 3.0 * mt * t * t * p2
            + t * t * t)


def _bezier_solve(x, p1x, p2x, eps=1e-4):
    lo, hi = 0.0, 1.0
    for _ in range(24):
        mid = (lo + hi) / 2.0
        cx = _bezier_1d(mid, p1x, p2x)
        if abs(cx - x) < eps:
            return mid
        if cx < x:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def cubic_bezier(p1x, p1y, p2x, p2y):
    """Возвращает функцию ease(t), где t ∈ [0..1] → [0..1]."""
    def ease(t):
        if t <= 0:
            return 0.0
        if t >= 1:
            return 1.0
        param = _bezier_solve(t, p1x, p2x)
        return _bezier_1d(param, p1y, p2y)
    return ease


EASE_IN_OUT = cubic_bezier(0.4, 0.0, 0.2, 1.0)
EASE_OUT    = cubic_bezier(0.0, 0.0, 0.2, 1.0)
EASE_IN     = cubic_bezier(0.4, 0.0, 1.0, 1.0)
SPRING_OUT  = cubic_bezier(0.34, 1.56, 0.64, 1.0)