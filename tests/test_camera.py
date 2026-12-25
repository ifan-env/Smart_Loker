"""Uji pemilihan sumber kamera tanpa membuka perangkat/stream sungguhan."""
from pathlib import Path

from PIL import Image

from app.services.camera_service import CameraService


class KonfigKamera:
    CAMERA_MODE = "real"
    CAMERA_URL = "http://192.168.1.40:8080/video"
    CAMERA_NAMA = "Iriun"
    CAMERA_INDEX = 9
    CAMERA_LEBAR = 1280
    CAMERA_TINGGI = 720
    FRAME_MOCK_DIR = Path("tests/frames")


def test_url_menang_atas_nama_dan_index():
    cam = CameraService(KonfigKamera)
    assert cam.sumber() == "url"
    assert cam.url == KonfigKamera.CAMERA_URL


def test_tanpa_url_memakai_perangkat_lokal():
    class Konfig(KonfigKamera):
        CAMERA_URL = ""

    assert CameraService(Konfig).sumber() == "device"


def test_mode_mock_tidak_memakai_url():
    class Konfig(KonfigKamera):
        CAMERA_MODE = "mock"

    assert CameraService(Konfig).sumber() == "mock"


def test_cek_url_tanpa_membuka_stream(monkeypatch):
    cam = CameraService(KonfigKamera)
    monkeypatch.setattr(cam, "ambil", lambda: Image.new("RGB", (640, 480)))

    hasil = cam.cek()
    assert hasil["ok"] is True
    assert hasil["sumber"] == "url"
    assert hasil["perangkat"] == KonfigKamera.CAMERA_URL
    assert hasil["ukuran"] == "640x480"


def test_kamera_mock_pada_app(app):
    assert app.extensions["camera"].sumber() == "mock"


def test_kamera_device_ditutup_setiap_selesai_ambil_dan_bisa_retry(monkeypatch):
    """Webcam USB (DirectShow) harus ditutup selesai ambil() agar tidak freeze
    pada capture berulang, dan otomatis retry sekali jika bacaan pertama gagal.
    """
    import numpy as np

    class Konfig(KonfigKamera):
        CAMERA_URL = ""

    cam = CameraService(Konfig)
    dilepas = []
    percobaan_buka = []

    class CapPalsu:
        def __init__(self, berhasil):
            self.berhasil = berhasil

        def isOpened(self):
            return True

        def set(self, *a):
            return True

        def grab(self):
            return True

        def read(self):
            if not self.berhasil:
                return False, None
            return True, np.full((120, 160, 3), 180, dtype=np.uint8)

        def release(self):
            dilepas.append(1)

    def buka_palsu(batas=None):
        percobaan_buka.append(1)
        # Percobaan pertama gagal baca frame, percobaan kedua berhasil
        cam._cap = CapPalsu(berhasil=(len(percobaan_buka) >= 2))

    monkeypatch.setattr(cam, "_buka", buka_palsu)
    img = cam.ambil()
    assert img.size == (160, 120)
    assert len(percobaan_buka) == 2
    assert cam._cap is None, "webcam USB harus ditutup setelah ambil()"
    assert len(dilepas) >= 2


def test_siapkan_buang_frame_pemanasan_untuk_auto_exposure():
    """_siapkan(..., buang_valid=5) membaca 1 frame valid + membuang 5 frame
    valid tambahan, sedangkan buang_valid=0 berhenti di frame valid pertama.
    """
    import numpy as np

    class CapHitung:
        def __init__(self):
            self.reads = 0

        def set(self, *a):
            return True

        def read(self):
            self.reads += 1
            return True, np.full((120, 160, 3), 150, dtype=np.uint8)

    cap0 = CapHitung()
    ok0, w0, h0 = CameraService._siapkan(cap0, True, 160, 120, pemanasan=5, buang_valid=0)
    assert (ok0, w0, h0) == (True, 160, 120)
    assert cap0.reads == 1

    cap5 = CapHitung()
    ok5, w5, h5 = CameraService._siapkan(cap5, True, 160, 120, pemanasan=5, buang_valid=5)
    assert (ok5, w5, h5) == (True, 160, 120)
    assert cap5.reads == 6


def test_siapkan_pemanasan_menghormati_batas_waktu():
    """_siapkan() harus berhenti membuang frame pemanasan lebih awal bila sisa
    waktu dari `batas` <= 1.5 detik supaya _baca_frame_terbaik() tetap kebagian.
    """
    import time
    import numpy as np

    class CapHitung:
        def __init__(self):
            self.reads = 0

        def set(self, *a):
            return True

        def read(self):
            self.reads += 1
            return True, np.full((120, 160, 3), 150, dtype=np.uint8)

    cap = CapHitung()
    batas = time.monotonic() + 1.2
    ok, w, h = CameraService._siapkan(
        cap, True, 160, 120, pemanasan=5, batas=batas, buang_valid=15, batas_hangat_s=1.2
    )
    assert (ok, w, h) == (True, 160, 120)
    assert cap.reads == 1
