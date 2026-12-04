import os
import secrets
from functools import wraps
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, request, session, url_for

from . import db

STATUSES = {
    "nowe": "Nowe",
    "przyjete": "Przyjęte",
    "w_realizacji": "W realizacji",
    "zakonczone": "Zakończone",
    "anulowane": "Anulowane",
}


def _env(name, default=None):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _load_dotenv(path: Path):
    """Proste wczytanie pliku .env (KEY=VALUE), bez dodatkowych bibliotek."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def create_app(test_config=None):
    root = Path(__file__).resolve().parent.parent
    _load_dotenv(root / ".env")

    app = Flask(__name__, instance_path=str(root / "instance"))
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    secret_file = Path(app.instance_path) / "secret_key"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32))

    app.config.update(
        SECRET_KEY=_env("SECRET_KEY", secret_file.read_text().strip()),
        DATABASE=_env("DATABASE", str(Path(app.instance_path) / "serwis.sqlite")),
        BASE_URL=_env("BASE_URL", "http://127.0.0.1:5000").rstrip("/"),
        COMPANY_NAME=_env("COMPANY_NAME", "GOPC CHORĄZKA Sp.K."),
        COMPANY_ADDRESS=_env("COMPANY_ADDRESS", "ul. Wojska Polskiego 3, 39-300 Mielec"),
        COMPANY_PHONE=_env("COMPANY_PHONE", "881 460 900"),
        SERVICE_EMAIL=_env("SERVICE_EMAIL"),
        SMTP_HOST=_env("SMTP_HOST"),
        SMTP_PORT=int(_env("SMTP_PORT", "587")),
        SMTP_USER=_env("SMTP_USER"),
        SMTP_PASSWORD=_env("SMTP_PASSWORD"),
        SMTP_FROM=_env("SMTP_FROM"),
        SMTP_SSL=_env("SMTP_SSL", "0") == "1",
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=_env("BASE_URL", "").startswith("https://"),
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
    )
    if test_config:
        app.config.update(test_config)

    db.init_db(app)
    app.teardown_appcontext(db.close_db)

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid:
            g.user = db.get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if g.user is None:
                session.clear()

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
            if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
                abort(400, "Nieprawidłowy token formularza. Odśwież stronę i spróbuj ponownie.")

    def csrf_token():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_urlsafe(32)
        return session["_csrf"]

    app.jinja_env.globals.update(csrf_token=csrf_token, STATUSES=STATUSES)

    @app.context_processor
    def inject_company():
        c = app.config
        return dict(company=dict(name=c["COMPANY_NAME"], address=c["COMPANY_ADDRESS"], phone=c["COMPANY_PHONE"]))

    from flask import render_template

    ERRORS = {
        400: ("Błędne żądanie", None),
        403: ("Brak dostępu", "Ta strona jest dostępna tylko dla administratorów."),
        404: ("Nie znaleziono", "Strona nie istnieje. Jeśli zeskanowałeś kod QR, zadzwoń do serwisu."),
        413: ("Plik jest za duży", "Maksymalny rozmiar pliku to 10 MB."),
    }

    def handle_error(e):
        title, msg = ERRORS.get(e.code, ("Błąd", None))
        return render_template("error.html", code=e.code, title=title, message=msg or e.description), e.code

    for code in ERRORS:
        app.register_error_handler(code, handle_error)

    from . import admin, auth, public
    app.register_blueprint(public.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(admin.bp, url_prefix="/admin")

    from .cli import register_cli
    register_cli(app)
    return app


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            flash("Zaloguj się, aby kontynuować.", "info")
            return redirect(url_for("auth.login", next=request.full_path))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.full_path))
        if not g.user["is_admin"]:
            abort(403)
        return view(*a, **kw)
    return wrapped
