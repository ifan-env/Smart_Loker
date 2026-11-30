"""Regresi untuk temuan audit: timeout analisis, OTP, foto, dan sesi."""
import pytest

from app.models import (Deposit, Event, LockerState, Parcel, PickupCode,
                        Resident, db, sekarang)
from app.services import locker_service as L


@pytest.fixture
def locker(app):
    with app.app_context():
        svc = app.extensions["locker"]
        svc._pulihkan()
        svc.serial.send = lambda cmd: True
        yield svc
        db.session.rollback()


def _warga(nomor):
    return Resident.query.filter_by(nomor_kamar=nomor).first()


def _parcel(warga, resi, status="tersimpan"):
    p = Parcel(resident_id=warga.id, tracking_number=resi, tracking_norm=resi,
               status=status, stored_at=sekarang())
    db.session.add(p)
    db.session.flush()
    return p


def test_timeout_analisis_keluar_dari_state_dan_tidak_membanjiri_event(locker):
    locker.state = L.ANALISIS
    locker._analisis_sampai = 1.0
    jumlah = Event.query.count()

    locker._tick()
    db.session.commit()
    assert locker.state == L.PERLU_MANUAL
    assert locker._analisis_sampai == 0.0
    setelah_satu = Event.query.count()
    assert setelah_satu > jumlah

    locker._tick()
    db.session.commit()
    assert Event.query.count() == setelah_satu, "tick berikutnya tidak boleh menambah event"


def test_otp_salah_hanya_menghabiskan_kode_milik_penghuni_itu(locker):
    a1, a2 = _warga("A1"), _warga("A2")
    kode1 = locker._buat_otp(_parcel(a1, "SPXOTP1"))
    locker._buat_otp(_parcel(a2, "SPXOTP2"))
    db.session.commit()

    for _ in range(locker.cfg.OTP_MAKS_PERCOBAAN):
        ok, _ = locker.verifikasi_otp("000000", a2.id)
        assert not ok

    sisa = {(c.parcel_id, c.failed_attempts) for c in PickupCode.query.all()}
    paket1 = Parcel.query.filter_by(tracking_norm="SPXOTP1").first()
    paket2 = Parcel.query.filter_by(tracking_norm="SPXOTP2").first()
    assert (paket1.id, 0) in sisa
    assert (paket2.id, locker.cfg.OTP_MAKS_PERCOBAAN) in sisa

    ok, pesan = locker.verifikasi_otp(kode1, a1.id)
    assert ok, pesan


def test_otp_berhasil_tersimpan_setelah_request(locker, client):
    a1 = _warga("A1")
    parcel = _parcel(a1, "SPXOTP3")
    kode = locker._buat_otp(parcel)
    locker._ubah_state(L.TERSIMPAN)
    db.session.commit()

    client.post("/login", data={"kamar": "A1", "password": "budi123"})
    r = client.post("/ambil", data={"kode": kode})
    assert r.status_code == 200
    assert "Pintu terbuka" in r.get_data(as_text=True)

    db.session.expire_all()
    assert db.session.get(LockerState, 1).state == L.PENGAMBILAN
    assert Event.query.filter_by(type="PENGAMBILAN_DIMULAI").count() == 1


def test_foto_hanya_untuk_pemilik_dan_admin(locker, client, app):
    a1, a2 = _warga("A1"), _warga("A2")
    parcel = _parcel(a1, "SPXFOTO1")
    nama = "deposit-1-abcdef12.jpg"
    (app.config["UPLOAD_DIR"] / nama).write_bytes(b"x")
    db.session.add(Deposit(parcel_id=parcel.id, photo_path=nama))
    db.session.commit()

    client.post("/login", data={"kamar": "A2", "password": "siti123"})
    assert client.get(f"/uploads/{nama}").status_code == 404

    client.get("/logout")
    client.post("/login", data={"kamar": "A1", "password": "budi123"})
    assert client.get(f"/uploads/{nama}").status_code == 200


def test_post_lintas_situs_ditolak(client):
    client.post("/login", data={"kamar": "admin", "password": "admin123"})
    r = client.post("/api/admin/unlock_paksa",
                    headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
