"""Единый пользовательский маппинг: имя / ШК / артикул → ID по складам."""
import json
from pathlib import Path

_FILE = "user_mapping.json"
_DATA = {}


def get_file(root):
    return Path(root) / _FILE


def _empty():
    return {"by_name": {}, "by_barcode": {}, "by_article": {}}


def load(root):
    global _DATA
    f = get_file(root)
    if not f.exists():
        _DATA = {}
        return 0
    try:
        data = json.loads(f.read_text(encoding="utf-8-sig"))
    except Exception:
        return 0
    result = {}
    if isinstance(data, dict):
        for k, v in data.items():
            try:
                wid = int(k)
            except (TypeError, ValueError):
                continue
            if not isinstance(v, dict):
                continue
            entry = _empty()
            for key in ("by_name", "by_barcode", "by_article"):
                sub = v.get(key)
                if isinstance(sub, dict):
                    for kk, vv in sub.items():
                        try:
                            entry[key][str(kk).strip()] = int(vv)
                        except (TypeError, ValueError):
                            continue
            result[wid] = entry
    _DATA = result
    return sum(len(e["by_name"]) + len(e["by_barcode"]) + len(e["by_article"])
               for e in _DATA.values())


def save(root):
    f = get_file(root)
    try:
        f.write_text(
            json.dumps(_DATA, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8")
        return True
    except Exception:
        return False


def get_wid(wid):
    return _DATA.setdefault(int(wid), _empty())


def add(root, wid, name=None, barcode=None, article=None, item_id=None):
    if item_id is None:
        return False
    try:
        iid = int(item_id)
    except (TypeError, ValueError):
        return False
    entry = get_wid(wid)
    changed = False
    if name:
        entry["by_name"][str(name).strip()] = iid
        changed = True
    if barcode:
        entry["by_barcode"][str(barcode).strip()] = iid
        changed = True
    if article:
        entry["by_article"][str(article).strip()] = iid
        changed = True
    if changed:
        save(root)
    return changed


def remove(root, wid, kind, key):
    entry = _DATA.get(int(wid))
    if not entry:
        return False
    bucket = entry.get(kind)
    if not bucket or key not in bucket:
        return False
    del bucket[key]
    save(root)
    return True


def lookup_by_name(wid, name):
    e = _DATA.get(int(wid))
    if not e:
        return None
    return e["by_name"].get(str(name).strip())


def lookup_by_barcode(wid, barcode):
    e = _DATA.get(int(wid))
    if not e:
        return None
    return e["by_barcode"].get(str(barcode).strip())


def lookup_by_article(wid, article):
    e = _DATA.get(int(wid))
    if not e:
        return None
    return e["by_article"].get(str(article).strip())


def count(wid=None):
    if wid is None:
        return sum(len(e["by_name"]) + len(e["by_barcode"]) + len(e["by_article"])
                   for e in _DATA.values())
    e = _DATA.get(int(wid))
    if not e:
        return 0
    return len(e["by_name"]) + len(e["by_barcode"]) + len(e["by_article"])


def all_entries(wid):
    e = _DATA.get(int(wid))
    if not e:
        return []
    out = []
    for k, v in e["by_name"].items():
        out.append(("by_name", k, v))
    for k, v in e["by_barcode"].items():
        out.append(("by_barcode", k, v))
    for k, v in e["by_article"].items():
        out.append(("by_article", k, v))
    return out