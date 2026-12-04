import click
from werkzeug.security import generate_password_hash

from .db import get_db


def register_cli(app):
    @app.cli.command("create-admin")
    @click.option("--email", required=True)
    @click.option("--name", default="Administrator")
    @click.password_option()
    def create_admin(email, name, password):
        """Tworzy konto administratora (albo nadaje uprawnienia istniejącemu i ustawia hasło)."""
        db = get_db()
        email = email.strip().lower()
        if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            db.execute("UPDATE users SET is_admin=1, password_hash=? WHERE email=?", (generate_password_hash(password), email))
            click.echo(f"Nadano uprawnienia administratora: {email}")
        else:
            db.execute("INSERT INTO users (email, password_hash, name, is_admin) VALUES (?,?,?,1)",
                       (email, generate_password_hash(password), name))
            click.echo(f"Utworzono administratora: {email}")
        db.commit()

    @app.cli.command("import-machines")
    @click.argument("path", type=click.Path(exists=True, dir_okay=False))
    @click.option("--client-id", type=int, default=None)
    @click.option("--overwrite-location", is_flag=True)
    def import_machines(path, client_id, overwrite_location):
        """Import maszyn z pliku xlsx z linii poleceń."""
        from .importer import apply_import, read_xlsx
        with open(path, "rb") as f:
            items, columns, errors = read_xlsx(f)
        stats = apply_import(get_db(), items, client_id=client_id, overwrite_location=overwrite_location, columns=columns)
        click.echo(f"Kolumny: {', '.join(columns)}")
        click.echo(f"Dodane: {stats['added']}, zaktualizowane: {stats['updated']}, bez zmian: {stats['unchanged']}")
        for e in errors:
            click.echo("  ! " + e)
