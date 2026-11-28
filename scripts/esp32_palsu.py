"""ESP32 palsu untuk uji MQTT tanpa hardware.

Menyamar sebagai perangkat `MQTT_DEVICE_ID` (default locker01): publish
online+status, lalu menjawab perintah dari backend seperti firmware asli.
Jalankan di terminal kedua saat `python run.py` sudah jalan:

    python scripts/esp32_palsu.py

Ctrl+C = publish online:false (sama seperti LWT firmware).
"""
import json
import logging
import sys
import threading
from pathlib import Path

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import Config

log = logging.getLogger("esp32-palsu")
TOPIK = f"{Config.MQTT_TOPIC_PREFIX}/{Config.MQTT_DEVICE_ID}"
kondisi = {"door": "closed", "lock": "locked", "solenoid": "off",
           "object": "empty", "light": "off", "dist": None, "baseline": 30.0}


def kirim(klien, akhiran, data, retain=False):
    return klien.publish(f"{TOPIK}/{akhiran}", json.dumps(data),
                         qos=1, retain=retain)


def kirim_status(klien):
    kirim(klien, "status", kondisi, retain=True)


def tutup_solenoid(klien):
    kondisi["solenoid"] = "off"
    kirim(klien, "event", {"type": "solenoid", "state": "off"})
    kirim_status(klien)


def saat_connect(klien, *a):
    log.info("tersambung ke %s:%s sebagai %s-esp32-palsu", Config.MQTT_HOST,
             Config.MQTT_PORT, Config.MQTT_DEVICE_ID)
    klien.subscribe(f"{TOPIK}/cmd", qos=1)
    kirim(klien, "online", {"online": True}, retain=True)
    kirim_status(klien)


def saat_pesan(klien, userdata, msg):
    try:
        perintah = json.loads(msg.payload)
    except ValueError:
        kirim(klien, "ack", {"type": "err", "msg": "payload bukan JSON"})
        return

    cmd = perintah.get("cmd")
    log.info("perintah: %s", cmd)
    if cmd == "unlock":
        ms = int(perintah.get("ms") or 2000)
        kondisi["solenoid"] = "on"
        kirim(klien, "event", {"type": "solenoid", "state": "on", "ms": ms})
        threading.Timer(ms / 1000, tutup_solenoid, args=(klien,)).start()
    elif cmd == "lock":
        kondisi["solenoid"] = "off"
        kirim(klien, "event", {"type": "solenoid", "state": "off"})
    elif cmd == "light":
        kondisi["light"] = perintah.get("state") or "on"
        kirim(klien, "event", {"type": "light", "state": kondisi["light"]})
    elif cmd == "cal":
        kondisi["baseline"] = 30.0
        kirim(klien, "ack", {"type": "ok", "for": "cal", "baseline": 30.0})
    elif cmd == "ping":
        kirim(klien, "ack", {"type": "pong"})
    elif cmd != "status":
        kirim(klien, "ack", {"type": "err", "msg": "perintah tidak dikenal"})
    kirim_status(klien)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    websocket = Config.MQTT_TRANSPORT == "websockets"
    klien = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                        client_id=f"{Config.MQTT_DEVICE_ID}-esp32-palsu",
                        transport="websockets" if websocket else "tcp")
    if websocket:
        klien.ws_set_options(path=Config.MQTT_WS_PATH or "/mqtt")
    if Config.MQTT_TLS:
        klien.tls_set()
    if Config.MQTT_USERNAME:
        klien.username_pw_set(Config.MQTT_USERNAME, Config.MQTT_PASSWORD or None)
    klien.on_connect = saat_connect
    klien.on_message = saat_pesan
    klien.connect(Config.MQTT_HOST, Config.MQTT_PORT, 30)
    try:
        klien.loop_forever()
    except KeyboardInterrupt:
        klien.loop_start()
        kirim(klien, "online", {"online": False}, retain=True).wait_for_publish(2)
        klien.disconnect()
        klien.loop_stop()
        log.info("berhenti, online:false dikirim")


if __name__ == "__main__":
    main()
