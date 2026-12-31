# Backend NutriVillage AI (FastAPI + MySQL)

Backend untuk **FR-01 Autentikasi & Akses**. Fase ini mencakup registrasi,
login, logout, dan profil sesi untuk dua jenis pengguna baru:

- **Masyarakat umum** (`role = user`)
- **Petugas SPPG MBG** (`role = petugas_sppg`) — menyimpan NIP, unit SPPG,
  wilayah, dan jabatan (opsional)

## Teknologi

| Komponen | Keterangan |
| --- | --- |
| Framework | FastAPI + Uvicorn |
| ORM | SQLAlchemy 2.0 |
| Database | MySQL 8 / MariaDB 10.4 (XAMPP) — database `nutri_village_ai` |
| Autentikasi | JWT (HS256, PyJWT) + bcrypt (password hash) |
| Validasi | Pydantic v2 |

## Menjalankan

```bash
# 0) Nyalakan MySQL 8 (+ Adminer) lewat Docker
#    (alternatif: pakai MySQL/MariaDB lokal dengan kredensial yang sama)
docker compose up -d
docker compose logs -f mysql   # tunggu "ready for connections"

# 1) Siapkan virtualenv & dependensi
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2) Buat database + tabel + data acuan
python scripts/init_db.py

# 3) Jalankan server
uvicorn app.main:app --reload --port 8000
```

> Jalankan uvicorn dari root repo ini karena `.env` dibaca relatif ke CWD.
> `docker-compose.yml` menyediakan MySQL 8 di `127.0.0.1:3306`
> (user `root`, tanpa password, database `nutri_village_ai`) dan Adminer di
> <http://localhost:8080>.

Dokumentasi interaktif: <http://127.0.0.1:8000/docs>

### Akun awal

Tidak ada akun demo yang di-seed. Pengguna mendaftar lewat halaman registrasi /
`POST /api/v1/auth/register`. Admin awal dapat dibuat lewat env
`BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`, dan `BOOTSTRAP_ADMIN_NAME`
saat `scripts/init_db.py` dijalankan.

## Endpoint

| Method | Endpoint | Keterangan |
| --- | --- | --- |
| POST | `/api/v1/auth/register` | Registrasi masyarakat / petugas SPPG |
| POST | `/api/v1/auth/login` | Login, mengembalikan JWT |
| POST | `/api/v1/auth/logout` | Logout (stateless, hapus cookie di klien) |
| GET | `/api/v1/auth/me` | Profil sesi (butuh `Authorization: Bearer <token>`) |
| GET | `/api/v1/users/count` | Jumlah pengguna (khusus admin) |
| GET | `/health` | Health check |

### Contoh registrasi petugas SPPG

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Siti Petugas",
    "email": "siti.sppg@example.com",
    "password": "sppgpass123",
    "confirm_password": "sppgpass123",
    "role": "petugas_sppg",
    "nip": "199203152019032007",
    "sppg_unit": "SPPG Dolopo",
    "region": "Kec. Dolopo, Kab. Madiun",
    "position": "Ahli Gizi"
  }'
```

## Konfigurasi

Salin `.env.example` menjadi `.env`. Variabel penting:

- `DATABASE_URL` — default `mysql+pymysql://root:@127.0.0.1:3306/nutri_village_ai?charset=utf8mb4`
- `JWT_SECRET` — **harus sama** dengan `JWT_SECRET` di frontend
  (folder `web-next/`, file `.env.local` pada repo `nutrivillage-ai-frontend`)
  agar frontend dapat memverifikasi token.

## Integrasi Frontend

Route Handler Next.js (`src/app/api/auth/*`) berperan sebagai **proxy** ke
backend ini melalui `src/server/backend-api.ts`. Cookie `nutrivillage_session`
(JWT) dan `nutrivillage_role` tetap dipakai middleware untuk proteksi rute.

## Skema basis data

Seluruh PDM SKPL V4 Final (Tabel 6.3–6.24) + tabel ekstensi aplikasi web kini
sudah ada (**30 tabel**), dibuat otomatis oleh `scripts/init_db.py`
(SQLAlchemy `create_all`). DDL dokumentasi: `db/schema.sql`
(dihasilkan `scripts/export_schema.py`).

Data acuan wajib (wilayah dan bobot SAW) di-seed oleh
`app/db/seed_reference.py` lewat `scripts/init_db.py`. Data katalog/resep/bahan
diisi dari dataset final melalui script import di `scripts/` (tidak ada seed
katalog mock di repository).

### Data operasional

Langkah memasak (177 resep) dan survei harga warung yang sudah disetujui
(104 baris) ada di `data/operasional/` — lihat `data/operasional/README.md`.
Setelah katalog dan admin siap:

```bash
python scripts/import_recipe_steps.py \
  --csv data/operasional/langkah_memasak.csv --apply

python scripts/import_warung_prices.py \
  --csv data/operasional/harga_warung_approved.csv --approved --apply
```

Contoh tabel: `profiles`, `family_members`, `regions`, `ingredients`,
`nutrition_facts`, `prices`, `price_verifications`, `price_history`,
`recipes`, `recipe_ingredients`, `seasonal_availability`, `local_availability`,
`recommendations`, `recommendation_items`, `shopping_lists`,
`shopping_list_items`, `scraper_runs`, `llm_explanations`, `system_config`,
`favorites`, `meal_plans`, `articles`, `notifications`, `food_safety_info`.

## Fase berikutnya

- Endpoint API per FR (FR-02 s.d. FR-10) untuk mengelola/membaca tabel di atas.
- Integrasi frontend ke API.
- Mesin rekomendasi SAW (Python) dengan bobot dari `system_config`.
