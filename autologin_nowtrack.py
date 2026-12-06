# -*- coding: utf-8 -*-
"""
Автовход в nowtrack через УЖЕ ОТКРЫТЫЙ Яндекс.Браузер.

Как работает:
  1. Скрипт подключается к запущенному Яндекс.Браузеру по CDP (порт 9222).
  2. Ищет вкладку nowtrack.me. Если нет — открывает новую в существующем окне.
  3. Проверяет сессию. Если не залогинен — логинится по credentials.txt.
  4. Ничего не закрывает и не открывает новый браузер.

Требование: Яндекс запущен с флагом --remote-debugging-port=9222
(через ярлык yandex_debug.bat).
"""
import os
import subprocess
import sys
import time
from pathlib import Path

LOGIN_URL = "https://nowtrack.me/"
TARGET_HOST = "nowtrack.me"
CDP_URL = "http://127.0.0.1:9222"

ROOT = Path(__file__).parent
CRED_FILE = ROOT / "credentials.txt"
YANDEX_EXE = Path(
    r"C:\Users\nglushkova\AppData\Local\Yandex\YandexBrowser"
    r"\Application\browser.exe"
)


def load_credentials():
    if not CRED_FILE.exists():
        return None, None
    login = password = None
    try:
        for line in CRED_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("login="):
                login = line[6:].strip().strip('"').strip("'")
            elif line.startswith("password="):
                password = line[9:].strip().strip('"').strip("'")
    except Exception:
        return None, None
    return login, password


def cdp_alive(timeout=2.0):
    """Проверяет, отвечает ли CDP-порт."""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 9222), timeout=timeout):
            return True
    except Exception:
        return False


def start_yandex_with_debug():
    """Запускает Яндекс с remote-debugging-port, если он ещё не запущен."""
    if not YANDEX_EXE.exists():
        return False, f"не найден браузер: {YANDEX_EXE}"
    try:
        subprocess.Popen(
            [str(YANDEX_EXE), "--remote-debugging-port=9222"],
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        return True, ""
    except Exception as e:
        return False, str(e)


def wait_for_cdp(max_wait=20):
    t0 = time.time()
    while time.time() - t0 < max_wait:
        if cdp_alive():
            return True
        time.sleep(0.5)
    return False


def is_logged_in(page):
    time.sleep(1.5)
    try:
        url = page.url or ""
    except Exception:
        url = ""
    if TARGET_HOST not in url:
        return False
    if "/login" in url or "/auth" in url:
        return False
    for sel in ('input[type="password"]', 'input[name="password"]',
                "#pass", 'input[name="pass"]'):
        try:
            if page.locator(sel).count() > 0:
                return False
        except Exception:
            pass
    return True


def autofill_login(page, login, password, on_status=print):
    time.sleep(1.0)

    def _fill(sels, val, msg):
        for sel in sels:
            try:
                loc = page.locator(sel)
                if loc.count() > 0:
                    loc.first.fill("")
                    loc.first.fill(val)
                    on_status(msg)
                    return sel
            except Exception:
                pass
        return None

    login_sels = [
        "#user", 'input[name="user"]', 'input[name="login"]',
        'input[name="username"]', 'input[name="email"]',
        'input[type="email"]', 'input[type="text"]',
        'input[placeholder*="огин" i]', 'input[placeholder*="user" i]',
        'input[placeholder*="mail" i]', 'input[placeholder="Email"]',
    ]
    pass_sels = [
        "#pass", 'input[name="pass"]', 'input[name="password"]',
        'input[type="password"]', 'input[placeholder*="ароль" i]',
        'input[placeholder*="pass" i]',
    ]
    submit_sels = [
        "#submit", 'button[type="submit"]', 'input[type="submit"]',
        'input[value="Войти"]', 'button:has-text("Войти")',
        'button:has-text("Вход")', 'button:has-text("Login")',
        'button:has-text("Sign in")',
    ]

    if not _fill(login_sels, login, "✓ Логин подставлен"):
        on_status("✗ Поле логина не найдено"); return False
    time.sleep(0.3)
    psel = _fill(pass_sels, password, "✓ Пароль подставлен")
    if not psel:
        on_status("✗ Поле пароля не найдено"); return False
    time.sleep(0.3)
    for sel in submit_sels:
        try:
            loc = page.locator(sel)
            if loc.count() > 0:
                loc.first.click()
                on_status("✓ Кнопка «Войти» нажата"); return True
        except Exception:
            pass
    try:
        page.press(psel, "Enter")
        on_status("✓ Enter"); return True
    except Exception:
        return False


def find_or_open_page(ctx):
    """Ищет среди открытых вкладок nowtrack.me. Если нет — открывает новую."""
    for p in ctx.pages:
        try:
            if TARGET_HOST in (p.url or ""):
                return p, False
        except Exception:
            continue
    page = ctx.new_page()
    try:
        page.goto(LOGIN_URL, timeout=30000)
    except Exception as e:
        print(f"⚠ Не открыть {LOGIN_URL}: {e}")
    return page, True


def main():
    from playwright.sync_api import sync_playwright

    # 1) Проверяем CDP-порт
    if not cdp_alive():
        print("CDP-порт 9222 не отвечает.")
        print("Пробую запустить Яндекс с --remote-debugging-port=9222...")
        ok, err = start_yandex_with_debug()
        if not ok:
            print(f"✗ Не удалось запустить: {err}")
            print("Открой Яндекс ярлыком yandex_debug.bat и запусти скрипт снова.")
            input("Enter для выхода...")
            return
        print("Жду появления порта...")
        if not wait_for_cdp(max_wait=20):
            print("✗ Порт так и не поднялся.")
            print("Скорее всего, Яндекс уже открыт БЕЗ флага отладки.")
            print("Закрой ВСЕ окна Яндекс.Браузера и запусти его снова")
            print("через ярлык yandex_debug.bat, затем перезапусти этот скрипт.")
            input("Enter для выхода...")
            return
        print("✓ Порт 9222 открыт")

    # 2) Подключаемся
    login, password = load_credentials()
    if login and password:
        print(f"Учётные данные: {login}")
    else:
        print("⚠ credentials.txt не найден или пуст")

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            print(f"✗ Не удалось подключиться к браузеру: {e}")
            input("Enter для выхода...")
            return

        contexts = browser.contexts
        if not contexts:
            print("✗ Нет открытых контекстов в браузере")
            input("Enter для выхода...")
            return
        # работаем в первом контексте (default профиль Яндекса)
        ctx = contexts[0]

        page, opened = find_or_open_page(ctx)
        if opened:
            print(f"✓ Открыл новую вкладку {LOGIN_URL}")
        else:
            print(f"✓ Нашёл вкладку nowtrack.me в открытом браузере")

        # активируем вкладку
        try:
            page.bring_to_front()
        except Exception:
            pass

        print("Проверяю сессию...")
        if is_logged_in(page):
            print("✓ Уже залогинен — вход не требуется")
        else:
            print("✗ Не залогинен — пробую автовход")
            if login and password:
                autofill_login(page, login, password,
                               on_status=lambda m: print(m))
                time.sleep(3)
                if is_logged_in(page):
                    print("✓ Вход выполнен")
                else:
                    print("⚠ Возможно, капча/2FA — войди вручную во вкладке")
            else:
                print("Логин/пароль не сохранены. Войди вручную.")

        print()
        print("Готово. Браузер оставлен как есть.")

    # не закрываем browser — он общий с пользователем
    # (Playwright сам отключится при выходе из with-блока)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        print(traceback.format_exc())
        input("Enter для выхода...")