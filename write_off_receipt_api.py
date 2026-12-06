"""Отправка приёмки в nowtrack + каталог + логи."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

from write_off_data import API_URL, HEADERS, CATALOG_URL, WAREHOUSES
from write_off_receipt import (
    ReceiptDoc, build_receipt_invoice,
    peek_next_number, take_next_number, set_counter,
)


def fetch_catalog(session, wid):
    if not session:
        return []
    url = f"{CATALOG_URL}?group_by=mission&id={wid}&unwrap_sets=false"
    try:
        r = requests.get(url, cookies={"session": session},
                         headers=HEADERS, timeout=30,
                         verify=False, allow_redirects=False)
    except Exception:
        return []
    if r.status_code != 200:
        return []
    body = r.text.lstrip()
    if not (body.startswith("[") or body.startswith("{")):
        return []
    try:
        data = r.json()
    except Exception:
        return []
    items = []

    def collect(node):
        if isinstance(node, list):
            for x in node:
                collect(x)
            return
        if not isinstance(node, dict):
            return
        if "id" in node and "name" in node:
            try:
                amt = int(node.get("current_amount") or node.get("quantity") or 0)
            except (TypeError, ValueError):
                amt = 0
            items.append({
                "id": node["id"],
                "name": (node.get("name") or "").strip(),
                "amount": amt,
            })
        for k in ("items", "data", "results", "products", "rows"):
            if k in node:
                collect(node[k])

    collect(data)
    seen = {}
    for it in items:
        if it["id"] is not None and it["id"] not in seen:
            seen[it["id"]] = it
    return list(seen.values())


def refresh_all_catalogs(session, wids=None):
    from write_off_receipt import set_catalog, get_catalog
    if wids is None:
        wids = list(WAREHOUSES.keys())
    result = {}
    for wid in wids:
        cat = fetch_catalog(session, wid)
        if cat:
            set_catalog(wid, cat)
            result[wid] = len(cat)
        else:
            old = get_catalog(wid)
            result[wid] = len(old)
    return result


def _post_receipt(session, wid, contents, invoice):
    if not session:
        return False, "нет сессии", None
    if not contents:
        return False, "пустой список позиций", None
    if wid not in WAREHOUSES:
        return False, f"неизвестный wid: {wid}", None
    payload = {
        "mission_id": wid,
        "contents": [
            {"id": int(c["id"]), "amount": int(c["amount"])}
            for c in contents
        ],
        "invoice_number": invoice,
        "type": 1,
    }
    try:
        r = requests.post(API_URL, headers=HEADERS,
                          cookies={"session": session},
                          json=payload, timeout=30,
                          verify=False, allow_redirects=False)
    except Exception as e:
        return False, f"сеть: {e}", None
    if r.status_code not in (200, 201):
        return False, f"HTTP {r.status_code}: {r.text[:200]}", None
    body = r.text.lstrip()
    if body[:1] == "<":
        return False, "HTML в ответе (сессия истекла?)", None
    try:
        resp = r.json() if body else {}
    except Exception:
        resp = {"raw": r.text[:500]}
    return True, "", resp


def find_duplicate_by_number(root, number, days_back=14):
    """Ищет файл прошлой приёмки с таким же номером в логах за N дней.
    Возвращает путь к первому найденному файлу или None."""
    logs_root = Path(root) / "logs"
    if not logs_root.exists():
        return None
    today = datetime.now()
    needle = f"№{number}"
    for i in range(days_back):
        d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        for f in logs_root.rglob(f"*приёмка_{d}*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if needle in (data.get("invoice") or ""):
                    return str(f)
            except Exception:
                continue
    return None


def preview_numbers(root, count, days_back=14):
    """Для предварительного показа номеров в UI.
    Возвращает список кортежей (number, dup_path_or_None):
      number      — номер, который будет использован
      dup_path    — путь к файлу прошлой приёмки, если номер занят
    Первый номер = peek_next_number(), далее +1, +2, ...
    """
    out = []
    try:
        start = peek_next_number()
    except Exception:
        start = 1
    try:
        n_count = int(count)
    except (TypeError, ValueError):
        n_count = 0
    for i in range(max(0, n_count)):
        n = start + i
        dup = find_duplicate_by_number(root, n, days_back=days_back)
        out.append((n, dup))
    return out


def _advance_counter_to(root, number):
    """Сдвигает счётчик вперёд, чтобы следующий номер был > number.
    Никогда не уменьшает текущее значение (безопасно для исторических номеров)."""
    try:
        current_last = peek_next_number() - 1
        if number > current_last:
            set_counter(root, number)
    except Exception:
        pass


def archive_receipt(root, wid, invoice, contents, src_file,
                    resp, warehouse_folder):
    """Пишет лог приёмки. Каждая приёмка — отдельный файл с уникальным
    timestamp, поэтому даже при одинаковых номерах накладных история
    прошлых приёмок не затирается."""
    today = datetime.now().strftime("%Y-%m-%d")
    stamp = datetime.now().strftime("%H%M%S")
    log_dir = Path(root) / "logs" / warehouse_folder / today / "приёмка"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        return None
    log_path = log_dir / f"приёмка_{today}_{stamp}.json"
    data = {
        "kind": "receipt",
        "wid": wid,
        "warehouse_folder": warehouse_folder,
        "invoice": invoice,
        "src_file": src_file.name if src_file else None,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "contents": [
            {"id": int(c["id"]), "amount": int(c["amount"]),
             "name": c.get("name", "")}
            for c in contents
        ],
        "total_items": len(contents),
        "total_units": sum(int(c["amount"]) for c in contents),
        "response": resp or {},
    }
    try:
        log_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return log_path
    except Exception:
        return None


def load_today_receipts(root, warehouse_folder=None):
    today = datetime.now().strftime("%Y-%m-%d")
    logs_root = Path(root) / "logs"
    if not logs_root.exists():
        return []
    result = []
    if warehouse_folder:
        candidates = [logs_root / warehouse_folder / today / "приёмка"]
    else:
        candidates = [p for p in logs_root.rglob(f"{today}/приёмка")
                      if p.is_dir()]
    for d in candidates:
        if not d.exists():
            continue
        for f in d.glob("приёмка_*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                data["_path"] = str(f)
                result.append(data)
            except Exception:
                continue
    result.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return result


def send_document(session, root, doc, active_items, force_number=None):
    """Отправляет приёмку.

    force_number : int | None
        Если задан — использовать именно этот номер накладной.
        Обычно приходит из UI после того, как пользователь увидел
        preview_numbers() и подтвердил отправку (в т.ч. с дублями).

        Если None — номер берётся из счётчика, при этом делается
        мягкая попытка уйти от занятых номеров (до 20 шагов).
        Жёсткого запрета на дубли нет: если все ближайшие номера заняты,
        будет использован текущий. История прошлых приёмок сохраняется —
        каждая пишется отдельным файлом с уникальным timestamp.
    """
    if not doc.wid:
        return False, "у документа не определён склад", None, None
    wh = WAREHOUSES.get(doc.wid)
    if wh is None:
        return False, f"нет склада для wid={doc.wid}", None, None

    contents = []
    missing = []
    for it in active_items:
        if it.match_id is None:
            missing.append(it.name[:40])
            continue
        contents.append({
            "id": int(it.match_id),
            "amount": int(it.eff_qty),
            "name": it.name,
        })
    if missing:
        return (False,
                f"нет ID для {len(missing)} позиц.: " + "; ".join(missing[:3]),
                None, None)
    if not contents:
        return False, "нечего отправлять", None, None

    # ---------- номер накладной ----------
    if force_number is not None:
        try:
            number = int(force_number)
        except (TypeError, ValueError):
            return False, f"некорректный номер: {force_number!r}", None, None
    else:
        number = peek_next_number()
        # мягкая попытка уйти от дублей — до 20 шагов
        for _ in range(20):
            dup = find_duplicate_by_number(root, number, days_back=14)
            if not dup:
                break
            number += 1

    invoice = build_receipt_invoice(number)

    # ---------- отправка ----------
    ok, err, resp = _post_receipt(session, doc.wid, contents, invoice)
    if not ok:
        return False, err, None, None

    # счётчик двигаем только вперёд
    _advance_counter_to(root, number)

    # ---------- архив ----------
    log_path = archive_receipt(
        root, doc.wid, invoice, contents, doc.path, resp,
        warehouse_folder=wh["folder"])

    return (True,
            f"{invoice} · {len(contents)} поз / "
            f"{sum(c['amount'] for c in contents)} шт",
            resp, log_path)