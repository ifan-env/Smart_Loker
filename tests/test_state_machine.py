"""Uji state machine tanpa hardware dan tanpa thread (deterministik)."""
import pytest

from app.models import Deposit, Event, Parcel, PickupCode, db, sekarang
from app.services import locker_service as L


@pytest.fixture
def locker(app):
    with app.app_context():
        svc = app.extensions["locker"]
        svc._pulihkan()
        svc.terkirim = []
        svc.serial.send = lambda cmd: svc.terkirim.append(cmd) or True
        yield svc


def atur_sensor(locker, **nilai):
    locker.serial._snapshot.update(nilai)
    return locker.serial._snapshot


def test_object_present_masuk_state_paket(locker):
    atur_sensor(locker, door="open", lock="released", object="empty")
    locker._tangani("OBJECT", {"state": "present"})
    assert locker.state == L.PAKET_MASUK
    assert "LIGHT ON" in locker.terkirim


def test_pintu_tertutup_dan_terkunci_memulai_timer_tenang(locker, monkeypatch):
    dipanggil = []
    monkeypatch.setattr(locker, "_mulai_analisis", lambda: dipanggil.append(1))
    locker.state = L.PAKET_MASUK
    locker._boleh_analisis = True
    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker._tangani("DOOR", {"state": "closed"})
    assert locker.state == L.MENUNGGU_TENANG
    assert locker._tenang_sampai > 0


def test_pintu_terbuka_lagi_membatalkan_timer(locker):
    locker.state = L.MENUNGGU_TENANG
    locker._tenang_sampai = 999999.0
    atur_sensor(locker, door="open")
    locker._tangani("DOOR", {"state": "open"})
    assert locker.state == L.PAKET_MASUK
    assert locker._tenang_sampai == 0.0


def test_tick_tidak_mulai_tenang_saat_pintu_masih_terbuka(locker):
    """Snapshot basi (door=closed) tidak boleh memulai capture saat pintu terbuka."""
    locker.state = L.PAKET_MASUK
    locker._boleh_analisis = True
    locker._pintu_terbuka_sejak = L._kini_monoton()
    atur_sensor(locker, door="closed", lock="locked", object="present")

    locker._tick()

    assert locker.state == L.PAKET_MASUK
    assert locker._tenang_sampai == 0.0


def test_capture_dibatalkan_saat_pintu_kembali_terbuka(locker, monkeypatch):
    dipanggil = []
    monkeypatch.setattr(locker, "_mulai_analisis", lambda: dipanggil.append(1))
    locker.state = L.MENUNGGU_TENANG
    locker._tenang_sampai = L._kini_monoton() - 1
    locker._pintu_terbuka_sejak = L._kini_monoton()
    atur_sensor(locker, door="closed", lock="locked", object="present")

    locker._tick()

    assert not dipanggil
    assert locker.state == L.PAKET_MASUK
    assert locker._tenang_sampai == 0.0


def test_timer_habis_capture_saat_pintu_sudah_tertutup(locker, monkeypatch):
    dipanggil = []
    monkeypatch.setattr(locker, "_mulai_analisis", lambda: dipanggil.append(1))
    locker.state = L.MENUNGGU_TENANG
    locker._tenang_sampai = L._kini_monoton() - 1
    locker._pintu_terbuka_sejak = 0.0
    atur_sensor(locker, door="closed", lock="locked", object="present")

    locker._tick()

    assert dipanggil == [1]


def test_tiga_penolakan_berakhir_di_tunggu_admin(locker, app):
    with app.app_context():
        dep = Deposit(captured_at=sekarang(), attempt_no=1)
        db.session.add(dep)
        db.session.commit()
        dep_id = dep.id

    for i in range(locker.cfg.BATAS_TOLAK - 1):
        dep = db.session.get(Deposit, dep_id)
        locker._tolak(dep, "uji")
        assert locker.state == L.PAKET_MASUK
        assert "UNLOCK 3000" in locker.terkirim

    dep = db.session.get(Deposit, dep_id)
    locker._tolak(dep, "uji")
    assert locker.state == L.TUNGGU_ADMIN
    assert locker.reject_count == locker.cfg.BATAS_TOLAK


def test_flap_objek_tidak_mereset_hitungan_penolakan(locker, app):
    """Sensor sempat 'empty' saat kurir menata ulang tidak boleh mereset limit.

    Tanpa ini paket yang sama dianalisis ulang selamanya karena tiap flap
    mengembalikan reject_count ke 0 sebelum BATAS_TOLAK tercapai.
    """
    with app.app_context():
        dep = Deposit(captured_at=sekarang(), attempt_no=1)
        db.session.add(dep)
        db.session.commit()
        dep_id = dep.id

    for _ in range(locker.cfg.BATAS_TOLAK):
        locker._tolak(db.session.get(Deposit, dep_id), "uji")
        locker._tangani("OBJECT", {"state": "empty"})
        locker._tangani("OBJECT", {"state": "present"})

    assert locker.state == L.TUNGGU_ADMIN


def test_tutup_pintu_setelah_ditolak_tidak_capture_ulang(locker, app):
    """Setelah reject, flap sensor/pintu tidak memicu capture ulang.

    Paket baru harus lewat tombol "Titip Paket" atau reset admin, bukan
    dari sensor object yang sempat kosong lalu present lagi.
    """
    with app.app_context():
        dep = Deposit(captured_at=sekarang(), attempt_no=1)
        db.session.add(dep)
        db.session.commit()
        dep_id = dep.id

    locker._boleh_analisis = True
    locker._mulai_analisis()          # paket ini terpakai
    locker._tolak(db.session.get(Deposit, dep_id), "uji")

    # Flap empty -> present, walau lama: masih paket yang sama.
    locker._tangani("OBJECT", {"state": "empty"})
    locker._kosong_sejak -= 60
    locker._tangani("OBJECT", {"state": "present"})
    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker._tangani("DOOR", {"state": "closed"})
    locker._tangani("LOCK", {"state": "locked"})
    locker._tick()
    assert locker.state == L.PAKET_MASUK, "tidak boleh analisis ulang otomatis"
    assert locker._tenang_sampai == 0.0

    # Siklus baru: paket dibuang, tombol Titip Paket ditekan.
    locker._tangani("OBJECT", {"state": "empty"})
    atur_sensor(locker, door="closed", lock="locked", object="empty")
    locker._tombol_terakhir = 0.0
    locker._tangani("BUTTON", {"state": "press"})
    assert locker._boleh_analisis is True
    locker._tangani("OBJECT", {"state": "present"})
    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker._tangani("DOOR", {"state": "closed"})
    locker._tangani("LOCK", {"state": "locked"})
    assert locker.state == L.MENUNGGU_TENANG


def test_pintu_dibuka_saat_kosong_langsung_analisis_tanpa_tombol(locker):
    """Pintu dibuka saat kosong = siklus titip baru, tanpa perlu tombol."""
    atur_sensor(locker, door="closed", lock="locked", object="empty")
    locker.state = L.IDLE_OPEN
    locker._boleh_analisis = False
    locker._siklus_dari_kosong = False

    locker._tangani("DOOR", {"state": "open"})
    assert locker._siklus_dari_kosong is True

    locker._tangani("OBJECT", {"state": "present"})
    assert locker._boleh_analisis is True
    assert locker.state == L.PAKET_MASUK

    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker._tangani("DOOR", {"state": "closed"})
    locker._tangani("LOCK", {"state": "locked"})
    assert locker.state == L.MENUNGGU_TENANG


def test_unlock_reject_saat_paket_masih_ada_tidak_arm_ulang(locker):
    """Unlock karena reject membuka pintu saat paket masih ada: bukan siklus baru."""
    locker.state = L.PAKET_MASUK
    locker._boleh_analisis = False
    locker._siklus_dari_kosong = False
    atur_sensor(locker, door="open", lock="released", object="present")

    locker._tangani("DOOR", {"state": "open"})
    assert locker._siklus_dari_kosong is False

    locker._tangani("OBJECT", {"state": "present"})
    locker._tick()
    assert locker.state == L.PAKET_MASUK
    assert locker._tenang_sampai == 0.0

    # Paket lama diambil; pintu ditutup lalu dibuka lagi saat kosong.
    locker._tangani("OBJECT", {"state": "empty"})
    assert locker.state == L.IDLE_OPEN
    locker._tangani("DOOR", {"state": "closed"})
    atur_sensor(locker, door="open", lock="released", object="empty")
    locker._tangani("DOOR", {"state": "open"})
    assert locker._siklus_dari_kosong is True

    locker._tangani("OBJECT", {"state": "present"})
    assert locker._boleh_analisis is True


def test_restart_tidak_mengulang_paket_yang_sudah_ditolak(locker, app):
    dep = Deposit(captured_at=sekarang(), attempt_no=1, result="ditolak")
    db.session.add(dep)
    db.session.flush()
    locker.state = L.PAKET_MASUK
    locker.reject_count = 1
    locker.deposit_id = dep.id
    locker._simpan()
    db.session.commit()

    locker._pulihkan()

    assert locker._boleh_analisis is False
    assert locker.state == L.PAKET_MASUK


def test_auto_unlock_dibatasi_dan_naik_ke_tunggu_admin(locker):
    locker.state = L.IDLE_OPEN
    locker.auto_unlock_count = 0
    locker.auto_unlock_terakhir = 0.0
    atur_sensor(locker, door="closed", lock="locked", object="empty")

    for i in range(locker.cfg.AUTO_UNLOCK_MAKS_PER_JAM):
        locker.auto_unlock_terakhir = 0.0     # lewati jeda
        locker._tick()
        assert locker.auto_unlock_count == i + 1

    locker.auto_unlock_terakhir = 0.0
    locker._tick()
    assert locker.state == L.TUNGGU_ADMIN, "harus berhenti, bukan unlock terus"


def test_rfid_tanpa_paket_tidak_membuka(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        assert warga and warga.rfid_uid
        locker.state = L.TERSIMPAN
        locker._tangani("RFID", {"uid": warga.rfid_uid.lower()})
    assert "UNLOCK 3000" not in locker.terkirim


def test_rfid_dengan_paket_membuka_pintu(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        db.session.add(Parcel(resident_id=warga.id, tracking_number="SPXID1",
                              tracking_norm="SPXID1", status="tersimpan",
                              stored_at=sekarang()))
        db.session.commit()
        locker.state = L.TERSIMPAN
        locker._tangani("RFID", {"uid": warga.rfid_uid})
    assert locker.state == L.PENGAMBILAN
    assert "UNLOCK 3000" in locker.terkirim


def test_rfid_dengan_paket_membuka_walau_state_melenceng(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        db.session.add(Parcel(resident_id=warga.id, tracking_number="SPXIDL1",
                              tracking_norm="SPXIDL1", status="tersimpan",
                              stored_at=sekarang()))
        db.session.commit()
        locker.state = L.IDLE_OPEN        # state tertinggal setelah reset admin
        atur_sensor(locker, door="closed", lock="locked", object="present")
        locker._tangani("RFID", {"uid": warga.rfid_uid})
    assert locker.state == L.PENGAMBILAN, "paket tersimpan harus bisa diambil"
    assert "UNLOCK 3000" in locker.terkirim


def test_object_empty_saat_pengambilan_menyelesaikan(locker, app):
    with app.app_context():
        from app.models import Resident
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        p = Parcel(resident_id=warga.id, tracking_number="SPXID2",
                   tracking_norm="SPXID2", status="tersimpan", stored_at=sekarang())
        db.session.add(p)
        db.session.commit()
        locker.state = L.PENGAMBILAN
        locker._tangani("OBJECT", {"state": "empty"})
        assert locker.state == L.DIAMBIL
        assert db.session.get(Parcel, p.id).status == "diambil"


def test_otp_benar_membuka_dan_sekali_pakai(locker, app):
    with app.app_context():
        from app.models import Resident
        warga = Resident.query.filter_by(nomor_kamar="A2").first()
        p = Parcel(resident_id=warga.id, tracking_number="SPXID3",
                   tracking_norm="SPXID3", status="tersimpan", stored_at=sekarang())
        db.session.add(p)
        db.session.commit()
        kode = locker._buat_otp(p)
        db.session.commit()
        assert PickupCode.query.count() >= 1

        ok, pesan = locker.verifikasi_otp(kode)
        assert ok, pesan
        assert locker.state == L.PENGAMBILAN

        locker.state = L.TERSIMPAN
        ok2, _ = locker.verifikasi_otp(kode)
        assert not ok2, "kode tidak boleh bisa dipakai dua kali"


def test_otp_salah_ditolak(locker, app):
    with app.app_context():
        from app.models import Resident
        warga = Resident.query.filter_by(nomor_kamar="A2").first()
        p = Parcel(resident_id=warga.id, tracking_number="SPXID4",
                   tracking_norm="SPXID4", status="tersimpan", stored_at=sekarang())
        db.session.add(p)
        db.session.commit()
        locker._buat_otp(p)
        db.session.commit()
        ok, _ = locker.verifikasi_otp("999999")
        assert not ok


def test_reset_admin_kembali_standby(locker):
    locker.state = L.TUNGGU_ADMIN
    locker.reject_count = 3
    locker.auto_unlock_count = 2
    hasil = locker.aksi_admin("reset")
    assert hasil["ok"]
    assert locker.state == L.IDLE_OPEN
    assert locker.reject_count == 0
    assert locker.auto_unlock_count == 0
    assert "LIGHT OFF" in locker.terkirim


def test_lampu_mencatat_sisa_waktu(locker):
    locker._lampu(True)
    assert 100 < locker.sisa_lampu() <= 120
    assert "LIGHT ON" in locker.terkirim
    locker._lampu(False)
    assert locker.sisa_lampu() == 0

def test_tombol_titip_membuka_saat_kosong(locker):
    locker._pulihkan()
    locker.state = L.IDLE_OPEN
    locker._tombol_terakhir = 0.0
    atur_sensor(locker, door="closed", lock="locked", object="empty")
    locker._tangani("BUTTON", {"state": "press"})
    assert "UNLOCK 3000" in locker.terkirim
    assert "LIGHT ON" in locker.terkirim


def test_tombol_titip_ditolak_saat_ada_paket(locker):
    locker.state = L.TERSIMPAN
    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker._tangani("BUTTON", {"state": "press"})
    assert not any(c.startswith("UNLOCK") for c in locker.terkirim)
    assert locker.state == L.TERSIMPAN


def test_tombol_titip_ditolak_saat_pintu_terbuka(locker):
    locker.state = L.IDLE_OPEN
    atur_sensor(locker, door="open", lock="locked", object="empty")
    locker._tangani("BUTTON", {"state": "press"})
    assert not any(c.startswith("UNLOCK") for c in locker.terkirim)


def test_fail_secure_tidak_auto_unlock_saat_kosong(locker):
    locker.cfg._cfg["KUNCI_FAIL_SECURE"] = True
    locker.state = L.IDLE_OPEN
    locker.auto_unlock_count = 0
    atur_sensor(locker, door="closed", lock="locked", object="empty")
    for _ in range(5):
        locker.auto_unlock_terakhir = 0.0
        locker._tick()
    assert locker.auto_unlock_count == 0
    assert locker.state == L.IDLE_OPEN
    assert not any(c.startswith("UNLOCK") for c in locker.terkirim)


def test_pengambilan_selesai_saat_pintu_ditutup_tanpa_event_object(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        p = Parcel(resident_id=warga.id, tracking_number="SPXID10",
                   tracking_norm="SPXID10", status="tersimpan", stored_at=sekarang())
        db.session.add(p)
        db.session.commit()
        locker.state = L.PENGAMBILAN
        locker._boleh_analisis = False
        locker._ambil_parcel_id = p.id
        locker._pengambilan_terbuka = True
        atur_sensor(locker, door="closed", lock="locked", object="empty")
        locker._tick()
        assert locker.state == L.DIAMBIL
        assert db.session.get(Parcel, p.id).status == "diambil"
        assert locker._boleh_analisis is False
        assert locker._siklus_dari_kosong is False


def test_pengambilan_batal_kembali_tersimpan(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        p = Parcel(resident_id=warga.id, tracking_number="SPXID9",
                   tracking_norm="SPXID9", status="tersimpan", stored_at=sekarang())
        db.session.add(p)
        db.session.commit()
    locker.state = L.PENGAMBILAN
    locker._pengambilan_sampai = 1.0        # sudah lewat
    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker._tick()
    assert locker.state == L.TERSIMPAN
    assert "PENGAMBILAN_BATAL" in [e.type for e in Event.query.all()]

def test_reset_admin_tidak_memicu_capture_saat_benda_masih_ada(locker):
    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker.state = L.TUNGGU_ADMIN
    locker._boleh_analisis = False

    assert locker.aksi_admin("reset")["ok"]

    assert locker._boleh_analisis is False
    assert locker.state == L.IDLE_OPEN


def test_reset_admin_membersihkan_paket_tersimpan_saat_loker_kosong(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        p = Parcel(resident_id=warga.id, tracking_number="SPXIDR1",
                   tracking_norm="SPXIDR1", status="tersimpan", stored_at=sekarang())
        db.session.add(p)
        db.session.commit()
        locker.state = L.TERSIMPAN
        atur_sensor(locker, door="closed", lock="locked", object="empty")
        assert locker.aksi_admin("reset")["ok"]
        assert db.session.get(Parcel, p.id).status == "diambil"

        # Setelah catatan bersih, tombol "Titip Paket" tidak diblokir lagi.
        locker._tombol_terakhir = 0.0
        locker._tangani("BUTTON", {"state": "press"})
        assert any(c.startswith("UNLOCK") for c in locker.terkirim)


def test_reset_admin_tidak_menyentuh_paket_saat_ada_benda(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        p = Parcel(resident_id=warga.id, tracking_number="SPXIDR2",
                   tracking_norm="SPXIDR2", status="tersimpan", stored_at=sekarang())
        db.session.add(p)
        db.session.commit()
        locker.state = L.TERSIMPAN
        atur_sensor(locker, door="closed", lock="locked", object="present")
        assert locker.aksi_admin("reset")["ok"]
        assert db.session.get(Parcel, p.id).status == "tersimpan"


def test_buka_manual_ditolak_saat_ada_paket_fisik(locker):
    locker.state = L.IDLE_OPEN
    atur_sensor(locker, door="closed", lock="locked", object="present")
    hasil = locker.aksi_admin("unlock")
    assert not hasil["ok"]
    assert not any(c.startswith("UNLOCK") for c in locker.terkirim)


def test_buka_manual_ditolak_saat_ada_paket_tersimpan(locker, app):
    from app.models import Resident
    with app.app_context():
        warga = Resident.query.filter_by(nomor_kamar="A1").first()
        db.session.add(Parcel(resident_id=warga.id, tracking_number="SPXBUKA1",
                              tracking_norm="SPXBUKA1", status="tersimpan",
                              stored_at=sekarang()))
        db.session.commit()
    locker.state = L.IDLE_OPEN
    atur_sensor(locker, door="closed", lock="locked", object="empty")
    hasil = locker.aksi_admin("unlock")
    assert not hasil["ok"]
    assert not any(c.startswith("UNLOCK") for c in locker.terkirim)


def test_buka_manual_boleh_saat_kosong(locker):
    locker.state = L.IDLE_OPEN
    atur_sensor(locker, door="closed", lock="locked", object="empty")
    hasil = locker.aksi_admin("unlock")
    assert hasil["ok"]
    assert "UNLOCK 3000" in locker.terkirim

def test_buka_paksa_tetap_bisa_saat_ada_paket(locker):
    locker.state = L.TERSIMPAN
    atur_sensor(locker, door="closed", lock="locked", object="present")
    locker.serial.terhubung = True
    hasil = locker.aksi_admin("unlock_paksa")
    assert hasil["ok"] and hasil.get("darurat")
    assert "UNLOCK 3000" in locker.terkirim


def test_buka_paksa_gagal_tanpa_serial(locker):
    locker.state = L.TERSIMPAN
    locker.serial.terhubung = False
    hasil = locker.aksi_admin("unlock_paksa")
    assert not hasil["ok"]
    assert not any(c.startswith("UNLOCK") for c in locker.terkirim)


def test_auto_cal_diulang_sampai_baseline_masuk_dan_err_tercatat(locker):
    locker.serial.terhubung = True
    locker._sinkron_baseline = False
    locker._cal_terakhir = 0.0
    atur_sensor(locker, door="closed", lock="locked", object="empty", baseline=None)

    locker._tick()
    assert locker.terkirim.count("CAL") == 1
    assert not locker._sinkron_baseline

    # Kalau gagal (ERR dari firmware), event tercatat & setelah jeda bisa coba lagi.
    locker._tangani("ERR", {"teks": "CAL tidak ada pantulan"})
    assert Event.query.filter_by(type="FIRMWARE_ERR").count() == 1
    locker._cal_terakhir = 0.0
    locker._tick()
    assert locker.terkirim.count("CAL") == 2

    # Begitu baseline masuk, auto-CAL berhenti.
    atur_sensor(locker, baseline=30.5)
    locker._cal_terakhir = 0.0
    locker._tick()
    assert locker._sinkron_baseline and locker.baseline_cm == 30.5
    locker._tick()
    assert locker.terkirim.count("CAL") == 2
