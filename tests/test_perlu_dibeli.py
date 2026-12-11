"""
Uji hitungan Perlu Dibeli (perlu_dibeli.py). Tanpa Streamlit/Google Sheets.

Jalankan:
    python3 tests/test_perlu_dibeli.py   (tanpa pytest)
    pytest tests/                         (kalau pytest terpasang)
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import perlu_dibeli as P  # noqa: E402


def brg(kode, nama, stok, hb=1000, kategori="bumbu"):
    return {"Kode": kode, "Nama": nama, "Kategori": kategori, "Harga Beli": hb, "Stok": stok, "Tipe": "Default"}


def rincian(cabang, hari, per_hari):
    """per_hari: {kode: (nama, qty per hari)} untuk tiap tanggal di `hari`."""
    return {"hari": {(cabang, d): {} for d in hari},
            "produk": {(cabang, d): {k: [n, "bumbu", q, 0, 0, 0] for k, (n, q) in per_hari.items()} for d in hari}}


MINGGU = [f"2026-12-{d:02d}" for d in range(7, 14)]


def test_penjualan_cabang_rentang_kalender():
    r = rincian("SULFAT", ["2026-12-07", "2026-12-13"], {"A": ("Ladaku", 2)})   # 2 hari ada transaksi, rentang 7 hari
    jual, n, dari, sampai = P.penjualan_cabang(r, "SULFAT")
    assert n == 7 and jual["A"]["Qty"] == 4 and str(dari) == "2026-12-07" and str(sampai) == "2026-12-13"
    assert P.penjualan_cabang(r, "PIRANHA")[1] == 0


def test_perlu_dibeli_memperhitungkan_stok_dan_cadangan():
    jual, n, _, _ = P.penjualan_cabang(rincian("SULFAT", MINGGU, {"A": ("Ladaku", 3), "B": ("Kecap", 1),
                                                                  "C": ("Masako", 2)}), "SULFAT")
    barang = [brg("A", "Ladaku", 5), brg("B", "Kecap", 20), brg("C", "Masako", 0)]
    b = {x["Kode"]: x for x in P.rencana(barang, jual, n, hari_belanja=7, cadangan=20)}
    # Ladaku: 21/minggu × 1,2 = 25,2 − 5 = 20,2 → 21
    assert b["A"]["Perlu"] == 21 and b["A"]["Status"] == P.BELI and b["A"]["Perkiraan Rp"] == 21_000
    # Kecap: butuh 8,4, stok 20 → tidak perlu beli
    assert b["B"]["Perlu"] == 0 and b["B"]["Status"] == P.CUKUP
    # Masako stok 0 tapi laku → habis, beli penuh 16,8 → 17
    assert b["C"]["Status"] == P.HABIS and b["C"]["Perlu"] == 17
    s = P.ringkas(list(b.values()))
    assert s["Perlu Dibeli"] == 2 and s["Habis"] == 1 and s["Perkiraan Rp"] == 38_000


def test_tertahan_dan_cek_fisik():
    jual, n, _, _ = P.penjualan_cabang(rincian("SULFAT", MINGGU, {"A": ("Kecap jempol", 1), "D": ("Sendok", 1)}),
                                       "SULFAT")
    barang = [brg("A", "Kecap jempol", 927), brg("B", "Sambal romansia", 941), brg("C", "Minyak filma", 40),
              brg("D", "Sendok", 70), brg("E", "Garam", -3), brg("F", "Kopi", 728_191),
              brg("G", "Tahu", 10, kategori="lauk"), brg("H", "Gula pasir kg an", 5)]
    b = {x["Kode"]: x for x in P.rencana(barang, jual, n)}
    assert b["A"]["Status"] == P.CEK and b["A"]["Perlu"] is None   # 927 padahal laku 7/minggu: >26 minggu
    assert b["B"]["Status"] == P.CEK                               # 941 dan tidak laku
    assert b["C"]["Status"] == P.CUKUP                             # tidak laku, tapi laporannya baru 7 hari
    assert b["D"]["Status"] == P.BERLEBIH and b["D"]["Nilai Stok"] == 70_000   # 10 minggu
    assert b["E"]["Status"] == P.CEK and b["F"]["Status"] == P.CEK
    assert "G" not in b and "H" not in b                           # lauk & barang kiloan tidak ikut
    # dengan laporan 4 minggu, barang yang tidak laku sama sekali = stok mati
    b4 = {x["Kode"]: x for x in P.rencana(barang, jual, 28)}
    assert b4["C"]["Status"] == P.TIDAK_LAKU


def test_kiloan_kategori_kosong_dan_stok_setahun():
    for kiloan in ("salak kg", "KENTANG KOTOR KG", "telur kiloan", "ayam potong kg"):
        assert P.dijual_kiloan(kiloan), kiloan
    for kemasan in ("BERAS LAHAP 5KG", "Beras lahap 10 kg", "GULA PASIR 1/2 KG", "TEPUNG SEGITIGA BIRU @1kg"):
        assert not P.dijual_kiloan(kemasan), kemasan
    r = rincian("SULFAT", MINGGU, {"T": ("Terasi", 0.1), "S": ("salak kg", 1), "J": ("Jeruk", 1)})
    r["produk"] = {k: {**v, "J": ["Jeruk", "buah", 1, 0, 0, 0]} for k, v in r["produk"].items()}
    jual, n, _, _ = P.penjualan_cabang(r, "SULFAT")
    barang = [brg("T", "ABC TERASI UDANG 20S", 272), brg("S", "salak kg", 40, kategori=""),
              brg("J", "jeruk peras", 30, kategori="")]
    b = {x["Kode"]: x for x in P.rencana(barang, jual, n)}
    assert b["T"]["Status"] == P.CEK and "setahun" in b["T"]["Catatan"]   # 272 biji, laku 0,7 per minggu
    assert "S" not in b                                                   # kiloan walau kategorinya kosong
    assert "J" not in b                                                   # kategori kosong, laporan bilang buah
    assert P.tidak_ada_di_export([], jual) == ["Terasi"]                  # jeruk (buah) & salak (kiloan) tidak disebut


def test_lewat_sales_dan_barang_baru():
    jual, n, _, _ = P.penjualan_cabang(rincian("SULFAT", MINGGU, {"A": ("Sasa 100gr", 1), "X": ("Barang baru", 1)}),
                                       "SULFAT")
    barang = [brg("A", "SASA MSG 100GR", 0)]
    b = P.rencana(barang, jual, n)
    assert b[0]["Lewat Sales"] and b[0]["Status"] == P.HABIS
    assert P.tidak_ada_di_export(barang, jual) == ["Barang baru"]


if __name__ == "__main__":
    lulus = 0
    for nama, fn in list(globals().items()):
        if nama.startswith("test_") and callable(fn):
            fn()
            print("ok ", nama)
            lulus += 1
    print(f"\n{lulus} tes lulus")
