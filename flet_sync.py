# -*- coding: utf-8 -*-
"""MQTT-синхронизация между ПК.

Один ПК публикует событие (списание/приёмка/ревизия/обновление маппинга),
другие мгновенно его видят через тост и обновляют UI.
"""
import json
import threading
import time
from pathlib import Path

try:
    import paho.mqtt.client as mqtt
    HAS_MQTT = True
except ImportError:
    HAS_MQTT = False


# ── Настройки ─────────────────────────────────────────────
# Придумай свой префикс — никому не показывай.
# Все ПК должны использовать ОДИН И ТОТ ЖЕ префикс.
BROKER_HOST = "broker.hivemq.com"
BROKER_PORT = 1883
TOPIC_PREFIX = "wb_gchb_2026_x7k9m2"
TOPIC_ALL = f"{TOPIC_PREFIX}/#"          # подписка на всё
KEEPALIVE = 30
DEBUG_ECHO = True
# Показывать системные уведомления Windows (как Telegram)?
SHOW_SYSTEM_TOASTS = True


def _event_topic(kind: str) -> str:
    return f"{TOPIC_PREFIX}/{kind}"


def _host_id() -> str:
    """Имя этого ПК — попадает в события, чтобы знать кто прислал."""
    import socket, os
    try:
        return os.environ.get("COMPUTERNAME") or socket.gethostname() or "?"
    except Exception:
        return "?"


class MqttSync:
    def __init__(self, app):
        self.app = app
        self.client = None
        self.connected = False
        self.host = _host_id()
        self._events: list = []          # последние 50 событий
        self._lock = threading.Lock()

    # ── Публичное API ─────────────────────────────────────

    def start(self):
        """Запуск при инициализации приложения."""
        if not HAS_MQTT:
            print("[mqtt] paho-mqtt не установлен, синхронизация выключена")
            return
        try:
            client = mqtt.Client(client_id=f"wb_{self.host}_{int(time.time())}")
            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.on_message = self._on_message
            client.connect_async(BROKER_HOST, BROKER_PORT, KEEPALIVE)
            client.loop_start()
            self.client = client
            print(f"[mqtt] подключение к {BROKER_HOST}:{BROKER_PORT}")
        except Exception as e:
            print(f"[mqtt] ошибка старта: {e}")

    def stop(self):
        if self.client:
            try:
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:
                pass

    def publish(self, kind: str, payload: dict):
        """Отправить событие всем ПК. kind: writeoff, receipt, revision,
        mapping, session, message."""
        if not self.client or not self.connected:
            return False
        try:
            data = {
                "from": self.host,
                "ts": time.time(),
                "payload": payload,
            }
            self.client.publish(_event_topic(kind),
                                json.dumps(data, ensure_ascii=False),
                                qos=1)
            return True
        except Exception as e:
            print(f"[mqtt] publish: {e}")
            return False

    def recent_events(self, limit=20):
        with self._lock:
            return list(self._events[-limit:])

    # ── Колбэки MQTT ──────────────────────────────────────

    def _on_connect(self, client, userdata, flags, rc):
        self.connected = (rc == 0)
        if self.connected:
            print(f"[mqtt] ✓ подключён как {self.host}")
            try:
                client.subscribe(TOPIC_ALL, qos=1)
            except Exception as e:
                print(f"[mqtt] subscribe: {e}")
        else:
            print(f"[mqtt] rc={rc}")

    def _on_disconnect(self, client, userdata, rc):
        self.connected = False
        print(f"[mqtt] отключён (rc={rc})")

    def _on_message(self, client, userdata, msg):
        """Пришло событие от другого ПК."""
        try:
            data = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            return
        if data.get("from") == self.host and not DEBUG_ECHO:
            return  # свои сообщения игнорируем

        # topic = wb_xxx/writeoff  →  kind = writeoff
        kind = (msg.topic or "").split("/")[-1]
        data["kind"] = kind

        with self._lock:
            self._events.append(data)
            if len(self._events) > 50:
                self._events = self._events[-50:]

        # Обновление UI должно быть в главном потоке Flet
        try:
            self.app.page.run_task(self._handle_event, data)
        except Exception as e:
            print(f"[mqtt] run_task: {e}")

    async def _handle_event(self, data):
        """Показать системный тост + обновить UI."""
        import asyncio
        await asyncio.sleep(0)

        kind = data.get("kind")
        src = data.get("from", "?")
        p = data.get("payload") or {}

        # Формируем заголовок и текст уведомления
        title = None
        msg = None
        ui_text = None
        ui_color = "#94A3B8"

        try:
            if kind == "writeoff":
                title = f"🟢 Списание · {src}"
                msg = (f"{p.get('invoice','?')}\n"
                       f"{p.get('items',0)} поз / {p.get('units',0)} шт · "
                       f"{p.get('warehouse','')}")
                ui_text = (f"ПК {src}: списано {p.get('invoice','?')} · "
                           f"{p.get('items',0)} поз / {p.get('units',0)} шт")
                ui_color = "#10B981"
            elif kind == "receipt":
                title = f"🔵 Приёмка · {src}"
                msg = (f"{p.get('invoice','?')}\n"
                       f"{p.get('items',0)} поз")
                ui_text = (f"ПК {src}: приёмка {p.get('invoice','?')} · "
                           f"{p.get('items',0)} поз")
                ui_color = "#60A5FA"
            elif kind == "revision":
                title = f"🟡 Ревизия · {src}"
                msg = f"{p.get('invoice','?')}"
                ui_text = f"ПК {src}: выравнивание {p.get('invoice','?')}"
                ui_color = "#FBBF24"
            elif kind == "mapping":
                title = f"🟣 Маппинг · {src}"
                msg = (f"склад {p.get('wid','?')} · "
                       f"{p.get('action','?')} {p.get('id', p.get('key',''))}")
                ui_text = f"ПК {src}: обновлён маппинг ({p.get('wid','?')})"
                ui_color = "#A78BFA"
                try:
                    from write_off_user_mapping import load as um_load
                    um_load(self.app.root_dir)
                except Exception:
                    pass
            elif kind == "session":
                title = f"🔑 Сессия · {src}"
                msg = "обновлена"
                ui_text = f"ПК {src}: обновлена сессия"
                ui_color = "#60A5FA"
                try:
                    from write_off_utils import load_session_from_file
                    self.app.session = load_session_from_file(self.app.root_dir)
                    self.app.invalidate_session()
                except Exception:
                    pass
            elif kind == "message":
                title = f"💬 Сообщение · {src}"
                msg = p.get("text", "?")
                ui_text = f"ПК {src}: {p.get('text','?')}"
                ui_color = "#FBBF24"
            else:
                title = f"📣 {src}"
                msg = str(kind)
                ui_text = f"ПК {src}: {kind}"
        except Exception as e:
            print(f"[mqtt] handle build: {e}")
            return

        # 1) Системный тост
        if title and msg:
            try:
                from flet_popup import show as popup_show
                kind_map = {
                    "writeoff": "success",
                    "receipt":  "info",
                    "revision": "warning",
                    "mapping":  "info",
                    "session":  "info",
                    "message":  "warning",
                }
                popup_show(title, msg,
                           kind=kind_map.get(kind, "info"),
                           duration_ms=6000,
                           sound=True)
            except Exception as e:
                print(f"[mqtt] popup: {e}")

        # 2) Обновление UI
        try:
            if ui_text:
                self.app.set_status(ui_text, ui_color)
            self.app.rebuild()
        except Exception as e:
            print(f"[mqtt] ui: {e}")


# ── Глобальный экземпляр ─────────────────────────────────
_INSTANCE: MqttSync | None = None


def get_sync() -> MqttSync | None:
    return _INSTANCE


def install(app) -> MqttSync:
    """Вызывается один раз при старте приложения."""
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    _INSTANCE = MqttSync(app)
    _INSTANCE.start()
    return _INSTANCE