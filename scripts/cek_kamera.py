"""Cek kamera yang terpasang dan tentukan CAMERA_INDEX yang benar.

Pakai:
    python scripts/cek_kamera.py                 # pindai index 0-5
    python scripts/cek_kamera.py --simpan        # simpan snapshot tiap index
    python scripts/cek_kamera.py --url URL       # tes kamera HP / stream
    python scripts/cek_kamera.py --url URL --simpan

Tutup dulu aplikasi lain yang memakai kamera (Camera, Zoom, Teams, OBS).
"""
import argparse
import sys
from pathlib import Path

import cv2

AKAR = Path(__file__).resolve().parents[1]
KELUARAN = AKAR / "tests" / "frames" / "cek"


def nama_kamera():
    """Nama perangkat DirectShow; urutannya sama dengan index VideoCapture."""
    try:
        from pygrabber.dshow_graph import FilterGraph
        return [n.strip() for n in FilterGraph().get_input_devices()]
    except Exception:
        return []


def pindai(maks=6, simpan=False):
    if simpan:
        KELUARAN.mkdir(parents=True, exist_ok=True)

    nama = nama_kamera()
    print("Memindai kamera index 0-%d ...\n" % (maks - 1))
    ditemukan = 0
    for index in range(maks):
        label = nama[index] if index < len(nama) else "?"
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(index)
        if not cap.isOpened():
            print(f"  index {index}: -  ({label})")
            cap.release()
            continue

        for _ in range(3):        # buang frame awal yang gelap
            cap.grab()
        ok, frame = cap.read()
        if not ok:
            print(f"  index {index}: terbuka tapi gagal baca frame  ({label})")
            cap.release()
            continue

        lebar = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        tinggi = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        print(f"  index {index}: OK  {lebar}x{tinggi} @ {fps:.0f} fps  ({label})")

        if simpan:
            tujuan = KELUARAN / f"index-{index}.jpg"
            cv2.imwrite(str(tujuan), frame)
            print(f"           snapshot -> {tujuan}")

        ditemukan += 1
        cap.release()

    print()
    if ditemukan == 0:
        print("Tidak ada kamera yang bisa dibuka.")
        print("Periksa: kabel USB, izin kamera Windows, aplikasi lain yang memakai kamera.")
        return 1

    print("Buka snapshot (kalau --simpan) dan lihat mana yang mengarah ke dalam loker.")
    print("Lalu isi di .env:  CAMERA_NAMA=<nama perangkat>  atau  CAMERA_INDEX=<index>")
    print("dan  CAMERA_MODE=real")
    return 0


def cek_url(url, simpan=False):
    """Tes kamera HP lewat URL stream (IP Webcam / DroidCam WiFi)."""
    if simpan:
        KELUARAN.mkdir(parents=True, exist_ok=True)

    print(f"Membuka stream: {url}")
    cap = cv2.VideoCapture()
    try:
        cap.open(url, cv2.CAP_FFMPEG, [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
            cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
        ])
    except Exception:
        pass
    if not cap.isOpened():
        cap.release()
        cap = cv2.VideoCapture(url)
    if not cap.isOpened():
        print("Stream tidak bisa dibuka.")
        print("Periksa: app IP Webcam/DroidCam sudah Start, HP dan laptop satu WiFi,")
        print("URL benar (contoh: http://192.168.1.40:8080/video), dan HP tidak auto-lock.")
        return 1

    ok, frame = False, None
    for _ in range(5):          # buang frame awal / tunggu stream stabil
        ok, frame = cap.read()
        if ok and frame is not None:
            break
    if not ok or frame is None:
        print("Stream terbuka tetapi tidak mengirim frame.")
        cap.release()
        return 1

    lebar = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    tinggi = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    print(f"OK  {lebar}x{tinggi} @ {fps:.0f} fps")

    if simpan:
        tujuan = KELUARAN / "url.jpg"
        cv2.imwrite(str(tujuan), frame)
        print(f"Snapshot -> {tujuan}")

    cap.release()
    print()
    print("Isi di .env:")
    print("  CAMERA_MODE=real")
    print(f"  CAMERA_URL={url}")
    print("  CAMERA_NAMA=        (kosongkan)")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--maks", type=int, default=6)
    ap.add_argument("--simpan", action="store_true")
    ap.add_argument("--url", help="tes stream kamera HP, mis. http://IP:8080/video")
    a = ap.parse_args()
    if a.url:
        sys.exit(cek_url(a.url, a.simpan))
    sys.exit(pindai(a.maks, a.simpan))
