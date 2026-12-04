"""Dane firmy po NIP z publicznego API "Wykaz podatników VAT" (Biała lista, Ministerstwo Finansów).

Nie wymaga klucza. Zwraca nazwę, REGON i adres dla podatników VAT (czynnych, zwolnionych,
wykreślonych). Wyniki są cache'owane w bazie na 30 dni, bo API ma dzienny limit zapytań.
"""
import json
import re
import urllib.error
import urllib.request
from datetime import date

from .db import get_db
from .services import digits, nip_valid

API = "https://wl-api.mf.gov.pl/api/search/nip/{nip}?date={date}"


def _split_address(addr):
    """'UL. PRZYKŁADOWA 1, 00-001 WARSZAWA' -> ('UL. PRZYKŁADOWA 1', '00-001', 'WARSZAWA')"""
    if not addr:
        return "", "", ""
    m = re.match(r"^(.*?),?\s*(\d{2}-\d{3})\s+(.+)$", addr.strip())
    if not m:
        return addr.strip(), "", ""
    return m.group(1).strip(" ,"), m.group(2), m.group(3).strip()


def _title(s):
    """Adresy z API są WIELKIMI LITERAMI: 'UL. JANA PAWŁA II 3/5' -> 'ul. Jana Pawła II 3/5'."""
    small = {"UL.": "ul.", "AL.": "al.", "OS.": "os.", "PL.": "pl."}
    out = []
    for w in (s or "").split():
        if w.upper() in small:
            out.append(small[w.upper()])
        elif any(ch.isdigit() for ch in w) or re.fullmatch(r"[IVXL]+", w):
            out.append(w)
        else:
            out.append("-".join(p.capitalize() for p in w.split("-")))
    return " ".join(out)


def lookup(nip):
    nip = digits(nip)
    if not nip_valid(nip):
        return {"ok": False, "error": "Nieprawidłowy NIP."}
    db = get_db()
    row = db.execute(
        "SELECT data FROM nip_cache WHERE nip=? AND fetched_at >= datetime('now','localtime','-30 days')", (nip,)
    ).fetchone()
    if row:
        return json.loads(row["data"])

    url = API.format(nip=nip, date=date.today().isoformat())
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "serwis-zgloszenia/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            payload = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("message")
        except Exception:
            msg = None
        return {"ok": False, "error": msg or f"Wyszukiwarka NIP zwróciła błąd {e.code}."}
    except Exception:
        return {"ok": False, "error": "Nie udało się połączyć z wyszukiwarką NIP. Wpisz dane ręcznie."}

    subj = (payload.get("result") or {}).get("subject")
    if not subj:
        result = {"ok": False, "error": "Nie znaleziono firmy w wykazie podatników VAT. Wpisz dane ręcznie."}
    else:
        street, postal, city = _split_address(subj.get("workingAddress") or subj.get("residenceAddress"))
        result = {
            "ok": True,
            "nip": nip,
            "name": subj.get("name") or "",
            "regon": subj.get("regon") or "",
            "address": _title(street),
            "postal_code": postal,
            "city": _title(city),
            "status_vat": subj.get("statusVat") or "",
        }
    db.execute("INSERT OR REPLACE INTO nip_cache (nip, data) VALUES (?, ?)", (nip, json.dumps(result, ensure_ascii=False)))
    db.commit()
    return result
