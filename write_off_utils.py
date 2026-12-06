"""
Утилиты: настройки, credentials, звуки, парсеры файлов, invoice-логика,
compute_positions, поиск по каталогу, автоопределение склада.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl

from write_off_data import (
    CREDENTIALS_FILE, WB_COOKIE_FILE, WB_CREDENTIALS_FILE,
    WB_PROCESSED_FILE, MANUAL_ORDERS_FILE, ZYA_MAPPING_FILE,
    OZON_MAPPING_FILE, WAREHOUSE_ORDER,
)
from write_off_mappings import (
    WAREHOUSE_MAPPING, OZON_MAPPING, NAME_MAPPING, SHK_MAPPING,
    SETS_MAPPING,
)


# ============ ЗВУКИ ============

def play_success_sound():
    try:
        import winsound
        winsound.Beep(880, 70); winsound.Beep(1180, 70); winsound.Beep(1560, 120)
    except Exception: pass


def play_warning_sound():
    try:
        import winsound
        winsound.Beep(900, 120); winsound.Beep(700, 120); winsound.Beep(900, 120)
    except Exception: pass


def play_error_sound():
    try:
        import winsound
        winsound.Beep(400, 180); winsound.Beep(280, 260)
    except Exception: pass


# ============ ПУТИ И НАСТРОЙКИ ============

def app_dir():
    import sys
    if getattr(sys, "frozen", False): return Path(sys.executable).parent
    return Path(__file__).parent


def settings_path(root): return root / "settings.json"


def load_settings(root):
    f = settings_path(root)
    if not f.exists(): return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return data
    except Exception:
        return {}


def save_settings(root, data):
    try:
        settings_path(root).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception: pass


def hash_pin(pin): return hashlib.sha256(pin.encode("utf-8")).hexdigest()


# ============ SESSION / CREDENTIALS ============

def load_session_from_file(root):
    f = root / "session.txt"
    if not f.exists(): return None
    text = f.read_text(encoding="utf-8").strip()
    if text.startswith("session="): text = text[len("session="):]
    return text.strip().strip('"').strip("'") or None


def save_session_to_file(root, value):
    try: (root / "session.txt").write_text(value, encoding="utf-8")
    except Exception: pass


def load_credentials(root):
    f = root / CREDENTIALS_FILE
    if not f.exists(): return None, None
    login = password = None
    try:
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"): continue
            if line.startswith("login="): login = line[6:].strip().strip('"').strip("'")
            elif line.startswith("password="): password = line[9:].strip().strip('"').strip("'")
    except Exception: return None, None
    return login, password


def save_credentials(root, login, password):
    try:
        (root / CREDENTIALS_FILE).write_text(
            f"login={login}\npassword={password}\n", encoding="utf-8")
        return True
    except Exception: return False


# ============ WB-ПРОКСИ FILES ============

def load_wb_cookie(root):
    f = root / WB_COOKIE_FILE
    if not f.exists(): return None
    return f.read_text(encoding="utf-8").strip() or None


def save_wb_cookie(root, value):
    try:
        (root / WB_COOKIE_FILE).write_text(value.strip(), encoding="utf-8")
        return True
    except Exception: return False


def load_wb_credentials(root):
    f = root / WB_CREDENTIALS_FILE
    if not f.exists(): return None, None
    login = password = None
    try:
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"): continue
            if line.startswith("login="): login = line[6:].strip().strip('"').strip("'")
            elif line.startswith("password="): password = line[9:].strip().strip('"').strip("'")
    except Exception: return None, None
    return login, password


def save_wb_credentials(root, login, password):
    try:
        (root / WB_CREDENTIALS_FILE).write_text(
            f"login={login}\npassword={password}\n", encoding="utf-8")
        return True
    except Exception: return False


def delete_wb_credentials(root):
    f = root / WB_CREDENTIALS_FILE
    if f.exists():
        try: f.unlink()
        except Exception: pass


def load_wb_processed(root):
    f = root / WB_PROCESSED_FILE
    if not f.exists(): return {}
    try: return json.loads(f.read_text(encoding="utf-8"))
    except Exception: return {}


def save_wb_processed(root, data):
    try:
        (root / WB_PROCESSED_FILE).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception: pass


def load_manual_orders(root):
    f = root / MANUAL_ORDERS_FILE
    if not f.exists(): return {}
    try: return json.loads(f.read_text(encoding="utf-8"))
    except Exception: return {}


def save_manual_orders(root, data):
    try:
        (root / MANUAL_ORDERS_FILE).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception: pass


# ============ ВНЕШНИЕ МАППИНГИ ============

def _load_external_zya_mapping(root):
    f = root / ZYA_MAPPING_FILE
    if not f.exists(): return
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(data, dict): return
    target = NAME_MAPPING.setdefault(5, {})
    for k, v in data.items():
        try:
            if isinstance(v, int):
                target[str(k).strip()] = v
            elif isinstance(v, str) and str(k).strip().isdigit():
                target[v.strip()] = int(k)
        except Exception:
            continue


def _load_external_ozon_mapping(root):
    """Читает ozon_mapping.json и мержит с OZON_MAPPING."""
    f = root / OZON_MAPPING_FILE
    if not f.exists(): return
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(data, dict): return
    for wid_key, items in data.items():
        try:
            wid = int(wid_key)
        except (TypeError, ValueError):
            continue
        if not isinstance(items, dict): continue
        target = OZON_MAPPING.setdefault(wid, {})
        for k, v in items.items():
            try:
                if isinstance(v, int) and v > 0:
                    target[str(k).strip()] = v
                elif isinstance(v, str) and str(k).strip().isdigit():
                    if int(k) > 0:
                        target[v.strip()] = int(k)
            except Exception:
                continue


# ============ ФАЙЛОВЫЕ ПАРСЕРЫ ============

def detect_file_type(path):
    """Определяет тип файла.

    Порядок:
      1. .txt                 → OZON_TXT
      2. ozon_fbs_*.xlsx      → OZON_FBS
      3. ЗЯ по имени          → ZY  («зя»/«золот» + «свод»/«заказ»)
      4. ЗЯ по листам         → ZY  (есть лист со «свод» и нет «компонент»)
      5. FBO по заголовку     → FBO (нет «Компоненты», «Артикул»+«Номенклатура»)
      6. остальное            → FBS
    """
    if path.suffix.lower() == ".txt":
        return "OZON_TXT"

    name = path.name.lower()

    if name.startswith("ozon_fbs_supply_") or name.startswith("ozon_fbs_"):
        return "OZON_FBS"

    if ("зя" in name or "золот" in name) and ("свод" in name or "заказ" in name):
        return "ZY"

    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        sheets = list(wb.sheetnames)

        first = ()
        try:
            ws = wb.active
            first = next(ws.iter_rows(min_row=1, max_row=1,
                                      values_only=True), ())
        except Exception:
            first = ()
        try:
            wb.close()
        except Exception:
            pass

        sheet_lower = [str(s).lower() for s in sheets]
        has_svod = any("свод" in s for s in sheet_lower)
        has_komp = any("компонент" in s for s in sheet_lower)

        if has_svod and not has_komp:
            return "ZY"

        if not has_komp:
            header = [str(c).strip().lower()
                      for c in first if c is not None]
            if "артикул" in header and "номенклатура" in header:
                return "FBO"

        return "FBS"
    except Exception:
        return "FBS"


def load_supply_file(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    if "Компоненты" not in wb.sheetnames:
        raise ValueError(f"Нет листа «Компоненты». Есть: {wb.sheetnames}")
    ws = wb["Компоненты"]
    header = [str(c.value or "").strip() for c in ws[1]]
    i_name = header.index("Компонент") if "Компонент" in header else 0
    i_qty  = header.index("Списать, шт.") if "Списать, шт." in header else 1
    i_art = None
    for h in header:
        if h.lower() in ("артикул компонента", "артикул"):
            i_art = header.index(h); break
    items = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row: continue
        name = row[i_name] if i_name < len(row) else None
        qty  = row[i_qty]  if i_qty  < len(row) else None
        art  = row[i_art]  if (i_art is not None and i_art < len(row)) else None
        if not name or qty in (None, 0, ""): continue
        try: q = int(qty)
        except (TypeError, ValueError): continue
        if q == 0: continue
        items.append({"name": str(name).strip(), "qty": q,
                      "article": str(art).strip() if art else "", "shk": ""})
    return items


def load_ozon_txt_file(path):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []
    lines = text.splitlines()
    items = []
    i = 0; n = len(lines)
    while i < n:
        while i < n and not lines[i].strip(): i += 1
        if i >= n: break
        name = lines[i].strip(); i += 1
        art_line = ""
        while i < n:
            cand = lines[i].strip()
            if re.search(r"SKU\s*\d+", cand, re.I):
                art_line = cand; i += 1; break
            if cand == "": i += 1; continue
            break
        if not art_line: continue
        nums_line = ""
        while i < n:
            cand = lines[i].strip()
            if not cand: i += 1; continue
            if re.fullmatch(r"[\d\s\t]+", cand):
                nums_line = cand; i += 1; break
            break
        if not nums_line: continue
        m = re.match(r"^(.+?)\s*·\s*SKU\s*(\d+)\s*$", art_line, re.I)
        if m:
            art = m.group(1).strip(); sku = m.group(2).strip()
        else:
            art = art_line.split()[0]; sku = ""
        nums = re.findall(r"\d+", nums_line)
        if not nums: continue
        sent   = int(nums[0])
        total  = int(nums[1]) if len(nums) > 1 else sent
        picked = int(nums[2]) if len(nums) > 2 else total
        if picked <= 0 or not art: continue
        mult = 1
        mm = re.search(r"\b(\d+)\s*(упаков|уп\.?\b|шт\.?\b|саше)", name.lower())
        if mm:
            try:
                v = int(mm.group(1))
                if 1 <= v <= 20: mult = v
            except ValueError: pass
        qty = picked * mult
        items.append({"name": name, "qty": qty, "article": art, "shk": sku or ""})
    return items


def load_zy_file(path):
    """Читает ЗЯ-свод. Ищет лист с «свод» в имени, иначе активный/первый."""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = None

    for sn in wb.sheetnames:
        if "свод" in sn.lower():
            ws = wb[sn]
            break

    if ws is None:
        try:
            ws = wb.active
        except Exception:
            ws = None

    if ws is None and wb.sheetnames:
        ws = wb[wb.sheetnames[0]]

    if ws is None:
        raise ValueError(f"Не найти ни одного листа. Есть: {wb.sheetnames}")

    return _parse_zy_svod(ws)


def _parse_zy_svod(ws):
    items = []
    rows = list(ws.iter_rows(values_only=True))

    header_found = False
    for row in rows:
        if not row or row[0] is None:
            continue
        a = str(row[0]).strip().lower()
        if "названия строк" in a or "наименование" in a or "название" in a:
            header_found = True
            break

    started = not header_found

    for row in rows:
        if not row or row[0] is None:
            continue
        a = str(row[0]).strip()
        low = a.lower()

        if not started:
            if "названия строк" in low or "наименование" in low or "название" in low:
                started = True
            continue

        if "общий итог" in low or low == "итог":
            break

        m = re.match(r"^(\d{8,14})\s+(.+)$", a)
        if not m:
            continue
        shk = m.group(1)
        name = m.group(2).strip()

        qty = None
        for cell in row[1:]:
            if cell is None:
                continue
            if isinstance(cell, (int, float)) and not isinstance(cell, bool):
                qty = int(cell)
                break
            s = str(cell).strip().replace("\u00a0", "").replace(" ", "")
            if s.isdigit():
                try:
                    qty = int(s)
                    break
                except ValueError:
                    continue

        if qty is None or qty == 0:
            continue

        items.append({"name": name, "qty": qty,
                      "article": "", "shk": shk})
    return items


# ============ АВТООПРЕДЕЛЕНИЕ СКЛАДА ============

def _norm_name_for_detect(s):
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s).strip().lower())


def detect_wid_by_content(items):
    """Определяет wid склада по содержимому позиций.

    items: список словарей {name, qty, article, shk}.
    Возвращает (best_wid | None, scores).

    Очки:
      артикул в WAREHOUSE_MAPPING[wid]  → +2
      ШК в SHK_MAPPING[wid]             → +3  (ШК очень точен)
      имя в NAME_MAPPING[wid]           → +2
      имя в WAREHOUSE_MAPPING[wid]      → +1 (редко, но бывает)

    Порог: best_score ≥ 3.
    """
    if not items:
        return None, {}

    scores = {w: 0 for w in WAREHOUSE_ORDER}

    for it in items:
        art = (it.get("article") or "").strip()
        name = (it.get("name") or "").strip()
        shk = (it.get("shk") or "").strip()

        # 1) Артикул в WAREHOUSE_MAPPING
        if art:
            for wid, wm in WAREHOUSE_MAPPING.items():
                if wid not in scores:
                    continue
                if art in wm:
                    scores[wid] += 2
                    break

        # 2) ШК в SHK_MAPPING
        if shk:
            for wid, sm in SHK_MAPPING.items():
                if wid not in scores:
                    continue
                if shk in sm:
                    scores[wid] += 3
                    break

        # 3) Имя в NAME_MAPPING (exact)
        if name:
            for wid, nm in NAME_MAPPING.items():
                if wid not in scores:
                    continue
                if name in nm:
                    scores[wid] += 2
                    break
            # normalized fallback
            else:
                nn = _norm_name_for_detect(name)
                if nn:
                    for wid, nm in NAME_MAPPING.items():
                        if wid not in scores:
                            continue
                        hit = False
                        for k in nm:
                            if _norm_name_for_detect(k) == nn:
                                scores[wid] += 2
                                hit = True
                                break
                        if hit:
                            break

    if not any(scores.values()):
        return None, scores

    best_wid, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score < 3:
        return None, scores
    return best_wid, scores


def detect_ozon_warehouse(file_path, min_match_ratio=0.3):
    """Совместимость со старым API. Использует общий детектор."""
    try:
        items = load_supply_file(file_path)
    except Exception:
        return None, 0, 0
    if not items:
        return None, 0, 0
    total = len(items)
    wid, scores = detect_wid_by_content(items)
    if wid is None:
        return None, 0, total
    return wid, scores.get(wid, 0), total


def detect_ozon_warehouse_detail(file_path):
    """Совместимость со старым API. Возвращает счёт по каждому складу."""
    try:
        items = load_supply_file(file_path)
    except Exception:
        return {}
    _, scores = detect_wid_by_content(items)
    return scores


# ============ CATALOG SEARCH ============

def _find_id_by_name_in_catalog(catalog, name_query):
    if not catalog or not name_query:
        return None
        
    q = re.sub(r"[^a-zа-я0-9]+", " ", name_query.lower()).strip()
    qw = set(q.split())
    # Убираем служебные слова из запроса
    qw -= {"шт", "уп", "упаковка", "упаковки", "новый", "new", "pro", "+", "for", "women"}
    
    if not qw:
        return None

    best = None
    for c in catalog:
        n = re.sub(r"[^a-zа-я0-9]+", " ", c["name"].lower()).strip()
        nw = set(n.split())
        # Убираем служебные слова из каталога
        nw -= {"zt", "бад", "гчб", "guarchibao", "шт", "уп", "упаковка", "новый", "new"}
        
        if not nw or not qw:
            continue
            
        common = qw & nw
        if not common:
            continue
            
        # Даем очки за совпадения: длинные слова важнее
        score = 0
        for word in common:
            if len(word) >= 4:
                score += 10
            else:
                score += 2
                
        # Бонус за полное вхождение
        if q in n or n in q:
            score += 20
            
        if best is None or score > best["score"]:
            best = {"id": c["id"], "score": score, "name": c["name"]}
            
    # Если набрали достаточно очков (хотя бы одно длинное слово) — берем
    return best["id"] if (best and best["score"] >= 10) else None


def nowtrack_find_sku(session_value, query, mission_id=7):
    from write_off_api import nowtrack_fetch_catalog
    catalog = nowtrack_fetch_catalog(session_value, mission_id)
    if not catalog or not query: return []
    q_norm = re.sub(r"[^a-zа-я0-9]+", " ", query.lower()).strip()
    q_words = set(q_norm.split())
    if not q_words: return []
    results = []
    for it in catalog:
        n = re.sub(r"[^a-zа-я0-9]+", " ", (it["name"] or "").lower()).strip()
        n_words = set(n.split())
        if not n_words: continue
        common = q_words & n_words
        score = len(common)
        if q_norm and q_norm in n: score += 10
        for w in q_words:
            if len(w) >= 3 and w in n: score += 1
        if score > 0:
            results.append({**it, "score": score})
    results.sort(key=lambda x: -x["score"])
    return results[:15]


# ============ ARTICLES / POSITIONS ============

def _art_variants(art):
    if not art: return []
    a = str(art).strip()
    v = [a]
    if len(a) > 1 and a[-1] in ("2", "3"):
        v.append(a[:-1])
    up = a.upper()
    for pfx in ("OZ-", "OZON-", "WB-"):
        if up.startswith(pfx): v.append(a[len(pfx):])
    for sfx in ("-OZ", "-WB"):
        if up.endswith(sfx): v.append(a[:-len(sfx)])
    return list(dict.fromkeys(v))


def _normalize_name(s):
    if not s: return ""
    return re.sub(r"\s+", " ", str(s).strip().lower())


def _match_set(wid, name):
    """Ищет имя в SETS_MAPPING[wid]."""
    sets = SETS_MAPPING.get(wid, {}) or {}
    if not sets:
        return None
    low = (name or "").lower()
    if not low:
        return None
        
    # Если в названии нет слова "набор" или "формула" — это точно не набор
    if "набор" not in low and "формула" not in low:
        return None
        
    # ⬇️⬇️⬇️ ЖЕСТКИЙ МАТЧИНГ ПО КЛЮЧЕВЫМ СЛОВАМ ⬇️⬇️⬇️
    # Плевать на слэши, скобки и опечатки. Если видим "жен" — это женский набор.
    if "жен" in low or "women" in low:
        return [(186, 1), (458, 1), (181, 1)]
        
    # Если видим "муж" — это мужской набор.
    if "муж" in low or "men" in low:
        return [(190, 1), (369, 1), (187, 1)]
    # ⬆️⬆️⬆️ КОНЕЦ ЖЕСТКОГО МАТЧИНГА ⬆️⬆️⬆️
        
    for pattern, contents in sets.items():
        if pattern.lower() in low:
            return contents
    return None


def compute_positions_for_file(file_path, ftype, wid, stocks, platform="WB", catalog=None):
    # единый пользовательский маппинг — приоритет №1
    from write_off_user_mapping import (
        lookup_by_name as _um_name,
        lookup_by_barcode as _um_bc,
        lookup_by_article as _um_art,
    )
    if platform == "OZON" or ftype == "OZON_FBS":
        art_mapping = {}
        name_mapping = OZON_MAPPING.get(wid, {})
        name_fallback = NAME_MAPPING.get(wid, {})
    else:
        art_mapping = OZON_MAPPING.get(wid, {}) if ftype == "OZON_TXT" else WAREHOUSE_MAPPING.get(wid, {})
        name_mapping = NAME_MAPPING.get(wid, {})
        name_fallback = {}
    shk_mapping = SHK_MAPPING.get(wid, {})

    try:
        if ftype == "OZON_TXT": items = load_ozon_txt_file(file_path)
        elif ftype == "ZY": items = load_zy_file(file_path)
        else: items = load_supply_file(file_path)
    except Exception as e:
        return None, f"Ошибка чтения: {e}", 0

    contents = []
    skipped = {"no_mapping": [], "no_article": [], "insufficient": [], "no_csv_row": []}
    for it in items:
        art = it.get("article", ""); name = it.get("name", ""); shk = it.get("shk", "")

        # ── НАБОР: если имя матчится по SETS_MAPPING, разворачиваем ──
        # ── НАБОР: если имя матчится по SETS_MAPPING, разворачиваем ──
        set_contents = _match_set(wid, name)
        if set_contents:
            need = abs(it["qty"])
            for sid, sqty in set_contents:
                total_qty = sqty * need
                have = None; have_after = None
                
                # ⬇️⬇️⬇️ ИЩЕМ НАЗВАНИЕ КОМПОНЕНТА В КАТАЛОГЕ ⬇️⬇️⬇️
                track_name = f"ID {sid}"
                if catalog:
                    for c in catalog:
                        if int(c.get("id", 0)) == sid:
                            track_name = c.get("name", track_name)
                            break
                
                if stocks is not None:
                    have = stocks.get(sid)
                    if have is None:
                        skipped["no_csv_row"].append(
                            {**it, "id": sid, "_set_part": True})
                        continue
                    have_after = have - total_qty
                    if have < total_qty:
                        skipped["insufficient"].append({
                            **it, "id": sid, "have": have,
                            "need": total_qty,
                            "have_after": have_after,
                            "_set_part": True,
                        })
                        continue
                contents.append({
                    "id": sid, "amount": -total_qty,
                    "_src": {**it, "_set_from": name, "_track_name": track_name}, # <-- ПЕРЕДАЕМ ИМЯ
                    "_matched_by": "набор",
                    "_have": have, "_have_after": have_after,
                })
            continue

        aid = None; matched_by = ""
        if shk and shk_mapping:
            aid = shk_mapping.get(shk)
            if aid is not None: matched_by = "штрихкод"
        # 0) пользовательский маппинг — приоритет №1
        if shk:
            _uid = _um_bc(wid, shk)
            if _uid is not None:
                aid = _uid; matched_by = "user:ШК"
        if aid is None and art:
            _uid = _um_art(wid, art)
            if _uid is not None:
                aid = _uid; matched_by = "user:артикул"
        if aid is None and name:
            _uid = _um_name(wid, name)
            if _uid is not None:
                aid = _uid; matched_by = "user:имя"
        if aid is None and art:
            for v in _art_variants(art):
                aid = art_mapping.get(v)
                if aid is not None:
                    matched_by = f"артикул {v}"; break
        if aid is None and name:
            aid = name_mapping.get(name)
            if aid is not None: matched_by = "имя (mapping)"
        if aid is None and name and name_fallback:
            aid = name_fallback.get(name)
            if aid is not None: matched_by = "имя (WB-mapping)"
        if aid is None and name and name_mapping:
            nname = _normalize_name(name)
            for k, v in name_mapping.items():
                if _normalize_name(k) == nname:
                    aid = v; matched_by = "имя (норм.)"; break
        if aid is None and catalog and name:
            dyn = _find_id_by_name_in_catalog(catalog, name)
            if dyn is not None:
                aid = dyn; matched_by = "имя (каталог)"
        if aid is None:
            skipped["no_mapping"].append({**it, "art": art or shk or "(нет)"}); continue
        need = abs(it["qty"])
        have = None; have_after = None
        if stocks is not None:
            have = stocks.get(aid)
            if have is None:
                skipped["no_csv_row"].append({**it, "id": aid}); continue
            have_after = have - need
            if have < need:
                skipped["insufficient"].append({
                    **it, "id": aid, "have": have, "need": need,
                    "have_after": have_after,
                }); continue
        contents.append({
            "id": aid, "amount": -need, "_src": it,
            "_matched_by": matched_by,
            "_have": have, "_have_after": have_after,
        })
    # ⬇️⬇️⬇️ СЛИВАЕМ ОДИНАКОВЫЕ ID В ОДНУ СТРОКУ ⬇️⬇️⬇️
    merged = {}
    for c in contents:
        cid = int(c["id"])
        if cid not in merged:
            merged[cid] = c
        else:
            # Суммируем количество
            merged[cid]["amount"] += c["amount"]
            
            # Собираем историю, откуда пришло (чтобы потом в UI показать)
            src1 = merged[cid].get("_src", {})
            src2 = c.get("_src", {})
            
            name1 = src1.get("name", "")
            name2 = src2.get("name", "")
            
            extra = list(src1.get("_extra_sources") or [])
            if name2 and name2 != name1:
                entry = f"{name2} ×{abs(c['amount'])}"
                if entry not in extra:
                    extra.append(entry)
            src1["_extra_sources"] = extra
            
            # Если один из них набор — сохраняем признак набора для подсветки
            if src2.get("_track_name") and not src1.get("_track_name"):
                src1["_track_name"] = src2["_track_name"]
            if src2.get("_set_from") and not src1.get("_set_from"):
                src1["_set_from"] = src2["_set_from"]
                
            merged[cid]["_src"] = src1

    contents = list(merged.values())
    # ⬆️⬆️⬆️ КОНЕЦ СЛИВАНИЯ ⬆️⬆️⬆️

    total = sum(abs(c["amount"]) for c in contents)
    return contents, skipped, total


# ============ INVOICE + ORDERS ============

def _invoice_base_from_filename(stem: str) -> str:
    m = re.match(r"^fbs_supply_WB-GI-(\d+)_(\d{4}-\d{2}-\d{2})", stem)
    if m: return f"{m.group(1)}_{m.group(2)}"
    m3 = re.match(r"^ozon_fbs_supply_ozls-([A-Za-z0-9]+)_(\d{4}-\d{2}-\d{2})", stem)
    if m3: return f"OZ-{m3.group(1)}_{m3.group(2)}"
    m2 = re.match(r"^(.*?)\[\d+\]$", stem)
    if m2: return m2.group(1)
    return stem


def get_orders_count(root, path, ftype=None):
    if ftype is None: ftype = detect_file_type(path)
    name = path.name
    processed = load_wb_processed(root)
    for info in processed.values():
        if info.get("file") == name:
            c = info.get("orders_count")
            if isinstance(c, int) and c > 0: return c
            return None
    manual = load_manual_orders(root)
    c = manual.get(name)
    if isinstance(c, int) and c > 0: return c
    return None


def get_marking_info(root, path, ftype=None):
    if ftype is None: ftype = detect_file_type(path)
    name = path.name
    processed = load_wb_processed(root)
    for info in processed.values():
        if info.get("file") == name:
            return {
                "errors": int(info.get("marking_errors", 0) or 0),
                "ready": info.get("marking_ready"),
                "required": info.get("marking_required"),
                "problem_orders": info.get("problem_orders") or [],
            }
    return None


def invoice_from_filename(root, path, ftype=None) -> str:
    base = _invoice_base_from_filename(path.stem)
    n = get_orders_count(root, path, ftype)
    if n is not None:
        return f"{base}[{n}]"
    return base


def sanitize_filename(name): return re.sub(r'[\\/:*?"<>|]', "_", name)


def get_next_number(folder):
    if not folder.exists(): return 1
    max_n = 0
    for f in folder.iterdir():
        if not f.is_file(): continue
        m = re.match(r"^N(\d+)\s", f.name)
        if m: max_n = max(max_n, int(m.group(1)))
    return max_n + 1


def update_summary(root, warehouse, wid, invoice, wb_file, num, contents, platform):
    today = datetime.now().strftime("%Y-%m-%d")
    summary_dir = root / "logs" / "сводный_отчет"
    summary_dir.mkdir(parents=True, exist_ok=True)
    json_path = summary_dir / f"{today}.json"
    if json_path.exists():
        try: data = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception: data = {"date": today, "entries": []}
    else: data = {"date": today, "entries": []}
    entry = {"time": datetime.now().strftime("%H:%M:%S"),
             "warehouse_id": wid, "warehouse": warehouse["full_name"],
             "platform": platform, "invoice": invoice,
             "wb_file": wb_file.name if wb_file else "manual", "num": num,
             "items": [{"id": c["id"], "name": c["_src"]["name"], "amount": c["amount"]} for c in contents],
             "total_items": len(contents),
             "total_units": sum(abs(c["amount"]) for c in contents)}
    data["entries"].append(entry)
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (summary_dir / f"{today}.txt").write_text(build_text_report(data), encoding="utf-8")
    return data


def build_text_report(data):
    date_human = datetime.strptime(data["date"], "%Y-%m-%d").strftime("%d.%m.%Y")
    lines = ["=" * 72, f"  СВОДНЫЙ ОТЧЁТ ЗА {date_human}", "=" * 72, ""]
    if not data["entries"]:
        lines.append("  (нет записей)"); return "\n".join(lines)
    for i, e in enumerate(data["entries"], 1):
        plat = e.get("platform", "WB")
        lines.append(f"#{i}  [{e['time']}]  {plat}  {e['warehouse']}  —  {e['invoice']}")
        lines.append(f"     Файл: {e['wb_file']}")
        lines.append(f"     Позиций: {e['total_items']},  единиц: {e['total_units']}")
        lines.append("")
        for it in e["items"]:
            lines.append(f"       ID {it['id']:<5} {it['amount']:>5}   {it['name']}")
        lines.append("       " + "-" * 55)
        lines.append(f"       Итого: {e['total_items']} позиций, {e['total_units']} единиц")
        lines.append(""); lines.append("")
    by_wh = {}; order = []
    for e in data["entries"]:
        wn = e["warehouse"]
        if wn not in by_wh: by_wh[wn] = {"parties": 0, "items": 0, "units": 0}; order.append(wn)
        by_wh[wn]["parties"] += 1
        by_wh[wn]["items"] += e["total_items"]
        by_wh[wn]["units"] += e["total_units"]
    gp = gi = gu = 0
    lines += ["=" * 72, "  ИТОГИ ПО СКЛАДАМ", "=" * 72]
    for wn in order:
        s = by_wh[wn]
        lines.append(f"  {wn:<20} партий: {s['parties']:>3}   позиций: {s['items']:>4}   единиц: {s['units']:>5}")
        gp += s["parties"]; gi += s["items"]; gu += s["units"]
    lines.append("  " + "-" * 62)
    lines.append(f"  {'ВСЕГО':<20} партий: {gp:>3}   позиций: {gi:>4}   единиц: {gu:>5}")
    lines.append("=" * 72)
    return "\n".join(lines)