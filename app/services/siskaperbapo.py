"""Scraper harga pangan SISKAPERBAPO Jawa Timur + penjadwal harian.

Sumber: https://siskaperbapo.jatimprov.go.id/harga/tabel.nodesign
Endpoint menerima POST form `tanggal` (YYYY-MM-DD), `kabkota`, dan `pasar`.
Respons berupa potongan tabel HTML; kolom harga yang dipakai adalah
"HARGA SEKARANG" (harga kosong/0 dilewati).
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta
from decimal import Decimal, InvalidOperation
from app.services.price_normalization import normalize_ingredient_price
from html.parser import HTMLParser
from html import unescape
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.catalog import Ingredient
from app.models.enums import PriceStatus, ScraperStatus
from app.models.price import ScrapedPrice, ScraperRun

logger = logging.getLogger(__name__)

SISKAPERBAPO_BASE_URL = "https://siskaperbapo.jatimprov.go.id"
SISKAPERBAPO_ENDPOINT = f"{SISKAPERBAPO_BASE_URL}/harga/tabel.nodesign"
SOURCE_NAME = "SISKAPERBAPO Jatim"
SOURCE_URL = f"{SISKAPERBAPO_BASE_URL}/harga/tabel"

# kode wilayah di endpoint -> nama wilayah yang disimpan/ditampilkan
WILAYAH: tuple[tuple[str, str], ...] = (
    ("madiunkab", "Kabupaten Madiun"),
    ("madiunkota", "Kota Madiun"),
)
KODE_WILAYAH: dict[str, str] = {nama: kode for kode, nama in WILAYAH}

# Saran pemetaan komoditas SISKAPERBAPO -> kode bahan aktif (BPxxxx), diambil
# dari audit pemetaan harga 5B.3.6 (hanya yang berstatus dipakai). Saran ini
# tetap harus disetujui admin sebelum masuk ke `prices`/mesin rekomendasi.
KOMODITAS_KE_KODE_BAHAN: dict[str, str] = {
    "Beras Medium": "BP0001",
    "Terigu Protein Sedang (Kemasan)": "BP0005",
    "Telur Ayam Ras": "BP0008",
    "Daging Ayam Ras": "BP0009",
    "Daging Sapi Paha Belakang": "BP0010",
    "Kacang Tanah": "BP0013",
    "KOL/KUBIS": "BP0018",
    "Tomat Merah": "BP0019",
    "Cabe Merah Besar": "BP0020",
    "Cabe Rawit Merah": "BP0021",
    "Bawang Merah": "BP0022",
    "Bawang Putih Sinco/Honan": "BP0023",
    "Minyak Goreng Curah": "BP0033",
    "BUNCIS": "BP0036",
    "KENTANG": "BP0041",
    "WORTEL": "BP0049",
    "Garam Beryodium Halus": "BP0056",
    "Gula Kristal Putih": "BP0057",
    "Susu Bubuk Merk Bendera (Instant)": "BP0072",
    "Susu Bubuk Merk Indomilk (Instant)": "BP0072",
}


def kode_wilayah(nama: str) -> str:
    return KODE_WILAYAH.get(nama, "")

_SCRAPE_LOCK = threading.Lock()


class ScrapeBusyError(RuntimeError):
    """Scraping lain masih berjalan; permintaan baru ditolak agar tidak tumpang tindih."""


@dataclass(frozen=True)
class ParsedPrice:
    komoditas: str
    satuan: str
    harga: Decimal


@dataclass
class ScrapeOutcome:
    run_id: int
    status: ScraperStatus
    tanggal: date
    items_count: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    per_region: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None


def now_wib() -> datetime:
    """Waktu WIB tanpa tzinfo (kolom DateTime proyek menyimpan naive)."""
    return datetime.now(ZoneInfo("Asia/Jakarta")).replace(tzinfo=None)


class _HargaTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        tag = tag.lower()
        if tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "td" and self._row is not None and self._cell is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            self._row.append(text)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _parse_harga(raw: str) -> Decimal | None:
    text = raw.strip().replace("Rp", "").replace(" ", "")
    if not text or text in {"-", "–", "—"}:
        return None
    text = re.sub(r"[^0-9.,]", "", text)
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(".", "")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_harga_html(html: str) -> list[ParsedPrice]:
    """Ambil semua baris komoditas dengan HARGA SEKARANG > 0 dari HTML tabel."""
    parser = _HargaTableParser()
    parser.feed(html)
    parser.close()

    items: list[ParsedPrice] = []
    seen: set[tuple[str, str]] = set()
    kategori = ""
    for cells in parser.rows:
        if len(cells) < 7:
            continue
        _, nama_raw, satuan_raw, _, sekarang_raw, *_ = cells[:7]
        nama = nama_raw.strip()
        if not nama:
            continue
        if not nama.startswith("-"):
            # Baris judul kategori/subkategori (satuan & harga kosong/0).
            if not satuan_raw.strip():
                kategori = nama
            continue

        komoditas = nama.lstrip("-").strip()
        if not komoditas:
            continue
        # "Bata" dan "Halus" di bawah kategori GARAM BERYODIUM terlalu umum
        # bila disimpan apa adanya.
        if komoditas in {"Bata", "Halus"} and kategori:
            komoditas = f"{kategori.title()} {komoditas}"

        satuan = satuan_raw.strip() or "-"
        harga = _parse_harga(sekarang_raw)
        if harga is None or harga <= 0:
            continue
        key = (komoditas, satuan)
        if key in seen:
            continue
        seen.add(key)
        items.append(ParsedPrice(komoditas=komoditas, satuan=satuan, harga=harga))
    return items


_CSRF_INPUT_RE = re.compile(
    r"<input\b[^>]*name=[\"']csrf_token[\"'][^>]*>", re.IGNORECASE
)
_INPUT_VALUE_RE = re.compile(r"value=[\"']([^\"']+)[\"']", re.IGNORECASE)


def _extract_csrf_token(html: str) -> str | None:
    """Ambil token CSRF dari form halaman; situs memakai sesi + token ini."""
    match = _CSRF_INPUT_RE.search(html or "")
    if not match:
        return None
    value = _INPUT_VALUE_RE.search(match.group(0))
    return unescape(value.group(1)) if value else None


def _decode(resp) -> str:
    charset = resp.headers.get_content_charset() or "utf-8"
    return resp.read().decode(charset, errors="replace")


def fetch_region_html(tanggal: date, kode: str, timeout: float | None = None) -> str:
    """Ambil tabel harga lewat sesi wajar: GET halaman (cookie+CSRF) lalu POST form.

    Situs SISKAPERBAPO memerlukan cookie sesi dan token CSRF dari halaman
    `/harga/tabel`; POST tanpa keduanya dibalas 403. Tidak ada upaya melewati
    autentikasi/kontrol akses — hanya mengikuti mekanisme form yang disediakan.
    """
    batas = timeout or settings.scraper_timeout_seconds
    page_url = f"{SOURCE_URL}?{urlencode({'kabkota': kode, 'tanggal': tanggal.isoformat()})}"
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    headers_get = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": SOURCE_URL,
        "User-Agent": "NutriVillageAI/1.0 (scraper harga pangan; akses wajar)",
    }
    try:
        with opener.open(Request(page_url, method="GET", headers=headers_get), timeout=batas) as resp:
            page_html = _decode(resp)
    except HTTPError as exc:
        raise RuntimeError(
            f"SISKAPERBAPO menolak halaman tabel (HTTP {exc.code}); data tidak diambil."
        ) from exc
    token = _extract_csrf_token(page_html)
    if not token:
        raise RuntimeError(
            "Token CSRF SISKAPERBAPO tidak ditemukan pada halaman tabel; "
            "form tidak dapat dikirim dengan aman."
        )
    payload = urlencode(
        {
            "csrf_token": token,
            "tanggal": tanggal.isoformat(),
            "kabkota": kode,
            "pasar": "",
        }
    ).encode("utf-8")
    request = Request(
        SISKAPERBAPO_ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "text/html, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": page_url,
            "Origin": SISKAPERBAPO_BASE_URL,
            "User-Agent": "NutriVillageAI/1.0 (scraper harga pangan; akses wajar)",
        },
    )
    try:
        with opener.open(request, timeout=batas) as resp:
            return _decode(resp)
    except HTTPError as exc:
        raise RuntimeError(
            f"SISKAPERBAPO menolak permintaan tabel (HTTP {exc.code}); "
            "sesi/CSRF mungkin kedaluwarsa atau situs sedang membatasi akses."
        ) from exc


def _fetch_region_items(tanggal: date, kode: str) -> list[ParsedPrice]:
    html = fetch_region_html(tanggal, kode)
    items = parse_harga_html(html)
    if not items:
        raise ValueError("tidak ada baris harga > 0 pada respons")
    return items


def _fetch_with_retries(
    tanggal: date, kode: str, wilayah: str, *, max_retries: int, delay: float
) -> list[ParsedPrice]:
    last_error: Exception | None = None
    total_attempts = max_retries + 1
    for attempt in range(1, total_attempts + 1):
        try:
            return _fetch_region_items(tanggal, kode)
        except Exception as exc:  # noqa: BLE001 - semua kegagalan jaringan/parsing diulang
            last_error = exc
            logger.warning(
                "Scraping %s percobaan %s/%s gagal: %s",
                wilayah, attempt, total_attempts, exc,
            )
            if attempt < total_attempts and delay > 0:
                time.sleep(delay * attempt)
    raise RuntimeError(
        f"gagal setelah {total_attempts} percobaan ({max_retries} kali ulang): {last_error}"
    )


def saran_bahan(db: Session) -> dict[str, int]:
    """Peta komoditas -> ingredient_id aktif berdasarkan kode BP hasil audit."""
    kode_ke_id: dict[str, int] = {}
    rows = (
        db.query(Ingredient.id, Ingredient.code)
        .filter(Ingredient.code.in_(set(KOMODITAS_KE_KODE_BAHAN.values())))
        .all()
    )
    for ingredient_id, code in rows:
        if code:
            kode_ke_id[code] = ingredient_id
    return {
        komoditas: kode_ke_id[kode]
        for komoditas, kode in KOMODITAS_KE_KODE_BAHAN.items()
        if kode in kode_ke_id
    }


def _fill_scraped_metadata(
    row: ScrapedPrice, parsed: ParsedPrice, tanggal: date, wilayah: str
) -> None:
    norm = normalize_ingredient_price(parsed.harga, parsed.satuan)
    row.source_name = SOURCE_NAME
    row.source_type = "OFFICIAL_PORTAL_SCRAPER"
    row.source_date = tanggal
    if row.collected_at is None:
        row.collected_at = now_wib()
    row.original_price = norm["original_price"]
    row.original_unit = norm["original_unit"]
    row.normalized_price = norm["normalized_price"]
    row.normalized_unit = norm["normalized_unit"]
    row.normalization_note = norm["note"]
    row.location = wilayah
    row.expires_at = tanggal + timedelta(days=90)


def _scraped_verification_label(status_value) -> str:
    text = status_value.value if hasattr(status_value, "value") else str(status_value)
    return {"approved": "REVIEWED", "rejected": "REJECTED"}.get(text, "UNVERIFIED")


def _upsert_rows(
    db: Session,
    tanggal: date,
    wilayah: str,
    rows: list[ParsedPrice],
    saran: dict[str, int],
) -> tuple[int, int, int]:
    inserted = updated = unchanged = 0
    for row in rows:
        existing = (
            db.query(ScrapedPrice)
            .filter(
                ScrapedPrice.tanggal == tanggal,
                ScrapedPrice.wilayah == wilayah,
                ScrapedPrice.komoditas == row.komoditas,
                ScrapedPrice.satuan == row.satuan,
            )
            .one_or_none()
        )
        saran_id = saran.get(row.komoditas)
        if existing is None:
            obj = ScrapedPrice(
                tanggal=tanggal,
                wilayah=wilayah,
                komoditas=row.komoditas,
                satuan=row.satuan,
                harga=row.harga,
                source=SOURCE_NAME,
                source_url=SOURCE_URL,
                status=PriceStatus.PENDING,
                ingredient_id=saran_id,
                verification_status="UNVERIFIED",
            )
            _fill_scraped_metadata(obj, row, tanggal, wilayah)
            db.add(obj)
            inserted += 1
        elif Decimal(existing.harga) != row.harga:
            # Harga berubah: verifikasi lama tidak berlaku lagi.
            existing.harga = row.harga
            existing.status = PriceStatus.PENDING
            existing.verified_by = None
            existing.verified_at = None
            existing.verification_note = None
            existing.price_id = None
            existing.verification_status = "UNVERIFIED"
            _fill_scraped_metadata(existing, row, tanggal, wilayah)
            updated += 1
        else:
            if (
                existing.status == PriceStatus.PENDING
                and existing.ingredient_id is None
                and saran_id is not None
            ):
                existing.ingredient_id = saran_id
            if existing.normalized_unit is None and existing.normalized_price is None:
                _fill_scraped_metadata(existing, row, tanggal, wilayah)
            if existing.verification_status is None:
                existing.verification_status = _scraped_verification_label(
                    existing.status
                )
            unchanged += 1
    return inserted, updated, unchanged


def run_scrape(
    db: Session,
    *,
    tanggal: date | None = None,
    scheduled_at: datetime | None = None,
) -> ScrapeOutcome:
    """Scrape kedua wilayah, simpan tanpa duplikat, dan catat di scraper_runs.

    Setiap wilayah yang gagal dicoba ulang `SCRAPER_MAX_RETRIES` kali (jeda
    bertambah) sebelum kegagalannya dicatat.
    """
    if not _SCRAPE_LOCK.acquire(blocking=False):
        raise ScrapeBusyError("Scraper sedang berjalan. Coba lagi sebentar.")

    started = now_wib()
    tanggal = tanggal or started.date()
    run = ScraperRun(
        source=SOURCE_NAME,
        scheduled_at=scheduled_at,
        started_at=started,
        status=ScraperStatus.FAILED,
        items_count=0,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    outcome = ScrapeOutcome(
        run_id=run.id, status=ScraperStatus.FAILED, tanggal=tanggal, started_at=started
    )
    try:
        max_retries = max(0, int(settings.scraper_max_retries))
        delay = max(0.0, float(settings.scraper_retry_delay_seconds))
        saran_bahan_map = saran_bahan(db)
        for kode, wilayah in WILAYAH:
            outcome.per_region[wilayah] = 0
            try:
                rows = _fetch_with_retries(
                    tanggal, kode, wilayah, max_retries=max_retries, delay=delay
                )
                inserted, updated, unchanged = _upsert_rows(
                    db, tanggal, wilayah, rows, saran_bahan_map
                )
                db.commit()
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                message = f"{wilayah}: {exc}"
                outcome.errors.append(message)
                logger.error("Scraping %s gagal: %s", wilayah, exc)
                continue
            outcome.per_region[wilayah] = len(rows)
            outcome.items_count += len(rows)
            outcome.inserted += inserted
            outcome.updated += updated
            outcome.unchanged += unchanged

        if outcome.errors and outcome.items_count > 0:
            outcome.status = ScraperStatus.PARTIAL
        elif outcome.errors or outcome.items_count == 0:
            outcome.status = ScraperStatus.FAILED
            if outcome.items_count == 0 and not outcome.errors:
                outcome.errors.append("Tidak ada data harga yang bisa disimpan.")
        else:
            outcome.status = ScraperStatus.SUCCESS

        outcome.finished_at = now_wib()
        run.status = outcome.status
        run.items_count = outcome.items_count
        run.finished_at = outcome.finished_at
        run.error_message = "; ".join(outcome.errors) or None
        db.commit()
        db.refresh(run)
        logger.info(
            "Scraping %s selesai: status=%s item=%s baru=%s ubah=%s tetap=%s per_wilayah=%s",
            tanggal, outcome.status.value, outcome.items_count, outcome.inserted,
            outcome.updated, outcome.unchanged, outcome.per_region,
        )
        return outcome
    except Exception as exc:  # noqa: BLE001 - kegagalan tak terduga tetap harus tercatat
        db.rollback()
        outcome.errors.append(str(exc))
        outcome.status = ScraperStatus.FAILED
        outcome.finished_at = now_wib()
        logger.exception("Scraping SISKAPERBAPO gagal tak terduga")
        try:
            run = db.get(ScraperRun, run.id)
            if run is not None:
                run.status = ScraperStatus.FAILED
                run.items_count = outcome.items_count
                run.finished_at = outcome.finished_at
                run.error_message = "; ".join(outcome.errors)
                db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
        return outcome
    finally:
        _SCRAPE_LOCK.release()


# --------------------------------------------------------------------------
# Penjadwal harian
# --------------------------------------------------------------------------
def parse_schedule_time(raw: str) -> tuple[int, int]:
    parts = raw.strip().split(":")
    if len(parts) != 2:
        raise ValueError("Format jam harus HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Jam harus 00:00 sampai 23:59")
    return hour, minute


def next_run_datetime(now: datetime, hour: int, minute: int) -> datetime:
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def _schedule_config() -> tuple[int, int, ZoneInfo]:
    try:
        hour, minute = parse_schedule_time(settings.scraper_schedule_time)
    except ValueError as exc:
        logger.error(
            "SCRAPER_SCHEDULE_TIME=%r tidak valid (%s); memakai 13:00",
            settings.scraper_schedule_time, exc,
        )
        hour, minute = 13, 0
    try:
        tz = ZoneInfo(settings.scraper_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        logger.error(
            "SCRAPER_TIMEZONE=%r tidak dikenal; memakai Asia/Jakarta",
            settings.scraper_timezone,
        )
        tz = ZoneInfo("Asia/Jakarta")
    return hour, minute, tz


def _has_run_on_date(day: date) -> bool:
    start = datetime.combine(day, dtime.min)
    end = start + timedelta(days=1)
    with SessionLocal() as db:
        return (
            db.query(ScraperRun.id)
            .filter(
                ScraperRun.source == SOURCE_NAME,
                ScraperRun.started_at >= start,
                ScraperRun.started_at < end,
            )
            .first()
            is not None
        )


def _run_scheduled_scrape(target: datetime) -> None:
    try:
        with SessionLocal() as db:
            outcome = run_scrape(db, scheduled_at=target.replace(tzinfo=None))
        logger.info(
            "Scraping terjadwal %s: status=%s item=%s",
            target.isoformat(), outcome.status.value, outcome.items_count,
        )
    except ScrapeBusyError:
        logger.warning("Scraping terjadwal dilewati: scraper sedang berjalan")
    except Exception:  # noqa: BLE001
        logger.exception("Scraping terjadwal gagal")


async def scheduler_loop() -> None:
    """Loop harian: jalankan scraper pada jam yang dikonfigurasi (default 13:00 WIB).

    Bila aplikasi baru menyala setelah jam jadwal dan hari itu belum ada
    eksekusi sama sekali, scraper langsung dijalankan sekali (catch-up).
    """
    hour, minute, tz = _schedule_config()
    now = datetime.now(tz)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        if await asyncio.to_thread(_has_run_on_date, now.date()):
            target += timedelta(days=1)
        else:
            target = now

    while True:
        now = datetime.now(tz)
        if now >= target:
            await asyncio.to_thread(_run_scheduled_scrape, target)
            target = next_run_datetime(datetime.now(tz), hour, minute)
            continue
        # Tidur maksimal 30 detik agar perubahan jam sistem tetap terdeteksi.
        await asyncio.sleep(min(30.0, max(0.05, (target - now).total_seconds())))
