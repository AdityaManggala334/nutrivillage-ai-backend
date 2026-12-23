"""Normalisasi harga (Decimal) untuk bahan pangan dan makanan siap santap.

Aturan utama:
- Selalu mulai dari harga & satuan ASLI; nilai ternormalisasi tidak pernah
  dinormalisasi ulang (mencegah konversi ganda).
- Massa -> per kg, volume -> per liter. Tidak ada asumsi densitas 1 g/ml.
- Satuan tak terukur (buah, ekor, ikat, porsi, ...) tidak dikonversi:
  normalized_price/unit = None dan harga asli tetap disimpan.
- Harga siap santap hanya per unit penyajian (porsi/paket/gelas/...), tidak
  pernah diubah menjadi per 100 g.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

Q4 = Decimal("0.0001")
Q2 = Decimal("0.01")

_MASS_TO_KG = {
    "kg": Decimal("1"), "kilogram": Decimal("1"), "kilo": Decimal("1"),
    "g": Decimal("0.001"), "gr": Decimal("0.001"), "gram": Decimal("0.001"),
    "ons": Decimal("0.1"), "kwintal": Decimal("100"),
}
_VOLUME_TO_L = {
    "liter": Decimal("1"), "litre": Decimal("1"), "l": Decimal("1"), "ltr": Decimal("1"),
    "ml": Decimal("0.001"), "mili": Decimal("0.001"), "milliliter": Decimal("0.001"),
}
_COUNT_UNITS = {
    "buah", "biji", "butir", "ekor", "ikat", "porsi", "potong", "gelas",
    "cangkir", "sdm", "sdt", "sendok", "pcs", "bungkus", "paket", "pak",
    "sachet", "lembar", "siung", "ruas", "dus", "dos", "kl", "kaleng",
}
# Satuan kemasan tanpa ukuran (ukuran datang dari package_size/package_unit).
_PACKAGE_UNITS = {"paket", "pak", "kemasan", "bungkus", "dus", "dos", "sachet", "kaleng"}
_PACKAGE_RE = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*([a-zA-Z]+)(?:\s*/\s*([a-zA-Z]+))?\s*$"
)
_READY_UNITS = {"porsi", "paket", "gelas", "botol", "potong", "buah", "bungkus", "ekor", "pcs"}


def to_decimal(value) -> Decimal:
    """Konversi angka/teks ke Decimal tanpa melewati float bila bisa."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or value is None:
        raise ValueError("nilai harga tidak valid")
    text = str(value).strip()
    if not text:
        raise ValueError("nilai harga kosong")
    try:
        return Decimal(text.replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError(f"nilai harga bukan angka: {value!r}") from exc


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _factor(kind: str, unit: str) -> tuple[Decimal, str] | None:
    if kind == "mass" and unit in _MASS_TO_KG:
        return _MASS_TO_KG[unit], "kg"
    if kind == "volume" and unit in _VOLUME_TO_L:
        return _VOLUME_TO_L[unit], "liter"
    return None


def _kind_of(unit: str) -> str | None:
    if unit in _MASS_TO_KG:
        return "mass"
    if unit in _VOLUME_TO_L:
        return "volume"
    return None


def normalize_ingredient_price(
    original_price,
    original_unit: str | None,
    package_size=None,
    package_unit: str | None = None,
) -> dict:
    """Hitung harga ternormalisasi per kg/liter dari harga asli.

    Mengembalikan dict berisi ``original_price``, ``original_unit``,
    ``normalized_price``, ``normalized_unit``, ``note``.
    """
    price = to_decimal(original_price)
    if price <= 0:
        raise ValueError("harga asli harus > 0")
    unit_raw = (original_unit or "").strip()
    unit = _norm(unit_raw)
    out = {
        "original_price": price.quantize(Q2, rounding=ROUND_HALF_UP),
        "original_unit": unit_raw or "tidak diketahui",
        "normalized_price": None,
        "normalized_unit": None,
        "note": None,
    }
    if not unit:
        out["note"] = "satuan asli kosong; harga asli disimpan tanpa konversi"
        return out

    # 1) Satuan langsung yang sudah per kg/liter.
    kind = _kind_of(unit)
    if kind is not None:
        factor, target = _factor(kind, unit)
        out["normalized_price"] = (price / factor).quantize(Q4, rounding=ROUND_HALF_UP)
        out["normalized_unit"] = target
        return out

    # 2) Satuan kemasan berisi ukuran, mis. "1 liter", "400 gr/dos", "500 ml".
    m = _PACKAGE_RE.match(unit)
    if m:
        qty = Decimal(m.group(1).replace(",", "."))
        inner = m.group(2).lower()
        inner_kind = _kind_of(inner)
        if inner_kind is not None and qty > 0:
            factor, target = _factor(inner_kind, inner)
            total = qty * factor
            out["normalized_price"] = (price / total).quantize(Q4, rounding=ROUND_HALF_UP)
            out["normalized_unit"] = target
            out["note"] = f"dari {unit_raw} ({qty} {inner})"
            return out

    # 3) Satuan hitung + ukuran kemasan eksplisit (package_size/package_unit).
    if unit in _PACKAGE_UNITS and package_size is not None and package_unit:
        try:
            size = to_decimal(package_size)
        except ValueError:
            size = Decimal("0")
        p_unit = _norm(package_unit)
        p_kind = _kind_of(p_unit)
        if size > 0 and p_kind is not None:
            factor, target = _factor(p_kind, p_unit)
            total = size * factor
            out["normalized_price"] = (price / total).quantize(Q4, rounding=ROUND_HALF_UP)
            out["normalized_unit"] = target
            out["note"] = f"dari 1 {unit_raw} isi {size} {p_unit}"
            return out
        out["note"] = "ukuran kemasan tidak valid/kosong; konversi dilewati"
        return out

    if unit in _COUNT_UNITS or unit in _PACKAGE_UNITS:
        out["note"] = (
            f"satuan '{unit_raw}' tidak memiliki berat/isi diketahui; "
            "harga asli disimpan tanpa konversi"
        )
        return out

    out["note"] = f"satuan '{unit_raw}' tidak dikenal; harga asli disimpan tanpa konversi"
    return out


def normalize_ready_to_eat_price(original_price, original_unit: str | None = "porsi") -> dict:
    """Harga siap santap: rupiah bulat per unit penyajian, bukan per 100 g."""
    price = to_decimal(original_price)
    if price <= 0:
        raise ValueError("harga siap santap harus > 0")
    if price != price.to_integral_value():
        raise ValueError("harga siap santap harus bilangan bulat rupiah")
    unit = _norm(original_unit or "porsi")
    if _kind_of(unit) is not None or unit in {"gram", "gr", "ml", "100g", "per100g"}:
        raise ValueError("harga siap santap tidak boleh dinormalisasi ke per berat/volume (100 g)")
    if unit not in _READY_UNITS:
        raise ValueError(
            "satuan siap santap harus salah satu: " + ", ".join(sorted(_READY_UNITS))
        )
    amount = Decimal(int(price))
    return {
        "original_price": amount,
        "original_unit": unit,
        "normalized_price": amount,
        "normalized_unit": unit,
        "note": "harga per unit penyajian; tidak dikonversi ke per 100 g",
    }
