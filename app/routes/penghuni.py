"""Halaman penghuni: login, daftar paket, detail, ambil dengan OTP."""
from __future__ import annotations

from flask import (Blueprint, abort, current_app, flash, redirect,
                   render_template, request, url_for)
from werkzeug.security import check_password_hash

from ..auth import keluar, login_required, masuk, pengguna
from ..models import Deposit, Parcel, Resident, db

bp_web = Blueprint("web", __name__)


@bp_web.get("/")
def beranda():
    if not pengguna():
        return redirect(url_for("web.login"))
    return redirect(url_for("admin.beranda") if pengguna().admin
                    else url_for("web.dashboard"))


@bp_web.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        kamar = (request.form.get("kamar") or "").strip()
        sandi = request.form.get("password") or ""
        warga = Resident.query.filter_by(nomor_kamar=kamar, aktif=True).first()
        if warga and check_password_hash(warga.password_hash, sandi):
            masuk(warga)
            return redirect(url_for("web.beranda"))
        flash("Nomor kamar atau password salah.", "error")
    return render_template("login.html")


@bp_web.get("/logout")
def logout():
    keluar()
    return redirect(url_for("web.login"))


@bp_web.get("/penghuni")
@login_required
def dashboard():
    u = pengguna()
    paket = (Parcel.query.filter_by(resident_id=u.id)
             .order_by(Parcel.created_at.desc()).all())
    return render_template("penghuni/index.html", paket=paket)


@bp_web.get("/penghuni/daftar")
@login_required
def daftar():
    return render_template("penghuni/daftar.html")


@bp_web.post("/penghuni/paket")
@login_required
def tambah_paket():
    from ..services import matcher

    u = pengguna()
    resi = (request.form.get("resi") or "").strip()
    if len(resi) < 6:
        flash("Nomor resi minimal 6 karakter.", "error")
        return redirect(url_for("web.daftar"))
    norm = matcher.normalisasi(resi)
    if Parcel.query.filter(Parcel.tracking_norm == norm,
                           Parcel.status.in_(("menunggu", "tersimpan"))).first():
        flash("Nomor resi itu sudah terdaftar di loker.", "error")
        return redirect(url_for("web.daftar"))

    from ..models import LockerState
    terhubung = False

    klaim = Parcel.query.filter_by(
        tracking_norm=norm, resident_id=None, status="perlu_manual"
    ).first()
    if klaim is not None:
        klaim.resident_id = u.id
        klaim.status = "tersimpan"
        terhubung = True
    else:
        kandidat_dep = (
            Deposit.query.filter_by(hasil="perlu_manual", parcel_id=None)
            .order_by(Deposit.id.desc())
            .all()
        )
        for dep in kandidat_dep:
            if dep.ocr_resi and matcher.resi_cocok(dep.ocr_resi, resi)[0]:
                paket_baru = Parcel(
                    resident_id=u.id,
                    tracking_number=resi.upper(),
                    tracking_norm=norm,
                    status="tersimpan",
                    deposited_at=dep.created_at,
                )
                db.session.add(paket_baru)
                db.session.flush()
                dep.parcel_id = paket_baru.id
                terhubung = True
                break

    if terhubung:
        st = db.session.get(LockerState, 1)
        if st and st.state == "TERSIMPAN_PERLU_MANUAL":
            st.state = "TERSIMPAN"
        db.session.commit()
        flash("Resi cocok dengan paket di loker! Paket siap diambil dengan RFID.", "ok")
        return redirect(url_for("web.dashboard"))

    db.session.add(Parcel(resident_id=u.id, tracking_number=resi.upper(),
                          tracking_norm=norm,
                          status="menunggu"))
    db.session.commit()
    flash("Resi didaftarkan. Paket akan dikenali otomatis saat tiba.", "ok")
    return redirect(url_for("web.dashboard"))


@bp_web.get("/penghuni/paket/<int:pid>")
@login_required
def detail(pid):
    u = pengguna()
    parcel = db.session.get(Parcel, pid)
    if parcel is None or (parcel.resident_id != u.id and not u.admin):
        flash("Paket tidak ditemukan.", "error")
        return redirect(url_for("web.dashboard"))
    deposit = (Deposit.query.filter_by(parcel_id=parcel.id)
               .order_by(Deposit.id.desc()).first())
    return render_template("penghuni/detail.html", parcel=parcel, deposit=deposit)


@bp_web.post("/penghuni/paket/<int:pid>/hapus")
@login_required
def hapus_paket(pid):
    from ..models import PickupCode

    u = pengguna()
    parcel = db.session.get(Parcel, pid)
    if parcel is None or (parcel.resident_id != u.id and not u.admin):
        flash("Paket tidak ditemukan.", "error")
        return redirect(url_for("web.dashboard"))
    if parcel.status == "tersimpan":
        flash("Paket yang masih tersimpan di loker tidak bisa dihapus.", "error")
        return redirect(url_for("web.detail", pid=pid))

    Deposit.query.filter_by(parcel_id=parcel.id).update({"parcel_id": None})
    PickupCode.query.filter_by(parcel_id=parcel.id).delete()
    db.session.delete(parcel)
    db.session.commit()
    flash("Paket dihapus dari riwayat.", "ok")
    return redirect(url_for("web.dashboard"))


@bp_web.route("/ambil", methods=["GET", "POST"])
@login_required
def ambil():
    hasil = None
    pesan = None
    if request.method == "POST":
        kode = (request.form.get("kode") or "").strip()
        if not kode:
            kode = "".join((request.form.get(f"d{i}") or "") for i in range(1, 7))
        ok, pesan = current_app.extensions["locker"].verifikasi_otp(
            kode, pengguna().id)
        hasil = "ok" if ok else "err"
    return render_template("penghuni/ambil.html", hasil=hasil, pesan=pesan)


@bp_web.get("/uploads/<path:nama>")
@login_required
def upload(nama):
    """Foto bukti hanya untuk pemilik paket (atau admin)."""
    from flask import send_from_directory

    u = pengguna()
    dep = Deposit.query.filter_by(photo_path=nama).first()
    if (dep is None or dep.parcel is None
            or (dep.parcel.resident_id != u.id and not u.admin)):
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_DIR"], nama)
