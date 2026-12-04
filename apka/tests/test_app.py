"""Testy przepływu: import -> strona maszyny -> zgłoszenie -> status -> panel admina.

Uruchom:  .venv\\Scripts\\python -m pytest -q   (albo: .venv\\Scripts\\python tests\\test_app.py)
"""
import io
import re
import sys
import tempfile
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app  # noqa: E402
from app.db import get_db  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402


def make_app():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATABASE": str(Path(tmp) / "t.sqlite"), "TESTING": True, "BASE_URL": "https://serwis.example"})
    with app.app_context():
        db = get_db()
        db.execute("INSERT INTO users (email, password_hash, name, is_admin) VALUES (?,?,?,1)",
                   ("admin@t.test", generate_password_hash("admin-pass-123"), "Admin"))
        db.execute("INSERT INTO clients (name, nip, address, postal_code, city) VALUES (?,?,?,?,?)",
                   ("KIRCHHOFF MIELEC", "8171706314", "ul. Wojska Polskiego 3", "39-300", "Mielec"))
        db.commit()
    return app


def csrf(client, url="/"):
    html = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


def xlsx_bytes(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Numer seryjny", "Producent", "Model", "Nr wewnętrzny", "Lokalizacja (STOI)"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def login(client, email, pw):
    t = csrf(client, "/logowanie")
    return client.post("/logowanie", data={"_csrf": t, "email": email, "password": pw})


def test_full_flow():
    app = make_app()
    c = app.test_client()

    # admin: import xlsx
    assert login(c, "admin@t.test", "admin-pass-123").status_code == 302
    t = csrf(c, "/admin/import")
    r = c.post("/admin/import", data={
        "_csrf": t, "client_id": "1",
        "file": (xlsx_bytes([["SN001", "Zebra Technologies", "ZT411", "MIEPRN001", "Hala 1"],
                             ["SN002", "Zebra Technologies", "ZQ630", "MIEPRN002", None],
                             ["SN001", "dup", "dup", "dup", "dup"]]), "m.xlsx")},
        content_type="multipart/form-data")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "<b>2</b><span>dodane" in html and "powtarza się" in html

    with app.app_context():
        m = get_db().execute("SELECT * FROM machines WHERE serial='SN001'").fetchone()
        token = m["token"]
        assert m["client_id"] == 1 and m["location"] == "Hala 1"

    # naklejki PDF i QR
    r = c.get("/admin/naklejki.pdf?preset=3x8&border=1")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    r = c.get(f"/admin/maszyny/{m['id']}/qr.svg")
    assert r.status_code == 200 and b"<svg" in r.data

    # ponowny import nie zmienia tokenu ani poprawionej lokalizacji
    c.post("/wyloguj", data={"_csrf": csrf(c)})

    # anonimowe zgłoszenie z kodu QR, ze zmianą lokalizacji
    anon = app.test_client()
    page = anon.get(f"/m/{token}").get_data(as_text=True)
    assert "MIEPRN001" in page and "Hala 1" in page
    t = csrf(anon, f"/m/{token}")
    r = anon.post(f"/m/{token}", data={"_csrf": t, "description": "Nie drukuje", "location": "Hala 2",
                                       "contact_name": "Jan Test", "phone": "500 600 700"})
    assert r.status_code == 302 and "/zgloszenie/wyslane/" in r.location
    done = anon.get(r.location).get_data(as_text=True)
    number = re.search(r"Z/\d{4}/\d{4}", done).group(0)
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders WHERE number=?", (number,)).fetchone()
        assert o["serial"] == "SN001" and o["internal_no"] == "MIEPRN001" and o["company_name"] == "KIRCHHOFF MIELEC"
        assert o["location"] == "Hala 2" and o["location_changed"] == 1 and o["user_id"] is None
        assert get_db().execute("SELECT location FROM machines WHERE serial='SN001'").fetchone()[0] == "Hala 2"

    # walidacja: brak opisu i kontaktu
    r = anon.post(f"/m/{token}", data={"_csrf": t, "description": "", "contact_name": ""})
    assert r.status_code == 200 and "Opisz krótko problem" in r.get_data(as_text=True)

    # pole-pułapka (spam) nie tworzy zlecenia
    r = anon.post(f"/m/{token}", data={"_csrf": t, "description": "x", "contact_name": "Bot", "phone": "500600700", "website": "x"})
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1

    # brak tokenu CSRF -> 400
    assert anon.post(f"/m/{token}", data={"description": "x"}).status_code == 400

    # status po numerze + telefonie
    t = csrf(anon, "/status")
    r = anon.post("/status", data={"_csrf": t, "number": number.lower(), "contact": "+48 500-600-700"})
    assert r.status_code == 302 and "/status/" in r.location
    assert "Nie drukuje" in anon.get(r.location).get_data(as_text=True)
    r = anon.post("/status", data={"_csrf": t, "number": number, "contact": "zly@mail.pl"})
    assert r.status_code == 200 and "Nie znaleziono" in r.get_data(as_text=True)

    # ponowny import: lokalizacja poprawiona przez zgłaszającego zostaje, token ten sam
    login(c, "admin@t.test", "admin-pass-123")
    t = csrf(c, "/admin/import")
    c.post("/admin/import", data={"_csrf": t, "file": (xlsx_bytes([["SN001", "Zebra Technologies", "ZT411", "MIEPRN001", "Hala 1"]]), "m.xlsx")},
           content_type="multipart/form-data")
    with app.app_context():
        m2 = get_db().execute("SELECT * FROM machines WHERE serial='SN001'").fetchone()
        assert m2["token"] == token and m2["location"] == "Hala 2"

    # admin: lista i zmiana statusu
    assert number in c.get("/admin/zlecenia").get_data(as_text=True)
    with app.app_context():
        oid = get_db().execute("SELECT id FROM orders WHERE number=?", (number,)).fetchone()[0]
    t = csrf(c, f"/admin/zlecenia/{oid}")
    c.post(f"/admin/zlecenia/{oid}", data={"_csrf": t, "status": "w_realizacji", "admin_note": "Technik jutro"})
    with app.app_context():
        assert get_db().execute("SELECT status FROM orders WHERE id=?", (oid,)).fetchone()[0] == "w_realizacji"
    for url in ("/admin/maszyny", "/admin/maszyny?q=MIEPRN002", f"/admin/maszyny/{m['id']}", "/admin/maszyny/nowa",
                "/admin/klienci", "/admin/uzytkownicy", "/admin/import"):
        assert c.get(url).status_code == 200, url
    c.post("/wyloguj", data={"_csrf": csrf(c)})

    # rejestracja -> zalogowany użytkownik ma wpisane dane w formularzu maszyny
    u = app.test_client()
    t = csrf(u, "/rejestracja")
    r = u.post("/rejestracja", data={"_csrf": t, "email": "Anna@Firma.test", "password": "haslo-12345", "password2": "haslo-12345",
                                     "name": "Anna Nowak", "phone": "601 602 603", "nip": "817-170-63-14",
                                     "company_name": "Kirchhoff", "address": "", "postal_code": "", "city": ""})
    assert r.status_code == 302
    page = u.get(f"/m/{token}").get_data(as_text=True)
    assert "Zgłaszasz jako <b>Anna Nowak</b>" in page and 'value="601 602 603"' in page
    t = csrf(u, f"/m/{token}")
    r = u.post(f"/m/{token}", data={"_csrf": t, "description": "Zacina papier", "location": "Hala 2",
                                    "contact_name": "Anna Nowak", "phone": "601 602 603", "email": "anna@firma.test"})
    assert r.status_code == 302
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders ORDER BY id DESC LIMIT 1").fetchone()
        usr = get_db().execute("SELECT * FROM users WHERE email='anna@firma.test'").fetchone()
        assert o["user_id"] == usr["id"] and o["location_changed"] == 0 and usr["client_id"] == 1
    assert "Zacina papier" not in u.get("/konto").get_data(as_text=True)  # lista pokazuje numer, nie opis
    assert re.search(r"Z/\d{4}/0002", u.get("/konto").get_data(as_text=True))

    # zwykły użytkownik nie wejdzie do panelu admina
    assert u.get("/admin/zlecenia").status_code == 403

    # ogólny formularz: znany numer seryjny podpina maszynę
    t = csrf(anon, "/zgloszenie")
    r = anon.post("/zgloszenie", data={"_csrf": t, "serial": "sn002", "description": "Błąd", "contact_name": "Ola",
                                       "email": "ola@x.test"})
    assert r.status_code == 302
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders ORDER BY id DESC LIMIT 1").fetchone()
        assert o["machine_id"] is not None and o["model"] == "ZQ630" and o["company_name"] == "KIRCHHOFF MIELEC"
    # nieznane urządzenie bez firmy -> błąd
    r = anon.post("/zgloszenie", data={"_csrf": t, "serial": "XXX", "description": "Błąd", "contact_name": "Ola", "email": "ola@x.test"})
    assert "Podaj nazwę firmy" in r.get_data(as_text=True)

    assert anon.get("/api/maszyna?sn=SN001").get_json()["internal_no"] == "MIEPRN001"
    assert anon.get("/api/nip/1234567890").get_json()["ok"] is False
    assert anon.get("/m/nieistnieje").status_code == 404


if __name__ == "__main__":
    test_full_flow()
    print("OK")
