# -*- coding: utf-8 -*-
"""AuditMixin: Автоматический аудит остатков (поиск неучтенных движений)."""
import json
import threading
from datetime import datetime
from pathlib import Path
import flet as ft

from write_off_data import WAREHOUSES
from write_off_api import nowtrack_fetch_catalog
from flet_theme import (
    TEXT, TEXT_DIM, TEXT_FAINT, INDIGO, EMERALD, TEAL, SKY, AMBER, ROSE,
    ALIGN_C, wo, glass, glass_btn, gradient_btn, dark_text_button
)


class AuditMixin:

    def _get_audit_state(self):
        path = self.root_dir / "audit_state.json"
        if not path.exists():
            return {"baseline_time": None, "baseline_stock": {}}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {"baseline_time": None, "baseline_stock": {}}

    def _save_audit_state(self, state):
        path = self.root_dir / "audit_state.json"
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def build_audit_body(self):
        if not hasattr(self, "audit_state"):
            self.audit_state = self._get_audit_state()
        if not hasattr(self, "audit_diffs"):
            self.audit_diffs = []
        if not hasattr(self, "audit_current_stock"):
            self.audit_current_stock = None

        baseline_time = self.audit_state.get("baseline_time")
        
        if not baseline_time:
            # Нет базового снапшота
            content = ft.Column([
                ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE, size=64, color=EMERALD),
                ft.Text("Аудит не запущен", size=20, weight=ft.FontWeight.W_600, color=TEXT),
                ft.Text("Нажмите «Начать аудит», чтобы зафиксировать текущие остатки.\n"
                        "Программа запомнит их и будет автоматически учитывать все ваши списания, приёмки и ревизии.",
                        size=12, color=TEXT_DIM, text_align=ft.TextAlign.CENTER),
                ft.Container(height=10),
                gradient_btn("▶ Начать аудит (Базовый снапшот)", ft.Icons.PLAY_ARROW, 
                             self.on_audit_start, colors=[EMERALD, TEAL], glow=EMERALD)
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10)
            return [glass(ft.Container(content=content, height=400, alignment=ALIGN_C))]

        # Аудит запущен
        header = ft.Row([
            ft.Column([
                ft.Text("Автоматический аудит остатков", size=20, weight=ft.FontWeight.W_600, color=TEXT),
                ft.Text(f"Базовый снапшот снят: {baseline_time}. Движения по логам учитываются.", size=12, color=TEXT_DIM),
            ], spacing=2, tight=True),
            ft.Container(expand=True),
            glass_btn("Сбросить аудит", ft.Icons.RESTART_ALT, self.on_audit_reset),
            gradient_btn("Проверить расхождения", ft.Icons.FACT_CHECK,
                         self.on_audit_check, colors=[SKY, "#0ea5e9"], glow=SKY),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER)

        if self.audit_diffs:
            # Есть расхождения
            diff_rows = []
            for d in self.audit_diffs:
                wid = d["wid"]
                wh = WAREHOUSES.get(wid, {"emoji": "?"})
                color = ROSE if d["diff"] < 0 else EMERALD

                diff_rows.append(ft.Container(
                    content=ft.Row([
                        ft.Text(wh.get("emoji", "?"), size=16),
                        ft.Text(f"ID: {d['id']}", size=12, color=TEXT, width=70, weight=ft.FontWeight.W_600),
                        ft.Text(d['name'][:60], size=12, color=TEXT, expand=True),
                        ft.Text(f"Ожидалось: {d['expected']}", size=12, color=TEXT_DIM, width=110),
                        ft.Text(f"По факту: {d['actual']}", size=12, color=TEXT_DIM, width=110),
                        ft.Text(f"{d['diff']:+d} шт", size=12, color=color, weight=ft.FontWeight.BOLD, width=70),
                    ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=10, bgcolor=wo(0.03, "white"),
                    border=ft.Border.all(1, wo(0.10, color)),
                    border_radius=10
                ))

            content = ft.Column([
                ft.Container(
                    content=ft.Column([
                        ft.Text("⚠️ Обнаружены неучтенные движения", size=14, color=AMBER, weight=ft.FontWeight.W_600),
                        ft.Text("Разница между ожидаемым остатком (База + логи программы) и фактическим в Nowtrack.", size=11, color=TEXT_DIM),
                    ], spacing=4)
                ),
                ft.Container(height=6),
                ft.Column(diff_rows, spacing=6, scroll=ft.ScrollMode.AUTO, height=440),
                ft.Container(height=6),
                ft.Row([
                    ft.Text("Если это FBO или ручные списания — жмите «Принять факт».", size=11, color=TEXT_FAINT),
                    ft.Container(expand=True),
                    gradient_btn("✅ Принять факт (Сбросить разницу)", ft.Icons.CHECK, 
                                 self.on_audit_accept, colors=[EMERALD, TEAL], glow=EMERALD),
                ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
            ], spacing=10)
            return [glass(header), glass(content)]

        else:
            # Расхождений нет
            content = ft.Column([
                ft.Icon(ft.Icons.SEARCH, size=64, color=TEXT_FAINT),
                ft.Text("Нажмите «Проверить расхождения»", size=16, color=TEXT_DIM),
                ft.Text("Программа сравнит текущие остатки в Nowtrack\nс базовыми остатками + ваши движения по логам.", 
                        size=12, color=TEXT_FAINT, text_align=ft.TextAlign.CENTER)
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10)
            return [glass(header), glass(ft.Container(content=content, height=300, alignment=ALIGN_C))]

    def on_audit_start(self):
        self._fetch_stock_and_update("start")

    def on_audit_reset(self):
        self.audit_state = {"baseline_time": None, "baseline_stock": {}}
        self._save_audit_state(self.audit_state)
        self.audit_diffs = []
        self.set_status("Аудит сброшен", AMBER)
        self.rebuild()

    def on_audit_check(self):
        self._fetch_stock_and_update("check")

    def on_audit_accept(self):
        self.audit_state["baseline_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.audit_state["baseline_stock"] = self.audit_current_stock
        self._save_audit_state(self.audit_state)
        self.audit_diffs = []
        self.audit_current_stock = None
        self.set_status("Фактические остатки приняты. База обновлена.", EMERALD)
        self.rebuild()

    def _fetch_stock_and_update(self, mode):
        if not self.session_ok():
            self.set_status("Нет сессии", ROSE)
            return

        self.set_status("Скачиваю актуальные остатки...", INDIGO)
        self.page.run_task(self._set_progress, True)

        def worker():
            current_stock = {}
            try:
                for wid in (9, 7, 8):
                    cat = nowtrack_fetch_catalog(self.session, wid)
                    current_stock[str(wid)] = {
                        str(it["id"]): {"name": it.get("name", ""), "amount": int(it.get("amount") or 0)}
                        for it in cat if "id" in it
                    }
            except Exception as e:
                self.page.run_task(self._async_status, f"Ошибка API: {e}", ROSE)
                self.page.run_task(self._set_progress, False)
                return

            self.audit_current_stock = current_stock

            if mode == "start":
                self.audit_state["baseline_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.audit_state["baseline_stock"] = current_stock
                self._save_audit_state(self.audit_state)
                self.page.run_task(self._async_status, "Базовый снапшот создан!", EMERALD)
                self.page.run_task(self._set_progress, False)
                self.page.run_task(self._after_audit_action)
                return

            # mode == "check"
            baseline_time = self.audit_state.get("baseline_time")
            baseline_stock = self.audit_state.get("baseline_stock", {})

            try:
                since_dt = datetime.strptime(baseline_time, "%Y-%m-%d %H:%M:%S")
            except Exception:
                self.page.run_task(self._async_status, "Ошибка формата даты базы", ROSE)
                self.page.run_task(self._set_progress, False)
                return

            # Собираем движения из логов
            known_moves = self._collect_known_movements(since_dt)

            self.audit_diffs = []

            for wid in (9, 7, 8):
                wid_str = str(wid)
                base_items = baseline_stock.get(wid_str, {})
                curr_items = current_stock.get(wid_str, {})
                moves = known_moves.get(wid_str, {})

                all_ids = set(base_items.keys()) | set(curr_items.keys()) | set(moves.keys())

                for iid_str in all_ids:
                    b_qty = base_items.get(iid_str, {}).get("amount", 0)
                    c_qty = curr_items.get(iid_str, {}).get("amount", 0)
                    move_qty = moves.get(iid_str, 0)
                    
                    expected_qty = b_qty + move_qty
                    diff = c_qty - expected_qty

                    if diff != 0:
                        name = curr_items.get(iid_str, {}).get("name") or base_items.get(iid_str, {}).get("name") or f"ID {iid_str}"
                        self.audit_diffs.append({
                            "wid": wid,
                            "id": int(iid_str),
                            "name": name,
                            "expected": expected_qty,
                            "actual": c_qty,
                            "diff": diff
                        })

            if not self.audit_diffs:
                self.page.run_task(self._async_status, "Всё идеально, расхождений нет!", EMERALD)
            else:
                self.page.run_task(self._async_status, f"Найдено расхождений: {len(self.audit_diffs)}", AMBER)
                
            self.page.run_task(self._set_progress, False)
            self.page.run_task(self._after_audit_action)

        threading.Thread(target=worker, daemon=True).start()

    async def _after_audit_action(self):
        self.rebuild()

    def _collect_known_movements(self, since_dt):
        movements = {}
        
        def add_move(wid, iid, amount):
            wid_dict = movements.setdefault(wid, {})
            wid_dict[iid] = wid_dict.get(iid, 0) + amount

        logs_dir = self.root_dir / "logs"
        if not logs_dir.exists():
            return movements

        for f in logs_dir.rglob("*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                created_at = data.get("created_at")
                if not created_at: 
                    continue
                
                dt = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
                if dt <= since_dt: 
                    continue

                wid = data.get("wid")
                if not wid: 
                    continue

                wid_str = str(wid)
                kind = data.get("kind")
                
                if kind == "receipt":
                    for item in data.get("contents", []):
                        add_move(wid_str, str(item["id"]), int(item["amount"]))
                elif kind == "revision":
                    for item in data.get("write_off", []):
                        add_move(wid_str, str(item["id"]), int(item["amount"]))
                    for item in data.get("receipt", []):
                        add_move(wid_str, str(item["id"]), int(item["amount"]))
                else:
                    payload = data.get("payload", {})
                    if payload and payload.get("contents"):
                        for item in payload["contents"]:
                            add_move(wid_str, str(item["id"]), int(item["amount"]))
            except Exception:
                pass
                
        return movements