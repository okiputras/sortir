"""
Uji pesan & batas notifikasi Telegram sortir (notif_telegram.py). Tanpa jaringan.

Jalankan:
    python3 tests/test_notif_telegram.py   (tanpa pytest)
    pytest tests/                           (kalau pytest terpasang)
"""

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import notif_telegram as N  # noqa: E402

BARIS = [
    {"Tanggal": "2026-12-03", "Nama Karyawan": "Asha", "Cabang": "PIRANHA",
     "Produk": "kangkung", "Qty": 5, "Harga Satuan": 1000, "Subtotal": 5000},
    {"Tanggal": "2026-12-03", "Nama Karyawan": "Asha", "Cabang": "PIRANHA",
     "Produk": "bunga kol kg", "Qty": 0.86, "Harga Satuan": 21000, "Subtotal": 18060},
    {"Tanggal": "2026-12-03", "Nama Karyawan": "Asha", "Cabang": "PIRANHA",
     "Produk": "BROKOLI hijau kg", "Qty": 1.2, "Harga Satuan": 34000, "Subtotal": 40800},
]


def test_pesan_berisi_cabang_nama_total_dan_rincian_terbesar_dulu():
    t = N.pesan_sortir(BARIS, 63860, datetime(2026, 12, 3, 19, 37), total_hari_ini=120000)
    assert "Cabang: PIRANHA" in t and "Dicatat oleh: Asha" in t
    assert "Tanggal: Kam 03/12/2026, disimpan jam 19.37" in t
    assert "Total: Rp63.860 (3 item)" in t
    assert t.index("BROKOLI") < t.index("bunga kol") < t.index("kangkung")
    assert "• bunga kol kg: 0,86 × Rp21.000 = Rp18.060" in t
    assert t.endswith("Total sortir PIRANHA tanggal ini: Rp120.000")


def test_pesan_edit_dan_baris_lebih_dari_batas_diringkas():
    banyak = BARIS * 6  # 18 baris
    t = N.pesan_sortir(banyak, 383160, datetime(2026, 12, 3, 8, 5), diubah=True, maks_baris=15)
    assert t.startswith("⚠️ Sortir DIUBAH")
    assert "… dan 3 item lain" in t


def test_batas_bisa_diganti_lewat_env():
    os.environ.pop("SORTIR_NOTIF_MIN", None)
    assert N.batas_sortir() == 50000
    os.environ["SORTIR_NOTIF_MIN"] = "75000"
    assert N.batas_sortir() == 75000
    os.environ["SORTIR_NOTIF_MIN"] = "bukan angka"
    assert N.batas_sortir() == 50000
    os.environ.pop("SORTIR_NOTIF_MIN", None)


def test_tanpa_token_tidak_mengirim():
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        os.environ.pop(k, None)
    assert N.aktif() is False
    assert N.kirim("halo") is False


if __name__ == "__main__":
    uji = [f for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    for f in uji:
        f()
        print("ok ", f.__name__)
    print(f"{len(uji)} uji lulus")
