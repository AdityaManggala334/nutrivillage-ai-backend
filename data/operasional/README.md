# Data Operasional

Data operasional aplikasi, terpisah dari dataset kanonik (`DatasetV2`).
Isinya bukan data resmi pemerintah dan tidak mengubah status data kanonik.

| Berkas | Isi |
| --- | --- |
| `langkah_memasak.csv` | Langkah memasak untuk 177 resep (`kode_resep,langkah`; langkah dipisah `|`). |
| `harga_warung_approved.csv` | 104 baris survei harga warung yang sudah dipetakan ke bahan dan disetujui admin (`kode_bahan`). |

## Impor ke database

Jalankan dari root repo backend setelah katalog/resep dan admin tersedia
(misalnya `python scripts/init_db.py` dengan `BOOTSTRAP_ADMIN_*`):

```bash
python scripts/import_recipe_steps.py \
  --csv data/operasional/langkah_memasak.csv --apply

python scripts/import_warung_prices.py \
  --csv data/operasional/harga_warung_approved.csv --approved --apply
```

Kedua script idempoten: baris yang sudah sama dilewati. Tanpa `--apply`
hanya validasi (dry-run). Impor harga warung membuat harga `lapangan`
approved yang dipakai mesin biaya menu dan halaman harga warung.
