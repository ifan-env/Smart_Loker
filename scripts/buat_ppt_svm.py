"""Buat file PPTX: Metodologi SVM RBF (C=5) pada proyek Smart Parcel Locker."""
from pathlib import Path
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

OUT = Path(__file__).resolve().parents[1] / "Metodologi_SVM_RBF_C5_Smart_Loker.pptx"

BG = RGBColor(246, 245, 250)
INK = RGBColor(28, 28, 34)
MUTED = RGBColor(95, 95, 110)
ACCENT = RGBColor(108, 71, 255)
CARD = RGBColor(255, 255, 255)
BORDER = RGBColor(225, 222, 238)


def buat_ppt(jalur: Path):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    def tambah_slide(judul, subjudul, kartu):
        s = prs.slides.add_slide(blank)
        bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
        bg.fill.solid()
        bg.fill.fore_color.rgb = BG
        bg.line.fill.background()

        bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6), Inches(0.55), Inches(0.12), Inches(0.75))
        bar.fill.solid()
        bar.fill.fore_color.rgb = ACCENT
        bar.line.fill.background()

        tb = s.shapes.add_textbox(Inches(0.85), Inches(0.45), Inches(11.8), Inches(0.95))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = judul
        p.font.size = Pt(25)
        p.font.bold = True
        p.font.color.rgb = INK
        if subjudul:
            p2 = tf.add_paragraph()
            p2.text = subjudul
            p2.font.size = Pt(13)
            p2.font.color.rgb = MUTED

        n = len(kartu)
        gap = Inches(0.3)
        total_w = Inches(12.133)
        w = (total_w - gap * (n - 1)) / n
        for i, (kjudul, poin) in enumerate(kartu):
            x = Inches(0.6) + i * (w + gap)
            y = Inches(1.65)
            h = Inches(5.25)
            c = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
            c.fill.solid()
            c.fill.fore_color.rgb = CARD
            c.line.color.rgb = BORDER
            c.line.width = Pt(1)

            ctb = s.shapes.add_textbox(x + Inches(0.25), y + Inches(0.2), w - Inches(0.5), h - Inches(0.4))
            ctf = ctb.text_frame
            ctf.word_wrap = True
            cp = ctf.paragraphs[0]
            cp.text = kjudul
            cp.font.size = Pt(16)
            cp.font.bold = True
            cp.font.color.rgb = ACCENT
            for b in poin:
                bp = ctf.add_paragraph()
                bp.text = "• " + b
                bp.font.size = Pt(13.5)
                bp.font.color.rgb = INK
                bp.space_before = Pt(8)

    # Slide 1: Judul
    s0 = prs.slides.add_slide(blank)
    bg0 = s0.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
    bg0.fill.solid()
    bg0.fill.fore_color.rgb = INK
    bg0.line.fill.background()
    tb0 = s0.shapes.add_textbox(Inches(1.0), Inches(2.0), Inches(11.3), Inches(3.8))
    tf0 = tb0.text_frame
    tf0.word_wrap = True
    p0 = tf0.paragraphs[0]
    p0.text = "METODOLOGI KLASIFIKASI PAKET\nSVM KERNEL RBF (C = 5)"
    p0.font.size = Pt(38)
    p0.font.bold = True
    p0.font.color.rgb = RGBColor(255, 255, 255)
    p1 = tf0.add_paragraph()
    p1.text = "Smart Parcel Locker — Validasi Otomatis Keberadaan Resi Paket"
    p1.font.size = Pt(18)
    p1.font.color.rgb = RGBColor(190, 180, 255)
    p1.space_before = Pt(16)
    p2 = tf0.add_paragraph()
    p2.text = "Alur: CLAHE + Bilateral Filter  →  HOG & Histogram RGB (1.812 Fitur)  →  StandardScaler  →  SVM RBF (C=5)"
    p2.font.size = Pt(13.5)
    p2.font.color.rgb = RGBColor(210, 210, 220)
    p2.space_before = Pt(24)

    # Slide 2: Peran & Kelas
    tambah_slide(
        "1. Peran SVM & Definisi Kelas Klasifikasi",
        "Gerbang validasi otomatis sebelum pembacaan nomor resi/nama penerima dengan QR & OCR",
        [
            ("Kapan SVM Dijalankan?", [
                "Sensor ultrasonik mendeteksi objek masuk (OBJECT PRESENT).",
                "Pintu tertutup & solenoid terkunci (DOOR CLOSED, LOCK LOCKED).",
                "Lampu dalam loker menyala (LIGHT ON) & jeda tenang 1,5 detik selesai.",
                "Webcam dalam loker memotret 1 frame RGB untuk dianalisis.",
                "Tidak ada kelas loker kosong karena kondisi kosong sudah difilter sensor jarak.",
            ]),
            ("3 Kelas Target Klasifikasi", [
                "ada_resi : Paket dengan label/resi asli jasa pengiriman (DITERIMA -> lanjut OCR).",
                "bukanresi_m : Paket dengan kertas/tulisan tempelan bukan resi (DITOLAK).",
                "tidak_ada_resi : Kardus/paket polos tanpa label resi (DITOLAK).",
                "Jika ditolak: pintu otomatis UNLOCK & lampu berkedip (maks. 3x percobaan).",
            ]),
        ],
    )

    # Slide 3: Prapemrosesan
    tambah_slide(
        "2. Tahap Prapemrosesan Citra (Preprocessing)",
        "Menyeragamkan pencahayaan di dalam loker & meredam noise kamera tanpa mengaburkan tepi label resi",
        [
            ("1. Konversi & CLAHE", [
                "Citra input dikonversi ke format RGB dan Grayscale (uint8).",
                "CLAHE (Contrast Limited Adaptive Histogram Equalization):",
                "Parameter: clipLimit = 2.0, tileGridSize = (8, 8).",
                "Tujuan: Meratakan kontras lokal akibat pantulan lampu LED di dalam ruang loker.",
            ]),
            ("2. Bilateral Filter & Normalisasi", [
                "Bilateral Filter pada citra grayscale hasil CLAHE:",
                "Parameter: d = 9, sigmaColor = 75, sigmaSpace = 75.",
                "Tujuan: Menghaluskan noise permukaan kardus/plastik namun menjaga ketajaman tepi garis & teks resi.",
                "Resize ke 64 × 64 piksel dan normalisasi nilai piksel ke rentang [0, 1].",
            ]),
        ],
    )

    # Slide 4: Ekstraksi Fitur (1.812 Fitur)
    tambah_slide(
        "3. Ekstraksi Fitur Hibrida (Total: 1.812 Fitur)",
        "Menggabungkan struktur gradien tepi lokal (HOG) dan distribusi warna permukaan paket (Histogram RGB)",
        [
            ("Fitur Bentuk & Tekstur: HOG (1.764 Fitur)", [
                "Input: citra grayscale 64×64 pasca-prapemrosesan.",
                "orientations = 9 arah orientasi gradien.",
                "pixels_per_cell = (8, 8) -> membentuk 8×8 sel.",
                "cells_per_block = (2, 2) -> menghasilkan 7×7 posisi blok.",
                "block_norm = 'L2-Hys'.",
                "Total dimensi HOG: 7 × 7 × 2 × 2 × 9 = 1.764 fitur.",
            ]),
            ("Fitur Warna: Histogram RGB (48 Fitur)", [
                "Input: citra RGB yang di-resize ke 64×64 piksel.",
                "Histogram dihitung terpisah pada 3 kanal warna (R, G, B).",
                "Jumlah bin = 16 per kanal pada rentang intensitas (0, 256).",
                "Total dimensi warna: 3 kanal × 16 bin = 48 fitur.",
                "Normalisasi L1 (dibagi total jumlah piksel) lalu digabung dengan HOG -> 1.812 fitur.",
            ]),
        ],
    )

    # Slide 5: Formulasi SVM RBF C=5
    tambah_slide(
        "4. Pemodelan SVM Kernel RBF dengan Parameter C = 5",
        "Standardisasi Z-score dan pemetaan non-linear untuk memisahkan resi asli vs tempelan bukan resi",
        [
            ("StandardScaler & Kernel RBF", [
                "StandardScaler: menstandardisasi 1.812 fitur agar berpusat di mean = 0 dan variansi = 1.",
                "Kernel Radial Basis Function (RBF): K(x, x') = exp(-γ ||x - x'||²).",
                "Memetakan fitur ke ruang dimensi tinggi untuk menangani batas keputusan non-linear.",
                "Parameter gamma = 'scale' -> γ = 1 / (n_fitur × Var(X)) ≈ 1 / 1812 ≈ 0,000552.",
            ]),
            ("Peran Parameter Regularisasi C = 5", [
                "Parameter C mengontrol trade-off antara lebar margin dan penalti kesalahan klasifikasi.",
                "C = 5 (lebih tegas dibanding default C = 1) memberi penalti lebih besar pada kesalahan di data latih.",
                "Membuat hyperplane lebih presisi membedakan pola barcode/kotak resi asli dari tulisan tempelan (bukanresi_m).",
                "Dikombinasikan dengan γ = 'scale' agar tetap stabil dan tidak overfitting.",
            ]),
        ],
    )

    # Slide 6: Varian Pendamping & Strategi Evaluasi
    tambah_slide(
        "5. Skema Validasi & Varian Pendamping Ber-Epoch",
        "Pencegahan kebocoran data (data leakage) dan pemantauan konvergensi pelatihan per epoch",
        [
            ("Anti Data-Leakage: StratifiedGroupKFold", [
                "Dataset memuat foto asli beserta variasi rotasinya (_r90, _r180, _r270).",
                "StratifiedGroupKFold (5-fold, seed = 42) mengikat foto asli dan seluruh rotasinya dalam satu grup.",
                "Menjamin 0 grup tumpang tindih antara data latih dan data uji sehingga evaluasi akurat.",
            ]),
            ("SVC RBF C=5 vs Varian Epoch (Nystroem + SGD)", [
                "Model Utama: SVC(kernel='rbf', C=5, gamma='scale') dioptimasi dengan algoritma SMO hingga konvergen (syarat KKT).",
                "Varian Pendamping (vision/svm_epoch.py): aproksimasi Nystroem RBF (300 komponen) + SGDClassifier(loss='hinge').",
                "Memungkinkan visualisasi kurva Hinge Loss & akurasi uji per epoch (akurasi terbaik pada epoch ke-18).",
            ]),
        ],
    )

    # Slide 7: Inferensi & Ambang Kepercayaan (Confidence Margin)
    tambah_slide(
        "6. Inferensi Real-Time, Confidence Margin & Hasil Evaluasi",
        "Implementasi produksi pada app/services/svm_service.py dan evaluasi dataset",
        [
            ("Ambang Kepercayaan (SVM_MIN_MARGIN = 0.30)", [
                "Model mengeluarkan skor decision_function untuk masing-masing dari 3 kelas.",
                "Margin kepercayaan = Skor_Tertinggi_1 - Skor_Tertinggi_2.",
                "Syarat paket diterima: kelas == 'ada_resi' DAN margin >= 0.30.",
                "Jika margin < 0.30 -> status ragu = True, paket ditolak otomatis untuk mencegah false accept.",
            ]),
            ("Hasil Evaluasi & Integrasi Sistem", [
                "Akurasi pengujian pada dataset proyek (920 citra): 93,4% (scripts/uji_model_folder.py).",
                "Model dimuat sekali saat startup (singleton) dengan pengecekan ketat 1.812 fitur & versi scikit-learn (1.9.1).",
                "Inferensi berjalan di worker thread terpisah agar pembacaan sensor pintu/RFID/MQTT tidak terblokir.",
            ]),
        ],
    )

    prs.save(jalur)
    return len(prs.slides)


if __name__ == "__main__":
    n = buat_ppt(OUT)
    assert OUT.is_file() and n == 7
    print(f"Berhasil membuat {OUT.name} ({n} slide)")
