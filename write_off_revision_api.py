"""Отправка выравнивания ревизии в nowtrack."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import requests
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

from write_off_data import API_URL, HEADERS, WAREHOUSES
from write_off_revision import build_revision_invoice


def _post_tx(session, wid, contents, invoice, tx_type):
    if not session:
        return False, "нет сессии", None
    if not contents:
        return False, "пустой список позиций", None
    if wid not in WAREHOUSES:
        return False, f"неизвестный wid: {wid}", None

    payload = {
        "mission_id": wid,
        "contents": [{"id": int(c["id"]), "amount": int(c["amount"])} for c in contents],
        "invoice_number": invoice,
        "type": tx_type,
    }
    try:
        r = requests.post(API_URL, headers=HEADERS, cookies={"session": session},
                          json=payload, timeout=30, verify=False, allow_redirects=False)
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


def find_duplicate_by_invoice(root, invoice, days_back=14):
    logs_root = Path(root) / "logs"
    if not logs_root.exists():
        return None
    today = datetime.now()
    needle = invoice.strip()
    for i in range(days_back):
        d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        for f in logs_root.rglob(f"*ревизия_{d}*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if (data.get("invoice") or "").strip() == needle:
                    return str(f)
            except Exception:
                continue
    return None


def archive_revision(root, wid, invoice, write_off, receipt,
                     resp_wo, resp_rc, src_file, warehouse_folder):
    today = datetime.now().strftime("%Y-%m-%d")
    stamp = datetime.now().strftime("%H%M%S")
    log_dir = Path(root) / "logs" / warehouse_folder / today / "ревизия"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        return None

    path = log_dir / f"ревизия_{today}_{stamp}.json"
    data = {
        "kind": "revision",
        "wid": wid,
        "warehouse_folder": warehouse_folder,
        "invoice": invoice,
        "src_file": src_file.name if src_file else None,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "write_off": [
            {"id": int(c["id"]), "amount": int(c["amount"]),
             "name": c.get("name", "")}
            for c in write_off
        ],
        "receipt": [
            {"id": int(c["id"]), "amount": int(c["amount"]),
             "name": c.get("name", "")}
            for c in receipt
        ],
        "total_write_off_items": len(write_off),
        "total_write_off_units": sum(abs(int(c["amount"])) for c in write_off),
        "total_receipt_items": len(receipt),
        "total_receipt_units": sum(int(c["amount"]) for c in receipt),
        "response_write_off": resp_wo or {},
        "response_receipt": resp_rc or {},
    }
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return path
    except Exception:
        return None


def send_revision(session, root, doc):
    """Отправляет выравнивание. Возвращает (ok, msg, log_path)."""
    if not doc.is_ready:
        return False, "документ не готов", None
    if not doc.wid:
        return False, "не определён склад", None
    wh = WAREHOUSES.get(doc.wid)
    if wh is None:
        return False, f"нет склада для wid={doc.wid}", None

    base_invoice = build_revision_invoice(doc.wid)
    dup = find_duplicate_by_invoice(root, base_invoice, days_back=14)
    if dup:
        return False, f"{base_invoice} уже отправлялась ({Path(dup).name})", None

    wo_items = []
    for it in doc.write_off_items:
        wo_items.append({
            "id": int(it.item_id),
            "amount": -abs(int(it.diff)),
            "name": it.name,
        })
    rc_items = []
    for it in doc.receipt_items:
        rc_items.append({
            "id": int(it.item_id),
            "amount": abs(int(it.diff)),
            "name": it.name,
        })

    resp_wo = None
    resp_rc = None

    if wo_items:
        invoice_wo = f"{base_invoice} [списание]"
        ok, err, resp_wo = _post_tx(session, doc.wid, wo_items, invoice_wo, 3)
        if not ok:
            return False, f"списание: {err}", None

    if rc_items:
        invoice_rc = f"{base_invoice} [приход]"
        ok, err, resp_rc = _post_tx(session, doc.wid, rc_items, invoice_rc, 1)
        if not ok:
            if resp_wo is not None:
                return (False,
                        f"приход не отправлен: {err}. "
                        f"Списание УЖЕ СОЗДАНО, проверь nowtrack!", None)
            return False, f"приход: {err}", None

    log_path = archive_revision(root, doc.wid, base_invoice,
                                wo_items, rc_items,
                                resp_wo, resp_rc, doc.path, wh["folder"])

    n_wo = len(wo_items)
    s_wo = sum(abs(c["amount"]) for c in wo_items)
    n_rc = len(rc_items)
    s_rc = sum(c["amount"] for c in rc_items)
    msg = f"{base_invoice} · списание: {n_wo} поз / {s_wo} шт · приход: {n_rc} поз / {s_rc} шт"
    return True, msg, log_path