"""Smoke test web: login, halaman utama, endpoint status."""
import json

from app.models import Resident


def test_halaman_login_tersedia(client):
    r = client.get("/login")
    assert r.status_code == 200
    assert b"Masuk" in r.data


def test_root_mengarah_ke_login(client):
    r = client.get("/")
    assert r.status_code == 302
    assert "/login" in r.headers["Location"]


def test_login_berhasil_dan_masuk_dashboard(client, app):
    with app.app_context():
        assert Resident.query.filter_by(nomor_kamar="A1").first() is not None
    r = client.post("/login", data={"kamar": "A1", "password": "budi123"},
                    follow_redirects=False)
    assert r.status_code == 302
    r2 = client.get("/penghuni")
    assert r2.status_code == 200
    assert "Paket Saya" in r2.data.decode()


def test_login_salah_ditolak(client):
    r = client.post("/login", data={"kamar": "A1", "password": "salah"})
    assert r.status_code == 200
    assert "salah" in r.data.decode().lower()


def test_api_status_butuh_login(client, app):
    assert client.get("/api/status").status_code == 302
    client.post("/login", data={"kamar": "admin", "password": "admin123"})
    r = client.get("/api/status")
    assert r.status_code == 200
    data = r.get_json()
    assert data["ok"] is True
    assert data["data"]["state"] in {
        "IDLE_OPEN", "PAKET_MASUK", "MENUNGGU_TENANG", "ANALISIS",
        "TERSIMPAN", "TERSIMPAN_PERLU_MANUAL", "PENGAMBILAN", "DIAMBIL",
        "TUNGGU_ADMIN",
    }
    assert data["data"]["batas_tolak"] >= 1
    assert data["data"]["auto_unlock_maks"] >= 1
    assert data["data"]["lampu_maks"] > 0
    assert data["data"]["unlock_ms"] > 0


def test_halaman_admin_butuh_login(client):
    r = client.get("/admin")
    assert r.status_code == 302
    assert "/login" in r.headers["Location"]


def test_admin_bisa_masuk_beranda(client, app):
    from app.models import Event, db
    with app.app_context():
        db.session.add(Event(type="TES_DENYUT", severity="info", payload="{}"))
        db.session.commit()
    client.post("/login", data={"kamar": "admin", "password": "admin123"})
    r = client.get("/admin")
    assert r.status_code == 200
    html = r.data.decode()
    assert "Beranda" in html
    assert "denyut-batang kosong" in html
    assert '<em class="denyut-nilai">' in html


def test_semua_halaman_admin_terbuka(client):
    client.post("/login", data={"kamar": "admin", "password": "admin123"})
    for path in ("/admin", "/admin/monitor", "/admin/deposits",
                 "/admin/events", "/admin/kamar", "/admin/simulasi"):
        r = client.get(path)
        assert r.status_code == 200, f"{path} -> {r.status_code}"


def test_halaman_penghuni_terbuka(client):
    client.post("/login", data={"kamar": "A1", "password": "budi123"})
    for path in ("/penghuni", "/penghuni/daftar", "/ambil"):
        r = client.get(path)
        assert r.status_code == 200, f"{path} -> {r.status_code}"


def test_stream_sse_tanpa_request_context(app):
    """Regresi: generator SSE berjalan setelah request context ditutup.

    Klien TIDAK dipakai sebagai context manager (`with`), karena itu akan
    mempertahankan request context dan menyembunyikan bug current_app.
    """
    assert app.test_client().get("/api/stream").status_code == 302
    c = app.test_client()
    c.post("/login", data={"kamar": "admin", "password": "admin123"})
    r = c.get("/api/stream", buffered=False)
    assert r.status_code == 200
    assert r.mimetype == "text/event-stream"

    gen = r.response
    baris1 = next(gen)
    if isinstance(baris1, bytes):
        baris1 = baris1.decode()
    assert "terhubung" in baris1

    baris2 = next(gen)
    if isinstance(baris2, bytes):
        baris2 = baris2.decode()
    assert baris2.startswith("data: ")
    isi = json.loads(baris2[len("data: "):])
    assert isi["tipe"] == "status"
    assert "state" in isi["data"]

    gen.close()


def test_tambah_paket_loker_kosong_tidak_kaitkan_deposit_lama(client, app):
    from app.models import Deposit, Parcel, db, sekarang
    from app.services import locker_service as L

    with app.app_context():
        dep_lama = Deposit(
            captured_at=sekarang(),
            ocr_resi="SPXLAMA12345",
            result="perlu_manual",
        )
        db.session.add(dep_lama)
        db.session.commit()
        dep_id = dep_lama.id
        app.extensions["locker"].state = L.IDLE_OPEN

    client.post("/login", data={"kamar": "A1", "password": "budi123"})
    r = client.post("/penghuni/paket", data={"resi": "SPXLAMA12345"},
                    follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/penghuni")

    with app.app_context():
        p = Parcel.query.filter_by(tracking_norm="SPXLAMA12345").first()
        assert p is not None
        assert p.status == "menunggu"
        dep = db.session.get(Deposit, dep_id)
        assert dep.parcel_id is None
        assert dep.result == "perlu_manual"


def test_tambah_paket_auto_link_saat_perlu_manual(client, app):
    from app.models import Deposit, LockerState, Parcel, PickupCode, db, sekarang
    from app.services import locker_service as L

    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        warga_id = warga.id
        dep = Deposit(
            captured_at=sekarang(),
            ocr_resi="JY2045993407",
            result="perlu_manual",
        )
        db.session.add(dep)
        db.session.flush()
        dep_id = dep.id
        locker = app.extensions["locker"]
        locker.deposit_id = dep_id
        locker._ubah_state(L.PERLU_MANUAL, catatan="tak dikenali")
        db.session.commit()

    client.post("/login", data={"kamar": "A1", "password": "budi123"})
    r = client.post("/penghuni/paket", data={"resi": "JY2045993467"},
                    follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/penghuni")

    with app.app_context():
        p = Parcel.query.filter_by(tracking_norm="JY2045993467").first()
        assert p is not None
        assert p.status == "tersimpan"
        assert p.stored_at is not None
        assert p.resident_id == warga_id

        dep = db.session.get(Deposit, dep_id)
        assert dep.parcel_id == p.id
        assert dep.result == "diterima"
        assert dep.match_method == "resi"

        locker = app.extensions["locker"]
        assert locker.state == L.TERSIMPAN
        assert db.session.get(LockerState, 1).state == L.TERSIMPAN
        assert PickupCode.query.filter_by(parcel_id=p.id).count() == 1


def test_tambah_paket_tolak_resi_pendek_dan_duplikat(client):
    client.post("/login", data={"kamar": "A1", "password": "budi123"})

    r_pendek = client.post("/penghuni/paket", data={"resi": "ABC12"},
                           follow_redirects=False)
    assert r_pendek.status_code == 302
    assert "/penghuni/daftar" in r_pendek.headers["Location"]

    r_ok = client.post("/penghuni/paket", data={"resi": "SPXDUPLIKAT1"},
                       follow_redirects=False)
    assert r_ok.status_code == 302
    assert r_ok.headers["Location"].endswith("/penghuni")

    r_dup = client.post("/penghuni/paket", data={"resi": "SPXDUPLIKAT1"},
                        follow_redirects=False)
    assert r_dup.status_code == 302
    assert "/penghuni/daftar" in r_dup.headers["Location"]


def test_api_penghuni_paket_auto_link_perlu_manual(client, app):
    from app.models import Deposit, Parcel, db, sekarang
    from app.services import locker_service as L

    with app.app_context():
        dep = Deposit(
            captured_at=sekarang(),
            ocr_resi="SPXAPI009911",
            result="perlu_manual",
        )
        db.session.add(dep)
        db.session.flush()
        dep_id = dep.id
        locker = app.extensions["locker"]
        locker.deposit_id = dep_id
        locker._ubah_state(L.PERLU_MANUAL, catatan="tak dikenali")
        db.session.commit()

    client.post("/login", data={"kamar": "A1", "password": "budi123"})
    r = client.post("/api/penghuni/paket", json={"resi": "SPXAPI009911"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is True
    assert body["data"]["terhubung"] is True

    with app.app_context():
        p = db.session.get(Parcel, body["data"]["id"])
        assert p is not None and p.status == "tersimpan"
        dep = db.session.get(Deposit, dep_id)
        assert dep.parcel_id == p.id
        assert dep.result == "diterima"
        assert app.extensions["locker"].state == L.TERSIMPAN


def test_auto_link_barcode_menolak_resi_salah_meski_beda_satu_atau_dua_digit(client, app):
    from app.models import Deposit, Parcel, db, sekarang
    from app.services import locker_service as L

    with app.app_context():
        dep = Deposit(
            captured_at=sekarang(),
            ocr_resi="JY2045993467",
            raw_ocr=json.dumps({"teks": "", "kandidat": [], "sumber": "barcode", "catatan": None}),
            result="perlu_manual",
        )
        db.session.add(dep)
        db.session.flush()
        dep_id = dep.id
        locker = app.extensions["locker"]
        locker.deposit_id = dep_id
        locker._ubah_state(L.PERLU_MANUAL, catatan="tak dikenali")
        db.session.commit()

    client.post("/login", data={"kamar": "A1", "password": "budi123"})

    for resi_salah in ("JY2045993439", "JY2045993468", "JY2O45993467"):
        r = client.post("/api/penghuni/paket", json={"resi": resi_salah})
        assert r.status_code == 200
        body = r.get_json()
        assert body["ok"] is True
        assert body["data"]["terhubung"] is False
        assert "tidak cocok" in body["pesan"].lower()

        with app.app_context():
            p = db.session.get(Parcel, body["data"]["id"])
            assert p is not None and p.status == "menunggu"
            dep = db.session.get(Deposit, dep_id)
            assert dep.parcel_id is None
            assert dep.result == "perlu_manual"
            assert app.extensions["locker"].state == L.PERLU_MANUAL

    # Resi persis sama -> baru cocok & tersimpan
    r_ok = client.post("/api/penghuni/paket", json={"resi": "JY2045993467"})
    assert r_ok.status_code == 200
    body_ok = r_ok.get_json()
    assert body_ok["ok"] is True
    assert body_ok["data"]["terhubung"] is True
    with app.app_context():
        p = db.session.get(Parcel, body_ok["data"]["id"])
        assert p is not None and p.status == "tersimpan"
        dep = db.session.get(Deposit, dep_id)
        assert dep.parcel_id == p.id
        assert dep.result == "diterima"
        assert app.extensions["locker"].state == L.TERSIMPAN


def test_auto_link_ocr_menolak_dua_digit_salah(client, app):
    from app.models import Deposit, Parcel, db, sekarang
    from app.services import locker_service as L

    with app.app_context():
        dep = Deposit(
            captured_at=sekarang(),
            ocr_resi="JY2045993467",
            raw_ocr=json.dumps({"teks": "JY2045993467", "kandidat": ["JY2045993467"], "sumber": "ocr", "catatan": None}),
            result="perlu_manual",
        )
        db.session.add(dep)
        db.session.flush()
        dep_id = dep.id
        locker = app.extensions["locker"]
        locker.deposit_id = dep_id
        locker._ubah_state(L.PERLU_MANUAL, catatan="tak dikenali")
        db.session.commit()

    client.post("/login", data={"kamar": "A1", "password": "budi123"})
    r = client.post("/api/penghuni/paket", json={"resi": "JY2045993439"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is True
    assert body["data"]["terhubung"] is False

    with app.app_context():
        p = db.session.get(Parcel, body["data"]["id"])
        assert p is not None and p.status == "menunggu"
        dep = db.session.get(Deposit, dep_id)
        assert dep.parcel_id is None
        assert dep.result == "perlu_manual"
        assert app.extensions["locker"].state == L.PERLU_MANUAL


def test_monitor_menyembunyikan_penanda_lokasi_sensor(client):
    client.post("/login", data={"kamar": "admin", "password": "admin123"})
    r = client.get("/admin/monitor")
    assert r.status_code == 200
    html = r.data.decode()
    for pin_id in ("pin-kamera", "pin-lampu", "pin-kunci", "pin-sensor"):
        assert f'id="{pin_id}"' not in html
    assert "el('pin-kunci')?.setAttribute" in html
    assert 'id="cahaya"' in html


def test_monitor_stepper_empat_langkah_tanpa_tenang(client):
    client.post("/login", data={"kamar": "admin", "password": "admin123"})
    r = client.get("/admin/monitor")
    assert r.status_code == 200
    html = r.data.decode()
    for label in ("Standby", "Paket", "Analisis", "Simpan"):
        assert f"<span>{label}</span>" in html
    assert "<span>Tenang</span>" not in html
    assert "i / 3 * 100" in html


def test_menu_dan_halaman_simulasi_hanya_di_mode_mock(client, app):
    client.post("/login", data={"kamar": "admin", "password": "admin123"})

    app.config["HARDWARE_MODE"] = "mock"
    r_mon_mock = client.get("/admin/monitor")
    assert r_mon_mock.status_code == 200
    assert 'href="/admin/simulasi"' in r_mon_mock.data.decode()
    assert client.get("/admin/simulasi").status_code == 200

    for mode in ("mqtt", "serial"):
        app.config["HARDWARE_MODE"] = mode
        for path in ("/admin", "/admin/monitor"):
            r = client.get(path)
            assert r.status_code == 200
            assert 'href="/admin/simulasi"' not in r.data.decode()
        r_sim = client.get("/admin/simulasi", follow_redirects=False)
        assert r_sim.status_code == 302
        assert r_sim.headers["Location"].endswith("/admin/monitor")


def test_api_status_ambil_penghuni_dan_isolasi(client, app):
    from app.models import Parcel, db, sekarang

    # Wajib login
    assert client.get("/api/penghuni/ambil/status").status_code == 302

    with app.app_context():
        warga1 = Resident.query.filter_by(nomor_kamar="A1").first()
        p = Parcel(
            resident_id=warga1.id,
            tracking_number="SPXAMBIL01",
            tracking_norm="SPXAMBIL01",
            status="tersimpan",
            stored_at=sekarang(),
        )
        db.session.add(p)
        db.session.commit()
        parcel_id = p.id
        locker = app.extensions["locker"]
        locker.serial.send = lambda cmd: True
        locker.serial._snapshot.update(
            {"door": "closed", "lock": "locked", "object": "present"}
        )

    client.post("/login", data={"kamar": "A1", "password": "budi123"})

    # 1. Sebelum tap RFID/OTP -> menunggu
    r0 = client.get("/api/penghuni/ambil/status")
    assert r0.status_code == 200
    d0 = r0.get_json()["data"]
    assert d0["tahap"] == "menunggu"
    assert d0["ada_paket"] is True
    assert d0["parcel"]["id"] == parcel_id

    # 2. Tap RFID -> masuk PENGAMBILAN, pintu terbuka, paket masih ada
    with app.app_context():
        locker = app.extensions["locker"]
        locker.serial._snapshot.update(
            {"door": "open", "lock": "released", "object": "present"}
        )
        locker._tangani("RFID", {"uid": "A1B2C3D4"})
        locker._tangani("DOOR", {"state": "open"})

    r1 = client.get(f"/api/penghuni/ambil/status?parcel_id={parcel_id}")
    d1 = r1.get_json()["data"]
    assert d1["tahap"] == "pengambilan"
    assert d1["syarat"]["paket_kosong"] is False
    assert d1["syarat"]["pintu_terkunci"] is False

    # 3. Paket keluar, tapi pintu belum ditutup/dikunci -> masih pengambilan
    with app.app_context():
        locker = app.extensions["locker"]
        locker.serial._snapshot.update(
            {"door": "open", "lock": "released", "object": "empty"}
        )
        locker._tangani("OBJECT", {"state": "empty"})

    r2 = client.get(f"/api/penghuni/ambil/status?parcel_id={parcel_id}")
    d2 = r2.get_json()["data"]
    assert d2["tahap"] == "pengambilan"
    assert d2["syarat"]["paket_kosong"] is True
    assert d2["syarat"]["pintu_terkunci"] is False

    # Penghuni lain (A2) tidak boleh melihat sesi pengambilan A1
    c_lain = app.test_client()
    c_lain.post("/login", data={"kamar": "A2", "password": "siti123"})
    d_lain = c_lain.get(
        f"/api/penghuni/ambil/status?parcel_id={parcel_id}"
    ).get_json()["data"]
    assert d_lain["tahap"] == "menunggu"
    assert d_lain["parcel"] is None

    # 4. Pintu ditutup & dikunci -> langsung status diambil
    with app.app_context():
        locker = app.extensions["locker"]
        locker.serial._snapshot.update(
            {"door": "closed", "lock": "locked", "object": "empty"}
        )
        locker._tangani("DOOR", {"state": "closed"})
        locker._tangani("LOCK", {"state": "locked"})
        db.session.commit()

    r3 = client.get(f"/api/penghuni/ambil/status?parcel_id={parcel_id}")
    d3 = r3.get_json()["data"]
    assert d3["tahap"] == "diambil"
    assert d3["parcel"]["status"] == "diambil"
    assert d3["parcel"]["picked_at_teks"]

    # Tetap terbaca diambil via ?parcel_id= meski state loker lanjut ke IDLE_OPEN
    with app.app_context():
        app.extensions["locker"]._ubah_state("IDLE_OPEN", catatan="siklus baru")
        db.session.commit()

    r4 = client.get(f"/api/penghuni/ambil/status?parcel_id={parcel_id}")
    assert r4.get_json()["data"]["tahap"] == "diambil"


def test_halaman_ambil_menampilkan_status_diambil_dan_tanpa_script_mati(client, app):
    from app.models import Parcel, db, sekarang
    from app.services import locker_service as L

    client.post("/login", data={"kamar": "A1", "password": "budi123"})

    r_awal = client.get("/ambil")
    assert r_awal.status_code == 200
    html_awal = r_awal.data.decode()
    assert "form-ambil" not in html_awal
    assert "/api/penghuni/ambil/status" in html_awal

    with app.app_context():
        warga1 = Resident.query.filter_by(nomor_kamar="A1").first()
        p = Parcel(
            resident_id=warga1.id,
            tracking_number="SPXAMBIL02",
            tracking_norm="SPXAMBIL02",
            status="tersimpan",
            stored_at=sekarang(),
        )
        db.session.add(p)
        db.session.commit()
        locker = app.extensions["locker"]
        locker.serial.send = lambda cmd: True
        locker.state = L.PENGAMBILAN
        locker._ambil_parcel_id = p.id
        locker._ambil_resident_id = warga1.id
        locker._pengambilan_terbuka = True
        locker.serial._snapshot.update(
            {"door": "closed", "lock": "locked", "object": "empty"}
        )
        locker._tangani("LOCK", {"state": "locked"})
        db.session.commit()

    r_selesai = client.get("/ambil")
    assert r_selesai.status_code == 200
    html_selesai = r_selesai.data.decode()
    assert "Paket sudah diambil" in html_selesai
    assert "SPXAMBIL02" in html_selesai
