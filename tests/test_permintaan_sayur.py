"""
Uji hitungan Permintaan Sayur Siang (permintaan_sayur.py). Tanpa Streamlit/Google Sheets.

Jalankan:
    python3 tests/test_permintaan_sayur.py   (tanpa pytest)
    pytest tests/                             (kalau pytest terpasang)
"""

import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import permintaan_sayur as PS  # noqa: E402


def test_kebutuhan_porsi_pagi_ditambah_siang_lalu_buffer_dibulatkan_ke_atas():
    # 0,13 × 15 + 8,3 = 10,25 → × 1,2 = 12,3 → 13 ikat
    assert PS.kebutuhan_sampai_tutup(15, 8.3, 0.13, 20) == 13


def test_kebutuhan_pas_bulat_tidak_naik_satu():
    # 0,5 × 10 + 5 = 10 → × 1,2 = 12 persis (pembulatan float tidak membuatnya 13)
    assert PS.kebutuhan_sampai_tutup(10, 5, 0.5, 20) == 12


def test_kebutuhan_tanpa_histori_nol():
    assert PS.kebutuhan_sampai_tutup(None, None, 0.13, 20) == 0
    assert PS.kebutuhan_sampai_tutup(0, 4, 0.13, 0) == 4


def test_minta_selisih_dan_tidak_pernah_minus():
    assert PS.jumlah_minta(10, 5) == 5        # contoh owner: butuh 10, sisa 5 → minta 5
    assert PS.jumlah_minta(10, 12) == 0
    assert PS.jumlah_minta(10, 0) == 10 and PS.jumlah_minta(10, None) == 10


def test_porsi_per_cabang_dan_cadangan():
    assert PS.porsi_setelah_jam_10("PIRANHA", "selada air") == 0.10
    assert PS.porsi_setelah_jam_10("SULFAT", "sawi") == 0.25
    assert PS.porsi_setelah_jam_10("CABANG BARU", "bayam") == PS.PORSI_DEFAULT


def test_teks_pesan():
    baris = [{"Produk": "bayam", "Minta": 6}, {"Produk": "kangkung", "Minta": 5},
             {"Produk": "sawi", "Minta": 0}, {"Produk": "selada air", "Minta": 2}]
    t = PS.teks_pesan("PIRANHA", "SULFAT", date(2026, 11, 30), "Asha", baris)
    assert t.splitlines()[0] == "Permintaan sayur PIRANHA ke SULFAT, 30/11/2026 (dicatat Asha):"
    assert "- Bayam: 6 ikat" in t and "- Selada air: 2 ikat" in t and t.endswith("Total 13 ikat.")
    nol = PS.teks_pesan("PIRANHA", "SULFAT", date(2026, 11, 30), "Asha", [{"Produk": "bayam", "Minta": 0}])
    assert "tidak perlu kirim" in nol


if __name__ == "__main__":
    uji = [f for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    for f in uji:
        f()
        print("ok ", f.__name__)
    print(f"{len(uji)} uji lulus")
