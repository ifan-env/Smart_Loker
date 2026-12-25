"""Jembatan MQTT ke ESP32.

Transport ini menggantikan USB serial untuk mode hardware nyata, tetapi
memakai API yang **sama** dengan :class:`SerialService` (``send``, ``request``,
``snapshot``, ``hint``, ``skenario``, ``info``). Dengan begitu ``locker_service``
dan route tidak perlu tahu transport apa yang dipakai.

Protokol di kawat berupa JSON, satu dokumen per pesan:

  laptop -> ESP32  <prefix>/cmd     {"cmd":"unlock","ms":2000}
  ESP32 -> laptop  <prefix>/event   {"type":"door","state":"closed","ts":...}
  ESP32 -> laptop  <prefix>/status  {...}            (retained)
  ESP32 -> laptop  <prefix>/ack     {"type":"ok","for":"cal","baseline":25.0}
  ESP32 -> laptop  <prefix>/online  {"online":true}  (retained + LWT)

``<prefix>`` = ``MQTT_TOPIC_PREFIX/MQTT_DEVICE_ID``.

Mode ``mock`` menjalankan simulator ESP32 di dalam proses (tanpa broker),
menghasilkan dokumen JSON yang sama, jadi seluruh alur state machine dan
tombol skenario admin tetap bisa diuji tanpa hardware.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from collections import deque

log = logging.getLogger(__name__)

_SENSOR_AWAL = {
    "door": "open",
    "lock": "released",
    "solenoid": "off",
    "dist": None,
    "baseline": None,
    "object": "empty",
    "light": "off",
}

# Tipe event JSON -> jenis event internal (sama dengan parser serial).
_JENIS_EVENT = {
    "door": "DOOR",
    "lock": "LOCK",
    "object": "OBJECT",
    "light": "LIGHT",
    "solenoid": "SOLENOID",
    "button": "BUTTON",
}


# =====================================================================
# Fungsi murni (bisa diuji tanpa broker / thread)
# =====================================================================
def susun_perintah(perintah: str) -> dict | None:
    """Ubah perintah teks lama ('UNLOCK 2000') menjadi dokumen JSON.

    ``locker_service`` sengaja tetap memakai perintah teks supaya transport
    bisa ditukar tanpa mengubah state machine. ``None`` = perintah kosong.
    """
    mentah = (perintah or "").strip()
    if not mentah:
        return None

    bagian_mentah = mentah.split(None, 1)
    if bagian_mentah[0].upper() == "LCD":
        isi = bagian_mentah[1] if len(bagian_mentah) > 1 else ""
        baris = isi.split("|", 1)
        b1 = baris[0].strip()[:16]
        b2 = baris[1].strip()[:16] if len(baris) > 1 else ""
        return {"cmd": "lcd", "line1": b1, "line2": b2}

    perintah = mentah.upper()
    bagian = perintah.split()
    kepala = bagian[0]

    if kepala == "UNLOCK":
        ms = 2000
        if len(bagian) > 1 and bagian[1].isdigit():
            ms = int(bagian[1])
        return {"cmd": "unlock", "ms": ms}
    if kepala == "LOCK":
        return {"cmd": "lock"}
    if kepala == "LIGHT":
        nyala = len(bagian) > 1 and bagian[1] == "ON"
        return {"cmd": "light", "state": "on" if nyala else "off"}
    if kepala == "STATUS":
        return {"cmd": "status"}
    if kepala == "CAL":
        return {"cmd": "cal"}
    if kepala == "PING":
        return {"cmd": "ping"}
    return {"cmd": "raw", "line": perintah}


def urai_event(data: dict):
    """Dokumen event JSON -> (jenis, payload) internal.

    Bentuk hasilnya identik dengan :func:`serial_service.urai_baris`, jadi
    ``locker_service`` tidak perlu diubah.
    """
    if not isinstance(data, dict):
        return "EVT_TAK_DIKENAL", {"mentah": data}

    tipe = str(data.get("type") or "").lower()

    if tipe == "dist":
        try:
            cm = float(data.get("cm"))
        except (TypeError, ValueError):
            cm = None
        return "DIST", {"cm": cm}
    if tipe == "rfid":
        uid = str(data.get("uid") or "").strip().upper()
        return ("RFID", {"uid": uid}) if uid else (None, None)
    if tipe == "alert":
        kind = str(data.get("kind") or "UNKNOWN").strip().upper()
        return "ALERT", {"kind": kind}
    if tipe == "button":
        return "BUTTON", {"state": str(data.get("state") or "press").lower()}

    jenis = _JENIS_EVENT.get(tipe)
    if jenis is None:
        return "EVT_TAK_DIKENAL", {"mentah": data}

    state = str(data.get("state") or "").strip().lower()
    if not state:
        return "EVT_TAK_DIKENAL", {"mentah": data}
    payload = {"state": state}
    if jenis == "SOLENOID":
        try:
            payload["ms"] = int(data.get("ms"))
        except (TypeError, ValueError):
            payload["ms"] = None
    return jenis, payload


def urai_ack(data: dict):
    """Dokumen ack JSON -> (jenis, payload) seperti jawaban serial.

    jenis: ``PONG`` | ``OK`` | ``ERR``; ``None`` kalau tak dikenal.
    """
    if not isinstance(data, dict):
        return None, None
    tipe = str(data.get("type") or "").lower()

    if tipe == "pong":
        return "PONG", {}
    if tipe == "ok":
        teks = str(data.get("for") or "").strip().upper()
        baseline = data.get("baseline")
        if baseline is not None:
            teks = f"{teks} baseline={baseline}".strip()
            try:
                baseline = float(baseline)
            except (TypeError, ValueError):
                baseline = None
        return "OK", {"teks": teks, "baseline": baseline}
    if tipe == "err":
        return "ERR", {"teks": str(data.get("msg") or "").strip()}
    return None, None


def _baca_json(payload) -> dict | None:
    try:
        if isinstance(payload, bytes):
            payload = payload.decode("utf-8", errors="replace")
        data = json.loads(payload)
    except (TypeError, ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


# =====================================================================
# Simulator perangkat (mode mock, tanpa broker)
# =====================================================================
class _PerangkatMock:
    """Meniru firmware MQTT: menerima perintah JSON, memancarkan event JSON.

    Urutan sensor mengikuti ``_MockLink`` di ``serial_service`` supaya
    perilaku simulator lama dan baru tetap sama.
    """

    def __init__(self, terbit):
        self.terbit = terbit          # callable(topik_jenis, dict)
        self.sensor = dict(_SENSOR_AWAL)
        self.sensor["dist"] = 30.0
        self.sensor["baseline"] = 30.0
        self._antre = deque()         # (siap_pada, topik_jenis, data)
        self._mulai = time.monotonic()
        self._hint = None
        self.lcd = ("", "")

    # ---------- antrean ----------
    def _t(self):
        return time.monotonic() - self._mulai

    def _antri(self, topik, data, tunda=0.0):
        data = dict(data)
        data.setdefault("ts", int(time.time() * 1000))
        self._antre.append((self._t() + tunda, topik, data))

    def mulai(self):
        self._antri("online", {"online": True})
        self._antri("status", self.status())

    def poll(self):
        """Ambil semua pesan yang sudah waktunya terkirim."""
        siap = []
        sekarang = self._t()
        while self._antre and self._antre[0][0] <= sekarang:
            _, topik, data = self._antre.popleft()
            siap.append((topik, dict(data)))
        return siap

    def status(self) -> dict:
        s = self.sensor
        return {
            "door": s["door"], "lock": s["lock"], "solenoid": s["solenoid"],
            "dist": s["dist"], "baseline": s["baseline"],
            "object": s["object"], "light": s["light"],
        }

    def hint(self):
        return self._hint

    # ---------- perintah dari backend ----------
    def tulis(self, cmd: dict):
        nama = str(cmd.get("cmd") or "").lower()
        s = self.sensor

        if nama == "unlock":
            try:
                ms = int(cmd.get("ms") or 2000)
            except (TypeError, ValueError):
                ms = 2000
            ms = max(500, min(3000, ms))
            s["solenoid"] = "on"
            s["lock"] = "released"
            self._antri("event", {"type": "solenoid", "state": "on", "ms": ms})
            self._antri("event", {"type": "solenoid", "state": "off"}, ms / 1000.0)
            s["solenoid"] = "off"
        elif nama == "lock":
            s["solenoid"] = "off"
            self._antri("event", {"type": "solenoid", "state": "off"})
        elif nama == "status":
            self._antri("status", self.status())
        elif nama == "cal":
            s["baseline"] = s["dist"]
            s["object"] = "empty"
            self._antri("ack", {"type": "ok", "for": "cal",
                                "baseline": s["baseline"]})
        elif nama == "light":
            nyala = str(cmd.get("state") or "on").lower() == "on"
            s["light"] = "on" if nyala else "off"
            self._antri("event", {"type": "light", "state": s["light"]})
        elif nama == "lcd":
            self.lcd = (str(cmd.get("line1") or "")[:16],
                        str(cmd.get("line2") or "")[:16])
        elif nama == "ping":
            self._antri("ack", {"type": "pong"})
        else:
            self._antri("ack", {"type": "err",
                                "msg": f"perintah tidak dikenal: {nama}"})

    # ---------- skenario admin ----------
    def skenario(self, nama: str) -> bool:
        """Putar urutan event seperti loker sungguhan."""
        nama = (nama or "").lower()
        s = self.sensor

        if nama in ("paket_valid", "tanpa_resi", "tempelan_palsu",
                    "penerima_tak_dikenal"):
            kelas = {
                "paket_valid": "ada_resi",
                "tanpa_resi": "tidak_ada_resi",
                "tempelan_palsu": "bukanresi_m",
                "penerima_tak_dikenal": "ada_resi",
            }[nama]
            self._hint = {"kelas": kelas,
                          "resi": "SPXID06889509307A" if nama == "paket_valid" else None,
                          "nama": None}
            s["door"] = "closed"
            s["lock"] = "locked"
            s["object"] = "empty"
            s["light"] = "off"
            self._antri("status", self.status(), 0.02)
            # Siklus titip nyata selalu diawali tombol; backend hanya
            # menganalisis siklus yang dibuka tombol Titip Paket.
            self._antri("event", {"type": "button", "state": "press"}, 0.05)
            self._antri("event", {"type": "object", "state": "present"}, 0.2)
            s["object"] = "present"
            s["door"] = "open"
            self._antri("event", {"type": "door", "state": "closed"}, 1.0)
            s["door"] = "closed"
            self._antri("event", {"type": "lock", "state": "locked"}, 1.3)
            s["lock"] = "locked"
            return True

        if nama == "buka_paksa":
            self._hint = None
            s["door"] = "open"
            s["object"] = "empty"
            self._antri("event", {"type": "door", "state": "open"}, 0.2)
            self._antri("event", {"type": "alert", "kind": "DOOR_FORCED"}, 0.4)
            return True

        if nama == "pengambilan":
            self._hint = None
            s["solenoid"] = "on"
            self._antri("event", {"type": "solenoid",
                                  "state": "on", "ms": 2000}, 0.1)
            self._antri("event", {"type": "lock", "state": "released"}, 0.3)
            s["lock"] = "released"
            self._antri("event", {"type": "door", "state": "open"}, 0.5)
            s["door"] = "open"
            self._antri("event", {"type": "object", "state": "empty"}, 1.2)
            s["object"] = "empty"
            self._antri("event", {"type": "solenoid", "state": "off"}, 2.1)
            s["solenoid"] = "off"
            self._antri("event", {"type": "door", "state": "closed"}, 2.3)
            s["door"] = "closed"
            self._antri("event", {"type": "lock", "state": "locked"}, 2.5)
            s["lock"] = "locked"
            return True

        if nama == "reset":
            self.sensor = dict(_SENSOR_AWAL)
            self.sensor["dist"] = 30.0
            self.sensor["baseline"] = 30.0
            self._antre.clear()
            self._hint = None
            self._antri("status", self.status())
            return True
        return False


# =====================================================================
# Layanan MQTT
# =====================================================================
class MqttService:
    """Pengganti drop-in untuk ``SerialService`` dengan transport MQTT."""

    def __init__(self, cfg, on_event, mock: bool | None = None):
        self.cfg = cfg
        self.on_event = on_event
        self.mock = bool(cfg.HARDWARE_MODE == "mock" if mock is None else mock)
        self.mode = "mock" if self.mock else "mqtt"

        prefix = (cfg.MQTT_TOPIC_PREFIX or "smartlocker").strip("/")
        device = (cfg.MQTT_DEVICE_ID or "locker01").strip("/")
        self.topik_prefix = f"{prefix}/{device}"
        self.topik = {nama: f"{self.topik_prefix}/{nama}"
                      for nama in ("event", "status", "cmd", "ack", "online")}

        self._klien = None
        self._klien_terhubung = False
        self._perangkat_online = False
        self._perangkat = None
        self._thread = None
        self._jalan = False
        self._tulis = queue.Queue(maxsize=64)
        self._jawab = queue.Queue()
        self._snapshot = dict(_SENSOR_AWAL)
        self._kunci = threading.Lock()

        self.terhubung = False
        self.terakhir_error = None

    # ---------- siklus hidup ----------
    def mulai(self):
        if self._thread and self._thread.is_alive():
            return
        self._jalan = True
        target = self._loop_mock if self.mock else self._loop_mqtt
        self._thread = threading.Thread(target=target, name="mqtt", daemon=True)
        self._thread.start()

    def berhenti(self):
        self._jalan = False
        if self._thread:
            self._thread.join(timeout=2)
        if self._klien is not None:
            try:
                self._klien.disconnect()
                self._klien.loop_stop()
            except Exception:
                pass
            self._klien = None
        self.terhubung = False

    # ---------- loop mode mock ----------
    def _loop_mock(self):
        self._perangkat = _PerangkatMock(self._tangani_pesan)
        self._perangkat.mulai()
        self._perangkat_online = True
        self.terhubung = True
        log.info("MQTT MOCK aktif (simulator firmware, topik %s)",
                 self.topik_prefix)

        while self._jalan:
            for topik, data in self._perangkat.poll():
                self._tangani_pesan(topik, data)

            try:
                jenis, isi = self._tulis.get_nowait()
            except queue.Empty:
                jenis = isi = None

            if jenis == "cmd":
                self._perangkat.tulis(isi)
            elif jenis == "skenario":
                self._perangkat.skenario(isi)

            time.sleep(0.02)

    # ---------- loop mode broker nyata ----------
    def _loop_mqtt(self):
        while self._jalan:
            if self._klien is None:
                try:
                    self._buat_klien()
                except Exception as exc:
                    self.terakhir_error = str(exc)
                    self.terhubung = False
                    log.warning("Gagal menyiapkan klien MQTT: %s", exc)
                    time.sleep(max(1, self.cfg.MQTT_RECONNECT_DETIK))
                    continue

            # Kirim perintah hanya saat broker terhubung; kalau belum, perintah
            # tetap di antrean agar tidak hilang saat jaringan pulih.
            if self._klien_terhubung:
                try:
                    jenis, isi = self._tulis.get_nowait()
                except queue.Empty:
                    jenis = isi = None
                if jenis == "cmd":
                    try:
                        self._klien.publish(
                            self.topik["cmd"],
                            json.dumps(isi, separators=(",", ":")),
                            qos=self.cfg.MQTT_QOS,
                        )
                        log.debug(">> MQTT %s", isi)
                    except Exception as exc:
                        self.terakhir_error = str(exc)
                        log.warning("Gagal publish perintah: %s", exc)

            time.sleep(0.02)

    def _buat_klien(self):
        import paho.mqtt.client as mqtt

        klien_id = (self.cfg.MQTT_CLIENT_ID
                    or f"smartlocker-backend-{self.cfg.MQTT_DEVICE_ID}")
        transport = ("websockets" if str(self.cfg.MQTT_TRANSPORT).lower()
                     == "websockets" else "tcp")
        klien = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                            client_id=klien_id, clean_session=True,
                            transport=transport)
        if transport == "websockets":
            klien.ws_set_options(path=self.cfg.MQTT_WS_PATH or "/mqtt")
        if self.cfg.MQTT_TLS:
            klien.tls_set()
        if self.cfg.MQTT_USERNAME:
            klien.username_pw_set(self.cfg.MQTT_USERNAME,
                                  self.cfg.MQTT_PASSWORD or None)
        klien.on_connect = self._saat_connect
        klien.on_disconnect = self._saat_disconnect
        klien.on_message = self._saat_pesan
        # Tanpa LWT: topik online milik ESP32. Kalau backend memasang will
        # di topik itu, mematikan/merestart backend menerbitkan online:false
        # retained dan perangkat yang hidup tampak terputus di dashboard.
        klien.reconnect_delay_set(min_delay=1, max_delay=10)
        klien.connect_async(self.cfg.MQTT_HOST, self.cfg.MQTT_PORT,
                            keepalive=self.cfg.MQTT_KEEPALIVE)
        klien.loop_start()
        self._klien = klien
        self.terakhir_error = None
        skema = "ws" if transport == "websockets" else "mqtt"
        log.info("MQTT menyambung ke %s%s://%s:%s sebagai %s (topik %s)",
                 skema, "s" if self.cfg.MQTT_TLS else "",
                 self.cfg.MQTT_HOST, self.cfg.MQTT_PORT, klien_id,
                 self.topik_prefix)

    # ---------- callback paho ----------
    def _saat_connect(self, klien, userdata, flags, reason_code,
                      properties=None):
        kode = getattr(reason_code, "value", reason_code)
        if kode != 0:
            self._klien_terhubung = False
            self.terakhir_error = f"broker menolak koneksi (rc={kode})"
            log.warning("MQTT ditolak broker: %s", reason_code)
            return
        self._klien_terhubung = True
        self.terakhir_error = None
        # Backend TIDAK boleh menerbitkan topik online: itu milik ESP32
        # (retained + LWT). Kalau backend ikut publish, ia akan mendengar
        # pesannya sendiri dan mengira perangkat hidup padahal belum tentu.
        self._perangkat_online = False
        for nama in ("event", "status", "ack", "online"):
            klien.subscribe(self.topik[nama], qos=self.cfg.MQTT_QOS)
        # Status retained mungkin belum ada; minta snapshot terbaru.
        klien.publish(self.topik["cmd"], json.dumps({"cmd": "status"}),
                      qos=self.cfg.MQTT_QOS)
        self._perbarui_terhubung()
        log.info("MQTT terhubung ke %s:%s", self.cfg.MQTT_HOST,
                 self.cfg.MQTT_PORT)

    def _saat_disconnect(self, klien, userdata, *args):
        self._klien_terhubung = False
        self._perangkat_online = False
        self.terhubung = False
        if self._jalan:
            log.warning("MQTT terputus, mencoba menyambung ulang")

    def _saat_pesan(self, klien, userdata, msg):
        data = _baca_json(msg.payload)
        if data is None:
            log.debug("Pesan MQTT bukan JSON di %s: %r", msg.topic, msg.payload)
            return
        self._tangani_pesan(self._jenis_topik(msg.topic), data)

    # ---------- pemrosesan pesan ----------
    def _jenis_topik(self, topik: str) -> str:
        for nama, lengkap in self.topik.items():
            if topik == lengkap:
                return nama
        return "lain"

    def _tangani_pesan(self, jenis_topik: str, data: dict):
        try:
            if jenis_topik == "event":
                jenis, payload = urai_event(data)
                if jenis is None:
                    return
                if jenis == "EVT_TAK_DIKENAL":
                    log.debug("Event MQTT tak dikenal: %s", data)
                self._perbarui_snapshot(jenis, payload)
                self.on_event(jenis, payload)
            elif jenis_topik == "status":
                self._terapkan_status(data)
            elif jenis_topik == "ack":
                jenis, payload = urai_ack(data)
                if jenis is None:
                    return
                if jenis == "OK" and payload.get("baseline") is not None:
                    self._snapshot["baseline"] = payload["baseline"]
                elif jenis == "ERR":
                    self.on_event("ERR", payload)
                self._jawab.put((jenis, payload))
            elif jenis_topik == "online":
                self._perangkat_online = bool(data.get("online"))
                self._perbarui_terhubung()
        except Exception:
            log.exception("Gagal memproses pesan MQTT %s: %s",
                          jenis_topik, data)

    def _perbarui_terhubung(self):
        self.terhubung = (self._perangkat_online
                          and (self.mock or self._klien_terhubung))

    def _terapkan_status(self, p):
        self._snapshot.update({
            "door": str(p.get("door") or "OPEN").lower(),
            "lock": str(p.get("lock") or "RELEASED").lower(),
            "solenoid": str(p.get("solenoid") or "OFF").lower(),
            "object": str(p.get("object") or "EMPTY").lower(),
            "light": str(p.get("light") or "OFF").lower(),
        })
        for kunci in ("dist", "baseline"):
            try:
                self._snapshot[kunci] = float(p.get(kunci))
            except (TypeError, ValueError):
                self._snapshot[kunci] = None

    def _perbarui_snapshot(self, jenis, payload):
        if jenis == "DOOR":
            self._snapshot["door"] = payload["state"]
        elif jenis == "LOCK":
            self._snapshot["lock"] = payload["state"]
        elif jenis == "OBJECT":
            self._snapshot["object"] = payload["state"]
        elif jenis == "LIGHT":
            self._snapshot["light"] = payload["state"]
        elif jenis == "SOLENOID":
            self._snapshot["solenoid"] = payload["state"]
        elif jenis == "DIST":
            self._snapshot["dist"] = payload.get("cm")

    # ---------- API publik (sama dengan SerialService) ----------
    def send(self, cmd: str) -> bool:
        isi = susun_perintah(cmd)
        if isi is None:
            return False
        try:
            self._tulis.put_nowait(("cmd", isi))
            return True
        except queue.Full:
            log.warning("Antrean perintah MQTT penuh, '%s' dibuang", cmd)
            return False

    def request(self, cmd: str, harap=("OK", "PONG"), timeout=1.5):
        self.send(cmd)
        batas = time.monotonic() + timeout
        while time.monotonic() < batas:
            try:
                jenis, payload = self._jawab.get(timeout=0.1)
            except queue.Empty:
                continue
            if jenis in harap:
                return payload
        return None

    def snapshot(self) -> dict:
        return dict(self._snapshot)

    def hint(self):
        if self._perangkat is not None:
            return self._perangkat.hint()
        return None

    def skenario(self, nama: str) -> bool:
        if not self.mock:
            return False
        try:
            self._tulis.put_nowait(("skenario", nama))
            return True
        except queue.Full:
            return False

    def info(self) -> dict:
        return {
            "mode": self.mode,                 # mock | mqtt
            "transport": "mqtt",
            "sambungan": ("websockets" if self.cfg.MQTT_TRANSPORT == "websockets"
                          else "tcp") + ("+tls" if self.cfg.MQTT_TLS else ""),
            "port": None,
            "broker": f"{self.cfg.MQTT_HOST}:{self.cfg.MQTT_PORT}",
            "topik": self.topik_prefix,
            "terhubung": self.terhubung,
            "perangkat_online": self._perangkat_online,
            "error": self.terakhir_error,
        }
