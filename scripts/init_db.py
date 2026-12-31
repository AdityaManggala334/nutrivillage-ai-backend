"""Inisialisasi database NutriVillage AI.

Jalankan dari folder `backend/`:

    python scripts/init_db.py

Skrip akan:
1. Membuat database `nutri_village_ai` (utf8mb4) bila belum ada.
2. Membuat seluruh tabel (SQLAlchemy `create_all`).
3. Menyisipkan data acuan (wilayah, bobot SAW), kebijakan anggaran kosong,
   dan akun admin awal dari env `BOOTSTRAP_ADMIN_*` bila diisi — idempoten.
"""

from __future__ import annotations

import os
import sys

# Pastikan paket `app` dapat diimpor saat skrip dijalankan langsung.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymysql  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.seed_reference import seed_reference  # noqa: E402
from app.db.session import Base, SessionLocal, build_connect_args, engine  # noqa: E402
from app.models.budget_policy import BudgetPolicy  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402


def create_database_if_missing() -> None:
    if settings.skip_create_database:
        print("[db] SKIP_CREATE_DATABASE aktif — database dikelola provider.")
        return
    url = make_url(settings.database_url)
    connection = pymysql.connect(
        host=url.host or "127.0.0.1",
        port=url.port or 3306,
        user=url.username or "root",
        password=url.password or "",
        charset="utf8mb4",
        autocommit=True,
        **build_connect_args(),
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{url.database}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        connection.close()
    print(f"[db] database siap: {url.database}")


def _ensure_user(
    db,
    *,
    email: str,
    name: str,
    password: str,
    role: UserRole,
) -> None:
    existing = db.query(User).filter(User.email == email).one_or_none()
    if existing is not None:
        print(f"[seed] dilewati (sudah ada): {email}")
        return
    user = User(
        name=name,
        email=email,
        password_hash=hash_password(password),
        role=role,
    )
    db.add(user)
    db.commit()
    print(f"[seed] dibuat: {email} ({role.value})")


def seed_bootstrap_admin() -> None:
    """Akun admin awal dari env (produksi), dibuat hanya bila belum ada."""
    email = settings.bootstrap_admin_email.strip()
    password = settings.bootstrap_admin_password.strip()
    if not email or not password:
        return
    db = SessionLocal()
    try:
        _ensure_user(
            db,
            email=email,
            name=settings.bootstrap_admin_name.strip() or "Administrator",
            password=password,
            role=UserRole.ADMIN,
        )
    finally:
        db.close()


def seed_budget_policies() -> None:
    """Kebijakan anggaran awal — sengaja KOSONG dan belum diverifikasi.

    Aplikasi tidak mengarang angka anggaran. Admin mengisi nilainya setelah
    diverifikasi dengan ketentuan resmi yang berlaku.
    """
    db = SessionLocal()
    try:
        policies = [
            ("global", "Batas anggaran bahan pangan (default)"),
            ("level:sd_1_3", "SD kelas 1-3"),
            ("level:sd_4_6", "SD kelas 4-6"),
            ("level:smp", "SMP"),
            ("level:sma", "SMA"),
        ]
        for scope, label in policies:
            existing = (
                db.query(BudgetPolicy)
                .filter(BudgetPolicy.scope == scope)
                .one_or_none()
            )
            if existing is not None:
                continue
            db.add(
                BudgetPolicy(
                    scope=scope,
                    label=label,
                    amount_per_portion=None,
                    source=None,
                    verified=False,
                )
            )
        db.commit()
        print("[seed] kebijakan anggaran siap (status: belum dikonfigurasi)")
    finally:
        db.close()


def ensure_schema() -> None:
    """Migrasi non-destruktif untuk kolom yang ditambahkan setelah rilis awal."""
    statements = [
        "ALTER TABLE users ADD COLUMN is_active TINYINT NOT NULL DEFAULT 1",
        # Sesi dapat dicabut (T-02): token tanpa klaim tver dihitung sebagai 0,
        # sehingga pengguna lama tidak keluar mendadak setelah migrasi.
        "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0",
        # Halaman Profil: nomor HP kontak + sakelar notifikasi (FR-21).
        "ALTER TABLE users ADD COLUMN phone VARCHAR(30) NULL",
        "ALTER TABLE profiles ADD COLUMN notifications_enabled TINYINT NOT NULL DEFAULT 1",
        # v2.2 — data gizi & slot MBG yang dibaca mesin rekomendasi.
        "ALTER TABLE ingredients ADD COLUMN mbg_slot ENUM('pokok','hewani','nabati','sayur','buah','susu') NULL",
        "ALTER TABLE ingredients ADD COLUMN allergens JSON NULL",
        "ALTER TABLE nutrition_facts ADD COLUMN bdd_percent NUMERIC(5,1) NOT NULL DEFAULT 100",
        "ALTER TABLE nutrition_facts ADD COLUMN calcium_mg NUMERIC(8,1) NOT NULL DEFAULT 0",
        "ALTER TABLE nutrition_facts ADD COLUMN iron_mg NUMERIC(6,1) NOT NULL DEFAULT 0",
        "ALTER TABLE nutrition_facts ADD COLUMN vitamin_a_mcg NUMERIC(8,1) NOT NULL DEFAULT 0",
        "ALTER TABLE nutrition_facts ADD COLUMN vitamin_c_mg NUMERIC(6,1) NOT NULL DEFAULT 0",
        "ALTER TABLE nutrition_facts ADD COLUMN sugar_g NUMERIC(6,1) NOT NULL DEFAULT 0",
        "ALTER TABLE nutrition_facts ADD COLUMN sodium_mg NUMERIC(8,1) NOT NULL DEFAULT 0",
        "ALTER TABLE nutrition_facts ADD COLUMN details JSON NULL",
        "ALTER TABLE recipes ADD COLUMN meal_kind VARCHAR(12) NOT NULL DEFAULT 'komponen'",
        "ALTER TABLE recipes ADD COLUMN image_file_id VARCHAR(120) NULL",
        "ALTER TABLE family_members ADD COLUMN height_cm NUMERIC(5,1) NULL",
        "ALTER TABLE profiles ADD COLUMN meals_per_day INTEGER NOT NULL DEFAULT 3",
        "ALTER TABLE profiles ADD COLUMN include_susu TINYINT NOT NULL DEFAULT 1",
        # Peran Petugas Lapangan + asal harga "lapangan" + pencatat harga.
        # ENUM harus dilebarkan lebih dulu; kode yang menulis nilai baru tidak
        # boleh jalan sebelum pernyataan ini diterapkan (lihat DEPLOY.md).
        "ALTER TABLE users MODIFY role ENUM('user','petugas_sppg','petugas_lapangan','admin','guest') NOT NULL",
        "ALTER TABLE prices MODIFY source_type ENUM('scraper','manual','lapangan') NOT NULL",
        "ALTER TABLE price_history MODIFY source_type ENUM('scraper','manual','lapangan') NOT NULL",
        "ALTER TABLE prices ADD COLUMN created_by INTEGER NULL",
        # FR-05 revisi: meal planner menjadi 5 waktu makan penuh.
        "ALTER TABLE meal_plans MODIFY meal_type ENUM('sarapan','selingan-pagi','makan-siang','selingan-sore','makan-malam') NOT NULL",
        # Paket MBG SPPG: satu baris = satu komponen paket (pokok/hewani/nabati/
        # sayur/buah/susu) untuk satu hari pada satu kelompok penerima. Baris
        # keluarga membiarkan ketiga kolom NULL, jadi tidak ada data lama yang
        # perlu diisi ulang.
        "ALTER TABLE meal_plans ADD COLUMN school_id INTEGER NULL",
        "ALTER TABLE meal_plans ADD COLUMN beneficiary_group_id INTEGER NULL",
        "ALTER TABLE meal_plans ADD COLUMN mbg_slot ENUM('pokok','hewani','nabati','sayur','buah','susu') NULL",
        "ALTER TABLE meal_plans ADD INDEX ix_meal_plans_school_id (school_id)",
        "ALTER TABLE meal_plans ADD INDEX ix_meal_plans_beneficiary_group_id (beneficiary_group_id)",
        # B8: gerbang publikasi artikel. Semua artikel lama dianggap sudah
        # dipublikasikan supaya tidak hilang dari halaman publik.
        "ALTER TABLE articles ADD COLUMN status VARCHAR(12) NOT NULL DEFAULT 'published'",
        # Surat tugas SPPG (ImageKit). Tanpa kolom ini, login gagal 500 karena
        # UserOut selalu memuat relasi sppg_officer.
        "ALTER TABLE sppg_officers ADD COLUMN assignment_letter_file_id VARCHAR(255) NULL",
        "ALTER TABLE sppg_officers ADD COLUMN assignment_letter_path VARCHAR(500) NULL",
        "ALTER TABLE sppg_officers ADD COLUMN assignment_letter_name VARCHAR(255) NULL",
        "ALTER TABLE sppg_officers ADD COLUMN assignment_letter_uploaded_at DATETIME NULL",
        # Sekolah yang tetap masuk pada hari Sabtu (default: libur).
        "ALTER TABLE schools ADD COLUMN include_saturday TINYINT NOT NULL DEFAULT 0",
        # Login Google OAuth (klaim `sub` akun Google).
        "ALTER TABLE users ADD COLUMN google_sub VARCHAR(255) NULL",
        "CREATE UNIQUE INDEX ix_users_google_sub ON users (google_sub)",
    ]
    with engine.connect() as conn:
        for statement in statements:
            try:
                conn.execute(text(statement))
                conn.commit()
                print(f"[db] migrasi diterapkan: {statement.split('ADD COLUMN ')[-1]}")
            except Exception as exc:  # noqa: BLE001
                message = str(exc).lower()
                if (
                    "1060" in message
                    or "duplicate column" in message
                    or "duplicate key name" in message
                    or "1061" in message
                    or "already exists" in message
                ):
                    continue
                raise
    print("[db] skema terbaru terverifikasi (termasuk kolom gizi & slot MBG v2.2)")


def main() -> None:
    settings.validate_production()
    create_database_if_missing()
    Base.metadata.create_all(bind=engine)
    print("[db] tabel users, sppg_officers, schools, dsb. siap")
    ensure_schema()
    seed_bootstrap_admin()
    seed_budget_policies()

    # Data acuan (wilayah + bobot SAW) selalu disiapkan karena tidak punya
    # form admin.
    catalog_db = SessionLocal()
    try:
        seed_reference(catalog_db)
    finally:
        catalog_db.close()

    if settings.reset_data:
        print(
            "\n"
            "============================================================\n"
            "[reset] RESET_DATA aktif — SELURUH DATA DIHAPUS.\n"
            "Segera kembalikan env RESET_DATA=0 di Render!\n"
            "============================================================"
        )
        import app.models  # noqa: F401  # daftarkan seluruh tabel ke metadata

        from app.db.reset import reset_data, table_names_to_clear

        tables = table_names_to_clear(t.name for t in Base.metadata.sorted_tables)
        reset_data(engine, list(reversed(tables)), assume_yes=True)

    print("[db] selesai.")


if __name__ == "__main__":
    main()
