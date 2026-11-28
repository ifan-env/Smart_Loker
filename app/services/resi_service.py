"""Pembacaan resi dari gambar kamera dalam loker.

Urutan: barcode/QR dulu (paling andal), lalu OCR teks. Pipeline OCR memakai
`vision/ocr_resi.py` apa adanya — file itu sudah diuji terpisah pada dataset
proyek, jadi tidak ditulis ulang di sini.

PATCH 28 Nov 2026 — baca barcode + orientasi + deskew (deposit #67):
  - `baca_barcode()` kini benar-benar membaca barcode Code128, bukan
    cuma QR: zxing-cpp dulu (`pip install zxing-cpp`, tanpa DLL
    tambahan), lalu pyzbar bila terpasang, lalu detektor barcode OpenCV.
  - Kode dibaca di keempat orientasi (0/90/180/270) — label yang miring
    90° seperti deposit #67 tetap terbaca.
  - Hasil kode divalidasi pola resi sebelum dipakai (bukan sembarang
    string): minimal 8 karakter, berpola huruf+angka, bukan nomor HP
    atau tanggal.
  - OCR dijalankan pada orientasi yang sama dengan saat kode ditemukan,
    dan gambarnya diluruskan dulu dengan `_deskew()` terjaga (port
    perbaikan 24 Nov 2026: dua penjaga — klaster garis |sudut| <= 2°
    dan skor proyeksi >15%).

PATCH 28 Nov 2026 — deteksi label + warp (deposit #117, gerbang dan
pembaca sama-sama gagal padahal label jelas):
  - `_cari_roi_label()` (port persis Flask `baca_nomor.py`): Bilateral
    -> CLAHE -> Canny 50/150 -> closing -> kontur dengan batas luas
    2%-85% + gerbang cerah (fraksi piksel >160 minimal 0,35) +
    cadangan minAreaRect -> warp perspektif label jadi datar.
  - `baca()` mencoba label yang sudah diluruskan DULU, baru foto utuh
    (barcode dan OCR). Label miring/perspektif seperti #117 tidak
    bisa dibaca dari foto utuh — garis teksnya tidak horizontal.
  - `_kode_zxing()` mencoba tiga varian tiap gambar: asli, Otsu,
    dan negatif — barcode yang gagal di gambar asli kadang terbaca
    setelah Otsu (foto JY dekat) atau dinegatifkan.
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

log = logging.getLogger(__name__)

_VISION = Path(__file__).resolve().parents[2] / "vision"
if str(_VISION) not in sys.path:
    sys.path.insert(0, str(_VISION))

_ocr = None
_ocr_error = None


def _muat_ocr():
    """Impor ocr_resi secara lazy: modul itu memanggil Tesseract saat import."""
    global _ocr, _ocr_error
    if _ocr is not None or _ocr_error is not None:
        return _ocr
    try:
        import ocr_resi  # type: ignore
        _ocr = ocr_resi
    except Exception as exc:  # Tesseract tidak terpasang / DLL hilang
        _ocr_error = str(exc)
        log.warning("OCR tidak tersedia: %s", exc)
    return _ocr


# Label nama pada resi: "Penerima:", "Nama: Budi", "Kepada Yth. Budi"
_POLA_NAMA = (
    re.compile(r"(?:PENERIMA|NAMA\s*PENERIMA|KEPADA|NAMA)\s*[:.\-]?\s*([A-Z][A-Z .'\-]{3,40})"),
)


# ---------- validasi hasil kode ------------------------------------------
_POLA_RESI_VALID = re.compile(r"^(?:[A-Z]{2,6}\d{7,}[A-Z]?|\d{8,})$")
_PREFIX_KURIR = ("SPX", "JD", "JY", "JNE", "JX", "LP", "MP", "CGK")
_POLA_HP = re.compile(r"^[A-Z]{0,4}(?:62)?0?8\d{7,}$")
_POLA_TANGGAL = re.compile(r"^(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2])(?:19|20)\d{2}$")


def _layak_resi(teks):
    """True kalau string ini layak jadi nomor resi (bukan sampah decode)."""
    if not teks:
        return False
    s = re.sub(r"[\s\-.]", "", str(teks).strip().upper())
    if len(s) < 8 or not re.search(r"\d{5,}", s):
        return False
    if _POLA_HP.match(s) or _POLA_TANGGAL.match(s):
        return False
    return bool(_POLA_RESI_VALID.match(s))


def _rapikan_kode(teks):
    return re.sub(r"[\s\-.]", "", str(teks).strip().upper())


# ---------- pembaca kode (barcode / QR) ----------------------------------
def _kode_zxing(img):
    """Code128/QR lewat zxing-cpp (pip install zxing-cpp).

    Tiga varian tiap gambar: asli, Otsu, dan negatif. Barcode yang
    gagal di gambar asli kadang terbaca setelah Otsu (foto JY dekat,
    28 Nov 2026) atau dinegatifkan.
    """
    try:
        import zxingcpp
    except ImportError:
        return []
    try:
        hasil = []
        abu = np.asarray(img.convert("L"))
        _, otsu = cv2.threshold(abu, 0, 255, cv2.THRESH_OTSU)
        varian = [img, Image.fromarray(otsu),
                  Image.fromarray(255 - abu)]
        for gambar in varian:
            for kode in zxingcpp.read_barcodes(gambar):
                teks = (kode.text or "").strip()
                if teks and teks not in hasil:
                    hasil.append(teks)
        return hasil
    except Exception as exc:
        log.debug("zxing gagal: %s", exc)
        return []


def _kode_pyzbar(img):
    """Code128/QR lewat pyzbar (opsional, bila terpasang)."""
    try:
        from pyzbar.pyzbar import decode
    except ImportError:
        return []
    try:
        hasil = []
        for kode in decode(img):
            try:
                teks = kode.data.decode("utf-8", "ignore").strip()
            except Exception:
                continue
            if teks and teks not in hasil:
                hasil.append(teks)
        return hasil
    except Exception as exc:
        log.debug("pyzbar gagal: %s", exc)
        return []


def _kode_cv2(arr_bgr):
    """QR lewat cv2.QRCodeDetector + barcode lewat detektor barcode OpenCV."""
    hasil = []
    detektor = cv2.QRCodeDetector()
    for sumber in (arr_bgr, cv2.cvtColor(arr_bgr, cv2.COLOR_BGR2GRAY)):
        try:
            teks, _, _ = detektor.detectAndDecode(sumber)
        except cv2.error:
            continue
        if teks and teks.strip() and teks.strip() not in hasil:
            hasil.append(teks.strip())
    if hasattr(cv2, "barcode_BarcodeDetector"):
        try:
            det = cv2.barcode_BarcodeDetector()
            keluar = det.detectAndDecode(arr_bgr)
            # OpenCV 4.x mengembalikan 4 nilai (ok, info, jenis, titik),
            # OpenCV 5.x mengembalikan 3 nilai — jangan unpack kaku.
            if isinstance(keluar, tuple) and len(keluar) == 4:
                _ok, info, _jenis, _titik = keluar
            elif isinstance(keluar, tuple) and len(keluar) == 3:
                info = keluar[0]
            else:
                info = []
            if isinstance(info, str):
                info = [info]
            for teks in (info or []):
                if teks and str(teks).strip() and str(teks).strip() not in hasil:
                    hasil.append(str(teks).strip())
        except Exception:
            # Pembaca cadangan tidak boleh menggagalkan analisis.
            pass
    return hasil


def _kecilkan(img, maks=1600):
    """Perkecil gambar besar supaya decode cepat (barcode tetap terbaca)."""
    if max(img.size) <= maks:
        return img
    skala = maks / max(img.size)
    ukuran = (max(1, int(img.width * skala)), max(1, int(img.height * skala)))
    return img.resize(ukuran, Image.LANCZOS)


_ORIENTASI = (0, 90, 180, 270)


def _orientasi_kode(img):
    """Cari kode resi di keempat orientasi.

    Kembalikan (kode, derajat) — kode pertama yang lolos validasi pola
    resi, atau (None, 0) bila tidak ada.
    """
    for derajat in _ORIENTASI:
        coba = img.rotate(-derajat, expand=True) if derajat else img
        kecil = _kecilkan(coba)
        varian = [kecil]
        # Barcode kecil (mis. ROI lebar deposit) baru terbaca setelah
        # diperbesar 2x — coba juga varian itu (dibatasi ukurannya).
        if max(kecil.size) <= 1200:
            varian.append(
                kecil.resize((kecil.width * 2, kecil.height * 2), Image.LANCZOS))
        for gambar in varian:
            for teks in _kode_zxing(gambar) + _kode_pyzbar(gambar):
                if _layak_resi(teks):
                    return _rapikan_kode(teks), derajat
        arr = cv2.cvtColor(np.asarray(kecil.convert("RGB")), cv2.COLOR_RGB2BGR)
        for teks in _kode_cv2(arr):
            if _layak_resi(teks):
                return _rapikan_kode(teks), derajat
    return None, 0


def baca_barcode(img: Image.Image) -> str | None:
    """QR/barcode yang lolos validasi pola resi, di semua orientasi."""
    kode, _derajat = _orientasi_kode(img)
    return kode


# ---------- deskew terjaga (port perbaikan 24 Nov 2026) ------------------
def _skor_proyeksi(biner):
    """Skor kelurusan teks: variansi jumlah tinta per baris."""
    baris = biner.astype(np.float64).sum(axis=1)
    return float(np.var(baris))


def _deskew(arr_bgr):
    """Luruskan teks miring di dalam gambar (BGR numpy).

    Kembalikan (gambar_lurus, sudut_derajat). Dua penjaga (temuan foto
    SPX 23 Nov 2026): (1) bila >=5 garis Hough berkumpul di |sudut|
    <= 2°, teks sudah lurus — tidak diputar; (2) rotasi hanya bila
    skor proyeksi horizontal setelah diputar >15% lebih tinggi.
    """
    abu = cv2.cvtColor(arr_bgr, cv2.COLOR_BGR2GRAY) if arr_bgr.ndim == 3 else arr_bgr
    _, biner = cv2.threshold(abu, 0, 255, cv2.THRESH_OTSU)
    biner = cv2.bitwise_not(biner)
    garis = cv2.HoughLinesP(biner, 1, np.pi / 180, threshold=100,
                            minLineLength=max(40, arr_bgr.shape[1] // 4),
                            maxLineGap=20)
    if garis is None:
        return arr_bgr, 0.0
    sudut_list = []
    for x1, y1, x2, y2 in garis.reshape(-1, 4):
        if x2 == x1:
            continue
        sudut = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
        if abs(sudut) < 30:
            sudut_list.append(sudut)
    if not sudut_list:
        return arr_bgr, 0.0
    dekat_nol = sum(1 for s in sudut_list if abs(s) <= 2.0)
    if dekat_nol >= 5:
        return arr_bgr, 0.0
    sudut = float(np.median(sudut_list))
    if abs(sudut) < 0.5:
        return arr_bgr, 0.0
    h, w = arr_bgr.shape[:2]
    matriks = cv2.getRotationMatrix2D((w / 2, h / 2), sudut, 1.0)
    biner_putar = cv2.warpAffine(biner, matriks, (w, h),
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    if _skor_proyeksi(biner_putar) <= _skor_proyeksi(biner) * 1.15:
        return arr_bgr, 0.0
    lurus = cv2.warpAffine(arr_bgr, matriks, (w, h),
                           borderMode=cv2.BORDER_REPLICATE)
    return lurus, round(sudut, 2)


def _deskew_pil(img):
    """Deskew terjaga untuk gambar PIL. Kembalikan (gambar, sudut)."""
    try:
        arr = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
        lurus, sudut = _deskew(arr)
        if sudut == 0.0:
            return img, 0.0
        return Image.fromarray(cv2.cvtColor(lurus, cv2.COLOR_BGR2RGB)), sudut
    except Exception as exc:
        log.debug("deskew gagal: %s", exc)
        return img, 0.0


# ---------- deteksi label + warp perspektif ---------------------------
# Port persis Flask `baca_nomor.py` `_cari_roi_label` (parameter sama:
# Bilateral 9/75/75 -> CLAHE 2.0/8x8 -> Canny 50/150 -> closing 5x5 x2,
# luas kontur 2%-85%, fraksi cerah >= 0,35, cadangan minAreaRect).
# Bedanya: deskew memakai `_deskew()` terjaga yang sudah ada di file ini.
_CANNY_RENDAH, _CANNY_TINGGI = 50, 150
_LUAS_MIN, _LUAS_MAKS = 0.02, 0.85
_CERAH_MIN = 0.35


def _urutkan_sudut(poli):
    titik = poli.reshape(4, 2).astype(np.float32)
    jumlah = titik.sum(axis=1)
    selisih = np.diff(titik, axis=1).ravel()
    return np.array([titik[np.argmin(jumlah)],
                     titik[np.argmin(selisih)],
                     titik[np.argmax(jumlah)],
                     titik[np.argmax(selisih)]], dtype=np.float32)


def _cari_roi_label(img_pil):
    """Deteksi label dan luruskan (warp perspektif).

    Kembalikan gambar PIL label yang sudah datar, atau None bila tidak
    ada segiempat label yang lolos gerbang luas + cerah. Label di
    bubble wrap yang keriput sering tidak membentuk segiempat bersih —
    karena itu ada cadangan minAreaRect per kontur, dan `baca()` tetap
    mencoba foto utuh bila ROI tidak ketemu.
    """
    try:
        arr_bgr = cv2.cvtColor(np.asarray(img_pil.convert("RGB")),
                               cv2.COLOR_RGB2BGR)
    except Exception as exc:
        log.debug("roi label gagal: %s", exc)
        return None
    tinggi, lebar = arr_bgr.shape[:2]
    abu = cv2.cvtColor(arr_bgr, cv2.COLOR_BGR2GRAY)
    halus = cv2.bilateralFilter(abu, 9, 75, 75)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    siap = clahe.apply(halus)
    tepi = cv2.Canny(siap, _CANNY_RENDAH, _CANNY_TINGGI)
    tertutup = cv2.morphologyEx(tepi, cv2.MORPH_CLOSE,
                                np.ones((5, 5), np.uint8), iterations=2)
    kontur = sorted(list(cv2.findContours(
        tertutup, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]),
        key=cv2.contourArea, reverse=True)
    for c in kontur:
        fraksi = cv2.contourArea(c) / (tinggi * lebar)
        if fraksi < _LUAS_MIN or fraksi > _LUAS_MAKS:
            continue
        hull = cv2.convexHull(c)
        poli = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
        if len(poli) != 4:
            rect = cv2.minAreaRect(c)
            poli = cv2.boxPoints(rect).reshape(4, 1, 2).astype(np.int32)
        mask = np.zeros((tinggi, lebar), np.uint8)
        cv2.drawContours(mask, [poli], -1, 255, -1)
        isi = abu[mask == 255]
        fraksi_cerah = float((isi > 160).mean()) if isi.size else 0.0
        if fraksi_cerah < _CERAH_MIN:
            continue
        sudut = _urutkan_sudut(poli)
        lebar_roi = int(max(np.linalg.norm(sudut[0] - sudut[1]),
                            np.linalg.norm(sudut[2] - sudut[3])))
        tinggi_roi = int(max(np.linalg.norm(sudut[1] - sudut[2]),
                             np.linalg.norm(sudut[3] - sudut[0])))
        lebar_roi, tinggi_roi = max(lebar_roi, 40), max(tinggi_roi, 40)
        tujuan = np.array([[0, 0], [lebar_roi - 1, 0],
                           [lebar_roi - 1, tinggi_roi - 1], [0, tinggi_roi - 1]],
                          dtype=np.float32)
        roi = cv2.warpPerspective(
            arr_bgr, cv2.getPerspectiveTransform(sudut, tujuan),
            (lebar_roi, tinggi_roi))
        roi_lurus, _sudut = _deskew(roi)
        return Image.fromarray(cv2.cvtColor(roi_lurus, cv2.COLOR_BGR2RGB))
    return None


# ---------- nama penerima -------------------------------------------------
def ambil_nama(teks: str) -> str | None:
    """Ambil nama penerima dari teks resi, kalau ada."""
    if not teks:
        return None
    for pola in _POLA_NAMA:
        for m in pola.finditer(teks.upper()):
            kandidat = re.sub(r"\s+", " ", m.group(1)).strip(" .-")
            if len(kandidat) >= 3:
                return kandidat.title()
    return None


# ---------- pipeline lengkap ----------------------------------------------
def baca(gambar) -> dict:
    """Baca resi dari satu frame.

    -> {"resi", "nama", "sumber", "teks", "kandidat", "catatan"}
    sumber: "barcode" | "ocr" | None

    Urutan: label yang sudah diluruskan (warp) dulu, baru foto utuh —
    untuk barcode maupun OCR. Label miring/perspektif seperti deposit
    #117 tidak bisa dibaca dari foto utuh: garis teksnya tidak
    horizontal dan barcode-nya menyudut. Bila label tidak ketemu,
    foto utuh tetap dicoba seperti sebelumnya.
    """
    if not isinstance(gambar, Image.Image):
        gambar = Image.open(gambar)

    hasil = {
        "resi": None,
        "nama": None,
        "sumber": None,
        "teks": "",
        "kandidat": [],
        "catatan": None,
    }

    roi = _cari_roi_label(gambar)
    daftar_gambar = [roi, gambar] if roi is not None else [gambar]

    # 1. Barcode: label dulu, lalu utuh.
    gambar_kode, derajat_kode = None, 0
    for g in daftar_gambar:
        kode, derajat = _orientasi_kode(g)
        if kode:
            hasil.update(resi=kode, sumber="barcode")
            gambar_kode, derajat_kode = g, derajat
            if derajat:
                hasil["catatan"] = f"kode terbaca setelah diputar {derajat}°"
            break

    # 2. OCR: mulai dari gambar yang sama dengan saat kode ditemukan,
    # lalu gambar lainnya. Berhenti begitu ada kandidat berawalan
    # kurir — itu hasil terbaik yang bisa didapat.
    ocr = _muat_ocr()
    if ocr is None:
        if hasil["resi"] is None:
            hasil["catatan"] = f"OCR tidak tersedia: {_ocr_error}"
        return hasil

    urutan_ocr = []
    if gambar_kode is not None:
        urutan_ocr.append((gambar_kode, derajat_kode))
    for g in daftar_gambar:
        if g is not gambar_kode:
            urutan_ocr.append((g, 0))

    kandidat_cadangan = None
    for g, derajat in urutan_ocr:
        gambar_ocr = g.rotate(-derajat, expand=True) if derajat else g
        gambar_ocr, _sudut_deskew = _deskew_pil(gambar_ocr)
        try:
            teks, kandidat = ocr.baca_resi(gambar_ocr)
        except Exception as exc:  # Tesseract error, gambar rusak, dll.
            if hasil["resi"] is None and kandidat_cadangan is None:
                hasil["catatan"] = f"OCR gagal: {exc}"
            continue
        if teks and not hasil["teks"]:
            hasil["teks"] = (teks or "")[:4000]
            hasil["kandidat"] = list(kandidat or [])
            hasil["nama"] = ambil_nama(teks or "")
        if kandidat and kandidat_cadangan is None:
            kandidat_cadangan = kandidat[0]
        # Barcode retail (UPC/EAN, 12 digit) di label bukan nomor resi
        # kurir — jangan menang atas OCR yang menemukan nomor berawalan
        # kurir.
        if kandidat and kandidat[0].startswith(_PREFIX_KURIR):
            if not hasil["resi"] or hasil["resi"].isdigit():
                hasil["resi"] = kandidat[0]
                hasil["sumber"] = "ocr"
            break
        # Resi barcode sudah ada dan teks sudah didapat: cukup.
        if hasil["resi"] and hasil["teks"]:
            break

    # Bila tidak ada kandidat berawalan kurir, pakai kandidat terbaik
    # yang ada (perilaku lama) — asalkan belum ada resi barcode.
    if kandidat_cadangan and not hasil["resi"]:
        hasil["resi"] = kandidat_cadangan
        hasil["sumber"] = "ocr"
    return hasil
