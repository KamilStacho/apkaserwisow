from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from . import nip as nip_service
from .db import get_db
from .services import clean, create_order, digits, too_many_orders, validate_contact

bp = Blueprint("public", __name__)


def _prefill():
    """Dane kontaktowe/firmowe wpisywane automatycznie dla zalogowanego użytkownika."""
    u = g.user
    if not u:
        return {}
    return {k: u[k] or "" for k in ("company_name", "nip", "address", "postal_code", "city", "phone")} | {
        "contact_name": u["name"], "email": u["email"],
    }


def _spam(form):
    return bool(form.get("website"))  # pole-pułapka niewidoczne dla ludzi


@bp.route("/")
def index():
    return render_template("index.html")


@bp.route("/m/<token>", methods=["GET", "POST"])
def machine(token):
    """Strona maszyny (z kodu QR): dane urządzenia wpisane, trzeba tylko opisać problem."""
    db = get_db()
    m = db.execute(
        "SELECT m.*, c.name AS client_name FROM machines m LEFT JOIN clients c ON c.id=m.client_id WHERE m.token=?",
        (token,),
    ).fetchone()
    if m is None or not m["active"]:
        abort(404)
    errors = {}
    form = request.form if request.method == "POST" else ({"location": m["location"] or ""} | _prefill())
    if request.method == "POST":
        if _spam(request.form):
            return redirect(url_for("public.index"))
        if not clean(request.form.get("description")):
            errors["description"] = "Opisz krótko problem."
        validate_contact(request.form, errors)
        if not errors and too_many_orders(request.remote_addr):
            errors["description"] = "Zbyt wiele zgłoszeń w krótkim czasie. Spróbuj za kilka minut lub zadzwoń."
        if not errors:
            data = dict(request.form)
            if g.user:  # dane firmy z konta, jeśli maszyna nie jest przypisana do klienta
                for k, v in _prefill().items():
                    data.setdefault(k, v)
            order = create_order(data, machine=m, user=g.user)
            return redirect(url_for("public.order_done", code=order["code"]))
    history = db.execute(
        "SELECT number, status, created_at FROM orders WHERE machine_id=? AND status NOT IN ('zakonczone','anulowane') "
        "ORDER BY id DESC LIMIT 5", (m["id"],),
    ).fetchall()
    return render_template("machine.html", m=m, form=form, errors=errors, open_orders=history)


@bp.route("/zgloszenie", methods=["GET", "POST"])
def new_order():
    """Zgłoszenie bez kodu QR: urządzenie wpisuje się ręcznie albo wyszukuje po numerze seryjnym."""
    errors = {}
    form = request.form if request.method == "POST" else _prefill()
    if request.method == "POST":
        if _spam(request.form):
            return redirect(url_for("public.index"))
        sn = clean(request.form.get("serial"))
        m = None
        if sn:
            m = get_db().execute("SELECT * FROM machines WHERE serial=? AND active=1", (sn,)).fetchone()
        if not m and not (sn or clean(request.form.get("model"))):
            errors["serial"] = "Podaj numer seryjny lub model urządzenia."
        if not m and not clean(request.form.get("company_name")):
            errors["company_name"] = "Podaj nazwę firmy lub imię i nazwisko."
        if not clean(request.form.get("description")):
            errors["description"] = "Opisz krótko problem."
        validate_contact(request.form, errors)
        if not errors and too_many_orders(request.remote_addr):
            errors["description"] = "Zbyt wiele zgłoszeń w krótkim czasie. Spróbuj za kilka minut lub zadzwoń."
        if not errors:
            order = create_order(request.form, machine=m, user=g.user)
            return redirect(url_for("public.order_done", code=order["code"]))
    return render_template("new_order.html", form=form, errors=errors)


@bp.route("/zgloszenie/wyslane/<code>")
def order_done(code):
    o = get_db().execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
    if o is None:
        abort(404)
    return render_template("order_done.html", o=o)


@bp.route("/status", methods=["GET", "POST"])
def status_lookup():
    if request.method == "POST":
        number = clean(request.form.get("number")).upper()
        contact = clean(request.form.get("contact")).lower()
        o = get_db().execute("SELECT * FROM orders WHERE upper(number)=?", (number,)).fetchone()
        if o and contact and (contact == (o["email"] or "").lower() or
                              (digits(contact) and digits(contact)[-9:] == digits(o["phone"])[-9:])):
            return redirect(url_for("public.order_status", code=o["code"]))
        flash("Nie znaleziono zlecenia o tym numerze i danych kontaktowych.", "error")
    return render_template("status_lookup.html")


@bp.route("/status/<code>")
def order_status(code):
    o = get_db().execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
    if o is None:
        abort(404)
    return render_template("order_status.html", o=o)


@bp.route("/api/nip/<nip>")
def api_nip(nip):
    return jsonify(nip_service.lookup(nip))


@bp.route("/api/maszyna")
def api_machine():
    """Podpowiedź w ogólnym formularzu: po wpisaniu numeru seryjnego uzupełnia model itd."""
    sn = clean(request.args.get("sn"))
    m = get_db().execute(
        "SELECT manufacturer, model, internal_no, token FROM machines WHERE serial=? AND active=1", (sn,)
    ).fetchone() if sn else None
    return jsonify({"found": False} if m is None else {"found": True, **dict(m)})
