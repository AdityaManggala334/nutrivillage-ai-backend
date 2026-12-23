"""Enum domain bersama.

Nilai enum **disesuaikan dengan istilah yang dipakai aplikasi web**
(mis. `activity_level` = rendah/sedang/tinggi), bukan label mentah SKPL,
supaya tidak perlu lapisan penerjemahan di frontend.

Pemetaan ke SKPL V4 (untuk dokumentasi):
- activity_level: rendah=low, sedang=medium, tinggi=high
- meal_type: sarapan, makan-siang, makan-malam (SKPL: makan_siang)
- users.role: user/petugas_sppg/admin/guest (SKPL: user/admin; diperluas)
"""

from __future__ import annotations

from enum import Enum

from sqlalchemy import Enum as SAEnum


def enum_column(enum_cls: type[Enum], name: str) -> SAEnum:
    """Kolom ENUM yang menyimpan *value* anggota (bukan nama)."""
    return SAEnum(
        enum_cls,
        name=name,
        values_callable=lambda cls: [member.value for member in cls],
    )


class IngredientCategory(str, Enum):
    POKOK = "Pokok"
    PROTEIN = "Protein"
    SAYUR = "Sayur"
    BUAH = "Buah"
    BUMBU = "Bumbu"
    SUSU = "Susu"
    LAINNYA = "Lainnya"


class RecipeCategory(str, Enum):
    MAKANAN_UTAMA = "Makanan Utama"
    SAYUR = "Sayur"
    LAUK = "Lauk"
    BERKUAH = "Berkuah"
    CAMILAN = "Camilan"
    MINUMAN = "Minuman"


class ActivityLevel(str, Enum):
    RENDAH = "rendah"
    SEDANG = "sedang"
    TINGGI = "tinggi"


class Gender(str, Enum):
    LAKI_LAKI = "laki-laki"
    PEREMPUAN = "perempuan"


class AgeGroup(str, Enum):
    BALITA = "balita"
    ANAK = "anak"
    DEWASA = "dewasa"
    LANSIA = "lansia"


class PriceStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class PriceSourceType(str, Enum):
    SCRAPER = "scraper"
    MANUAL = "manual"
    LAPANGAN = "lapangan"


class VerificationStatus(str, Enum):
    """Status verifikasi/kualitas data harga (5B.3.23)."""

    UNVERIFIED = "UNVERIFIED"
    REVIEWED = "REVIEWED"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class MarketMenuCategory(str, Enum):
    """Sembilan kategori menu siap santap (tetap, tidak diperluas)."""

    MAKANAN_LENGKAP = "MAKANAN_LENGKAP"
    MAKANAN_POKOK = "MAKANAN_POKOK"
    LAUK_HEWANI = "LAUK_HEWANI"
    LAUK_NABATI = "LAUK_NABATI"
    SAYURAN = "SAYURAN"
    BUAH = "BUAH"
    MAKANAN_RINGAN = "MAKANAN_RINGAN"
    MINUMAN = "MINUMAN"
    OTHER = "OTHER"


class PriceVerificationStatus(str, Enum):
    APPROVED = "approved"
    REJECTED = "rejected"


class SeasonalStatus(str, Enum):
    IN_SEASON = "in_season"
    SHOULDER = "shoulder"
    OFF_SEASON = "off_season"
    UNKNOWN = "unknown"


class LocalLevel(str, Enum):
    ABUNDANT = "abundant"
    AVAILABLE = "available"
    LIMITED = "limited"
    NOT_AVAILABLE = "not_available"
    UNKNOWN = "unknown"


class MbgSlot(str, Enum):
    """Slot komponen paket MBG (BGN): satu bahan mengisi tepat satu slot."""

    POKOK = "pokok"
    HEWANI = "hewani"
    NABATI = "nabati"
    SAYUR = "sayur"
    BUAH = "buah"
    SUSU = "susu"


class MealType(str, Enum):
    """Slot jadwal Meal Planner. FR-05 revisi: 5 waktu makan penuh.

    ENUM MySQL harus dilebarkan sebelum kode yang menulis nilai baru
    di-deploy (lihat DEPLOY.md bagian 5a).
    """

    SARAPAN = "sarapan"
    SELINGAN_PAGI = "selingan-pagi"
    MAKAN_SIANG = "makan-siang"
    SELINGAN_SORE = "selingan-sore"
    MAKAN_MALAM = "makan-malam"


class DayOfWeek(str, Enum):
    SENIN = "senin"
    SELASA = "selasa"
    RABU = "rabu"
    KAMIS = "kamis"
    JUMAT = "jumat"
    SABTU = "sabtu"
    MINGGU = "minggu"


class ScraperStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


class FoodSafetyVerification(str, Enum):
    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"


class NotificationKind(str, Enum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"


class ArticleCategory(str, Enum):
    GIZI_DASAR = "Gizi Dasar"
    PANGAN_LOKAL = "Pangan Lokal"
    TIPS_HEMAT = "Tips Hemat"
    KESEHATAN = "Kesehatan"


class HistoryKind(str, Enum):
    RECOMMENDATION = "recommendation"
    MEAL_PLAN = "meal-plan"


# ---------------------------------------------------------------------------
# Kosakata Dataset V2. Disimpan sebagai kolom String (bukan ENUM database) agar
# ALTER TABLE pada database yang sudah berjalan tetap ringan dan aman. Nilai
# yang sah divalidasi di lapisan impor, bukan ditebak di sini.
#
# DataStatus adalah satu-satunya kosakata kualitas data. Status ini terpisah
# dari IdentityStatus, PriceStatus, PriceVerificationStatus, StatusDataNutrisi,
# IngredientCondition, LocalLevel, dan SeasonalStatus.
# ---------------------------------------------------------------------------
class DataStatus(str, Enum):
    """Status kualitas data kanonik.

    - verified: didukung sumber yang dapat ditelusuri dan sudah diverifikasi.
    - reviewed: ditinjau manusia/ahli, belum tentu sumber primer.
    - estimated: estimasi dengan metode terdokumentasi.
    - unverified: nilai tersedia tetapi belum diverifikasi.
    - unknown: nilai atau status belum diketahui.
    - not_available: nilai dinyatakan tidak tersedia dalam ruang lingkup.

    ``data_status`` tingkat record bukan status otomatis setiap nilai, dan
    ``not_applicable`` bukan status kualitas kanonik.
    """

    VERIFIED = "verified"
    REVIEWED = "reviewed"
    ESTIMATED = "estimated"
    UNVERIFIED = "unverified"
    UNKNOWN = "unknown"
    NOT_AVAILABLE = "not_available"


class PriceBasis(str, Enum):
    """Basis berat yang diukur ketika harga dicatat.

    ``gross``      = harga bahan utuh; kebutuhan beli = bersih / BDD.
    ``net_edible`` = harga bahan siap pakai; BDD tidak boleh diterapkan lagi.
    ``processed``  = harga produk olahan/kemasan.
    """

    GROSS = "gross"
    NET_EDIBLE = "net_edible"
    PROCESSED = "processed"


class IngredientCondition(str, Enum):
    SEGAR = "segar"
    MENTAH = "mentah"
    KERING_MENTAH = "kering_mentah"
    KERING = "kering"
    MATANG = "matang"
    OLAHAN = "olahan"
    BELUM_DIKETAHUI = "belum_diketahui"


class IdentityStatus(str, Enum):
    JELAS = "jelas"
    AMBIGU = "ambigu"
    BELUM_DIKETAHUI = "belum_diketahui"


class AllergenStatus(str, Enum):
    """Status satu baris alergen. ``BELUM_DIKETAHUI`` bukan berarti bebas."""

    KANDIDAT = "kandidat"
    BELUM_DIKETAHUI = "belum_diketahui"
    TERVERIFIKASI = "terverifikasi"
