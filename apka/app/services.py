"""Logika wspólna: walidacja, zakładanie zleceń, wysyłka maili."""
import re
import secrets
import smtplib
import string
from datetime import datetime
from email.message import EmailMessage

from flask import current_app, request

from .db import get_db

TOKEN_ALPHABET = string.ascii_lowercase + string.digits


def new_token(n=8):
    return "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(n))


def clean(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def digits(s):
    return re.sub(r"\D", "", s or "")


def nip_valid(nip):
    nip = digits(nip)
    if len(nip) != 10:
        return False
    w = (6, 5, 7, 2, 3, 4, 5, 6, 7)
    return sum(int(a) * b for a, b in zip(nip, w)) % 11 == int(nip[9])


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_contact(form, errors):
    if not clean(form.get("contact_name")):
        errors["contact_name"] = "Podaj imię i nazwisko."
    phone, email = clean(form.get("phone")), clean(form.get("email"))
    if not phone and not email:
        errors["phone"] = "Podaj telefon lub e-mail, żebyśmy mogli się skontaktować."
    if phone and len(digits(phone)) < 9:
        errors["phone"] = "Nieprawidłowy numer telefonu."
    if email and not EMAIL_RE.match(email):
        errors["email"] = "Nieprawidłowy adres e-mail."
    nip = clean(form.get("nip"))
    if nip and not nip_valid(nip):
        errors["nip"] = "Nieprawidłowy NIP (błędna suma kontrolna)."


def too_many_orders(ip, limit=10, minutes=10):
    row = get_db().execute(
        "SELECT COUNT(*) FROM orders WHERE ip=? AND created_at >= datetime('now','localtime',?)",
        (ip, f"-{minutes} minutes"),
    ).fetchone()
    return row[0] >= limit


def next_order_number(db):
    year = datetime.now().year
    prefix = f"Z/{year}/"
    row = db.execute(
        "SELECT number FROM orders WHERE number LIKE ? ORDER BY id DESC LIMIT 1", (prefix + "%",)
    ).fetchone()
    n = int(row["number"].rsplit("/", 1)[1]) + 1 if row else 1
    return f"{prefix}{n:04d}"


ORDER_FIELDS = (
    "company_name", "nip", "address", "postal_code", "city",
    "contact_name", "phone", "email",
    "manufacturer", "model", "serial", "internal_no", "location", "description",
)


def create_order(data, machine=None, user=None):
    """Zapisuje zlecenie. Jeśli zgłoszono inną lokalizację maszyny, aktualizuje ją."""
    db = get_db()
    vals = {k: clean(data.get(k)) for k in ORDER_FIELDS}
    vals["description"] = (data.get("description") or "").strip()
    vals["nip"] = digits(vals["nip"]) or None
    loc_changed = 0
    client_id = None
    if machine is not None:
        for k in ("manufacturer", "model", "serial", "internal_no"):
            vals[k] = machine[k] or ""
        client_id = machine["client_id"]
        if not vals["location"]:
            vals["location"] = machine["location"] or ""
        elif vals["location"] != (machine["location"] or ""):
            loc_changed = 1
        if client_id and not vals["company_name"]:
            c = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
            if c:
                for k in ("nip", "address", "postal_code", "city"):
                    vals[k] = c[k] or vals[k]
                vals["company_name"] = c["name"]
    if client_id is None and user is not None:
        client_id = user["client_id"]

    for _ in range(5):
        number = next_order_number(db)
        try:
            cur = db.execute(
                f"""INSERT INTO orders (number, code, machine_id, user_id, client_id, location_changed, ip,
                    {", ".join(ORDER_FIELDS)}) VALUES (?,?,?,?,?,?,?,{",".join("?" * len(ORDER_FIELDS))})""",
                (number, new_token(12), machine["id"] if machine else None, user["id"] if user else None,
                 client_id, loc_changed, request.remote_addr, *[vals[k] for k in ORDER_FIELDS]),
            )
            break
        except Exception as e:  # kolizja numeru przy równoległych zgłoszeniach
            if "UNIQUE" not in str(e):
                raise
    else:
        raise RuntimeError("Nie udało się nadać numeru zlecenia")

    if machine is not None and loc_changed and vals["location"]:
        db.execute(
            "UPDATE machines SET location=?, updated_at=datetime('now','localtime') WHERE id=?",
            (vals["location"], machine["id"]),
        )
    db.commit()
    order = db.execute("SELECT * FROM orders WHERE id=?", (cur.lastrowid,)).fetchone()
    notify_new_order(order)
    return order


# ---------------------------------------------------------------- e-mail

def send_mail(to, subject, body):
    c = current_app.config
    if not (c["SMTP_HOST"] and to):
        current_app.logger.info("E-mail nie wysłany (brak SMTP_HOST lub adresata): %s", subject)
        return False
    msg = EmailMessage()
    msg["From"] = c["SMTP_FROM"] or c["SMTP_USER"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        cls = smtplib.SMTP_SSL if c["SMTP_SSL"] else smtplib.SMTP
        with cls(c["SMTP_HOST"], c["SMTP_PORT"], timeout=15) as s:
            if not c["SMTP_SSL"]:
                s.starttls()
            if c["SMTP_USER"]:
                s.login(c["SMTP_USER"], c["SMTP_PASSWORD"] or "")
            s.send_message(msg)
        return True
    except Exception:
        current_app.logger.exception("Błąd wysyłki e-mail: %s", subject)
        return False


def order_summary(o):
    base = current_app.config["BASE_URL"]
    lines = [
        f"Zlecenie {o['number']} z {o['created_at']}",
        "",
        f"Urządzenie: {o['manufacturer'] or ''} {o['model'] or ''}".strip(),
        f"Numer seryjny: {o['serial'] or '-'}",
        f"Nr wewnętrzny: {o['internal_no'] or '-'}",
        f"Lokalizacja: {o['location'] or '-'}" + (" (zmieniona)" if o["location_changed"] else ""),
        "",
        "Opis usterki:",
        o["description"],
        "",
        f"Firma: {o['company_name'] or '-'} {('NIP ' + o['nip']) if o['nip'] else ''}".strip(),
        f"Zgłaszający: {o['contact_name'] or '-'}, tel. {o['phone'] or '-'}, e-mail {o['email'] or '-'}",
        "",
        f"Status zlecenia: {base}/status/{o['code']}",
    ]
    return "\n".join(lines)


def notify_new_order(o):
    c = current_app.config
    body = order_summary(o)
    if c["SERVICE_EMAIL"]:
        send_mail(c["SERVICE_EMAIL"], f"Nowe zlecenie {o['number']}: {o['internal_no'] or o['serial'] or ''}", body)
    if o["email"]:
        send_mail(o["email"], f"Przyjęliśmy zgłoszenie {o['number']}",
                  f"Dziękujemy, zgłoszenie zostało zarejestrowane.\n\n{body}\n\n{c['COMPANY_NAME']}, tel. {c['COMPANY_PHONE']}")
