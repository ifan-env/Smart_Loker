"""Halaman penghuni: login, daftar paket, detail, ambil dengan OTP."""
from __future__ import annotations

import json

from flask import (Blueprint, abort, current_app, flash, redirect,
                   render_template, request, url_for)
from werkzeug.security import check_password_hash

from ..auth import keluar, login_required, masuk, pengguna
from ..models import Deposit, Event, Parcel, Resident, db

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
    u = pengguna()
    hasil = current_app.extensions["locker"].daftar_resi(
        u.id, request.form.get("resi") or ""
    )
    if not hasil["ok"]:
        flash(hasil["error"], "error")
        return redirect(url_for("web.daftar"))
    flash(hasil["pesan"], "ok")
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
    from ..models import LockerState, PickupCode

    u = pengguna()
    parcel = db.session.get(Parcel, pid)
    if parcel is None or (parcel.resident_id != u.id and not u.admin):
        flash("Paket tidak ditemukan.", "error")
        return redirect(url_for("web.dashboard"))
    if parcel.status == "tersimpan":
        flash("Paket yang masih tersimpan di loker tidak bisa dihapus. "
              "Ambil dulu paketnya, atau minta admin yang menghapusnya.", "error")
        return redirect(url_for("web.detail", pid=pid))

    # Paket perlu_manual yang depositnya masih aktif di loker (state
    # TERSIMPAN_PERLU_MANUAL) juga jangan dihapus: paket fisiknya masih
    # di dalam loker menunggu penetapan admin. Menghapus catatannya
    # akan membuat state machine menunjuk deposit yang sudah yatim.
    st = db.session.get(LockerState, 1)
    if st is not None and st.active_deposit_id:
        dep_aktif = db.session.get(Deposit, st.active_deposit_id)
        if dep_aktif is not None and dep_aktif.parcel_id == parcel.id:
            flash("Paket ini masih menunggu penetapan admin di loker, "
                  "tidak bisa dihapus dulu.", "error")
            return redirect(url_for("web.detail", pid=pid))

    resi = parcel.tracking_number or f"#{parcel.id}"
    status_lama = parcel.status
    oleh_admin = bool(u.admin and parcel.resident_id != u.id)

    Deposit.query.filter_by(parcel_id=parcel.id).update({"parcel_id": None})
    PickupCode.query.filter_by(parcel_id=parcel.id).delete()
    db.session.add(Event(
        type="PAKET_DIHAPUS", severity="info",
        payload=json.dumps({
            "parcel_id": parcel.id,
            "tracking_number": resi,
            "status": status_lama,
            "resident_id": parcel.resident_id,
            "dihapus_oleh": u.id,
            "oleh_admin": oleh_admin,
        }),
    ))
    db.session.delete(parcel)
    db.session.commit()
    flash(f"Paket {resi} dihapus dari riwayat.", "ok")
    return redirect(url_for("web.dashboard"))


@bp_web.route("/ambil", methods=["GET", "POST"])
@login_required
def ambil():
    u = pengguna()
    hasil = None
    pesan = None
    if request.method == "POST":
        kode = (request.form.get("kode") or "").strip()
        if not kode:
            kode = "".join((request.form.get(f"d{i}") or "") for i in range(1, 7))
        ok, pesan = current_app.extensions["locker"].verifikasi_otp(
            kode, u.id)
        hasil = "ok" if ok else "err"
    status_ambil = current_app.extensions["locker"].status_ambil_penghuni(u.id)
    return render_template(
        "penghuni/ambil.html",
        hasil=hasil,
        pesan=pesan,
        status_ambil=status_ambil,
    )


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