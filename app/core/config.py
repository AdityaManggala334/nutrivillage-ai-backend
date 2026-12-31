"""Konfigurasi backend (environment + default pengembangan)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "nutrivillage-dev-secret-change-me"
_MIN_JWT_SECRET_LEN = 32
_MIN_JWT_UNIQUE_CHARS = 12
_JWT_PLACEHOLDER_MARKERS = (
    "change-me",
    "changeme",
    "example",
    "placeholder",
    "your-",
    "ganti",
)


def jwt_secret_problem(raw: str | None) -> str | None:
    """Alasan JWT_SECRET tidak aman untuk production, tanpa mengembalikan nilainya."""
    value = (raw or "").strip()
    if not value:
        return "kosong"
    if value == DEV_JWT_SECRET:
        return "masih memakai default development"
    low = value.lower()
    if any(marker in low for marker in _JWT_PLACEHOLDER_MARKERS):
        return "terdeteksi placeholder"
    if len(value) < _MIN_JWT_SECRET_LEN:
        return f"minimal {_MIN_JWT_SECRET_LEN} karakter"
    if len(set(value)) < _MIN_JWT_UNIQUE_CHARS:
        return "variasi karakter terlalu rendah"
    classes = sum(
        (
            any(c.islower() for c in value),
            any(c.isupper() for c in value),
            any(c.isdigit() for c in value),
            any(not c.isalnum() for c in value),
        )
    )
    if classes < 2:
        return "minimal dua jenis karakter"
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "NutriVillage AI API"
    api_prefix: str = "/api/v1"

    # MySQL/MariaDB XAMPP: root tanpa password, database nutri_village_ai.
    database_url: str = (
        "mysql+pymysql://root:@127.0.0.1:3306/nutri_village_ai?charset=utf8mb4"
    )

    # HARUS sama dengan JWT_SECRET pada frontend Next.js (web-next/.env.local)
    # agar token yang ditandatangani backend bisa diverifikasi middleware/Route Handler.
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 8

    # Sesi jangka panjang untuk aplikasi mobile; dirotasi tiap kali dipakai.
    refresh_token_expire_days: int = 30

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- Lingkungan & produksi ---------------------------------------------
    # "development" (default) atau "production".
    environment: str = "development"

    # True hanya bila backend benar-benar di belakang proxy yang menyetel
    # X-Forwarded-For (Render/nginx). Default False: IP diambil dari koneksi
    # TCP supaya header palsu tidak bisa melewati pembatas laju.
    trust_proxy: bool = False

    # TLS database (mis. TiDB Cloud). Isi DATABASE_SSL_CA dengan ISI file CA
    # (PEM) atau path ke file .pem. Kosongkan untuk MySQL lokal.
    database_ssl_ca: str = ""
    # False = enkripsi tanpa verifikasi sertifikat (kurang aman, untuk uji saja).
    database_ssl_verify: bool = True

    # Di DB terkelola (TiDB/Aiven) database sudah dibuat provider -> lewati
    # `CREATE DATABASE`. Set "1"/"true" di produksi.
    skip_create_database: bool = False

    # SAKLAR BERBAHAYA: mengosongkan seluruh data aplikasi saat startup
    # (kecuali akun admin, system_config, regions, budget_policies).
    # Selalu kembalikan ke False setelah dipakai — lihat DEPLOY.md.
    reset_data: bool = False

    # Akun admin awal (dipakai saat produksi). Dibuat hanya jika belum ada.
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_name: str = "Administrator"

    # --- Google OAuth (login dengan Google) --------------------------------
    # Kosong = login Google nonaktif (endpoint /auth/google membalas 503).
    # Isi dari Google Cloud Console > Credentials (OAuth 2.0 Client Web).
    google_client_id: str = ""
    google_client_secret: str = ""

    # --- Integrasi LLM (penjelasan menu) -----------------------------------
    # Endpoint OpenAI-compatible. Kosong = fitur nonaktif (endpoint memakai
    # teks fallback sehingga aplikasi tetap berjalan).
    #   Ollama (Docker)        : http://ollama:11434/v1
    #   Ollama (host)          : http://host.docker.internal:11434/v1
    #   Grok / xAI             : https://api.x.ai/v1
    #   Gemini (OpenAI-compat) : https://generativelanguage.googleapis.com/v1beta/openai
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "llama3.2:1b"
    llm_timeout_seconds: float = 180.0
    # True = POST /ai/explain wajib login. Default aktif agar endpoint tidak
    # bisa dipakai gratis oleh pihak luar saat API cloud berbayar tersambung.
    llm_require_auth: bool = True

    # --- ImageKit (surat tugas SPPG) ----------------------------------------
    # Kosong = unggah surat tugas nonaktif (endpoint membalas 503). File
    # disimpan privat; akses admin memakai signed URL berumur 1 jam.
    imagekit_private_key: str = ""
    imagekit_public_key: str = ""
    imagekit_url_endpoint: str = ""
    imagekit_sppg_folder: str = "/sppg-documents"

    # --- Scraper harga SISKAPERBAPO Jatim -----------------------------------
    # Jadwal harian (jam WIB) dapat diubah lewat environment tanpa mengubah kode.
    scraper_enabled: bool = True
    scraper_schedule_time: str = "13:00"
    scraper_timezone: str = "Asia/Jakarta"
    scraper_max_retries: int = 3
    scraper_retry_delay_seconds: float = 2.0
    scraper_timeout_seconds: float = 30.0

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def validate_production(self) -> None:
        """Gagal cepat bila konfigurasi produksi belum aman."""
        if not self.is_production:
            return
        problems: list[str] = []
        masalah_jwt = jwt_secret_problem(self.jwt_secret)
        if masalah_jwt:
            problems.append(
                f"JWT_SECRET tidak aman untuk production ({masalah_jwt}). "
                "Gunakan secret acak yang kuat dan sama dengan frontend."
            )
        if "root:@127.0.0.1" in self.database_url or "@localhost" in self.database_url:
            problems.append(
                "DATABASE_URL masih menunjuk ke MySQL lokal. Gunakan URL database produksi."
            )
        if not self.database_ssl_ca and self.database_url.startswith("mysql+"):
            problems.append(
                "DATABASE_SSL_CA belum diisi (TiDB/DB terkelola biasanya wajib TLS)."
            )
        if any("localhost" in o or "127.0.0.1" in o for o in self.cors_origin_list):
            problems.append(
                "CORS_ORIGINS masih berisi localhost. Isi domain frontend produksi."
            )
        if problems:
            raise RuntimeError(
                "Konfigurasi produksi belum aman:\n - " + "\n - ".join(problems)
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
