import sqlite3
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    nip         TEXT,
    address     TEXT,
    postal_code TEXT,
    city        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    name          TEXT NOT NULL,
    phone         TEXT,
    company_name  TEXT,
    nip           TEXT,
    address       TEXT,
    postal_code   TEXT,
    city          TEXT,
    client_id     INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS machines (
    id           INTEGER PRIMARY KEY,
    token        TEXT NOT NULL UNIQUE,          -- w adresie strony / kodzie QR, nie zmienia się
    serial       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    manufacturer TEXT,
    model        TEXT,
    internal_no  TEXT,
    location     TEXT,
    client_id    INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_machines_internal ON machines(internal_no);

CREATE TABLE IF NOT EXISTS orders (
    id            INTEGER PRIMARY KEY,
    number        TEXT NOT NULL UNIQUE,         -- np. Z/2026/0001
    code          TEXT NOT NULL UNIQUE,         -- losowy kod do podglądu statusu
    status        TEXT NOT NULL DEFAULT 'nowe',
    machine_id    INTEGER REFERENCES machines(id) ON DELETE SET NULL,
    user_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    client_id     INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    company_name  TEXT,
    nip           TEXT,
    address       TEXT,
    postal_code   TEXT,
    city          TEXT,
    contact_name  TEXT,
    phone         TEXT,
    email         TEXT,
    manufacturer  TEXT,
    model         TEXT,
    serial        TEXT,
    internal_no   TEXT,
    location      TEXT,
    location_changed INTEGER NOT NULL DEFAULT 0,
    description   TEXT NOT NULL,
    admin_note    TEXT,
    ip            TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS ix_orders_machine ON orders(machine_id);

CREATE TABLE IF NOT EXISTS nip_cache (
    nip        TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(app):
    con = sqlite3.connect(app.config["DATABASE"])
    con.executescript(SCHEMA)
    con.commit()
    con.close()
