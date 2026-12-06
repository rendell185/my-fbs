"""
nowtrack API + WB-прокси + Playwright-логин.
Открытая версия (пересобрана из write_off_old.py).
"""
import json
import re
import time
import traceback
from datetime import datetime, timedelta

import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

from write_off_data import (
    API_URL, TRANSACTIONS_URL, APPROVE_URL, CATALOG_URL, LOGIN_URL,
    HEADERS, WB_BASE, HISTORY_DAYS,
)
from write_off_utils import (
    get_next_number, sanitize_filename, update_summary,
)


# ================== NOWTRACK: сессия ==================

def check_session_alive(session_value):
    try:
        url = f"{TRANSACTIONS_URL}?dateend=1789419600&datestart=1789419600&state=1"
        r = requests.get(url, cookies={"session": session_value}, headers=HEADERS,
                         timeout=10, verify=False, allow_redirects=False)
        if r.status_code != 200:
            return False
        body = r.text.lstrip()[:20]
        return body.startswith("[") or body.startswith("{")
    except Exception:
        return False


# ================== NOWTRACK: каталог ==================

def nowtrack_fetch_catalog(session_value, mission_id=7):
    if not session_value:
        return []
    url = f"{CATALOG_URL}?group_by=mission&id={mission_id}&unwrap_sets=false"
    try:
        r = requests.get(url, cookies={"session": session_value},
                         headers=HEADERS, timeout=20, verify=False,
                         allow_redirects=False)
        if r.status_code != 200:
            return []
        body = r.text.lstrip()
        if not (body.startswith("[") or body.startswith("{")):
            return []
        data = r.json()
    except Exception:
        return []
    items = []

    def _collect(node):
        if isinstance(node, list):
            for x in node:
                _collect(x)
            return
        if not isinstance(node, dict):
            return
        if "id" in node and "name" in node:
            items.append({
                "id": node["id"],
                "name": (node.get("name") or "").strip(),
                "amount": node.get("current_amount") or node.get("quantity") or 0,
            })
        for k in ("items", "data", "results", "products", "rows"):
            if k in node:
                _collect(node[k])

    _collect(data)
    seen = {}
    for it in items:
        if it["id"] is not None and it["id"] not in seen:
            seen[it["id"]] = it
    return list(seen.values())


def nowtrack_find_sku(session_value, query, mission_id=7):
    catalog = nowtrack_fetch_catalog(session_value, mission_id)
    if not catalog or not query:
        return []
    q_norm = re.sub(r"[^a-zа-я0-9]+", " ", query.lower()).strip()
    q_words = set(q_norm.split())
    if not q_words:
        return []
    results = []
    for it in catalog:
        n = re.sub(r"[^a-zа-я0-9]+", " ", (it["name"] or "").lower()).strip()
        n_words = set(n.split())
        if not n_words:
            continue
        common = q_words & n_words
        score = len(common)
        if q_norm and q_norm in n:
            score += 10
        for w in q_words:
            if len(w) >= 3 and w in n:
                score += 1
        if score > 0:
            results.append({**it, "score": score})
    results.sort(key=lambda x: -x["score"])
    return results[:15]


# ================== NOWTRACK: история / транзакции ==================

def fetch_history(session_value, days_back=HISTORY_DAYS):
    if not session_value:
        return []
    try:
        now = datetime.now()
        start = (now - timedelta(days=days_back)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        end = now + timedelta(days=1)
        url = (f"{TRANSACTIONS_URL}?dateend={int(end.timestamp())}"
               f"&datestart={int(start.timestamp())}")
        r = requests.get(url, cookies={"session": session_value},
                         headers=HEADERS, timeout=25, verify=False,
                         allow_redirects=False)
        if r.status_code != 200:
            return []
        body = r.text.lstrip()
        if not (body.startswith("[") or body.startswith("{")):
            return []
        data = r.json()
        txs = data if isinstance(data, list) else (data.get("items") or data.get("data") or [])
        if not isinstance(txs, list):
            return []
        return txs
    except Exception:
        return []


def commit_transaction(session_value, tx_id):
    if not session_value or not tx_id:
        return False, "нет сессии или id"
    params = {"commit": "true", "transaction_id": int(tx_id)}
    try:
        r = requests.get(APPROVE_URL, headers=HEADERS,
                         cookies={"session": session_value},
                         params=params, timeout=20,
                         verify=False, allow_redirects=False)
    except Exception as e:
        return False, str(e)[:100]
    if r.status_code not in (200, 201, 204):
        return False, f"HTTP {r.status_code}: {r.text[:150]}"
    body = r.text.lstrip()
    if body[:1] == "<":
        return False, "HTML ответ — сессия истекла?"
    return True, "ok"


def _history_tx_to_view(tx):
    """Преобразует сырую транзакцию из nowtrack в структуру для UI."""
    tx_id = tx.get("id")
    inv = str(tx.get("invoice_number") or "").strip() or "—"
    wh = str(tx.get("trademission") or "").strip() or "?"
    tx_type = tx.get("type")
    state_raw = tx.get("state")
    done = False
    state_str = ""
    if isinstance(state_raw, (int, float)):
        iv = int(state_raw)
        done = iv == 1
        state_str = {0: "черновик", 1: "проведена", 2: "отменена",
                     3: "удалена"}.get(iv, str(iv))
    else:
        s = str(state_raw or "").strip().lower()
        state_str = s or "?"
        done = s in ("проведена", "проведено", "принят", "принято",
                     "done", "committed", "approved", "1", "true")
    date_raw = (tx.get("date") or tx.get("created_at") or tx.get("createdAt")
                or tx.get("time") or tx.get("timestamp") or 0)
    try:
        ts = int(date_raw)
        dt = datetime.fromtimestamp(ts) if ts > 1_000_000_000 else datetime.now()
    except (TypeError, ValueError):
        dt = datetime.now()
    items = []
    for it in (tx.get("contents") or []):
        if not isinstance(it, dict):
            continue
        aid = (it.get("id") or it.get("asset_id") or it.get("current_id")
               or it.get("product_id") or 0)
        qty = (it.get("quantity") or it.get("amount") or it.get("qty") or 0)
        nm = it.get("name") or it.get("asset_name") or ""
        try:
            items.append({"id": int(aid), "amount": int(qty), "name": str(nm)})
        except (TypeError, ValueError):
            continue
    total_units = sum(abs(i["amount"]) for i in items)
    return {
        "id": tx_id, "invoice": inv, "warehouse": wh, "type": tx_type,
        "state_str": state_str, "state_raw": state_raw, "done": done,
        "editable": bool(tx.get("editable")),
        "dt": dt, "items": items,
        "total_units": total_units, "total_items": len(items),
    }


# ================== NOWTRACK: дубли / POST ==================

_NOWTRACK_WH_BY_NAME = [
    ("краер", 7), ("арго", 8), ("атлантик", 9), ("аполлон", 5),
]


def _wid_from_trademission(name):
    if not name:
        return None
    low = str(name).strip().lower()
    for key, wid in _NOWTRACK_WH_BY_NAME:
        if key in low:
            return wid
    return None


def is_invoice_already_written_off_local(root, invoice):
    invoice = str(invoice).strip()
    if not invoice:
        return None
    processed_root = root / "incoming" / "processed"
    if processed_root.exists():
        try:
            for p in processed_root.rglob(f"*({invoice})*"):
                if p.is_file():
                    return f"файл уже в processed/: {p.name}"
        except Exception:
            pass
    now = datetime.now()
    summary_dir = root / "logs" / "сводный_отчет"
    if summary_dir.exists():
        for i in range(7):
            d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
            f = summary_dir / f"{d}.json"
            if not f.exists():
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                for e in data.get("entries", []):
                    if str(e.get("invoice", "")).strip() == invoice:
                        return (f"в сводном отчёте за {d}, "
                                f"{e.get('time','?')} · {e.get('warehouse','?')}")
            except Exception:
                continue
    return None


def find_invoice_in_nowtrack(session_value, invoice_number, days_back=7):
    invoice_number = str(invoice_number).strip()
    if not invoice_number or not session_value:
        return None
    try:
        now = datetime.now()
        start = (now - timedelta(days=days_back)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        end = now + timedelta(days=1)
        url = (f"{TRANSACTIONS_URL}?dateend={int(end.timestamp())}"
               f"&datestart={int(start.timestamp())}&state=1")
        r = requests.get(url, cookies={"session": session_value},
                         headers=HEADERS, timeout=10, verify=False,
                         allow_redirects=False)
        if r.status_code != 200:
            return None
        body = r.text.lstrip()
        if not (body.startswith("[") or body.startswith("{")):
            return None
        data = r.json()
        txs = data if isinstance(data, list) else (data.get("items") or data.get("data") or [])
        for tx in txs:
            tx_inv = str(tx.get("invoice_number") or "").strip()
            if tx_inv != invoice_number:
                continue
            st = tx.get("state")
            is_done = (st == 1) if isinstance(st, (int, float)) else \
                      (str(st).strip().lower() in ("проведена", "принято", "done", "1"))
            if not is_done:
                continue
            wh_name = tx.get("trademission") or "?"
            return {
                "tx_id": tx.get("id", "?"),
                "mission_name": wh_name,
                "wid": _wid_from_trademission(wh_name),
                "invoice": tx_inv,
            }
        return None
    except Exception:
        return None


def _do_post_transaction(session, root_dir, wid, contents, invoice, platform):
    """Проверяет дубли (локально + nowtrack), шлёт POST для СПИСАНИЯ (type=3)."""
    local = is_invoice_already_written_off_local(root_dir, invoice)
    if local:
        return False, f"{invoice} уже списывалась ({local})", None
    remote = find_invoice_in_nowtrack(session, invoice, days_back=7)
    if remote:
        return False, (f"{invoice} уже проведена в nowtrack "
                       f"(tx#{remote.get('tx_id','?')}, "
                       f"{remote.get('mission_name','?')})"), None
    payload = {"mission_id": wid,
               "contents": [{"id": c["id"], "amount": c["amount"]} for c in contents],
               "invoice_number": invoice, "type": 3}
    try:
        r = requests.post(API_URL, headers=HEADERS, cookies={"session": session},
                          json=payload, timeout=30, verify=False, allow_redirects=False)
    except Exception as e:
        return False, f"сеть: {e}", None
    if r.status_code not in (200, 201):
        return False, f"HTTP {r.status_code}: {r.text[:200]}", None
    if r.text.lstrip()[:1] == "<":
        return False, "HTML (сессия истекла?)", None
    return True, "", payload


def _archive_transaction(root_dir, wh, wid, contents, invoice, wb_file,
                         platform, payload, batch=False):
    """Пишет лог, переносит файл в processed/, обновляет сводный отчёт."""
    import shutil
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        logs_dir = root_dir / "logs" / wh["folder"] / today
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / f"{datetime.now().strftime('%H%M%S')}_wh{wid}.json").write_text(
            json.dumps({"wb_file": wb_file.name if wb_file else "manual",
                        "warehouse_id": wid, "warehouse": wh["full_name"],
                        "platform": platform, "invoice": invoice,
                        "payload": payload, "total_items": len(contents),
                        "total_units": sum(abs(c["amount"]) for c in contents),
                        "batch": batch}, ensure_ascii=False, indent=2),
            encoding="utf-8")
    except Exception as e:
        print(f"Log write error: {e}")
    if wb_file:
        try:
            processed = root_dir / "incoming" / "processed" / wh["folder"] / today
            processed.mkdir(parents=True, exist_ok=True)
            n = get_next_number(processed)
            today_human = datetime.now().strftime("%d.%m.%Y")
            base = sanitize_filename(wb_file.stem)
            target = processed / f"N{n} - {today_human} {base} ({invoice}){wb_file.suffix}"
            if target.exists():
                stamp = datetime.now().strftime("%H%M%S")
                target = processed / f"{target.stem}_{stamp}{target.suffix}"
            shutil.move(str(wb_file), str(target))
        except Exception as e:
            print(f"Move error: {e}")
    try:
        update_summary(root_dir, wh, wid, invoice, wb_file or None,
                       invoice, contents, platform)
    except Exception:
        pass


# ================== WB-ПРОКСИ ==================

def wb_fetch_overview(cookie):
    url = f"{WB_BASE}/api/fbs/overview?store=all&limit=10000"
    r = requests.get(url, cookies={"wbfbssess": cookie},
                     headers={"Accept": "*/*", "Referer": f"{WB_BASE}/fbs/"},
                     timeout=30, verify=False)
    r.raise_for_status()
    return r.json()


def wb_fetch_supply_detail(cookie, store_oid, supply_id):
    url = (f"{WB_BASE}/api/fbs/supply-pack"
           f"?store={store_oid}&supply={supply_id}&_={int(time.time() * 1000)}")
    try:
        r = requests.get(url, cookies={"wbfbssess": cookie},
                         headers={"Accept": "*/*", "Referer": f"{WB_BASE}/fbs/"},
                         timeout=30, verify=False)
        if r.status_code != 200:
            return None
        d = r.json()
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    order_count = d.get("orderCount")
    assembled = d.get("assembledCount")
    mark_req = d.get("markingRequiredCount")
    mark_ready = d.get("markingReadyCount")
    errors = 0
    if isinstance(mark_req, int) and isinstance(mark_ready, int) and mark_req > mark_ready:
        errors = mark_req - mark_ready
    problem_orders = []
    try:
        for o in d.get("orders") or []:
            kiz_state = o.get("kiz_state")
            wb_val = o.get("wb_validation_state")
            meta_state = o.get("meta_state")
            err_code = o.get("error_code")
            err_msg = o.get("error_message")
            assembled_flag = o.get("assembled")
            needs_sgtin = "sgtin" in (o.get("requiredMeta") or [])
            has_kiz = (kiz_state == "linked")
            reasons = []
            if needs_sgtin and not has_kiz and not kiz_state:
                reasons.append("КИЗ не привязан")
            if kiz_state and kiz_state != "linked":
                reasons.append(f"kiz={kiz_state}")
            if wb_val and wb_val != "ready":
                reasons.append(f"wb={wb_val}")
            if meta_state and meta_state != "ready":
                reasons.append(f"meta={meta_state}")
            if err_code:
                reasons.append(f"err={err_code}")
            if err_msg:
                reasons.append(str(err_msg)[:120])
            if assembled_flag is False:
                reasons.append("не собран")
            if not reasons:
                continue
            problem_orders.append({
                "order_id": o.get("orderId") or o.get("order_id"),
                "article": o.get("supplierArticle") or o.get("product_article") or "",
                "wb_article": o.get("wbArticle") or o.get("product_nm_id"),
                "name": o.get("name") or o.get("inputName") or "",
                "reason": " · ".join(reasons),
            })
    except Exception:
        pass
    return {
        "orders_count": order_count if isinstance(order_count, int) else None,
        "assembled_count": assembled if isinstance(assembled, int) else None,
        "marking_required": mark_req if isinstance(mark_req, int) else None,
        "marking_ready": mark_ready if isinstance(mark_ready, int) else None,
        "marking_errors": errors,
        "problem_orders": problem_orders,
    }


def wb_download_supply(cookie, store_oid, supply_id, target_path):
    url = f"{WB_BASE}/api/fbs/supply-export"
    params = {
        "store": store_oid, "supply": supply_id, "sheets": "components",
        "productColumns": ("productName,inputProductName,supplierArticle,"
                           "wbArticle,barcode,quantity,unitPrice,totalPrice"),
        "orderColumns": ("orderId,createdAt,productName,supplierArticle,"
                         "wbArticle,barcode,price,supplierStatus,supplierStatusAt,"
                         "wbStatus,wbStatusAt"),
        "componentColumns": "componentName,quantity,componentArticle",
    }
    r = requests.get(url, params=params, cookies={"wbfbssess": cookie},
                     headers={"Accept": "*/*", "Referer": f"{WB_BASE}/fbs/"},
                     timeout=60, verify=False)
    r.raise_for_status()
    target_path.write_bytes(r.content)
    return True


def wb_format_filename(supply):
    sid = supply.get("id", "WB-GI-UNKNOWN")
    created = supply.get("createdAt", "")[:10]
    return f"fbs_supply_{sid}_{created}.xlsx"


# ================== PLAYWRIGHT-ЛОГИН ==================

def _autofill_login(page, login, password, on_status=None):
    time.sleep(1.0)

    def _try_fill(sels, val, msg):
        for sel in sels:
            try:
                loc = page.locator(sel)
                if loc.count() > 0:
                    loc.first.fill("")
                    loc.first.fill(val)
                    if on_status:
                        on_status(msg)
                    return sel
            except Exception:
                pass
        return None

    login_sels = ["#user", 'input[name="user"]', 'input[name="login"]',
                  'input[name="username"]', 'input[name="email"]',
                  'input[type="email"]', 'input[type="text"]',
                  'input[placeholder*="огин" i]', 'input[placeholder*="user" i]',
                  'input[placeholder*="mail" i]', 'input[placeholder="Email"]']
    pass_sels = ["#pass", 'input[name="pass"]', 'input[name="password"]',
                 'input[type="password"]', 'input[placeholder*="ароль" i]',
                 'input[placeholder*="pass" i]']
    submit_sels = ["#submit", 'button[type="submit"]', 'input[type="submit"]',
                   'input[value="Войти"]', 'button:has-text("Войти")',
                   'button:has-text("Вход")', 'button:has-text("Login")',
                   'button:has-text("Sign in")']
    if not _try_fill(login_sels, login, "✓ Логин подставлен"):
        return False
    time.sleep(0.3)
    psel = _try_fill(pass_sels, password, "✓ Пароль подставлен")
    if not psel:
        return False
    time.sleep(0.3)
    for sel in submit_sels:
        try:
            loc = page.locator(sel)
            if loc.count() > 0:
                loc.first.click()
                if on_status:
                    on_status("✓ Кнопка «Войти» нажата")
                return True
        except Exception:
            pass
    try:
        page.press(psel, "Enter")
        if on_status:
            on_status("✓ Enter")
        return True
    except Exception:
        return False


def _playwright_login(target_url, cookie_name, domain_contains, validator,
                      on_status=None, credentials=None):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "Playwright не установлен"
    attempts = [("chrome", "Google Chrome"),
                ("msedge", "Microsoft Edge"),
                (None, "Chromium")]
    flags = ["--ignore-certificate-errors", "--ignore-ssl-errors",
             "--allow-running-insecure-content"]
    ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36")
    last_error = None
    for channel, label in attempts:
        try:
            with sync_playwright() as p:
                browser = (p.chromium.launch(headless=False, channel=channel, args=flags)
                           if channel else p.chromium.launch(headless=False, args=flags))
                ctx = browser.new_context(ignore_https_errors=True, user_agent=ua)
                page = ctx.new_page()
                if on_status:
                    on_status(f"Открыл {label}...")
                try:
                    page.goto(target_url, timeout=30000)
                except Exception:
                    pass
                if credentials and credentials[0] and credentials[1]:
                    if on_status:
                        on_status(f"Автовход: {credentials[0]}")
                    try:
                        _autofill_login(page, credentials[0], credentials[1], on_status)
                    except Exception as e:
                        if on_status:
                            on_status(f"Автозаполнение не удалось: {e}")
                    time.sleep(2)
                elif on_status:
                    on_status("Логин/пароль не заданы — войдите вручную")
                for _ in range(300):
                    for c in ctx.cookies():
                        if c.get("name") == cookie_name and domain_contains in c.get("domain", ""):
                            v = c.get("value")
                            if v:
                                try:
                                    if validator(v):
                                        try:
                                            browser.close()
                                        except Exception:
                                            pass
                                        return v, f"получена через {label}"
                                except Exception:
                                    pass
                    try:
                        page.wait_for_timeout(1000)
                    except Exception:
                        return None, "браузер закрыт"
                try:
                    browser.close()
                except Exception:
                    pass
                return None, "истекло время ожидания"
        except Exception as e:
            last_error = f"{label}: {e}"
            if on_status:
                on_status(f"{label} не сработал, пробую следующий...")
    return None, f"не удалось: {last_error}"


def _wb_cookie_valid(v):
    try:
        return "supplies" in wb_fetch_overview(v)
    except Exception:
        return False


def login_via_playwright(on_status=None, credentials=None):
    return _playwright_login(LOGIN_URL, "session", "nowtrack.me",
                             check_session_alive, on_status, credentials)


def fetch_wb_cookie_via_browser(on_status=None, credentials=None):
    return _playwright_login(f"{WB_BASE}/fbs/", "wbfbssess", "",
                             _wb_cookie_valid, on_status, credentials)
                             
def wb_fetch_supply_orders(cookie, store_oid, supply_id):
    """Возвращает список заказов (артикул + количество) для поставки WB."""
    url = f"{WB_BASE}/api/fbs/supply-pack?store={store_oid}&supply={supply_id}&_={int(time.time() * 1000)}"
    try:
        r = requests.get(url, cookies={"wbfbssess": cookie},
                         headers={"Accept": "*/*", "Referer": f"{WB_BASE}/fbs/"},
                         timeout=30, verify=False)
        if r.status_code != 200:
            return []
        d = r.json()
        return d.get("orders") or []
    except Exception:
        return []                             