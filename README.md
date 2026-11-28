# Smart Parcel Locker — Web & Backend (Flask)

Loker paket pintar: kurir memasukkan paket dan menutup pintu, sistem yang
mendeteksi, memotret, mengklasifikasi (SVM), mengenali penerima (barcode/OCR),
lalu mengirim notifikasi. Penghuni mengambil dengan RFID atau OTP.

## Menjalankan

```powershell
cd "D:\Sekolah\tugas\kuliah\Sems 5\Project\Smart_Loker"
pip install -r requirements.txt      # sekali saja
copy .env.example .env               # lalu sesuaikan
python run.py
```

Buka <http://127.0.0.1:5000> — akun awal: `admin/admin123`, `A1/budi123`,
`A2/siti123`. **Ganti sebelum dipakai sungguhan.**

Secara bawaan `HARDWARE_MODE=mock` dan `CAMERA_MODE=mock`, jadi aplikasi jalan
penuh tanpa hardware. Halaman admin punya tombol skenario simulasi.

## Mode MQTT (hardware nyata)

ESP32 dan backend berkomunikasi lewat **MQTT** (JSON), bukan USB serial.
Backend tetap memakai state machine yang sama; transportnya saja yang berbeda
(`app/services/mqtt_service.py`). USB serial masih tersedia sebagai cadangan.

### 1. Broker Mosquitto (opsional — hanya untuk broker lokal)

Kalau memakai broker online (Mosquitto di server, di belakang Cloudflare),
lewati bagian ini dan langsung ke **Isi firmware ESP32**.

1. Unduh installer Windows dari <https://mosquitto.org/download/> lalu install.
2. Jalankan broker dengan konfigurasi contoh dari proyek ini (PowerShell
   **Administrator**):

   ```powershell
   & "C:\Program Files\mosquitto\mosquitto.exe" `
     -c "D:\Sekolah\tugas\kuliah\Sems 5\Project\Smart_Loker\scripts\mosquitto.example.conf" -v
   ```

   Baris penting di konfigurasi itu: `listener 1883 0.0.0.0` (agar ESP32 bisa
   menyambung) dan `allow_anonymous true` (khusus LAN).
3. Buka port 1883 di Windows Firewall:

   ```powershell
   New-NetFirewallRule -DisplayName "Smart Locker MQTT (1883)" `
     -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
   ```

4. Cek dari laptop: `Test-NetConnection 127.0.0.1 -Port 1883`.

> **Jangan** meneruskan port 1883 dari router ke internet. Konfigurasi contoh
> memakai `allow_anonymous true`, jadi aman hanya di Wi-Fi lokal. Untuk
> produksi, aktifkan `password_file` di Mosquitto dan isi `MQTT_USERNAME` /
> `MQTT_PASSWORD` di `.env` serta `config.h`.

### 2. Isi firmware ESP32

1. Buka `Arduino/locker_firmware_mqtt/locker_firmware_mqtt.ino`.
2. Tidak perlu library MQTT tambahan: firmware memakai **esp-mqtt** bawaan
   core ESP32 (MQTT over WebSocket). Cukup pasang **ArduinoJson 7**,
   **MFRC522**, dan **LiquidCrystal I2C** (Frank de Brabander).
3. Salin `config.example.h` menjadi `config.h` di folder yang sama, lalu isi
   `WIFI_SSID` dan `WIFI_PASSWORD`. `MQTT_HOST`/`MQTT_PORT`/`MQTT_WS_PATH`
   sudah menunjuk broker online (`ws://mqtt.walker880.my.id:8080/mqtt`).
4. Upload. Buka Serial Monitor 115200 untuk melihat log koneksi.

### 3. Nyalakan backend

Tambahkan ke `.env` (atau ubah yang sudah ada):

```dotenv
HARDWARE_MODE=mqtt
MQTT_URL=wss://mqtt.walker880.my.id:443/mqtt
MQTT_DEVICE_ID=locker01
MQTT_TOPIC_PREFIX=E41241494/smartlocker
```

`MQTT_URL` backend dan URI di `config.h` harus menunjuk **broker yang sama**.
Cloudflare hanya membuka port WebSocket untuk broker ini, jadi ESP32 memakai
`ws://` port 8080 dan backend `wss://` port 443. Pastikan `MQTT_DEVICE_ID` sama
dengan `config.h` firmware.

Lalu `python run.py`. Di halaman **Monitor** chip transport harus berubah
menjadi `MQTT ESP32 terhubung`. Tombol admin (buka, kalibrasi, lampu) langsung
mengirim perintah ke ESP32.

### Topik dan payload

Prefix: `E41241494/smartlocker/<device_id>/` (QoS 1).

| Topik | Arah | Contoh |
|---|---|---|
| `.../cmd` | backend → ESP32 | `{"cmd":"unlock","ms":2000}`, `{"cmd":"light","state":"on"}`, `{"cmd":"cal"}`, `{"cmd":"ping"}` |
| `.../event` | ESP32 → backend | `{"type":"door","state":"closed"}`, `{"type":"dist","cm":12.4}`, `{"type":"rfid","uid":"A1B2C3D4"}`, `{"type":"alert","kind":"DOOR_FORCED"}` |
| `.../status` | ESP32 → backend | retained: `{"door":"closed","lock":"locked","object":"empty","light":"off","dist":30.0,"baseline":30.0}` |
| `.../ack` | ESP32 → backend | `{"type":"ok","for":"cal","baseline":25.0}`, `{"type":"pong"}`, `{"type":"err","msg":"..."}` |
| `.../online` | ESP32 | retained `{"online":true}`; LWT mengirim `{"online":false}` saat ESP32 mati |

Perintah teks lama tetap dipakai di dalam kode (`send("UNLOCK 3000")`), lalu
`mqtt_service` yang mengubahnya menjadi JSON. Jadi perilaku state machine
tidak berubah dan transport bisa ditukar kapan saja.

### Kembali ke serial (cadangan)

```dotenv
HARDWARE_MODE=serial
SERIAL_MODE=real
SERIAL_PORT=COM21
```

Firmware serial lama ada di `Arduino/locker_firmware2/locker_firmware2.ino`.
Untuk menjalankan simulator tanpa broker, gunakan `HARDWARE_MODE=mock`
(default) — simulator MQTT berjalan di dalam proses.

## Akses dari HP / device lain di Wi-Fi

Server sudah terbuka di `0.0.0.0:5000` (lihat `run.py`), jadi HP bisa membuka
halaman admin. `run.py` mencetak alamat jaringannya saat start, contoh:

```
  Lokal   : http://127.0.0.1:5000
  Jaringan: http://192.168.1.6:5000
```

Buka `http://<IP itu>:5000` dari HP yang satu Wi-Fi.

Kalau tidak bisa terhubung, Windows Firewall memblokir koneksi masuk —
terutama kalau jaringan Wi-Fi berkategori **Public**. Buka PowerShell
**sebagai Administrator** lalu jalankan:

```powershell
New-NetFirewallRule -DisplayName "Smart Locker Flask (5000)" `
  -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow
```

Atau set saja jaringan Wi-Fi ke Private: **Settings → Network & internet →
Wi-Fi → (nama jaringan) → profil jaringan → Private**.

Pastikan `app.run(host="0.0.0.0")` — jangan diganti `127.0.0.1`, karena itu
hanya bisa diakses dari laptop itu sendiri.

## Pindah ke hardware nyata

1. `python scripts/cek_kamera.py --simpan` → lihat snapshot dan nama perangkat,
   lalu catat yang mengarah ke dalam loker.
2. Isi `.env`: `CAMERA_MODE=real`, `CAMERA_NAMA=<nama perangkat>` (lebih stabil
   daripada `CAMERA_INDEX` yang bergeser saat DroidCam/OBS aktif), lalu
   `HARDWARE_MODE=mqtt` (lihat bagian **Mode MQTT** di atas). Untuk jalur
   cadangan serial: `HARDWARE_MODE=serial`, `SERIAL_MODE=real`,
   `SERIAL_PORT=COM21`.
3. Tombol **"Titip Paket"**: satu kaki ke **GPIO 4**, satu kaki ke **GND**
   (internal pull-up, tidak perlu resistor).
4. Kalau memakai serial: tutup Serial Monitor Arduino IDE (port tidak bisa
   dipakai dua aplikasi). Pada MQTT, Serial Monitor hanya untuk log debug.
5. Jalankan `python run.py`. Di halaman admin tekan **Kalibrasi** saat loker
   kosong dan pintu **tertutup**.

## Kamera HP (Android) untuk demo

Kalau webcam USB kualitasnya kurang, kamera HP bisa dipakai dengan dua cara.

### A. Virtual webcam (tanpa ubah kode)

Paling cepat: **Iriun Webcam** (gratis, 1080p, Android/iOS).

1. Install app Iriun di HP dan klien Windows dari <https://iriun.com>.
2. Sambungkan HP dan laptop ke WiFi yang sama (atau lewat USB).
3. Isi `.env`:

   ```dotenv
   CAMERA_MODE=real
   CAMERA_NAMA=Iriun
   CAMERA_URL=
   ```

4. Tes: `python scripts/cek_kamera.py --simpan`, lalu buka snapshot di
   `tests/frames/cek/`.

`CAMERA_NAMA` dicocokkan sebagian (substring), jadi `Iriun` cukup. Kalau nama
perangkat berbeda, lihat daftar yang dicetak skrip.

### B. URL stream (IP Webcam, Android)

1. Install **IP Webcam**, buka, atur resolusi 1280×720 atau 1920×1080,
   lalu **Start server**.
2. Catat alamatnya, mis. `http://192.168.1.40:8080`; stream video ada di
   `/video`.
3. Isi `.env`:

   ```dotenv
   CAMERA_MODE=real
   CAMERA_URL=http://192.168.1.40:8080/video
   CAMERA_NAMA=
   ```

4. Tes: `python scripts/cek_kamera.py --url http://192.168.1.40:8080/video --simpan`,
   lalu lihat `tests/frames/cek/url.jpg`.

Urutan prioritas sumber kamera: **`CAMERA_URL` → `CAMERA_NAMA` → `CAMERA_INDEX`**.
Kalau stream putus, service menutup capture dan membukanya lagi pada analisis
berikutnya.

### Tips saat demo

- Matikan **auto-lock**, **HDR**, **night mode**, dan **beauty/filter** di app
  kamera; kunci fokus/exposure kalau tersedia.
- HP dan laptop harus satu WiFi (mis. `BISKUIT`).
- Gunakan posisi, jarak, dan lampu yang sama seperti webcam lama.
- Model SVM dilatih dengan frame webcam dalam loker. Setelah ganti kamera,
  uji dulu lewat **Tes kamera** di admin dan masukkan paket contoh. Kalau SVM
  meleset padahal resi jelas, geser posisi/zoom dulu; opsi terakhir retrain
  dengan frame kamera HP.

## Struktur

```
app/
  config.py        semua parameter (atau .env)
  models.py        residents, parcels, deposits, pickup_codes, events, locker_state
  routes/          penghuni.py (web), admin.py (halaman), api.py (JSON + SSE)
  services/
    features.py    ekstraksi fitur — SALINAN PERSIS dari vision/svm_epoch.py
    svm_service.py memuat model sekali, klasifikasi()
    resi_service.py barcode/QR (zxing-cpp) + OCR (vision/ocr_resi.py)
    matcher.py     normalisasi resi, fuzzy nama
    serial_service.py thread serial + parser + simulator (cadangan)
    mqtt_service.py  transport MQTT (JSON) + simulator in-process
    locker_service.py state machine (satu-satunya penulis events/locker_state)
    camera_service.py frame webcam / mock
    notify.py      Telegram (tanpa token = log saja)
    otp.py         OTP 6 digit, hash, sekali pakai
  templates/
    admin/_shell.html      sidebar + kepala halaman
    web/_shell.html        top bar untuk penghuni
  static/style.css         sistem desain (token warna, kartu, pill, tabel)
scripts/           cek_kamera.py, uji_model_folder.py
tests/             pytest
```

## Halaman

| URL | Untuk | Isi |
|---|---|---|
| `/login` | semua | masuk dengan nomor kamar + password |
| `/admin` | admin | beranda: ringkasan, aktivitas, kondisi perangkat |
| `/admin/monitor` | admin | monitor realtime (SSE): ilustrasi loker berengsel samping, state machine, lampu, hasil analisis SVM/OCR, foto bukti, aktivitas |
| `/admin/deposits` | admin | riwayat deposit + penetapan penerima manual |
| `/admin/events` | admin | log kejadian dengan filter tingkat |
| `/admin/kamar` | admin | tabel penghuni, form tambah/edit penghuni (RFID lewat tempel kartu) |
| `/admin/simulasi` | admin | 6 skenario uji (hanya saat `HARDWARE_MODE=mock`) |
| `/penghuni` | penghuni | daftar paket |
| `/penghuni/daftar` | penghuni | daftarkan resi |
| `/penghuni/paket/<id>` | penghuni | detail + foto bukti |
| `/ambil` | penghuni | ambil paket dengan OTP / RFID |

Desain antarmuka dibuat di FigCraft (dokumen "Smart Locker") dan diterapkan ke
template: sidebar lavender, kartu putih, aksen ungu, tinta `#1C1C22`.


## Uji

```powershell
pytest -q
python scripts/uji_model_folder.py     # akurasi + confusion matrix untuk laporan
```

## Protokol

**MQTT (utama).** Topik dan payload JSON dijelaskan di bagian **Mode MQTT**.
Backend tetap mengirim perintah teks internal (`UNLOCK [ms]`, `LOCK`,
`LIGHT ON|OFF`, `STATUS`, `CAL`, `PING`) yang diubah menjadi JSON oleh
`mqtt_service`.

**Serial (cadangan).** Perintah: `UNLOCK [ms]`, `LOCK`, `LIGHT ON|OFF`,
`STATUS`, `CAL`, `PING`. Event: `EVT DOOR|LOCK|OBJECT|LIGHT|SOLENOID ...`,
`EVT DIST <cm>`, `EVT RFID <UID>`, `EVT BUTTON PRESS`,
`EVT ALERT DOOR_FORCED|LOCK_FORCED`.

## Daftar kartu RFID

Tidak ada halaman terpisah. Kartu didaftarkan **di dalam form penghuni**
(`/admin/kamar`), baik saat menambah maupun mengedit:

1. Isi nama dan nomor kamar, lalu tekan **Tempel kartu**.
2. Tempelkan kartu ke reader loker — field RFID terisi otomatis (read-only,
   tidak bisa diketik). Form menampilkan sisa waktu 120 detik.
3. Tekan **Tambah penghuni** / **Simpan perubahan**.

Tombol **Edit** di tabel memuat data penghuni ke form yang sama (nama, nomor
kamar, RFID; password tidak diubah dari sini). **Lepas** menghapus `rfid_uid`
tanpa menghapus akun.

Selama sesi tempel kartu aktif, tap RFID hanya ditahan di server dan tidak
diproses sebagai pengambilan paket — kartu yang belum terdaftar pun aman
ditempel. Satu kartu hanya boleh dipakai satu penghuni; kalau sudah terpakai,
form langsung memberi tahu pemiliknya dan penyimpanan ditolak.

Firmware yang dipakai:

- MQTT (utama): `Arduino/locker_firmware_mqtt/locker_firmware_mqtt.ino`
  (butuh `config.h`, lihat `config.example.h`)
- Serial (cadangan): `Arduino/locker_firmware2/locker_firmware2.ino`

Keduanya mendukung lampu dan tombol "Titip Paket" di GPIO 4.
