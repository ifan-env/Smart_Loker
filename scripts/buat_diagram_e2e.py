"""Buat gambar PNG diagram End-to-End Smart Parcel Locker."""
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "diagram_end_to_end_smart_loker.png"

# Resolusi tinggi (2560 x 1480 px) dengan gutter lebar antar kolom untuk jalur panah
W, H = 2560, 1480

BG = "#F6F5FA"
INK = "#1C1C22"
MUTED = "#5F5F6E"
WHITE = "#FFFFFF"
BORDER = "#E1DEEE"

# Palet fase
BLUE_BG, BLUE_BD, BLUE_TX = "#EEF4FF", "#3B82F6", "#1D4ED8"
PURP_BG, PURP_BD, PURP_TX = "#F3EFFE", "#6C47FF", "#5028E0"
GREEN_BG, GREEN_BD, GREEN_TX = "#ECFDF5", "#10B981", "#047857"
WARN_BG, WARN_BD, WARN_TX = "#FFF7ED", "#F97316", "#C2410C"
RED_BG, RED_BD, RED_TX = "#FEF2F2", "#EF4444", "#B91C1C"
GRAY_BG, GRAY_BD, GRAY_TX = "#F3F4F6", "#9CA3AF", "#374151"


def _font(size: int, bold: bool = False):
    candidates = (
        ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/calibrib.ttf"]
        if bold else
        ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf"]
    )
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


F_H1 = _font(38, bold=True)
F_SUB = _font(20, bold=False)
F_COL = _font(23, bold=True)
F_TTL = _font(19, bold=True)
F_TXT = _font(16, bold=False)
F_SML = _font(14, bold=True)
F_BDG = _font(14, bold=True)


def draw_box(draw: ImageDraw.ImageDraw, rect, title, lines, fill=WHITE, outline=BORDER, title_color=INK, badge=None, badge_color=PURP_BD):
    x1, y1, x2, y2 = rect
    draw.rounded_rectangle((x1 + 3, y1 + 4, x2 + 3, y2 + 4), radius=16, fill="#E8E6F2")
    draw.rounded_rectangle(rect, radius=16, fill=fill, outline=outline, width=3)
    draw.rounded_rectangle((x1, y1 + 12, x1 + 8, y2 - 12), radius=4, fill=outline)

    ty = y1 + 15
    draw.text((x1 + 22, ty), title, font=F_TTL, fill=title_color)

    if badge:
        bbox = draw.textbbox((0, 0), badge, font=F_BDG)
        bw = bbox[2] - bbox[0] + 20
        bh = 26
        bx2 = x2 - 14
        bx1 = bx2 - bw
        by1 = y1 + 13
        draw.rounded_rectangle((bx1, by1, bx2, by1 + bh), radius=13, fill=badge_color)
        draw.text((bx1 + 10, by1 + 3), badge, font=F_BDG, fill=WHITE)

    ty += 31
    for line in lines:
        draw.text((x1 + 22, ty), line, font=F_TXT, fill=INK)
        ty += 24


def draw_pill_label(draw: ImageDraw.ImageDraw, pos, text, color):
    lx, ly = pos
    bbox = draw.textbbox((0, 0), text, font=F_SML)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 10, 5
    rx1, ry1 = lx - tw // 2 - pad_x, ly - th // 2 - pad_y
    rx2, ry2 = lx + tw // 2 + pad_x, ly + th // 2 + pad_y
    draw.rounded_rectangle((rx1, ry1, rx2, ry2), radius=9, fill=WHITE, outline=color, width=2)
    draw.text((rx1 + pad_x, ry1 + pad_y - 2), text, font=F_SML, fill=color)


def draw_arrow(draw: ImageDraw.ImageDraw, p1, p2, color="#4B5563", label=None, label_pos=None):
    x1, y1 = p1
    x2, y2 = p2
    draw.line((x1, y1, x2, y2), fill=color, width=4)
    angle = math.atan2(y2 - y1, x2 - x1)
    L = 13
    a1 = angle + math.pi * 0.82
    a2 = angle - math.pi * 0.82
    poly = [(x2, y2), (x2 + L * math.cos(a1), y2 + L * math.sin(a1)), (x2 + L * math.cos(a2), y2 + L * math.sin(a2))]
    draw.polygon(poly, fill=color)

    if label:
        pos = label_pos if label_pos else ((x1 + x2) // 2, (y1 + y2) // 2)
        draw_pill_label(draw, pos, label, color)


def draw_ortho_arrow(draw: ImageDraw.ImageDraw, pts, color="#4B5563", label=None, label_pos=None):
    for i in range(len(pts) - 2):
        draw.line((pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]), fill=color, width=4)
    draw_arrow(draw, pts[-2], pts[-1], color=color, label=label, label_pos=label_pos)


def buat_diagram(jalur: Path):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # ================= HEADER =================
    d.rounded_rectangle((40, 26, W - 40, 128), radius=18, fill=INK)
    d.rounded_rectangle((62, 46, 72, 108), radius=5, fill=PURP_BD)
    d.text((92, 40), "DIAGRAM END-TO-END SMART PARCEL LOCKER", font=F_H1, fill=WHITE)
    d.text((92, 86), "Alur Perangkat IoT (ESP32 + MQTT)  •  State Machine Backend (Flask)  •  Validasi SVM RBF & OCR Resi  •  Notifikasi Telegram & Pengambilan (RFID / OTP)", font=F_SUB, fill="#C4B5FD")

    # ================= 3 KOLOM CONTAINER =================
    # Gutter kiri: 780..910 (130 px), Gutter kanan: 1650..1780 (130 px)
    cols = [
        (40, 152, 780, 1365, "1. PENITIPAN PAKET & IOT (KURIR)", BLUE_BG, BLUE_BD, BLUE_TX),
        (910, 152, 1650, 1365, "2. ANALISIS VISION & STATE MACHINE (BACKEND)", PURP_BG, PURP_BD, PURP_TX),
        (1780, 152, 2520, 1365, "3. NOTIFIKASI & PENGAMBILAN (PENGHUNI & ADMIN)", GREEN_BG, GREEN_BD, GREEN_TX),
    ]
    for x1, y1, x2, y2, title, bg, bd, tx in cols:
        d.rounded_rectangle((x1, y1, x2, y2), radius=20, fill=WHITE, outline=BORDER, width=2)
        d.rounded_rectangle((x1, y1, x2, y1 + 56), radius=20, fill=bg, outline=bd, width=2)
        d.text((x1 + 24, y1 + 14), title, font=F_COL, fill=tx)

    # ================= KOLOM 1: KURIR & ESP32 =================
    b0 = (70, 232, 750, 352)
    draw_box(d, b0, "Pra-Deposit (Opsional — Penghuni)", [
        "• Penghuni mendaftarkan nomor resi di web (/penghuni/daftar)",
        "• Data tersimpan di SQLite dengan status Parcel = 'menunggu'",
    ], fill=GRAY_BG, outline=GRAY_BD, title_color=GRAY_TX, badge="Web Penghuni", badge_color=GRAY_TX)

    b1 = (70, 412, 750, 552)
    draw_box(d, b1, "1. Kurir Tekan Tombol Fisik 'Titip Paket'", [
        "• Tombol GPIO 4 ditekan -> ESP32 kirim event MQTT: button=press",
        "• Syarat buka: State IDLE_OPEN/DIAMBIL, sensor empty, tidak ada paket",
        "• Jika ditolak: lampu berkedip 2x (TOMBOL_DITOLAK)",
    ], fill=WHITE, outline=BLUE_BD, title_color=BLUE_TX, badge="IDLE_OPEN", badge_color=BLUE_BD)

    b2 = (70, 612, 750, 736)
    draw_box(d, b2, "2. Pintu Loker Terbuka & Lampu Menyala", [
        "• Backend kirim perintah MQTT: UNLOCK (solenoid buka) & LIGHT ON",
        "• Kurir membuka pintu dan memasukkan paket ke dalam ruang loker",
    ], fill=WHITE, outline=BLUE_BD, title_color=BLUE_TX, badge="MQTT cmd", badge_color=BLUE_BD)

    b3 = (70, 796, 750, 940)
    draw_box(d, b3, "3. Deteksi Objek & Penutupan Pintu", [
        "• Sensor Ultrasonik (HC-SR04) deteksi jarak < baseline (object=present)",
        "• Kurir menutup pintu -> Reed Switch & Kunci aktif (door=closed, lock=locked)",
        "• Jika paket diambil kembali sebelum tertutup -> kembali ke IDLE_OPEN",
    ], fill=WHITE, outline=BLUE_BD, title_color=BLUE_TX, badge="PAKET_MASUK", badge_color=BLUE_BD)

    b4 = (70, 1000, 750, 1125)
    draw_box(d, b4, "4. Jeda Stabilisasi Sensor (Tenang)", [
        "• Paket diam di dalam loker tertutup selama TENANG_MS (1,5 detik)",
        "• Memastikan tangan kurir sudah keluar & pintu benar-benar terkunci",
    ], fill=WHITE, outline=BLUE_BD, title_color=BLUE_TX, badge="MENUNGGU_TENANG", badge_color=BLUE_BD)

    b_mqtt = (70, 1185, 750, 1335)
    draw_box(d, b_mqtt, "Protokol Transport: ESP32 <-> Broker MQTT <-> Flask", [
        "• Topik: E41241494/smartlocker/<device_id>/{cmd, event, status, ack, online}",
        "• Cadangan: USB Serial (COM) & In-Process Simulator (HARDWARE_MODE=mock)",
        "• Auto-sinkronisasi kalibrasi jarak (CAL) jika ESP32 sempat restart",
    ], fill=BLUE_BG, outline=BLUE_BD, title_color=BLUE_TX, badge="QoS 1 JSON", badge_color=BLUE_TX)

    # ================= KOLOM 2: BACKEND & VISION =================
    c1 = (940, 232, 1620, 356)
    draw_box(d, c1, "5. Capture Kamera Loker (Worker Thread)", [
        "• Kamera (USB / Iriun / IP Webcam) memotret 1 frame RGB bukti deposit",
        "• Foto disimpan ke uploads/deposit-<id>.jpg",
    ], fill=WHITE, outline=PURP_BD, title_color=PURP_TX, badge="ANALISIS", badge_color=PURP_BD)

    c2 = (940, 412, 1620, 580)
    draw_box(d, c2, "6. Klasifikasi SVM Kernel RBF (C = 5)", [
        "• Prapemrosesan: CLAHE + Bilateral Filter -> Resize 64×64",
        "• Ekstraksi 1.812 Fitur: HOG (1.764) + Histogram Warna RGB (48)",
        "• Prediksi 3 Kelas: ada_resi | bukanresi_m | tidak_ada_resi",
        "• Syarat lolos: kelas == 'ada_resi' DAN confidence margin >= 0.30",
    ], fill=WHITE, outline=PURP_BD, title_color=PURP_TX, badge="SVM RBF", badge_color=PURP_BD)

    c_tolak = (940, 640, 1620, 788)
    draw_box(d, c_tolak, "Cabang Ditolak (Bukan Resi / Tanpa Resi)", [
        "• Jika percobaan < 3x: UNLOCK + Lampu kedip 4x -> kurir atur ulang posisi",
        "• Jika percobaan >= 3x (BATAS_TOLAK): UNLOCK + Alert Telegram ke Admin",
        "  dan loker dikunci sementara pada state TUNGGU_ADMIN",
    ], fill=RED_BG, outline=RED_BD, title_color=RED_TX, badge="DITOLAK / TUNGGU_ADMIN", badge_color=RED_BD)

    c3 = (940, 848, 1620, 990)
    draw_box(d, c3, "7. Pembacaan Resi: Barcode/QR & OCR", [
        "• Prioritas 1: Deteksi Barcode / QR Code dengan zxing-cpp",
        "• Prioritas 2: OCR teks label pengiriman (vision/ocr_resi.py)",
        "• Mengekstrak kandidat Nomor Resi dan Nama Penerima",
    ], fill=WHITE, outline=PURP_BD, title_color=PURP_TX, badge="Barcode + OCR", badge_color=PURP_BD)

    c4 = (940, 1050, 1620, 1185)
    draw_box(d, c4, "8. Pencocokan Penerima (Matcher)", [
        "• Cocokkan No. Resi (exact / jarak Levenshtein <= RESI_JARAK_MAKS)",
        "• Atau Fuzzy Matching Nama Penghuni aktif (RapidFuzz & cek ambiguitas)",
    ], fill=WHITE, outline=PURP_BD, title_color=PURP_TX, badge="Matcher", badge_color=PURP_BD)

    c_manual = (940, 1235, 1620, 1340)
    draw_box(d, c_manual, "Tidak Dikenali -> Perlu Manual", [
        "• Lampu OFF & kirim peringatan Telegram ke Admin (deposit tak dikenali)",
        "• Admin menetapkan penghuni secara manual di /admin/deposits",
    ], fill=WARN_BG, outline=WARN_BD, title_color=WARN_TX, badge="TERSIMPAN_PERLU_MANUAL", badge_color=WARN_BD)

    # ================= KOLOM 3: NOTIFIKASI & PENGAMBILAN =================
    r1 = (1810, 232, 2490, 380)
    draw_box(d, r1, "9. Paket Tersimpan & Buat OTP 6-Digit", [
        "• Status Parcel -> 'tersimpan', Lampu Loker dimatikan (LIGHT OFF)",
        "• Generate kode OTP 6-digit sekali pakai (disimpan dalam bentuk hash)",
        "• Juga dicapai setelah Admin melakukan Assign Manual pada deposit",
    ], fill=WHITE, outline=GREEN_BD, title_color=GREEN_TX, badge="TERSIMPAN", badge_color=GREEN_BD)

    r2 = (1810, 436, 2490, 562)
    draw_box(d, r2, "10. Notifikasi Realtime ke Penghuni", [
        "• Bot Telegram mengirim pesan paket masuk + kode OTP 6-digit ke penghuni",
        "• Foto bukti & detail paket dapat dilihat di Web Penghuni (/penghuni)",
    ], fill=WHITE, outline=GREEN_BD, title_color=GREEN_TX, badge="Telegram + Web", badge_color=GREEN_BD)

    r3a = (1810, 622, 2135, 782)
    draw_box(d, r3a, "11A. Tap Kartu RFID", [
        "• Tempel kartu di MFRC522",
        "• ESP32 kirim UID via MQTT",
        "• Cek warga aktif & punya",
        "  paket berstatus 'tersimpan'",
    ], fill=WHITE, outline=GREEN_BD, title_color=GREEN_TX, badge="RFID", badge_color=GREEN_BD)

    r3b = (2165, 622, 2490, 782)
    draw_box(d, r3b, "11B. Input Kode OTP", [
        "• Penghuni buka /ambil",
        "• Masukkan 6 digit OTP",
        "• Cek hash, masa berlaku,",
        "  & batas salah (maks 5x)",
    ], fill=WHITE, outline=GREEN_BD, title_color=GREEN_TX, badge="Web OTP", badge_color=GREEN_BD)

    r4 = (1810, 848, 2490, 998)
    draw_box(d, r4, "12. Buka Kunci untuk Pengambilan", [
        "• Backend kirim MQTT: UNLOCK & LIGHT ON",
        "• Tenggang waktu 10 detik untuk membuka pintu",
        "• Jika pintu tidak dibuka dalam 10 detik -> batal & kembali ke TERSIMPAN",
    ], fill=WHITE, outline=GREEN_BD, title_color=GREEN_TX, badge="PENGAMBILAN", badge_color=GREEN_BD)

    r5 = (1810, 1055, 2490, 1185)
    draw_box(d, r5, "13. Paket Diambil & Siklus Selesai", [
        "• Penghuni mengangkat paket (object=empty) dan menutup pintu (door=closed)",
        "• Status Parcel -> 'diambil', Lampu OFF, loker siap untuk kurir berikutnya",
    ], fill=GREEN_BG, outline=GREEN_BD, title_color=GREEN_TX, badge="DIAMBIL", badge_color=GREEN_TX)

    r_admin = (1810, 1225, 2490, 1340)
    draw_box(d, r_admin, "Keamanan & Monitor Admin (/admin/monitor)", [
        "• Pantau SSE Realtime, Daftar Kartu RFID (Tap-to-Register 120 dtk), Kalibrasi",
        "• Deteksi Anomali: DOOR_FORCED, PAKET_HILANG, PINTU_TERBUKA_LAMA -> Telegram",
    ], fill=PURP_BG, outline=PURP_BD, title_color=PURP_TX, badge="Admin & Alert", badge_color=PURP_BD)

    # ================= SEMUA PANAH (DIGAMBAR DI ATAS KOTAK) =================
    # Panah internal Kolom 1
    draw_arrow(d, (410, 352), (410, 412), color=GRAY_BD)
    draw_arrow(d, (410, 552), (410, 612), color=BLUE_BD, label="Valid: Buka Kunci")
    draw_arrow(d, (410, 736), (410, 796), color=BLUE_BD, label="Paket Masuk")
    draw_arrow(d, (410, 940), (410, 1000), color=BLUE_BD, label="door=closed & lock=locked")

    # Gutter 1 (x = 780..910):
    # 1) Panah dari b4 (750, 1062) -> naik di x=865 -> masuk c1 (940, 294)
    draw_ortho_arrow(d, [(750, 1062), (865, 1062), (865, 294), (940, 294)], color=PURP_BD, label="Timer Tenang Selesai", label_pos=(845, 580))

    # 2) Panah balik dari c_tolak (940, 714) -> turun di x=815 -> masuk b3 (750, 868)
    draw_ortho_arrow(d, [(940, 714), (815, 714), (815, 868), (750, 868)], color=RED_BD, label="< 3x: Atur Ulang", label_pos=(845, 790))

    # Panah internal Kolom 2
    draw_arrow(d, (1280, 356), (1280, 412), color=PURP_BD)
    draw_arrow(d, (1280, 580), (1280, 640), color=RED_BD, label="Tidak Lolos SVM")
    draw_arrow(d, (1280, 990), (1280, 1050), color=PURP_BD)
    draw_arrow(d, (1280, 1185), (1280, 1235), color=WARN_BD, label="Gagal Cocok")

    # Gutter 2 (x = 1650..1780):
    # 1) Lolos SVM: dari kanan c2 (1620, 496) -> x=1672 -> masuk kanan c3 (1620, 919)
    draw_ortho_arrow(d, [(1620, 496), (1672, 496), (1672, 919), (1620, 919)], color=GREEN_BD, label="Lolos: ada_resi", label_pos=(1700, 650))

    # 2) Penerima Cocok: dari kanan c4 (1620, 1117) -> x=1715 -> masuk kiri r1 (1810, 285)
    draw_ortho_arrow(d, [(1620, 1117), (1715, 1117), (1715, 285), (1810, 285)], color=GREEN_BD, label="Penerima Cocok", label_pos=(1715, 1030))

    # 3) Assign Manual: dari kanan c_manual (1620, 1287) -> x=1755 -> masuk kiri r1 (1810, 335)
    draw_ortho_arrow(d, [(1620, 1287), (1755, 1287), (1755, 335), (1810, 335)], color=WARN_BD, label="Assign Manual", label_pos=(1715, 1230))

    # Panah internal Kolom 3
    draw_arrow(d, (2150, 380), (2150, 436), color=GREEN_BD)
    draw_arrow(d, (1972, 562), (1972, 622), color=GREEN_BD, label="Metode 1")
    draw_arrow(d, (2327, 562), (2327, 622), color=GREEN_BD, label="Metode 2")
    draw_arrow(d, (1972, 782), (1972, 848), color=GREEN_BD, label="Valid")
    draw_arrow(d, (2327, 782), (2327, 848), color=GREEN_BD, label="Valid")
    draw_arrow(d, (2150, 998), (2150, 1055), color=GREEN_BD, label="empty + closed")

    # ================= FOOTER LEGEND =================
    fy = 1388
    d.rounded_rectangle((40, fy, W - 40, fy + 64), radius=14, fill=WHITE, outline=BORDER, width=2)
    legend = [
        (BLUE_BD, "Tahap Fisik & IoT (ESP32 / MQTT)"),
        (PURP_BD, "Tahap AI Vision & State Machine (SVM RBF + OCR)"),
        (GREEN_BD, "Tahap Penyimpanan, Notifikasi & Pengambilan"),
        (WARN_BD, "Penanganan Manual Admin (Fallback)"),
        (RED_BD, "Penolakan Paket Otomatis (Reject)"),
    ]
    lx = 75
    for col, text in legend:
        d.rounded_rectangle((lx, fy + 19, lx + 26, fy + 45), radius=6, fill=col)
        d.text((lx + 36, fy + 20), text, font=F_TXT, fill=INK)
        lx += 485

    img.save(jalur, format="PNG", optimize=True)
    return jalur


if __name__ == "__main__":
    p = buat_diagram(OUT)
    assert p.is_file() and p.stat().st_size > 50_000
    print(f"Berhasil membuat gambar: {p} ({p.stat().st_size:,} bytes)")
