"""Uji transport MQTT: pemetaan JSON dan simulator tanpa broker."""
import time

import pytest

from app.config import urai_mqtt_url
from app.services.mqtt_service import (MqttService, susun_perintah,
                                       urai_ack, urai_event)


def _tunggu(syarat, batas=3.0, jeda=0.02):
    akhir = time.monotonic() + batas
    while time.monotonic() < akhir:
        if syarat():
            return True
        time.sleep(jeda)
    return False


# ------------------------------------------------------------ perintah
def test_perintah_teks_lama_jadi_json():
    assert susun_perintah("UNLOCK") == {"cmd": "unlock", "ms": 2000}
    assert susun_perintah("unlock 2500") == {"cmd": "unlock", "ms": 2500}
    assert susun_perintah("LOCK") == {"cmd": "lock"}
    assert susun_perintah("LIGHT ON") == {"cmd": "light", "state": "on"}
    assert susun_perintah("LIGHT OFF") == {"cmd": "light", "state": "off"}
    assert susun_perintah("STATUS") == {"cmd": "status"}
    assert susun_perintah("CAL") == {"cmd": "cal"}
    assert susun_perintah("PING") == {"cmd": "ping"}
    assert susun_perintah("  ") is None


def test_perintah_tak_dikenal_diteruskan_mentah():
    assert susun_perintah("FOO BAR") == {"cmd": "raw", "line": "FOO BAR"}


def test_perintah_lcd_menjaga_kapitalisasi_dan_batas_16():
    from app.services.mqtt_service import _PerangkatMock

    assert susun_perintah("LCD Loker: ADA PAKET|Ambil: RFID/OTP") == {
        "cmd": "lcd",
        "line1": "Loker: ADA PAKET",
        "line2": "Ambil: RFID/OTP",
    }
    assert susun_perintah("lcd Baris Satu Lebih Panjang|Baris Dua Panjang Sekali") == {
        "cmd": "lcd",
        "line1": "Baris Satu Lebih",
        "line2": "Baris Dua Panjan",
    }
    assert susun_perintah("LCD Hanya Satu Baris") == {
        "cmd": "lcd",
        "line1": "Hanya Satu Baris",
        "line2": "",
    }

    alat = _PerangkatMock(terbit=lambda *a: None)
    alat.tulis({"cmd": "lcd", "line1": "Loker: ADA PAKET", "line2": "Ambil: RFID/OTP"})
    assert alat.lcd == ("Loker: ADA PAKET", "Ambil: RFID/OTP")
    assert all(data.get("type") != "err" for _, data in alat.poll())


# ------------------------------------------------------------ event
def test_event_json_jadi_jenis_internal():
    assert urai_event({"type": "door", "state": "CLOSED"}) == (
        "DOOR", {"state": "closed"})
    assert urai_event({"type": "lock", "state": "locked"}) == (
        "LOCK", {"state": "locked"})
    assert urai_event({"type": "object", "state": "present"}) == (
        "OBJECT", {"state": "present"})
    assert urai_event({"type": "light", "state": "on"}) == (
        "LIGHT", {"state": "on"})
    assert urai_event({"type": "button", "state": "press"}) == (
        "BUTTON", {"state": "press"})
    assert urai_event({"type": "solenoid", "state": "on", "ms": 2000}) == (
        "SOLENOID", {"state": "on", "ms": 2000})


def test_event_dist_rfid_alert():
    assert urai_event({"type": "dist", "cm": "12.5"}) == ("DIST", {"cm": 12.5})
    assert urai_event({"type": "rfid", "uid": "a1b2c3d4"}) == (
        "RFID", {"uid": "A1B2C3D4"})
    assert urai_event({"type": "alert", "kind": "door_forced"}) == (
        "ALERT", {"kind": "DOOR_FORCED"})
    assert urai_event({"type": "dist"}) == ("DIST", {"cm": None})
    assert urai_event({"type": "rfid", "uid": ""}) == (None, None)


def test_event_rusak_tidak_melempar_eksepsi():
    assert urai_event({"type": "ngawur"})[0] == "EVT_TAK_DIKENAL"
    assert urai_event({"state": "on"})[0] == "EVT_TAK_DIKENAL"
    assert urai_event({"type": "door"})[0] == "EVT_TAK_DIKENAL"
    assert urai_event("bukan dict")[0] == "EVT_TAK_DIKENAL"


def test_skenario_paket_diawali_tombol():
    """Simulator mengikuti alur nyata: status, tombol, baru paket."""
    from app.services.mqtt_service import _PerangkatMock

    alat = _PerangkatMock(terbit=lambda *a: None)
    assert alat.skenario("paket_valid")
    alat._mulai -= 10          # lepas semua event yang ditunda
    pesan = alat.poll()
    assert pesan[0][0] == "status"
    jenis = [d.get("type") for t, d in pesan if t == "event"]
    assert jenis[:2] == ["button", "object"]


# ------------------------------------------------------------ ack
def test_ack_json():
    assert urai_ack({"type": "pong"}) == ("PONG", {})
    jenis, payload = urai_ack({"type": "ok", "for": "cal", "baseline": 25.0})
    assert jenis == "OK"
    assert payload["baseline"] == 25.0
    assert urai_ack({"type": "err", "msg": "gagal"}) == ("ERR", {"teks": "gagal"})
    assert urai_ack({"type": "ngawur"}) == (None, None)


# ------------------------------------------------------------ simulator
def test_simulator_json_menghasilkan_status_dan_event(app):
    svc = app.extensions["hardware"]
    assert isinstance(svc, MqttService)
    assert svc.mode == "mock"

    svc.mulai()
    try:
        assert _tunggu(lambda: svc.terhubung)
        assert _tunggu(lambda: svc.snapshot()["baseline"] == 30.0)

        assert svc.skenario("paket_valid") is True
        assert _tunggu(lambda: svc.hint() is not None)
        assert _tunggu(lambda: svc.snapshot()["door"] == "closed"
                       and svc.snapshot()["lock"] == "locked"
                       and svc.snapshot()["object"] == "present")
        assert svc.snapshot()["object"] == "present"
    finally:
        svc.berhenti()


def test_simulator_menjawab_perintah(app):
    svc = app.extensions["hardware"]
    svc.mulai()
    try:
        assert _tunggu(lambda: svc.terhubung)
        assert svc.request("PING", timeout=2) == {}
        hasil = svc.request("CAL", timeout=2)
        assert hasil is not None and hasil["baseline"] == 30.0
    finally:
        svc.berhenti()


def test_backend_tidak_menganggap_perangkat_online_tanpa_pesan(app):
    """Regresi: backend tidak boleh publish topik online milik ESP32 sendiri."""
    svc = MqttService(app.extensions["locker"].cfg, lambda *a: None, mock=False)
    svc._klien_terhubung = True
    svc._perbarui_terhubung()
    assert svc.terhubung is False          # belum ada bukti perangkat hidup

    svc._tangani_pesan("online", {"online": True})
    assert svc.terhubung is True

    svc._tangani_pesan("online", {"online": False})
    assert svc.terhubung is False


def test_skenario_ditolak_di_mode_broker_nyata(app):
    svc = MqttService(app.extensions["locker"].cfg, lambda *a: None, mock=False)
    assert svc.skenario("paket_valid") is False


# ------------------------------------------------------------ satu baris MQTT_URL
def test_mqtt_url_kosong_pakai_variabel_terpisah():
    assert urai_mqtt_url("") == {}


def test_mqtt_url_tcp_tanpa_dan_dengan_port():
    assert urai_mqtt_url("mqtt://broker.contoh") == {
        "host": "broker.contoh", "port": 1883, "transport": "tcp", "tls": False}
    hasil = urai_mqtt_url("mqtt://broker.contoh:1884")
    assert hasil["port"] == 1884


def test_mqtt_url_tls_membaca_user_dan_password():
    hasil = urai_mqtt_url("mqtts://budi:p%40ss@broker.contoh")
    assert hasil["port"] == 8883 and hasil["tls"] is True
    assert hasil["username"] == "budi" and hasil["password"] == "p@ss"


def test_mqtt_url_websocket_dan_path():
    hasil = urai_mqtt_url("wss://broker.contoh/mqtt")
    assert hasil["transport"] == "websockets" and hasil["tls"] is True
    assert hasil["port"] == 443 and hasil["path"] == "/mqtt"
    hasil = urai_mqtt_url("ws://broker.contoh:8080/ws")
    assert hasil["port"] == 8080 and hasil["tls"] is False
    assert hasil["path"] == "/ws"


def test_mqtt_url_skema_salah_ditolak():
    with pytest.raises(ValueError):
        urai_mqtt_url("http://broker.contoh")


# ------------------------------------------------------------ TLS / WebSocket
class _CfgUji:
    MQTT_TOPIC_PREFIX = "smartlocker"
    MQTT_DEVICE_ID = "locker01"
    MQTT_QOS = 1
    MQTT_KEEPALIVE = 30
    MQTT_RECONNECT_DETIK = 3
    MQTT_HOST = "broker.contoh"
    MQTT_PORT = 443
    MQTT_CLIENT_ID = ""
    MQTT_USERNAME = ""
    MQTT_PASSWORD = ""
    MQTT_TRANSPORT = "websockets"
    MQTT_TLS = True
    MQTT_WS_PATH = "/mqtt"
    HARDWARE_MODE = "mqtt"


def test_klien_mqtt_websocket_dan_tls(monkeypatch):
    import paho.mqtt.client as mqtt

    jejak = {}

    class KlienPalsu:
        def __init__(self, *a, **kw):
            jejak["kw"] = kw

        def ws_set_options(self, **kw):
            jejak["ws"] = kw

        def tls_set(self):
            jejak["tls"] = True

        def __getattr__(self, nama):
            return lambda *a, **kw: None

    monkeypatch.setattr(mqtt, "Client", KlienPalsu)
    svc = MqttService(_CfgUji, lambda *a: None, mock=False)
    svc._buat_klien()

    assert jejak["kw"]["transport"] == "websockets"
    assert jejak["ws"]["path"] == "/mqtt"
    assert jejak["tls"] is True
    assert svc.info()["sambungan"] == "websockets+tls"
