"""Konfigurasi terpusat Smart Parcel Locker.

Semua angka yang bisa berubah ada di sini (atau di `.env`), tidak tersebar
di dalam kode. Lihat `.env.example` untuk daftar variabelnya.
"""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Muat .env kalau ada. Tidak wajib ada; bawaan di bawah sudah cukup untuk
# menjalankan aplikasi dalam mode mock.
load_dotenv(BASE_DIR / ".env")


def _teks(nama, bawaan):
    nilai = os.environ.get(nama)
    if nilai is None or nilai.strip() == "":
        return bawaan
    return nilai.strip()


def _angka(nama, bawaan, tipe=float):
    nilai = os.environ.get(nama)
    if nilai is None or nilai.strip() == "":
        return bawaan
    try:
        return tipe(nilai)
    except (TypeError, ValueError):
        return bawaan


def _jalur(nama, bawaan):
    nilai = os.environ.get(nama)
    return Path(nilai).expanduser() if nilai else bawaan


def _benar(nama, bawaan):
    nilai = os.environ.get(nama)
    if nilai is None or nilai.strip() == "":
        return bawaan
    return nilai.strip().lower() in {"1", "true", "ya", "yes", "on"}


def _secret_key():
    """Kunci sesi: jangan pernah memakai nilai contoh yang bisa ditebak."""
    nilai = _teks("SECRET_KEY", "")
    if not nilai or nilai.lower().startswith(("ganti-", "dev-", "changeme")):
        return secrets.token_hex(32)
    return nilai


_MQTT_SKEMA = {
    "mqtt": ("tcp", False, 1883),
    "mqtts": ("tcp", True, 8883),
    "ws": ("websockets", False, 80),
    "wss": ("websockets", True, 443),
}


def urai_mqtt_url(nilai):
    """Satu baris `MQTT_URL` -> dict host/port/transport/tls/path/user/pass.

    Contoh: mqtt://broker:1883, mqtts://broker, ws://broker:8080/mqtt,
    wss://user:pass@broker/mqtt. Kosong = pakai variabel MQTT_* terpisah.
    """
    nilai = (nilai or "").strip()
    if not nilai:
        return {}
    from urllib.parse import unquote, urlsplit

    bagian = urlsplit(nilai if "://" in nilai else f"mqtt://{nilai}")
    skema = _MQTT_SKEMA.get(bagian.scheme.lower())
    if skema is None:
        raise ValueError(
            f"MQTT_URL: skema '{bagian.scheme}' tidak dikenal "
            "(pakai mqtt, mqtts, ws, atau wss)."
        )
    transport, tls, port_bawaan = skema
    try:
        port = bagian.port or port_bawaan
    except ValueError as exc:
        raise ValueError("MQTT_URL: port tidak valid.") from exc
    if not bagian.hostname:
        raise ValueError("MQTT_URL: host kosong.")
    hasil = {"host": bagian.hostname, "port": port,
             "transport": transport, "tls": tls}
    if bagian.username:
        hasil["username"] = unquote(bagian.username)
    if bagian.password:
        hasil["password"] = unquote(bagian.password)
    jalur = (bagian.path or "").strip()
    if jalur and jalur != "/":
        hasil["path"] = jalur
    return hasil


class Config:
    # ---------- umum ----------
    SECRET_KEY = _secret_key()
    SESSION_COOKIE_SAMESITE = "Lax"
    # Waktu disimpan di DB sebagai UTC; tampilan web memakai zona ini.
    ZONA_WAKTU = _teks("ZONA_WAKTU", "Asia/Jakarta")
    UPLOAD_DIR = _jalur("UPLOAD_DIR", BASE_DIR / "uploads")
    DATA_DIR = BASE_DIR / "data"
    FOTO_RETENSI_HARI = _angka("FOTO_RETENSI_HARI", 30, int)

    # ---------- database ----------
    _db_file = (BASE_DIR / "data" / "locker.db").as_posix()
    SQLALCHEMY_DATABASE_URI = _teks("DATABASE_URL", f"sqlite:///{_db_file}")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"check_same_thread": False, "timeout": 15},
        "pool_pre_ping": True,
    }

    # ---------- model ----------
    MODEL_PATH = _jalur("SVM_MODEL_PATH", BASE_DIR / "models" / "model_svm_epoch.pkl")
    # Selisih skor dua kelas teratas di bawah ini = ragu -> ditolak.
    # Bila model punya predict_proba (SVC), selisih ini adalah selisih
    # probabilitas; bila tidak (SGD hinge), selisih margin decision_function.
    SVM_MIN_MARGIN = _angka("SVM_MIN_MARGIN", 0.30)
    SKLEARN_DIHARAPKAN = _teks("SKLEARN_DIHARAPKAN", "1.9.1")
    JUMLAH_FITUR = 1812

    # ---------- pencocokan ----------
    RESI_JARAK_MAKS = _angka("RESI_JARAK_MAKS", 2, int)
    NAMA_MIN_RASIO = _angka("NAMA_MIN_RASIO", 85.0)
    NAMA_AMBIGU_GAP = _angka("NAMA_AMBIGU_GAP", 5.0)

    # ---------- transport hardware ----------
    # mqtt | serial | mock
    # Kosong = otomatis: ikut SERIAL_MODE (mock -> mock, real -> serial).
    HARDWARE_MODE = (_teks("HARDWARE_MODE", "").lower()
                     or ("mock" if _teks("SERIAL_MODE", "mock").lower() == "mock"
                         else "serial"))

    # ---------- serial (fallback) ----------
    SERIAL_MODE = _teks("SERIAL_MODE", "mock").lower()        # real | mock
    SERIAL_PORT = _teks("SERIAL_PORT", "COM21")
    SERIAL_BAUD = _angka("SERIAL_BAUD", 115200, int)
    SERIAL_TIMEOUT = _angka("SERIAL_TIMEOUT", 0.5)
    SERIAL_AUTODETECT_VID = _teks("SERIAL_AUTODETECT_VID", "1A86")

    # ---------- MQTT ----------
    # Cara termudah: satu baris MQTT_URL (menimpa host/port/transport/tls/
    # user/pass di bawah). Contoh:
    #   mqtt://broker:1883
    #   mqtts://user:pass@broker
    #   ws://broker:8080/mqtt
    #   wss://user:pass@broker/mqtt
    MQTT_URL = _teks("MQTT_URL", "")
    _mqtt = urai_mqtt_url(MQTT_URL)
    MQTT_HOST = _mqtt.get("host") or _teks("MQTT_HOST", "127.0.0.1")
    MQTT_PORT = _mqtt.get("port") or _angka("MQTT_PORT", 1883, int)
    # tcp | websockets. Broker online di balik Cloudflare biasanya butuh
    # websockets + TLS (port 443), bukan MQTT TCP biasa.
    _transport = _mqtt.get("transport") or _teks("MQTT_TRANSPORT", "tcp")
    MQTT_TRANSPORT = ("websockets" if _transport.strip().lower() in
                      ("websockets", "websocket", "ws", "wss") else "tcp")
    MQTT_TLS = _mqtt.get("tls", _benar("MQTT_TLS", False))
    MQTT_WS_PATH = _mqtt.get("path") or _teks("MQTT_WS_PATH", "/mqtt")
    MQTT_USERNAME = _mqtt.get("username") or _teks("MQTT_USERNAME", "")
    MQTT_PASSWORD = _mqtt.get("password") or _teks("MQTT_PASSWORD", "")
    MQTT_DEVICE_ID = _teks("MQTT_DEVICE_ID", "locker01")
    MQTT_TOPIC_PREFIX = _teks("MQTT_TOPIC_PREFIX", "E41241494/smartlocker")
    # Kosong = dibuat dari MQTT_DEVICE_ID (harus unik per backend).
    MQTT_CLIENT_ID = _teks("MQTT_CLIENT_ID", "")
    MQTT_QOS = int(_angka("MQTT_QOS", 1, int))
    MQTT_KEEPALIVE = int(_angka("MQTT_KEEPALIVE", 30, int))
    MQTT_RECONNECT_DETIK = _angka("MQTT_RECONNECT_DETIK", 3, int)

    # ---------- kamera ----------
    CAMERA_MODE = _teks("CAMERA_MODE", "mock").lower()        # real | mock
    # Kosong = webcam/virtual webcam lewat CAMERA_NAMA atau CAMERA_INDEX.
    # Diisi = stream jaringan, mis. http://192.168.1.40:8080/video (IP Webcam).
    # Kalau diisi, CAMERA_URL menang atas CAMERA_NAMA/CAMERA_INDEX.
    CAMERA_URL = _teks("CAMERA_URL", "")
    CAMERA_INDEX = _angka("CAMERA_INDEX", 0, int)
    # Kalau diisi, kamera dicari berdasarkan nama perangkat (DirectShow),
    # bukan nomor index yang bisa berubah ketika kamera virtual aktif.
    CAMERA_NAMA = _teks("CAMERA_NAMA", "")
    CAMERA_LEBAR = _angka("CAMERA_LEBAR", 1280, int)
    CAMERA_TINGGI = _angka("CAMERA_TINGGI", 720, int)
    FRAME_MOCK_DIR = BASE_DIR / "tests" / "frames"
    # Batas waktu satu kali ambil frame (detik); harus di bawah
    # ANALYSIS_TIMEOUT_S supaya SVM + OCR masih kebagian waktu.
    CAPTURE_DEADLINE_S = _angka("CAPTURE_DEADLINE_S", 6.0)
    # Gagal beruntun sebelum stream ditutup lalu dibuka ulang.
    CAPTURE_GAGAL_MAKS = _angka("CAPTURE_GAGAL_MAKS", 3, int)

    # ---------- state machine ----------
    # Jeda sebelum foto diambil: paket diam + tangan keluar dari pandangan kamera.
    TENANG_MS = _angka("TENANG_MS", 4000, int)
    BATAS_TOLAK = _angka("BATAS_TOLAK", 3, int)
    ANALYSIS_TIMEOUT_S = _angka("ANALYSIS_TIMEOUT_S", 25, int)
    PINTU_TERBUKA_MAKS_S = _angka("PINTU_TERBUKA_MAKS_S", 120, int)
    AUTO_UNLOCK_MAKS_PER_JAM = _angka("AUTO_UNLOCK_MAKS_PER_JAM", 3, int)
    AUTO_UNLOCK_JEDA_S = _angka("AUTO_UNLOCK_JEDA_S", 10, int)
    # Kunci pegas/fail-secure: kait selalu terkunci saat solenoid mati, jadi
    # "kosong + terkunci" adalah kondisi normal, bukan anomali.
    KUNCI_FAIL_SECURE = _benar("KUNCI_FAIL_SECURE", False)
    UNLOCK_MS = _angka("UNLOCK_MS", 3000, int)                 # 500-3000 (batas firmware)
    TOMBOL_JEDA_S = _angka("TOMBOL_JEDA_S", 5, int)            # cooldown tombol titip

    # ---------- lampu ----------
    LAMPU_MAKS_DETIK = _angka("LAMPU_MAKS_DETIK", 120, int)

    # ---------- OTP ----------
    OTP_PANJANG = _angka("OTP_PANJANG", 6, int)
    OTP_MENIT = _angka("OTP_MENIT", 30, int)
    OTP_MAKS_PERCOBAAN = _angka("OTP_MAKS_PERCOBAAN", 5, int)

    # ---------- Telegram ----------
    TELEGRAM_TOKEN = _teks("TELEGRAM_TOKEN", "")
    TELEGRAM_CHAT_ADMIN = _teks("TELEGRAM_CHAT_ADMIN", "")

    # ---------- lain ----------
    TEMPLATES_AUTO_RELOAD = True
    TESTING = False
    START_SERVICES = True      # dimatikan saat unit test