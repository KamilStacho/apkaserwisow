from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request,
                   url_for)

from . import STATUSES, admin_required
from .db import get_db
from .importer import apply_import, read_xlsx
from .labels import PRESETS, labels_pdf, machine_url, qr_svg
from .services import clean, digits, nip_valid

bp = Blueprint("admin", __name__)


@bp.before_request
@admin_required
def _guard():
    pass


def _clients():
    return get_db().execute("SELECT * FROM clients ORDER BY name").fetchall()


# ------------------------------------------------------------------ zlecenia

@bp.route("/")
def home():
    return redirect(url_for("admin.orders"))


@bp.route("/zlecenia")
def orders():
    db = get_db()
    status = request.args.get("status", "otwarte")
    q = clean(request.args.get("q"))
    sql, args = "SELECT * FROM orders WHERE 1=1", []
    if status == "otwarte":
        sql += " AND status NOT IN ('zakonczone','anulowane')"
    elif status in STATUSES:
        sql += " AND status=?"
        args.append(status)
    if q:
        sql += " AND (number LIKE ? OR serial LIKE ? OR internal_no LIKE ? OR company_name LIKE ? OR contact_name LIKE ? OR location LIKE ?)"
        args += [f"%{q}%"] * 6
    rows = db.execute(sql + " ORDER BY id DESC LIMIT 500", args).fetchall()
    counts = dict(db.execute("SELECT status, COUNT(*) FROM orders GROUP BY status").fetchall())
    return render_template("admin/orders.html", orders=rows, status=status, q=q, counts=counts)


@bp.route("/zlecenia/<int:oid>", methods=["GET", "POST"])
def order_detail(oid):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone() or abort(404)
    if request.method == "POST":
        st = request.form.get("status")
        if st not in STATUSES:
            abort(400)
        db.execute(
            "UPDATE orders SET status=?, admin_note=?, updated_at=datetime('now','localtime') WHERE id=?",
            (st, (request.form.get("admin_note") or "").strip() or None, oid),
        )
        db.commit()
        flash("Zapisano zlecenie.", "success")
        return redirect(url_for("admin.order_detail", oid=oid))
    m = db.execute("SELECT * FROM machines WHERE id=?", (o["machine_id"],)).fetchone() if o["machine_id"] else None
    return render_template("admin/order_detail.html", o=o, m=m)


# ------------------------------------------------------------------ maszyny

def _machine_query(args):
    q, client = clean(args.get("q")), args.get("client", "")
    sql = ("SELECT m.*, c.name AS client_name, "
           "(SELECT COUNT(*) FROM orders o WHERE o.machine_id=m.id AND o.status NOT IN ('zakonczone','anulowane')) AS open_orders "
           "FROM machines m LEFT JOIN clients c ON c.id=m.client_id WHERE 1=1")
    params = []
    if q:
        sql += " AND (m.serial LIKE ? OR m.internal_no LIKE ? OR m.model LIKE ? OR m.location LIKE ?)"
        params += [f"%{q}%"] * 4
    if client == "brak":
        sql += " AND m.client_id IS NULL"
    elif client.isdigit():
        sql += " AND m.client_id=?"
        params.append(int(client))
    if args.get("nieaktywne") != "1":
        sql += " AND m.active=1"
    ids = [int(i) for i in args.getlist("id") if i.isdigit()]
    if ids:
        sql += f" AND m.id IN ({','.join('?' * len(ids))})"
        params += ids
    return sql + " ORDER BY m.internal_no IS NULL, m.internal_no, m.serial", params


@bp.route("/maszyny")
def machines():
    sql, params = _machine_query(request.args)
    rows = get_db().execute(sql, params).fetchall()
    return render_template("admin/machines.html", machines=rows, clients=_clients(), presets=PRESETS,
                           q=request.args.get("q", ""), client=request.args.get("client", ""),
                           base_url=current_app.config["BASE_URL"])


MACHINE_FIELDS = ("serial", "manufacturer", "model", "internal_no", "location")


@bp.route("/maszyny/nowa", methods=["GET", "POST"])
@bp.route("/maszyny/<int:mid>", methods=["GET", "POST"])
def machine_edit(mid=None):
    from .importer import _unique_token
    db = get_db()
    m = db.execute("SELECT * FROM machines WHERE id=?", (mid,)).fetchone() if mid else None
    if mid and m is None:
        abort(404)
    errors = {}
    if request.method == "POST":
        vals = {k: clean(request.form.get(k)) or None for k in MACHINE_FIELDS}
        client_id = request.form.get("client_id")
        client_id = int(client_id) if client_id and client_id.isdigit() else None
        active = 1 if request.form.get("active") else 0
        if not vals["serial"]:
            errors["serial"] = "Numer seryjny jest wymagany."
        else:
            other = db.execute("SELECT id FROM machines WHERE serial=? AND id IS NOT ?", (vals["serial"], mid)).fetchone()
            if other:
                errors["serial"] = "Maszyna z tym numerem seryjnym już istnieje."
        if not errors:
            if m:
                db.execute(
                    f"UPDATE machines SET {', '.join(k + '=?' for k in MACHINE_FIELDS)}, client_id=?, active=?, "
                    "updated_at=datetime('now','localtime') WHERE id=?",
                    (*vals.values(), client_id, active, mid),
                )
            else:
                mid = db.execute(
                    f"INSERT INTO machines (token, client_id, active, {', '.join(MACHINE_FIELDS)}) VALUES (?,?,?,?,?,?,?,?)",
                    (_unique_token(db), client_id, active, *vals.values()),
                ).lastrowid
            db.commit()
            flash("Zapisano maszynę.", "success")
            return redirect(url_for("admin.machine_edit", mid=mid))
    form = request.form if request.method == "POST" else (m or {"active": 1})
    orders = db.execute("SELECT * FROM orders WHERE machine_id=? ORDER BY id DESC", (mid,)).fetchall() if m else []
    url = machine_url(current_app.config["BASE_URL"], m) if m else None
    return render_template("admin/machine_edit.html", m=m, form=form, errors=errors, clients=_clients(),
                           orders=orders, url=url, qr=qr_svg(url) if url else None)


@bp.route("/maszyny/<int:mid>/qr.svg")
def machine_qr(mid):
    m = get_db().execute("SELECT * FROM machines WHERE id=?", (mid,)).fetchone() or abort(404)
    svg = qr_svg(machine_url(current_app.config["BASE_URL"], m))
    name = (m["internal_no"] or m["serial"]).replace("/", "_")
    return Response(svg, mimetype="image/svg+xml", headers={"Content-Disposition": f'attachment; filename="QR_{name}.svg"'})


@bp.route("/naklejki.pdf")
def labels():
    sql, params = _machine_query(request.args)
    rows = get_db().execute(sql, params).fetchall()
    c = current_app.config
    pdf = labels_pdf(rows, c["BASE_URL"], preset=request.args.get("preset", "3x8"),
                     border=request.args.get("border") == "1", footer=f"tel. {c['COMPANY_PHONE']}")
    return Response(pdf, mimetype="application/pdf", headers={"Content-Disposition": 'inline; filename="naklejki_qr.pdf"'})


# ------------------------------------------------------------------ import

@bp.route("/import", methods=["GET", "POST"])
def import_machines():
    db = get_db()
    result = None
    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith((".xlsx", ".xlsm")):
            flash("Wybierz plik .xlsx.", "error")
            return redirect(url_for("admin.import_machines"))
        client_id = request.form.get("client_id")
        client_id = int(client_id) if client_id and client_id.isdigit() else None
        try:
            items, columns, errors = read_xlsx(f.stream)
        except Exception as e:
            flash(f"Nie udało się odczytać pliku: {e}", "error")
            return redirect(url_for("admin.import_machines"))
        stats = apply_import(db, items, client_id=client_id,
                             overwrite_location=bool(request.form.get("overwrite_location")), columns=columns)
        result = dict(stats=stats, errors=errors, columns=columns, total=len(items), filename=f.filename)
    return render_template("admin/import.html", clients=_clients(), result=result)


# ------------------------------------------------------------------ klienci

CLIENT_FIELDS = ("name", "nip", "address", "postal_code", "city")


@bp.route("/klienci", methods=["GET", "POST"])
@bp.route("/klienci/<int:cid>", methods=["GET", "POST"])
def clients(cid=None):
    db = get_db()
    edit = db.execute("SELECT * FROM clients WHERE id=?", (cid,)).fetchone() if cid else None
    if cid and edit is None:
        abort(404)
    errors = {}
    if request.method == "POST":
        vals = {k: clean(request.form.get(k)) or None for k in CLIENT_FIELDS}
        vals["nip"] = digits(vals["nip"]) or None
        if not vals["name"]:
            errors["name"] = "Podaj nazwę."
        if vals["nip"] and not nip_valid(vals["nip"]):
            errors["nip"] = "Nieprawidłowy NIP."
        if not errors:
            if edit:
                db.execute(f"UPDATE clients SET {', '.join(k + '=?' for k in CLIENT_FIELDS)} WHERE id=?",
                           (*vals.values(), cid))
            else:
                cid = db.execute(f"INSERT INTO clients ({', '.join(CLIENT_FIELDS)}) VALUES (?,?,?,?,?)",
                                 tuple(vals.values())).lastrowid
            if vals["nip"]:  # podłącz konta użytkowników z tym samym NIP
                db.execute("UPDATE users SET client_id=? WHERE nip=? AND client_id IS NULL", (cid, vals["nip"]))
            db.commit()
            flash("Zapisano klienta.", "success")
            return redirect(url_for("admin.clients"))
    rows = db.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM machines m WHERE m.client_id=c.id AND m.active=1) AS machines, "
        "(SELECT COUNT(*) FROM users u WHERE u.client_id=c.id) AS users FROM clients c ORDER BY name"
    ).fetchall()
    form = request.form if request.method == "POST" else (edit or {})
    return render_template("admin/clients.html", clients=rows, edit=edit, form=form, errors=errors)


# ------------------------------------------------------------------ użytkownicy

@bp.route("/uzytkownicy", methods=["GET", "POST"])
def users():
    db = get_db()
    if request.method == "POST":
        uid = int(request.form.get("uid", 0))
        if uid == g.user["id"] and not request.form.get("is_admin"):
            flash("Nie możesz odebrać uprawnień administratora samemu sobie.", "error")
        else:
            client_id = request.form.get("client_id")
            db.execute("UPDATE users SET is_admin=?, client_id=? WHERE id=?",
                       (1 if request.form.get("is_admin") else 0,
                        int(client_id) if client_id and client_id.isdigit() else None, uid))
            db.commit()
            flash("Zapisano użytkownika.", "success")
        return redirect(url_for("admin.users"))
    rows = db.execute(
        "SELECT u.*, (SELECT COUNT(*) FROM orders o WHERE o.user_id=u.id) AS orders FROM users u ORDER BY u.created_at DESC"
    ).fetchall()
    return render_template("admin/users.html", users=rows, clients=_clients())
