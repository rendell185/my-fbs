# -*- coding: utf-8 -*-
"""Чтение страницы FBS через отдельный профиль Яндекс.Браузера + автовход."""
import os
import re
import subprocess
import time
from pathlib import Path

FBS_HOST = "138.124.54.180.sslip.io"
FBS_URL = f"https://{FBS_HOST}/fbs/"
CDP_URL = "http://127.0.0.1:9222"
APP_DIR = Path(__file__).parent
FBS_CRED_FILE = APP_DIR / "fbs_credentials.txt"
NOWTRACK_CRED_FILE = APP_DIR / "credentials.txt"


# ── Креды ─────────────────────────────────────────────────

def _parse_cred_file(path: Path):
    if not path.exists():
        return None, None
    login = password = None
    try:
        for ln in path.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            if ln.startswith("login="):
                login = ln[6:].strip().strip('"').strip("'")
            elif ln.startswith("password="):
                password = ln[9:].strip().strip('"').strip("'")
    except Exception:
        return None, None
    return login, password


def load_fbs_credentials():
    login, password = _parse_cred_file(FBS_CRED_FILE)
    if login and password:
        return login, password
    login, password = _parse_cred_file(NOWTRACK_CRED_FILE)
    if login and password:
        return login, password
    return None, None


def save_fbs_credentials(login: str, password: str):
    try:
        FBS_CRED_FILE.write_text(
            f"login={login}\npassword={password}\n", encoding="utf-8")
        return True
    except Exception:
        return False


# ── Пути/процесс ──────────────────────────────────────────

def browser_profile_dir():
    la = os.environ.get("LOCALAPPDATA", str(Path.home()))
    p = Path(la) / "FBS_AutoProfile"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return p


def find_yandex_exe():
    la = os.environ.get("LOCALAPPDATA", "")
    pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    pf64 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    for c in [
        Path(la) / "Yandex" / "YandexBrowser" / "Application" / "browser.exe",
        Path(pf86) / "Yandex" / "YandexBrowser" / "Application" / "browser.exe",
        Path(pf64) / "Yandex" / "YandexBrowser" / "Application" / "browser.exe",
    ]:
        try:
            if c.exists():
                return c
        except Exception:
            continue
    return None


def cdp_alive(timeout=0.8):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 9222), timeout=timeout):
            return True
    except Exception:
        return False


def start_browser_with_cdp():
    exe = find_yandex_exe()
    if not exe:
        return False, "Яндекс.Браузер не найден"
    profile = browser_profile_dir()
    args = [
        str(exe),
        "--remote-debugging-port=9222",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        FBS_URL,
    ]
    try:
        subprocess.Popen(args,
            creationflags=getattr(subprocess,
                                  "CREATE_NEW_PROCESS_GROUP", 0))
        return True, ""
    except Exception as e:
        return False, str(e)


# ── Автовход ──────────────────────────────────────────────

def _page_has_password_field(page) -> bool:
    try:
        return page.locator('input[type="password"]').count() > 0
    except Exception:
        return False


def try_fbs_autologin(page, on_status=None):
    def st(msg):
        if on_status:
            try: on_status(msg)
            except Exception: pass

    st("Проверяю форму логина FBS...")
    try:
        page.wait_for_selector('input[type="password"]', timeout=20000)
    except Exception:
        if not _page_has_password_field(page):
            st("Форма логина не найдена — вероятно, уже вошли")
            return True

    st("Форма найдена, ввожу логин/пароль")

    login, password = load_fbs_credentials()
    if not login or not password:
        st("Нет логина/пароля — войдите вручную один раз")
        return False

    st(f"Логин: {login}")
    login_ok = False
    for loc_getter in [
        lambda: page.get_by_placeholder("Логин сотрудника"),
        lambda: page.get_by_placeholder("Логин"),
        lambda: page.get_by_placeholder(re.compile("логин", re.I)),
        lambda: page.locator('input[type="text"]').first,
        lambda: page.locator('input[name="login"]'),
        lambda: page.locator('input[name="user"]'),
    ]:
        try:
            loc = loc_getter()
            if loc.count() > 0:
                loc.first.click()
                loc.first.fill("")
                loc.first.fill(login)
                login_ok = True
                st("✓ Логин подставлен")
                break
        except Exception:
            continue
    if not login_ok:
        st("Не нашёл поле логина")
        return False

    time.sleep(0.35)

    try:
        pfield = page.locator('input[type="password"]').first
        pfield.click()
        pfield.fill("")
        pfield.fill(password)
        st("✓ Пароль подставлен")
    except Exception as e:
        st(f"Не найти поле пароля: {e}")
        return False

    time.sleep(0.35)

    clicked = False
    for name_variants in ["Войти в FBS", "Войти", "Вход", "Login"]:
        try:
            btn = page.get_by_role("button",
                                    name=re.compile(name_variants, re.I))
            if btn.count() > 0:
                btn.first.click()
                clicked = True
                st(f"✓ Кнопка «{name_variants}» нажата")
                break
        except Exception:
            continue
    if not clicked:
        for sel in ['button:has-text("Войти")',
                    'button:has-text("Войти в FBS")',
                    'button[type="submit"]',
                    'input[type="submit"]']:
            try:
                loc = page.locator(sel)
                if loc.count() > 0:
                    loc.first.click()
                    clicked = True
                    st(f"✓ Кнопка (CSS): {sel}")
                    break
            except Exception:
                continue
    if not clicked:
        try:
            page.press('input[type="password"]', "Enter")
            st("✓ Нажат Enter")
        except Exception:
            st("Не нашёл кнопку входа")
            return False

    st("Жду завершения входа...")
    t0 = time.time()
    while time.time() - t0 < 20:
        if not _page_has_password_field(page):
            st("✓ Вход выполнен")
            return True
        time.sleep(0.4)

    st("Форма логина осталась — проверь логин/пароль или капчу")
    return False


# ── Раскрытие «Показать» ──────────────────────────────────

def _expand_all_show(page, on_status=None):
    def st(msg):
        if on_status:
            try: on_status(msg)
            except Exception: pass
    st("Раскрываю блоки «Показать»...")
    try:
        for _ in range(300):
            loc = page.locator("text=Показать")
            if loc.count() == 0:
                break
            try:
                loc.first.click(timeout=800)
                time.sleep(0.15)
            except Exception:
                break
    except Exception:
        pass


# ── Основная функция ──────────────────────────────────────

def read_fbs_page_from_browser(on_status=None, wait_port=25):
    def st(msg):
        if on_status:
            try: on_status(msg)
            except Exception: pass

    if not cdp_alive():
        st("Запускаю отдельный профиль Яндекс.Браузера...")
        ok, err = start_browser_with_cdp()
        if not ok:
            return None, err
        t0 = time.time()
        while time.time() - t0 < wait_port:
            if cdp_alive():
                break
            time.sleep(0.5)
        else:
            return None, ("Порт 9222 не поднялся за 25 секунд.\n"
                          "Проверь, что Яндекс установлен стандартно.")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "Playwright не установлен (pip install playwright)"

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            return None, f"CDP: {e}"

        page = None
        try:
            for ctx in browser.contexts:
                for pg in ctx.pages:
                    try:
                        if FBS_HOST in (pg.url or ""):
                            page = pg
                            break
                    except Exception:
                        continue
                if page:
                    break
        except Exception as e:
            return None, f"Не найти вкладку: {e}"

        if page is None:
            st("Открываю FBS...")
            try:
                ctx = browser.contexts[0] if browser.contexts else None
                page = ctx.new_page() if ctx else None
                if page:
                    page.goto(FBS_URL, timeout=30000)
            except Exception:
                page = None
            if page is None:
                return None, "Не удалось открыть вкладку FBS"

        st("Активирую вкладку FBS...")
        try:
            page.bring_to_front()
        except Exception:
            pass
        time.sleep(0.6)

        try:
            page.wait_for_selector("body", timeout=10000)
        except Exception:
            pass

        try:
            try_fbs_autologin(page, on_status=on_status)
        except Exception as e:
            st(f"Автовход: {e}")

        st("Ищу вкладку Ozon → Поставки...")
        try:
            for label in ("Ozon", "OZON"):
                loc = page.locator(f"text={label}")
                if loc.count() > 0:
                    try:
                        loc.first.click(timeout=1200)
                        time.sleep(0.6)
                        break
                    except Exception:
                        pass
            for label in ("Поставки", "Поставка"):
                loc = page.locator(f"text={label}")
                if loc.count() > 0:
                    try:
                        loc.first.click(timeout=1200)
                        time.sleep(0.6)
                        break
                    except Exception:
                        pass
        except Exception:
            pass

        _expand_all_show(page, on_status=on_status)

        st("Читаю текст страницы...")
        try:
            txt = page.inner_text("body")
        except Exception as e:
            return None, f"Не прочитать текст: {e}"

        try:
            browser.close()
        except Exception:
            pass

        return txt or "", None


# ── Парсер страницы ───────────────────────────────────────

# Артикул: MA110G/01, G4335/1, OZMANG-500 и т.п.
_ART_LINE_RE = re.compile(
    r"^([A-Za-zА-Яа-я0-9\-_/.]+)\s*·\s*EAN-?13\s*(\d+)?",
    re.IGNORECASE)


def _extract_outer_qty(lines):
    """Ищет 'N шт.' в блоке ДО блока компонентов
    («Как собрать»). Возвращает int или None."""
    stop = len(lines)
    for idx, ln in enumerate(lines):
        if re.search(r"Как\s+собрать", ln, re.IGNORECASE):
            stop = idx
            break

    # «N» на отдельной строке, следом «шт.»
    for j in range(stop - 1):
        if re.fullmatch(r"\d+", lines[j]) and \
           re.fullmatch(r"шт\.?", lines[j + 1]):
            try:
                return int(lines[j])
            except ValueError:
                pass
    # «N шт.» одной строкой
    for j in range(stop):
        m = re.fullmatch(r"(\d+)\s*шт\.?", lines[j].strip())
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                pass
    return None


_QTY_IN_NAME_RE = re.compile(
    r"\s+(\d+)\s+"
    r"(?:упаков(?:ка|ки|ок)|уп\.?|"
    r"пачк(?:а|и|ек)|"
    r"саше|стик(?:ов|а)?|"
    r"капсул(?:а|ы)?|таблет(?:ка|ки|ок)?)\b",
    re.IGNORECASE)


def _qty_from_name_suffix(name):
    """'Дренаж Арбуз Дыня 2 упаковки' → 2. Иначе None."""
    m = _QTY_IN_NAME_RE.search(name or "")
    if m:
        try:
            v = int(m.group(1))
            if 1 <= v <= 100:
                return v
        except ValueError:
            pass
    return None


def parse_ozon_page_text(text: str) -> list:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    markers = [m.start() for m in
               re.finditer(r"(?m)^\s*Мой\s+склад\s*$", text)]
    if not markers:
        return []

    items = []
    for i, start in enumerate(markers):
        end = markers[i + 1] if i + 1 < len(markers) else len(text)
        block = text[start:end]
        lines = [ln.strip() for ln in block.split("\n")]

        name = None
        for ln in lines[1:]:
            if ln:
                name = ln
                break
        if not name:
            continue

        cancelled = bool(re.search(r"(?mi)^\s*Отменён\s*$", block))

        qty = _extract_outer_qty(lines)
        if qty is None:
            qty = _qty_from_name_suffix(name)
        if qty is None or qty <= 0:
            qty = 1

        art = ""
        barcode = ""
        for ln in lines:
            m = _ART_LINE_RE.match(ln)
            if m:
                art = (m.group(1) or "").strip()
                barcode = (m.group(2) or "").strip()
                break

        is_bundle = bool(re.search(
            r"Как\s+собрать\s*·\s*\d+\s*компонент",
            block, re.IGNORECASE))
        components = parse_bundle_components(block) if is_bundle else []

        items.append({
            "name": name, "qty": qty, "article": art,
            "barcode": barcode,
            "cancelled": cancelled,
            "is_bundle": is_bundle, "components": components})
    return items


def parse_bundle_components(block: str) -> list:
    """Ищет компоненты в раскрытом блоке «Как собрать».
    Возвращает список {name, qty, per_set, article}, где
    qty — итоговое количество из правой колонки ('M шт.').
    Никаких перемножений: 'M шт.' уже учитывает и per_set,
    и количество набора.

    Плюс fallback: если строки 'M шт.' нет (иногда бывает
    скрыта), возвращаем qty = per_set.
    """
    m = re.search(r"состав\s+списания\s*\n\s*(?:Показать\s*\n\s*)?"
                  r"Как\s+собрать\s*\n\s*(?:Зафиксировано\s+при\s+"
                  r"списании\s*\n)?", block, re.IGNORECASE)
    if not m:
        m = re.search(
            r"Как\s+собрать\s*\n\s*"
            r"(?:Зафиксировано\s+при\s+списании\s*\n)?",
            block, re.IGNORECASE)
    if not m:
        return []
    tail = block[m.end():]
    stop = re.search(
        r"(?m)^\s*(?:Показать|Печатать|Проверить|КИЗ\s+не|Убрать|"
        r"Отгрузить\s+до|Склад\s+отгрузки|Доставка)\b", tail)
    if stop:
        tail = tail[:stop.start()]

    comps = []

    # Основной паттерн: name / article · N на набор / M шт.
    pattern_full = re.compile(
        r"(?m)^\s*([^\n]+?)\s*\n"
        r"\s*([A-Za-zА-Яа-я0-9\-_/.]+)\s*·\s*(\d+)\s+на\s+набор\s*\n"
        r"\s*(\d+)\s*шт\.?",
        re.MULTILINE)

    seen_positions = set()
    for mm in pattern_full.finditer(tail):
        cname = mm.group(1).strip()
        cart = mm.group(2).strip()
        per_set = int(mm.group(3))
        cqty = int(mm.group(4))
        if len(cname) < 2:
            continue
        seen_positions.add(mm.start())
        comps.append({
            "name": cname,
            "qty": cqty,        # ← берём как есть
            "per_set": per_set, # для справки
            "article": cart,
        })

    # Fallback: name / article · N на набор (без строки 'M шт.')
    pattern_short = re.compile(
        r"(?m)^\s*([^\n]+?)\s*\n"
        r"\s*([A-Za-zА-Яа-я0-9\-_/.]+)\s*·\s*(\d+)\s+на\s+набор\s*$",
        re.MULTILINE)
    for mm in pattern_short.finditer(tail):
        if any(abs(mm.start() - s) < 5 for s in seen_positions):
            continue
        cname = mm.group(1).strip()
        cart = mm.group(2).strip()
        per_set = int(mm.group(3))
        if len(cname) < 2:
            continue
        comps.append({
            "name": cname,
            "qty": per_set,     # нет 'M шт.' — считаем 1 набор × per_set
            "per_set": per_set,
            "article": cart,
        })
    return comps