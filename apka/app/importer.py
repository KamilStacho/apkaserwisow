"""Import maszyn z pliku xlsx.

Rozpoznaje kolumny po nagłówkach (pierwszy wiersz, w którym jest kolumna z numerem seryjnym).
Obsługuje m.in. plik drukarki_lokalizacje.xlsx (Numer seryjny / Producent / Model / Nr wewnętrzny /
Lokalizacja (STOI)) oraz eksport ustawień drukarek (serialnumber / device.company_name / ...).

Maszyny są dopasowywane po numerze seryjnym. Istniejąca maszyna zachowuje swój token,
więc wydrukowane już kody QR dalej działają.
"""
import re
import unicodedata

import openpyxl

from .services import clean, new_token

ALIASES = {
    "serial": ["numer seryjny", "nr seryjny", "serial", "serialnumber", "sn", "s/n", "numer fabryczny"],
    "manufacturer": ["producent", "marka", "device.company_name", "manufacturer", "vendor"],
    "model": ["model", "device.product_name", "model urzadzenia"],
    "internal_no": ["nr wewnetrzny", "numer wewnetrzny", "device.friendly_name", "nazwa", "id urzadzenia",
                    "nr ewidencyjny", "internal"],
    "location": ["lokalizacja (stoi)", "lokalizacja", "stoi", "miejsce", "miejsce instalacji", "location"],
}


def _norm(h):
    h = unicodedata.normalize("NFKD", str(h or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", h).strip()


def _map_headers(row):
    found = {}
    normed = [_norm(c) for c in row]
    for field, names in ALIASES.items():
        for name in names:  # kolejność aliasów = priorytet
            if name in normed:
                found[field] = normed.index(name)
                break
    return found


def read_xlsx(fileobj):
    wb = openpyxl.load_workbook(fileobj, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    cols, items, errors = None, [], []
    for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if cols is None:
            m = _map_headers(row)
            if "serial" in m:
                cols = m
            elif i > 20:
                break
            continue
        get = lambda f: clean(str(row[cols[f]])) if f in cols and cols[f] < len(row) and row[cols[f]] is not None else ""
        sn = get("serial")
        if not sn:
            continue
        items.append({"row": i, "serial": sn, **{f: get(f) for f in ("manufacturer", "model", "internal_no", "location")}})
    wb.close()
    if cols is None:
        raise ValueError("Nie znaleziono nagłówka z numerem seryjnym (np. „Numer seryjny”) w pierwszych 20 wierszach.")
    seen = {}
    for it in items:
        key = it["serial"].upper()
        if key in seen:
            errors.append(f"Wiersz {it['row']}: numer seryjny {it['serial']} powtarza się (wiersz {seen[key]}), pominięto.")
        else:
            seen[key] = it["row"]
    uniq = {it["serial"].upper(): it for it in reversed(items)}  # pierwsze wystąpienie wygrywa
    items = [it for it in items if uniq[it["serial"].upper()] is it]
    return items, sorted(cols), errors


def apply_import(db, items, client_id=None, overwrite_location=False, columns=()):
    stats = {"added": 0, "updated": 0, "unchanged": 0}
    for it in items:
        cur = db.execute("SELECT * FROM machines WHERE serial=?", (it["serial"],)).fetchone()
        if cur is None:
            db.execute(
                "INSERT INTO machines (token, serial, manufacturer, model, internal_no, location, client_id) "
                "VALUES (?,?,?,?,?,?,?)",
                (_unique_token(db), it["serial"], it["manufacturer"] or None, it["model"] or None,
                 it["internal_no"] or None, it["location"] or None, client_id),
            )
            stats["added"] += 1
            continue
        changes = {}
        for f in ("manufacturer", "model", "internal_no"):
            if f in columns and it[f] and it[f] != (cur[f] or ""):
                changes[f] = it[f]
        # lokalizację z pliku bierzemy tylko gdy maszyna jej nie ma albo zaznaczono nadpisanie –
        # bo mogła już zostać poprawiona przez zgłaszających
        if "location" in columns and it["location"] and it["location"] != (cur["location"] or ""):
            if overwrite_location or not cur["location"]:
                changes["location"] = it["location"]
        if client_id and cur["client_id"] != client_id:
            changes["client_id"] = client_id
        if not cur["active"]:
            changes["active"] = 1
        if changes:
            db.execute(
                f"UPDATE machines SET {', '.join(k + '=?' for k in changes)}, updated_at=datetime('now','localtime') "
                "WHERE id=?", (*changes.values(), cur["id"]),
            )
            stats["updated"] += 1
        else:
            stats["unchanged"] += 1
    db.commit()
    return stats


def _unique_token(db):
    while True:
        t = new_token(8)
        if not db.execute("SELECT 1 FROM machines WHERE token=?", (t,)).fetchone():
            return t
