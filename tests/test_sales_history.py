"""
Uji label bulan PenjualanBulanan (sales_history.py). Tanpa Google Sheets:
sheet-nya diganti tiruan kecil di memori.

Jalankan:
    python3 tests/test_sales_history.py   (tanpa pytest)
    pytest tests/                          (kalau pytest terpasang)
"""

import logging
import os
import sys
import warnings

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)  # st.cache_data di luar `streamlit run` cerewet

import sales_history as SH  # noqa: E402


class _SheetTiruan:
    """Cukup untuk load_all & replace_month: baca semua, clear, header, append."""

    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]

    def get_all_records(self):
        return [dict(r) for r in self.rows]

    def clear(self):
        self.rows = []

    def update(self, values, rng):
        assert values == [SH.HEADER] and rng == "A1"

    def append_rows(self, values, value_input_option=None):
        self.rows += [dict(zip(SH.HEADER, v)) for v in values]


def _pakai(rows):
    sheet = _SheetTiruan(rows)
    SH._ws = lambda: sheet
    SH.load_all.clear()
    return sheet


def _baris(bulan, produk, qty, hari, periode="Siang"):
    return {"Cabang": "PIRANHA", "Bulan": bulan, "Produk": produk, "Qty": qty, "Hari": hari,
            "Timestamp": "2026-11-01 10:00:00", "Periode": periode}


def test_bulan_rapi():
    assert SH._bulan_rapi("2026-9") == "2026-09"
    assert SH._bulan_rapi(" 2026-9 ") == "2026-09"
    assert SH._bulan_rapi("2026-09") == "2026-09"
    assert SH._bulan_rapi("2026-11") == "2026-11"
    assert SH._bulan_rapi("2026-09-01") == "2026-09"
    assert SH._bulan_rapi(46266) == "2026-09"      # nomor seri tanggal Sheets utk 1 Sep 2026
    assert SH._bulan_rapi("") == "" and SH._bulan_rapi("Total") == "Total"


def test_bulan_terpecah_tidak_jadi_bulan_terbaru():
    # Kejadian 1-20 Nov 2026: September PIRANHA Siang terbelah jadi '2026-09' dan '2026-9'.
    benar = [_baris("2026-08", "bayam", 186, 31), _baris("2026-09", "bayam", 188, 30),
             _baris("2026-10", "bayam", 210, 31), _baris("2026-09", "kangkung", 150, 30)]
    terbelah = [dict(r, Bulan="2026-9") if r["Produk"] == "kangkung" else r for r in benar]

    _pakai(benar)
    harap = SH.trend_avg_qty("PIRANHA", months=3, periode="Siang")
    _pakai(terbelah)
    assert {r["Bulan"] for r in SH.load_all()} == {"2026-08", "2026-09", "2026-10"}
    assert SH.trend_avg_qty("PIRANHA", months=3, periode="Siang") == harap
    assert SH.bulan_terupload("PIRANHA", "Siang") == {"2026-08", "2026-09", "2026-10"}


def test_replace_month_menimpa_label_pendek():
    sheet = _pakai([_baris("2026-9", "selada air", 99, 30), _baris("2026-09", "bayam", 99, 30),
                    _baris("2026-09", "bayam", 500, 30, periode="Total")])
    SH.replace_month("PIRANHA", "2026-09", {"bayam": 188, "selada air": 66}, 30, periode="Siang")
    siang = sorted((r["Bulan"], r["Produk"], r["Qty"]) for r in sheet.rows if r["Periode"] == "Siang")
    assert siang == [("2026-09", "bayam", 188), ("2026-09", "selada air", 66)]
    assert [r["Qty"] for r in sheet.rows if r["Periode"] == "Total"] == [500]   # periode lain utuh


def test_laju_saat_ada_barang_abaikan_bulan_stok_habis():
    # MIE INDOMIE RENDANG SULFAT Jun-Nov 2026: habis 11 Sep, Okt-Nov nol
    seri = [(0, 0.93), (1, 0.84), (2, 0.84), (3, 0.2), (4, 0.0), (5, 0.0)]
    assert SH.laju_saat_ada_barang(seri) == 0.84          # median bulan yang ada penjualannya
    assert SH.bulan_terakhir_laku(seri) == 3              # September
    assert SH.laju_saat_ada_barang([(0, 0.0), (1, 0.0)]) == 0.0
    assert SH.bulan_terakhir_laku([(0, 0.0)]) is None
    assert SH.laju_saat_ada_barang([(0, 1.0), (1, 3.0)]) == 2.0   # genap: rata-rata dua tengah


def test_laju_aman_cadangan_ikut_akar_laju():
    # 10 hari: stok target = laju*10 + 1,28*akar(laju*10)
    assert round(SH.laju_aman(10, 10) * 10, 1) == round(100 + 1.28 * 10, 1)   # laris: +12,8%
    assert round(SH.laju_aman(0.4, 10) * 10, 2) == round(4 + 1.28 * 2, 2)      # lambat: +64%
    assert SH.laju_aman(0, 10) == 0.0 and SH.laju_aman(None, 10) == 0.0
    assert SH.laju_aman(2, 7, z=0) == 2


def test_order_kemasan_dibulatkan_ke_atas():
    assert SH.order_kemasan(41, 40) == (2, 80)      # kurang 1 biji = 1 karton utuh
    assert SH.order_kemasan(40, 40) == (1, 40)
    assert SH.order_kemasan(0, 40) == (0, 0)
    assert SH.order_kemasan(7, None) == (None, 7)   # isi belum tercatat: apa adanya
    assert SH.order_kemasan(7, 1) == (None, 7)      # dibeli satuan


def test_isi_kemasan_baris_terbaru_menang():
    rows = [
        {"Cabang": "SULFAT", "Barang": "indomie goreng", "Isi": "40", "Satuan Beli": "CTN", "Dicatat": "2026-12-22 10:00:00"},
        {"Cabang": "SULFAT", "Barang": "INDOMIE GORENG", "Isi": "20", "Satuan Beli": "PAK", "Dicatat": "2026-12-23 09:00:00"},
        {"Cabang": "SULFAT", "Barang": "indomie goreng", "Isi": "99", "Satuan Beli": "CTN", "Dicatat": "2026-12-21 09:00:00"},
        {"Cabang": "PIRANHA", "Barang": "Molto Cair", "Isi": "6", "Satuan Beli": "renceng", "Dicatat": "2026-12-22 10:00:00"},
        {"Cabang": "PIRANHA", "Barang": "rusak", "Isi": "?", "Satuan Beli": "CTN", "Dicatat": "2026-12-22 10:00:00"},
    ]
    m = SH.isi_kemasan_terbaru(rows)
    assert m[("SULFAT", SH.norm("indomie goreng"))] == (20.0, "PAK")
    assert m[("PIRANHA", SH.norm("molto cair"))] == (6.0, "renceng")
    assert ("PIRANHA", SH.norm("rusak")) not in m


def test_nama_lama_tetap_barang_yang_sama():
    # Desember 2026 SULFAT: "lombok rawit kg an" diganti "CABAI RAWIT KG AN". Tab Produk
    # (Jadwal Sayur) masih memakai nama lama, katalog Olshopin sudah nama baru.
    rows = [_baris("2026-10", "lombok rawit kg an", 310, 31), _baris("2026-11", "lombok rawit kg an", 300, 30),
            dict(_baris("2026-12", "CABAI RAWIT KG AN", 320, 31), **{"Nama Lain": "lombok rawit kg an"}),
            _baris("2026-12", "bayam", 62, 31)]
    _pakai(rows)
    peta = SH.trend_avg_qty("PIRANHA", months=3, periode="Siang")
    baru, lama = SH.norm("CABAI RAWIT KG AN"), SH.norm("lombok rawit kg an")
    assert sorted(peta) == sorted([baru, SH.norm("bayam")])       # satu barang, bukan dua
    assert peta.get(lama) == peta.get(baru) == peta[lama]
    assert lama in peta
    assert peta[baru][0] == "CABAI RAWIT KG AN"                     # nama terakhir yang tampil
    assert abs(peta[baru][1] - 930 / 92) < 1e-9                     # tiga bulan dijumlah
    assert SH.bulan_histori("PIRANHA", months=3, periode="Siang").get(lama) == 3
    assert len(SH.monthly_series("PIRANHA", months=3, periode="Siang").get(lama)[1]) == 3


def test_tambah_transaksi_per_kode_dengan_nama_terakhir():
    import pandas as pd
    df = pd.DataFrame({
        "Timestamp": pd.to_datetime(["2026-11-30 08:00", "2026-12-20 13:00", "2026-12-21 07:00", "2026-12-21 09:00"]),
        "Kode": ["lombokrawit", "lombokrawit", "8992770011060.0", ""],
        "Nama": ["lombok rawit kg an", "CABAI RAWIT KG AN", "ajinomoto 50g", "titipan kue"],
        "Jumlah": [2.0, 1.5, 3.0, 4.0],
    })
    agg, info = {}, {}
    SH.tambah_transaksi(agg, info, df)
    assert agg["2026-12"]["Total"] == {"lombokrawit": 1.5, "8992770011060": 3.0, "nama:titipan kue": 4.0}
    assert agg["2026-11"]["Pagi"] == {"lombokrawit": 2.0} and agg["2026-12"]["Siang"] == {"lombokrawit": 1.5}
    qty, lain = SH.per_nama(agg["2026-11"]["Total"], info)
    assert qty == {"CABAI RAWIT KG AN": 2.0}                       # November ikut nama terakhir
    assert lain == {"CABAI RAWIT KG AN": "lombok rawit kg an"}
    # beda huruf besar/kecil saja tidak perlu dicatat sebagai nama lain
    df2 = df.assign(Nama=["Ajinomoto 50G" if n == "ajinomoto 50g" else n for n in df["Nama"]])
    agg2, info2 = {}, {}
    SH.tambah_transaksi(agg2, info2, df2.iloc[[2]])
    SH.tambah_transaksi(agg2, info2, df.iloc[[2]].assign(Timestamp=pd.to_datetime(["2026-12-01"])))
    assert SH.per_nama(agg2["2026-12"]["Total"], info2)[1] == {}


if __name__ == "__main__":
    uji = [f for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    for f in uji:
        f()
        print("ok ", f.__name__)
    print(f"{len(uji)} uji lulus")
