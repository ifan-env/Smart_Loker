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
