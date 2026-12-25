"""Ambil frame dari webcam dalam loker, atau dari gambar contoh saat mock.

Kamera dibuka sekali dan dipakai ulang (membuka/menutup VideoCapture tiap
frame lambat dan sering gagal di Windows). Akses dilindungi lock karena
analysis worker dan route admin bisa mengambil frame bersamaan.

Ketahanan terhadap stream MJPEG yang tersendat (IP Webcam via WiFi):
satu kali ambil frame dibatasi tenggat (CAPTURE_DEADLINE_S, default 6 dtk)
supaya tidak memakan jatah ANALYSIS_TIMEOUT_S; gangguan sesaat TIDAK
langsung menutup stream (tutup hanya setelah CAPTURE_GAGAL_MAKS kali
gagal beruntun); dan bila tidak ada frame segar, dipakai frame terakhir
yang masih muda (CAPTURE_CACHE_MAKS_DETIK, default 5 dtk; 0 = cadangan
mati) supaya deposit tetap punya foto.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

log = logging.getLogger(__name__)


class CameraError(RuntimeError):
    pass


class CameraService:
    def __init__(self, cfg):
        self.cfg = cfg
        self.mock = cfg.CAMERA_MODE == "mock"
        self.url = (getattr(cfg, "CAMERA_URL", "") or "").strip()
        self._cap = None
        # RLock: _frame_real() boleh memanggil tutup() saat lock masih dipegang.
        self._kunci = threading.RLock()
        self._kelas_paksa = None       # dipakai skenario mock
        self._folder_mock = Path(cfg.FRAME_MOCK_DIR)
        self._sumber = "mock" if self.mock else ("url" if self.url else "device")
        # Frame bagus terakhir + umurnya: dipakai bila stream tersendat
        # sesaat, supaya deposit tetap punya foto dan analisis bisa jalan.
        self._frame_terakhir = None
        self._frame_terakhir_waktu = 0.0
        self._pakai_cache = False      # ambil() terakhir memakai frame cache
        self._gagal_beruntun = 0
        # Batas waktu satu kali ambil frame; harus lebih kecil dari
        # ANALYSIS_TIMEOUT_S supaya SVM + OCR masih kebagian waktu.
        self._deadline_s = float(getattr(cfg, "CAPTURE_DEADLINE_S", 6.0) or 6.0)
        # Berapa kali gagal total beruntun sebelum stream ditutup/dibuka ulang.
        self._gagal_maks = int(getattr(cfg, "CAPTURE_GAGAL_MAKS", 3) or 3)
        # Umur maksimal frame cadangan (detik); 0 = cadangan mati, deposit
        # tanpa frame segar langsung gagal (jujur, tapi tanpa foto).
        # Default 5 dtk: cukup menutup gangguan MJPEG 1-3 dtk, tapi tidak
        # sampai memakai momen lama (loker kosong / tangan / parcel lama).
        _cache = getattr(cfg, "CAPTURE_CACHE_MAKS_DETIK", 5.0)
        self._cache_maks_s = 5.0 if _cache is None else float(_cache)
        # Format (mjpg, lebar, tinggi) yang terakhir berhasil dibuka pada
        # webcam USB, supaya buka-tutup tiap capture langsung memakai format
        # yang sudah terbukti jalan tanpa mencoba 3 kombinasi dari awal.
        self._format_berhasil = None
        _warmup = getattr(cfg, "CAMERA_WARMUP_FRAMES", 15)
        self._warmup_frames = 15 if _warmup is None else max(0, int(_warmup))
        _warmup_s = getattr(cfg, "CAMERA_WARMUP_MAKS_S", 1.2)
        self._warmup_maks_s = 1.2 if _warmup_s is None else max(0.0, float(_warmup_s))

    def sumber(self) -> str:
        """mock | url | device — dipakai UI/admin untuk menampilkan sumber kamera."""
        return self._sumber

    # ---------- mode mock ----------
    def pilih_kelas(self, kelas: str | None):
        """Skenario mock menentukan gambar mana yang akan 'terlihat' kamera."""
        self._kelas_paksa = kelas

    def _frame_mock(self) -> Image.Image:
        if self._kelas_paksa:
            folder = self._folder_mock / self._kelas_paksa
            if folder.is_dir():
                gambar = sorted(p for p in folder.iterdir() if p.suffix.lower() in
                                {".jpg", ".jpeg", ".png", ".bmp", ".webp"})
                if gambar:
                    return Image.open(random.choice(gambar)).convert("RGB")
        # Tidak ada contoh gambar: buat bidang abu-abu bertanda, supaya
        # aplikasi tetap jalan (hasil SVM-nya tidak bermakna, itu wajar).
        img = Image.new("RGB", (640, 480), (70, 70, 70))
        d = ImageDraw.Draw(img)
        d.rectangle([80, 80, 560, 400], outline=(200, 200, 200), width=3)
        d.text((100, 100), "MOCK FRAME", fill=(255, 255, 255))
        return img

    # ---------- mode real ----------
    @staticmethod
    def daftar_kamera() -> list[str]:
        """Nama kamera DirectShow, urutannya sama dengan index VideoCapture."""
        try:
            from pygrabber.dshow_graph import FilterGraph
            return FilterGraph().get_input_devices()
        except Exception:
            log.debug("Daftar nama kamera tidak tersedia (pygrabber)", exc_info=True)
            return []

    def _index_kamera(self) -> tuple[int, str]:
        """Tentukan index kamera; nama lebih stabil daripada nomor index.

        Index DirectShow bergeser saat kamera virtual (DroidCam/OBS) aktif,
        sehingga menulis index di .env mudah salah. Kalau CAMERA_NAMA diisi,
        perangkat dicari lewat namanya.
        """
        diminta = (self.cfg.CAMERA_NAMA or "").strip()
        if not diminta:
            return int(self.cfg.CAMERA_INDEX), ""
        daftar = self.daftar_kamera()
        if not daftar:
            log.warning("Daftar nama kamera tidak tersedia (pygrabber belum "
                        "terpasang); memakai CAMERA_INDEX=%s",
                        self.cfg.CAMERA_INDEX)
            return int(self.cfg.CAMERA_INDEX), ""
        for i, nama in enumerate(daftar):
            if diminta.lower() in nama.strip().lower():
                return i, nama.strip()
        raise CameraError(
            f"Kamera bernama '{diminta}' tidak ditemukan. Yang terpasang: "
            + (", ".join(n.strip() for n in daftar) or "tidak ada")
            + ". Jalankan python scripts/cek_kamera.py"
        )

    @staticmethod
    def _buka_perangkat(index):
        import cv2

        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(index)      # fallback backend bawaan
        return cap

    @staticmethod
    def _buka_stream(url):
        """Buka stream jaringan (MJPEG/RTSP) dengan batas waktu yang wajar.

        Tanpa batas waktu, alamat yang tidak merespons bisa membuat
        VideoCapture menggantung lama. Kalau backend FFMPEG menolak parameter
        timeout, fallback ke pembukaan biasa.
        """
        import cv2

        cap = cv2.VideoCapture()
        try:
            cap.open(url, cv2.CAP_FFMPEG, [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
            ])
        except Exception:
            log.debug("Buka stream dengan timeout gagal, mencoba biasa",
                      exc_info=True)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(url)
        return cap

    @staticmethod
    def _siapkan(cap, mjpg: bool, lebar, tinggi, pemanasan=8, batas=None,
                 buang_valid=0, batas_hangat_s=1.2):
        """Terapkan format lalu baca frame. Kembalikan (ok, lebar, tinggi).

        Sebagian webcam menolak MJPG/720p dan malah berhenti mengirim frame
        (get() jadi -1, read() gagal). Karena itu hasilnya divalidasi dengan
        membaca frame sungguhan, bukan hanya percaya nilai properti.
        `batas` (monotonic) membatasi pemanasan: pada stream jaringan yang
        macet, satu read() bisa blokir lama, jadi pemanasan tidak boleh
        menghabiskan jatah waktu analisis sendirian.
        `buang_valid` membuang sejumlah frame valid tambahan setelah format
        tervalidasi (dibatasi `batas_hangat_s` dan menyisakan minimal 1.5 dtk
        dari `batas`) supaya auto-exposure webcam USB sempat menyesuaikan.
        """
        import cv2

        if mjpg:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        if lebar and tinggi:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, lebar)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, tinggi)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        # Validasi format: pastikan kamera benar-benar mengirim frame.
        lebar_ok = tinggi_ok = 0
        for _ in range(pemanasan):
            if batas is not None and time.monotonic() >= batas:
                return False, 0, 0
            try:
                ok, frame = cap.read()
            except Exception:
                ok, frame = False, None
            if ok and frame is not None and frame.size:
                lebar_ok, tinggi_ok = frame.shape[1], frame.shape[0]
                break
        if not lebar_ok:
            return False, 0, 0

        # Pemanasan auto-exposure/white-balance webcam USB setelah format valid.
        if buang_valid > 0 and batas_hangat_s > 0:
            batas_hangat = time.monotonic() + batas_hangat_s
            if batas is not None:
                batas_hangat = min(batas_hangat, batas - 1.5)
            dibuang = 0
            gagal_berturut = 0
            while dibuang < buang_valid and time.monotonic() < batas_hangat:
                try:
                    ok, frame = cap.read()
                except Exception:
                    ok, frame = False, None
                if ok and frame is not None and frame.size:
                    dibuang += 1
                    gagal_berturut = 0
                else:
                    gagal_berturut += 1
                    if gagal_berturut >= 3:
                        break
        return True, lebar_ok, tinggi_ok

    def _buka_url(self, batas=None):
        """Buka kamera HP lewat URL stream (IP Webcam / DroidCam WiFi)."""
        minta = (self.cfg.CAMERA_LEBAR, self.cfg.CAMERA_TINGGI)
        cap = self._buka_stream(self.url)
        if not cap.isOpened():
            cap.release()
            raise CameraError(
                f"Stream kamera '{self.url}' tidak bisa dibuka. Pastikan aplikasi "
                f"di HP (IP Webcam/DroidCam) sedang jalan, HP dan laptop satu "
                f"WiFi, dan URL benar (contoh: http://IP-HP:8080/video)."
            )

        # Coba resolusi dari .env; stream boleh mengabaikannya dan memberi
        # ukuran lain — yang penting frame benar-benar bisa dibaca.
        # Pemanasan stream jaringan cukup 3 frame: 8 frame pada stream yang
        # macet bisa menghabiskan belasan detik sebelum analisis dimulai.
        ok, lebar, tinggi = self._siapkan(cap, False, *minta, pemanasan=3,
                                          batas=batas)
        if not ok:
            cap.release()
            raise CameraError(
                f"Stream '{self.url}' terbuka tetapi tidak mengirim frame. "
                f"Cek preview di app HP dan pastikan HP tidak auto-lock."
            )

        self._cap = cap
        self._index_aktif = None
        self._nama_aktif = self.url
        self._sumber = "url"
        log.info("Kamera URL %s terbuka (%sx%s)", self.url, lebar, tinggi)
        if lebar < minta[0] or tinggi < minta[1]:
            log.warning("Stream hanya memberi %sx%s, diminta %sx%s",
                        lebar, tinggi, *minta)

    def _buka(self, batas=None):
        if self.url:
            self._buka_url(batas)
            return

        index, nama = self._index_kamera()
        minta = (self.cfg.CAMERA_LEBAR, self.cfg.CAMERA_TINGGI)
        # Urutan percobaan: format yang terakhir sukses -> sesuai .env -> MJPG 640x480 -> apa adanya.
        bawaan = [(True, *minta), (True, 640, 480), (False, None, None)]
        if self._format_berhasil and self._format_berhasil in bawaan:
            percobaan = [self._format_berhasil] + [
                p for p in bawaan if p != self._format_berhasil
            ]
        else:
            percobaan = bawaan
        cap = None
        pemanasan = 2 if self._format_berhasil else 5
        for fmt in percobaan:
            mjpg, lebar_minta, tinggi_minta = fmt
            if batas is not None and time.monotonic() >= batas:
                break
            cap = self._buka_perangkat(index)
            if not cap.isOpened():
                cap.release()
                cap = None
                continue
            ok, lebar, tinggi = self._siapkan(
                cap, mjpg, lebar_minta, tinggi_minta, pemanasan=pemanasan,
                batas=batas, buang_valid=self._warmup_frames,
                batas_hangat_s=self._warmup_maks_s)
            if ok:
                self._format_berhasil = fmt
                break
            cap.release()
            cap = None

        if cap is None:
            raise CameraError(
                f"Kamera {nama or f'index {index}'} tidak bisa dibuka. Cek kabel "
                f"USB, tutup aplikasi lain (Camera/Zoom/Teams), lalu jalankan "
                f"python scripts/cek_kamera.py"
            )
        self._cap = cap
        self._index_aktif, self._nama_aktif = index, nama
        self._sumber = "device"
        log.info("Kamera %s (index %s) terbuka (%sx%s)",
                 nama or "tanpa nama", index, lebar, tinggi)
        if lebar < minta[0] or tinggi < minta[1]:
            log.warning("Kamera hanya memberi %sx%s, diminta %sx%s",
                        lebar, tinggi, *minta)

    def _baca_frame_terbaik(self, batas) -> Image.Image | None:
        import cv2

        baru_dibuka = self._cap is None
        if baru_dibuka:
            self._buka(batas)
        else:
            # Handle lama (mis. URL stream): buang buffer lama.
            for _ in range(2):
                if time.monotonic() >= batas:
                    break
                try:
                    self._cap.grab()
                except Exception:
                    break
        # Ambil beberapa frame, pakai yang paling tajam (variance of Laplacian)
        # supaya blur gerak/autofokus tidak langsung merusak OCR.
        terbaik, skor_terbaik = None, -1.0
        dibaca = 0
        target_frame = 3 if baru_dibuka else 4
        while dibaca < target_frame and time.monotonic() < batas:
            try:
                ok, frame = self._cap.read()
            except Exception:
                ok, frame = False, None
            dibaca += 1
            if not ok or frame is None or not getattr(frame, "size", 0):
                continue
            abu = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            skor = cv2.Laplacian(abu, cv2.CV_64F).var()
            if skor > skor_terbaik:
                terbaik, skor_terbaik = frame, skor
        if terbaik is None:
            return None
        return Image.fromarray(cv2.cvtColor(terbaik, cv2.COLOR_BGR2RGB))

    def _frame_real(self) -> Image.Image:
        # Satu tenggat untuk seluruh percobaan ambil frame (buka + baca):
        # analisis hanya punya ANALYSIS_TIMEOUT_S untuk capture + SVM + OCR,
        # jadi capture tidak boleh menggantung.
        batas = time.monotonic() + self._deadline_s
        try:
            img = self._baca_frame_terbaik(batas)
            # Bila percobaan pertama gagal (mis. handle lama macet di driver
            # DirectShow) dan waktu masih cukup, tutup lalu buka ulang sekali.
            if img is None and time.monotonic() + 1.0 < batas:
                self.tutup()
                self._format_berhasil = None
                time.sleep(0.2)
                img = self._baca_frame_terbaik(batas)
            if img is not None:
                self._frame_terakhir = img
                self._frame_terakhir_waktu = time.monotonic()
                self._pakai_cache = False
                self._gagal_beruntun = 0
                return img
        finally:
            # Webcam USB (DirectShow) dilepas selesai tiap capture supaya
            # driver tidak freeze pada capture berulang ke-2/ke-3.
            if not self.url:
                self.tutup()

        # Tidak ada frame segar sebelum tenggat. Stream MJPEG yang tersendat
        # sesaat TIDAK langsung dianggap mati: pakai frame terakhir yang masih
        # muda supaya deposit tetap punya foto dan analisis bisa jalan.
        self._gagal_beruntun += 1
        umur = time.monotonic() - self._frame_terakhir_waktu
        if (self._frame_terakhir is not None and self._cache_maks_s > 0
                and umur <= self._cache_maks_s):
            log.warning("Frame segar tidak terbaca (gagal beruntun %s); "
                        "memakai frame terakhir %.0f dtk lalu",
                        self._gagal_beruntun, umur)
            self._pakai_cache = True
            if self._gagal_beruntun >= self._gagal_maks:
                log.warning("Stream gagal %s kali beruntun; menutup untuk "
                            "dibuka ulang pada percobaan berikut",
                            self._gagal_beruntun)
                self.tutup()
            return self._frame_terakhir
        if self._gagal_beruntun >= self._gagal_maks:
            log.warning("Stream gagal %s kali beruntun; menutup untuk "
                        "dibuka ulang pada percobaan berikut",
                        self._gagal_beruntun)
            self.tutup()
        raise CameraError("Gagal membaca frame dari kamera (kabel/port?).")

    # ---------- API ----------
    def ambil(self) -> Image.Image:
        with self._kunci:
            if self.mock:
                return self._frame_mock()
            return self._frame_real()

    def cek(self) -> dict:
        """Cek cepat apakah kamera bisa dipakai (tombol admin)."""
        try:
            img = self.ambil()
            nama = getattr(self, "_nama_aktif", "") or ""
            if not nama and not self.mock and not self.url:
                daftar = self.daftar_kamera()
                index = getattr(self, "_index_aktif", None)
                if index is not None and 0 <= index < len(daftar):
                    nama = daftar[index].strip()
            if not nama:
                if self.mock:
                    nama = "mock"
                elif self.url:
                    nama = self.url
                else:
                    nama = f"index {getattr(self, '_index_aktif', self.cfg.CAMERA_INDEX)}"
            return {"ok": True, "mode": "mock" if self.mock else "real",
                    "sumber": self._sumber, "perangkat": nama,
                    "ukuran": f"{img.width}x{img.height}",
                    "frame": "cache" if getattr(self, "_pakai_cache", False)
                             else "segar"}
        except Exception as exc:
            return {"ok": False, "mode": "mock" if self.mock else "real",
                    "sumber": self._sumber, "error": str(exc)}

    def tutup(self):
        with self._kunci:
            if self._cap is not None:
                try:
                    self._cap.release()
                finally:
                    self._cap = None
