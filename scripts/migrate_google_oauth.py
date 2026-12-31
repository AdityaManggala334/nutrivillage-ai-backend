"""Migrasi aditif: kolom `users.google_sub` untuk login Google OAuth.

Aman dijalankan berulang (idempoten). Mendukung SQLite lokal dan MySQL/TiDB.
"""

from __future__ import annotations

from sqlalchemy import inspect, text

from app.db.session import engine


def main() -> None:
    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "google_sub" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN google_sub VARCHAR(255)"))
        print("Kolom users.google_sub ditambahkan.")
    else:
        print("Kolom users.google_sub sudah ada.")

    indexes = {index["name"] for index in inspect(engine).get_indexes("users")}
    if "ix_users_google_sub" not in indexes:
        with engine.begin() as connection:
            connection.execute(
                text("CREATE UNIQUE INDEX ix_users_google_sub ON users (google_sub)")
            )
        print("Indeks unik ix_users_google_sub dibuat.")
    else:
        print("Indeks unik ix_users_google_sub sudah ada.")


if __name__ == "__main__":
    main()
