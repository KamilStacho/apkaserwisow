from urllib.parse import urlparse

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import login_required
from .db import get_db
from .services import EMAIL_RE, clean, digits, nip_valid

bp = Blueprint("auth", __name__)

PROFILE_FIELDS = ("name", "phone", "company_name", "nip", "address", "postal_code", "city")


def _safe_next(target):
    if target and urlparse(target).netloc == "" and target.startswith("/") and not target.startswith("//"):
        return target
    return None


def _profile_errors(form, errors):
    if not clean(form.get("name")):
        errors["name"] = "Podaj imię i nazwisko."
    if clean(form.get("phone")) and len(digits(form.get("phone"))) < 9:
        errors["phone"] = "Nieprawidłowy numer telefonu."
    if clean(form.get("nip")) and not nip_valid(form.get("nip")):
        errors["nip"] = "Nieprawidłowy NIP."


@bp.route("/logowanie", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = clean(request.form.get("email")).lower()
        user = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            csrf = session.get("_csrf")
            session.clear()
            session["uid"] = user["id"]
            session["_csrf"] = csrf
            session.permanent = True
            nxt = _safe_next(request.args.get("next"))
            return redirect(nxt or (url_for("admin.orders") if user["is_admin"] else url_for("public.index")))
        flash("Nieprawidłowy e-mail lub hasło.", "error")
    return render_template("auth/login.html")


@bp.route("/rejestracja", methods=["GET", "POST"])
def register():
    errors, form = {}, request.form
    if request.method == "POST":
        email = clean(form.get("email")).lower()
        pw = form.get("password", "")
        if not EMAIL_RE.match(email):
            errors["email"] = "Nieprawidłowy adres e-mail."
        if len(pw) < 8:
            errors["password"] = "Hasło musi mieć co najmniej 8 znaków."
        elif pw != form.get("password2"):
            errors["password2"] = "Hasła nie są takie same."
        _profile_errors(form, errors)
        db = get_db()
        if not errors and db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            errors["email"] = "Konto z tym adresem już istnieje."
        if not errors:
            vals = {k: clean(form.get(k)) for k in PROFILE_FIELDS}
            vals["nip"] = digits(vals["nip"]) or None
            client = None
            if vals["nip"]:  # przypisz do klienta serwisu o tym samym NIP (jeśli istnieje)
                client = db.execute("SELECT id FROM clients WHERE nip=?", (vals["nip"],)).fetchone()
            cur = db.execute(
                f"INSERT INTO users (email, password_hash, client_id, {', '.join(PROFILE_FIELDS)}) "
                f"VALUES (?,?,?,{','.join('?' * len(PROFILE_FIELDS))})",
                (email, generate_password_hash(pw), client["id"] if client else None, *[vals[k] for k in PROFILE_FIELDS]),
            )
            db.commit()
            csrf = session.get("_csrf")
            session.clear()
            session["uid"] = cur.lastrowid
            session["_csrf"] = csrf
            session.permanent = True
            flash("Konto zostało założone. Twoje dane będą automatycznie wpisywane w zgłoszeniach.", "success")
            return redirect(_safe_next(request.args.get("next")) or url_for("public.index"))
    return render_template("auth/register.html", errors=errors, form=form)


@bp.route("/wyloguj", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("public.index"))


@bp.route("/konto", methods=["GET", "POST"])
@login_required
def account():
    db = get_db()
    errors = {}
    form = request.form if request.method == "POST" else g.user
    if request.method == "POST":
        _profile_errors(request.form, errors)
        new_pw = request.form.get("new_password", "")
        if new_pw:
            if not check_password_hash(g.user["password_hash"], request.form.get("password", "")):
                errors["password"] = "Obecne hasło jest nieprawidłowe."
            elif len(new_pw) < 8:
                errors["new_password"] = "Nowe hasło musi mieć co najmniej 8 znaków."
        if not errors:
            vals = {k: clean(request.form.get(k)) for k in PROFILE_FIELDS}
            vals["nip"] = digits(vals["nip"]) or None
            db.execute(
                f"UPDATE users SET {', '.join(k + '=?' for k in PROFILE_FIELDS)} WHERE id=?",
                (*[vals[k] for k in PROFILE_FIELDS], g.user["id"]),
            )
            if new_pw:
                db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new_pw), g.user["id"]))
            db.commit()
            flash("Zapisano zmiany.", "success")
            return redirect(url_for("auth.account"))
    orders = db.execute(
        "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 50", (g.user["id"],)
    ).fetchall()
    return render_template("auth/account.html", errors=errors, form=form, orders=orders)
