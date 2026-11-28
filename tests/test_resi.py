"""Uji pembacaan resi: barcode/QR harus menang atas OCR yang salah baca."""
from pathlib import Path

import pytest
from PIL import Image

from app.services import resi_service

FRAMES = Path(__file__).parent / "frames"
zxingcpp = pytest.importorskip("zxingcpp")


def test_code128_terbaca_tanpa_qr():
    """Crop hanya barcode 1D, tanpa QR, tetap menghasilkan nomor resi."""
    gambar = Image.open(FRAMES / "ada_resi" / "dataset_resi (1).jpg")
    crop = gambar.crop((140, 80, 730, 170))
    assert resi_service.baca_barcode(crop) == "JD0342355419"


def test_barcode_menang_atas_ocr(monkeypatch):
    class OcrPalsu:
        def baca_resi(self, gambar):
            return "PENERIMA: BUDI SANTOSO\nNO RESI: JY9999999999", ["JY9999999999"]

    monkeypatch.setattr(resi_service, "_muat_ocr", lambda: OcrPalsu())
    hasil = resi_service.baca(FRAMES / "ada_resi" / "dataset_resi (1).jpg")
    assert hasil["resi"] == "JD0342355419"
    assert hasil["sumber"] == "barcode"


def test_qr_url_tidak_dianggap_nomor_resi(monkeypatch):
    class HasilPalsu:
        text = "https://example.com/resi/JD0342355419"

    monkeypatch.setattr(zxingcpp, "read_barcodes", lambda gambar: [HasilPalsu()])
    assert resi_service.baca_barcode(Image.new("RGB", (20, 20))) is None


def test_barcode_numerik_bukan_resi_kurir(monkeypatch):
    """UPC/EAN 12 digit di label tidak boleh menang atas OCR berprefix."""
    monkeypatch.setattr(resi_service, "_orientasi_kode",
                        lambda gambar: ("380385259638", 180))

    class OcrPalsu:
        def baca_resi(self, gambar):
            return "NO RESI: JY2045993467", ["JY2045993467"]

    monkeypatch.setattr(resi_service, "_muat_ocr", lambda: OcrPalsu())
    hasil = resi_service.baca(Image.new("RGB", (100, 100), "white"))
    assert hasil["resi"] == "JY2045993467"
    assert hasil["sumber"] == "ocr"


def test_ocr_dipakai_kalau_barcode_tidak_ada(monkeypatch):
    class OcrPalsu:
        def baca_resi(self, gambar):
            return "NO RESI: SPXID06889509307A", ["SPXID06889509307A"]

    monkeypatch.setattr(resi_service, "_muat_ocr", lambda: OcrPalsu())
    hasil = resi_service.baca(Image.new("RGB", (100, 100), "white"))
    assert hasil["resi"] == "SPXID06889509307A"
    assert hasil["sumber"] == "ocr"
