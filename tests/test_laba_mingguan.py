"""
Uji hitungan Laba Mingguan (laba_mingguan.py). Tanpa Streamlit/Google Sheets.

Jalankan:
    python3 tests/test_laba_mingguan.py   (tanpa pytest)
    pytest tests/                          (kalau pytest terpasang)
"""

import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import laba_mingguan as L  # noqa: E402


def trx(kode_trx, waktu, kode, nama, jumlah, hb, total, kategori="bumbu", hj=None):
    return {"Trx": kode_trx, "Waktu": datetime.strptime(waktu, "%Y-%m-%d %H:%M"), "Kategori": kategori,
            "Kode": kode, "Nama": nama, "Jumlah": jumlah, "Harga Beli": hb,
            "Harga Jual": hj if hj is not None else total / jumlah, "Total": total}


def ops(tanggal, cabang, kategori, nominal, ket=""):
    return {"Tanggal": tanggal, "Cabang": cabang, "Kategori": kategori, "Keterangan": ket, "Nominal": nominal}


def test_kategori_dan_bagi_rata():
    assert L.masuk_laba("Gaji Karyawan") and L.masuk_laba("Lainnya") and L.masuk_laba("")
    for k in (L.PRIBADI, L.PERALATAN, L.BELANJA_TRANSFER):
        assert not L.masuk_laba(k) and k in L.KATEGORI_SEMUA
    assert L.bagi_rata(503000, 2) == [251500, 251500]
    assert L.bagi_rata(1175009, 2) == [587505, 587504]
    assert sum(L.bagi_rata(1000, 3)) == 1000


def test_baca_laporan_kp_buang_baris_total_dan_kode_barcode():
    import io

    import xlwt

    wb = xlwt.Workbook()
    sh = wb.add_sheet("TransaksiBarang")
    kolom = ["Kode Transaksi", "Timestamp", "Kategori", "Kode Barang", "Nama Barang", "Jumlah",
             "Harga Beli", "Harga Jual", "Total", "Diskon"]
    for c, k in enumerate(kolom):
        sh.write(0, c, k)
    isi = [["T1", "2026-11-24 07:00:00", "kopi", 8994171101289.0, "LUWAK WHITE", 2, 1600, 2000, 4000, 0],
           ["T1", "2026-11-24 07:00:00", "sayuran", "lengkuas", "laos", 0.06, 9000, 12000, 720, 0],
           ["Total Semua", "", "", "", "", 2.06, 10600, 14000, 4720, 0]]
    for r, baris in enumerate(isi, start=1):
        for c, v in enumerate(baris):
            sh.write(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    rows = L.baca_laporan_kp(buf.getvalue())
    assert len(rows) == 2
    assert rows[0]["Kode"] == "8994171101289" and rows[0]["Total"] == 4000 and rows[0]["Harga Jual"] == 2000
    assert rows[1]["Kategori"] == "sayuran"


def test_olah_dan_gabung_file_tanpa_membuang_barang_kembar_dalam_struk():
    a = [trx("T1", "2026-11-24 07:00", "k1", "Kopi", 1, 1600, 2000),
         trx("T1", "2026-11-24 07:00", "k1", "Kopi", 1, 1600, 2000),   # dua kali dalam struk yang sama: sah
         trx("T2", "2026-11-24 08:00", "k2", "Tempe", 2, 0, 10000),     # harga beli kosong
         trx("T3", "2026-11-25 08:00", "k1", "Kopi", 3, 1600, 6000)]
    h = L.olah_laporan(a)
    assert h["hari"]["2026-11-24"] == {"Omzet": 14000, "HPP": 3200, "Omzet HB Kosong": 10000, "Baris": 3,
                                          "Terakhir": "08:00", "Struk": 2}
    assert h["produk"]["2026-11-24"]["k1"][2:5] == [2, 4000, 3200]
    assert h["harga_beli"]["kopi"] == 1600
    # file kedua hanya berisi sebagian tanggal 25 (diunduh sebelum tutup): yang lengkap dipakai
    b = L.olah_laporan([trx("T3", "2026-11-25 08:00", "k1", "Kopi", 1, 1600, 2000)])
    g = L.gabung_file([("SULFAT", "a.xls", h), ("SULFAT", "b.xls", b)])
    assert g["hari"][("SULFAT", "2026-11-25")]["Omzet"] == 6000 and g["sumber"][("SULFAT", "2026-11-25")] == "a.xls"


def test_sortir_dinilai_harga_beli_kp():
    sortir = [{"Tanggal": "2026-11-24", "Cabang": "SULFAT", "Produk": "Tomat kg an", "Qty": 2, "Subtotal": 6000},
              {"Tanggal": "2026-11-24", "Cabang": "SULFAT", "Produk": "Kemangi", "Qty": 3, "Subtotal": 3000},
              {"Tanggal": "2026-11-24", "Cabang": "PIRANHA", "Produk": "Tomat", "Qty": 9, "Subtotal": 9}]
    form, modal = L.nilai_sortir(sortir, "SULFAT", "2026-11-24", {"tomat": 4000})
    assert form == 9000 and modal == 2 * 4000 + 3000   # kemangi tidak ada di transaksi: nilai formulir


def test_laci_hanya_biaya_kecil_dan_cash_sekali_per_sesi():
    lap = [{"Session ID": "s1", "Tanggal": "2026-11-24", "Cabang": "SULFAT", "Cash": 5000000, "Keterangan": "telur", "Nominal": 900000},
           {"Session ID": "s1", "Tanggal": "2026-11-24", "Cabang": "SULFAT", "Cash": 5000000, "Keterangan": "plastik kresek", "Nominal": 100000},
           {"Session ID": "s1", "Tanggal": "2026-11-24", "Cabang": "SULFAT", "Cash": 5000000, "Keterangan": "abon", "Nominal": 50000},
           {"Session ID": "s1", "Tanggal": "2026-11-24", "Cabang": "SULFAT", "Cash": 5000000, "Keterangan": "kulit lumpia", "Nominal": 40000},
           {"Session ID": "s2", "Tanggal": "2026-11-24", "Cabang": "SULFAT", "Cash": 3000000, "Keterangan": "", "Nominal": ""}]
    l = L.laci_per_hari(lap)[("SULFAT", "2026-11-24")]
    assert l == {"Dilaporkan": 8000000, "Keluar": 1090000, "Biaya": 100000, "Sesi": 2}


def test_jatah_biaya_bulan_berjalan_pakai_rata_rata_lalu_aktual():
    rows = [ops("2026-09-30", "SULFAT", "Gaji Karyawan", 9000000), ops("2026-10-31", "SULFAT", "Gaji Karyawan", 12000000),
            ops("2026-11-30", "SULFAT", "Gaji Karyawan", 15000000), ops("2026-11-20", "SULFAT", "Sewa", 3000000),
            ops("2026-11-30", "SULFAT", L.PRIBADI, 8000000, "mama"),
            ops("2026-10-23", "SULFAT", L.PERALATAN, 4800000, "freezer"),
            ops("2026-12-01", "SULFAT", L.BELANJA_TRANSFER, 20000000)]
    o = L.ringkas_operasional(rows)
    # November sudah lewat: biaya asli November / 30 hari; pribadi dan peralatan tidak ikut
    n, ket = L.jatah_biaya_harian(o, "SULFAT", date(2026, 11, 24), date(2026, 12, 11))
    assert ket == "aktual" and round(n) == round(18000000 / 30)
    # Desember berjalan: rata-rata Sep–Nov ((9+12+18)/3 = 13 jt) / 31 hari
    n, ket = L.jatah_biaya_harian(o, "SULFAT", date(2026, 12, 8), date(2026, 12, 11))
    assert ket.startswith("perkiraan") and round(n) == round(13000000 / 31)
    # freezer Rp4,8 jt disusutkan 48 bulan: Rp100 rb sebulan
    assert round(L.penyusutan_harian(o, "SULFAT", date(2026, 11, 24)) * L.HARI_PER_BULAN) == 100000
    assert L.penyusutan_harian(o, "SULFAT", date(2026, 10, 1)) == 0
    assert round(L.penyusutan_bulan(rows, "SULFAT", "2026-11")) == 100000
    assert o["gaji_sekaligus"] == {"2026-10", "2026-11"}


def test_uang_rumah_tangga_ikut_biaya_operasional_dengan_angka_bulan_lalu():
    rows = [ops("2026-09-30", "SULFAT", "Gaji Karyawan", 9000000), ops("2026-10-31", "SULFAT", "Gaji Karyawan", 12000000),
            ops("2026-11-30", "SULFAT", "Gaji Karyawan", 18000000),
            ops("2026-10-30", "SULFAT", L.RUMAH_TANGGA, 8000000, "istri"),
            ops("2026-11-30", "SULFAT", L.RUMAH_TANGGA, 8000000, "mama")]
    o = L.ringkas_operasional(rows)
    assert L.masuk_laba(L.RUMAH_TANGGA) and L.RUMAH_TANGGA in L.KATEGORI_SEMUA
    # November sudah lewat: gaji + rumah tangga asli
    n, _ = L.jatah_biaya_harian(o, "SULFAT", date(2026, 11, 24), date(2026, 12, 16))
    assert round(n) == round(26000000 / 30)
    # Desember berjalan: gaji rata-rata Sep–Nov (13 jt) + rumah tangga November (8 jt), bukan rata-rata (5,3 jt)
    n, _ = L.jatah_biaya_harian(o, "SULFAT", date(2026, 12, 8), date(2026, 12, 16))
    assert round(n) == round(21000000 / 31)
    assert L.rumah_tangga_belum_dicatat(o, date(2026, 12, 7), date(2026, 12, 13), date(2026, 12, 16)) == []
    # Januari berjalan, Desember belum dicatat: diingatkan. September (sebelum dicatat) tidak.
    assert L.rumah_tangga_belum_dicatat(o, date(2027, 1, 4), date(2027, 1, 10), date(2027, 1, 12)) == ["2026-12"]
    assert L.rumah_tangga_belum_dicatat(o, date(2026, 9, 1), date(2026, 9, 30), date(2026, 12, 16)) == []


def test_rekap_dan_jembatan_cocok_dengan_catatan_kas():
    hari_ini = date(2026, 12, 11)
    kp = {("SULFAT", "2026-11-24"): {"Omzet": 10_000_000, "HPP": 8_800_000, "Struk": 400, "Omzet HB Kosong": 0,
                                     "Sortir Form": 100_000, "Sortir Modal": 120_000}}
    sortir_hari = {("SULFAT", "2026-11-24"): 150_000}   # 50 rb ditambah sesudah diunggah
    laci = {("SULFAT", "2026-11-24"): {"Dilaporkan": 9_800_000, "Keluar": 3_000_000, "Biaya": 200_000, "Sesi": 2}}
    rows = [ops("2026-11-10", "SULFAT", "Sewa", 3_000_000), ops("2026-11-24", "SULFAT", "Listrik", 500_000),
            ops("2026-11-24", "SULFAT", L.PRIBADI, 1_000_000), ops("2026-11-24", "SULFAT", L.BELANJA_TRANSFER, 6_000_000)]
    o = L.ringkas_operasional(rows)
    rk = L.rekap_periode(date(2026, 11, 24), date(2026, 11, 24), ["SULFAT", "PIRANHA"], kp, sortir_hari, laci, o, hari_ini)
    s, t = rk["SULFAT"], rk["Total"]
    assert s["Sortir"] == 180_000                      # 150 rb × (120/100)
    assert round(s["Biaya Operasional"]) == round(3_500_000 / 30)
    assert s["Tidak Dilaporkan"] == 200_000 and s["Pribadi"] == 1_000_000 and s["Biaya Dibayar"] == 500_000
    assert not t["Lengkap"]                            # PIRANHA belum diunggah
    # Jembatan: uang seharusnya menurut catatan kas = penjualan Kasir Pintar (termasuk 19.30–20.00, diterima
    # owner langsung) − laci − semua Pengeluaran Operasional
    kas = 10_000_000 - 3_000_000 - (500_000 + 1_000_000 + 6_000_000)
    j = L.jembatan_uang(t, saldo_awal=50_000_000, saldo_akhir=50_000_000 + kas - 300_000)
    assert round(j["Seharusnya"] - j["Stok"]) == kas
    assert round(j["Sisa"]) == 300_000                 # yang keluar tanpa catatan
    assert round(j["Stok"]) == 2_800_000 + 6_000_000 - 8_800_000 - 180_000


def test_selisih_laporan_dan_saldo():
    kp = {("SULFAT", "2026-11-01"): {"Omzet": 10_000_000}, ("SULFAT", "2026-11-02"): {"Omzet": 9_000_000},
          ("SULFAT", "2026-11-03"): {"Omzet": 9_000_000}}
    laci = {("SULFAT", "2026-11-01"): {"Dilaporkan": 600_000, "Sesi": 1},
            ("SULFAT", "2026-11-02"): {"Dilaporkan": 8_800_000, "Sesi": 2}}
    s = L.selisih_laporan_harian(date(2026, 11, 1), date(2026, 11, 3), ["SULFAT"], kp, laci)
    assert [x["Catatan"] for x in s] == ["laporan kurang besar: hilang, salah tanggal, atau salah cabang?", "",
                                         "tidak ada laporan"]
    saldo = L.saldo_per_tanggal([
        {"Tanggal": "2026-11-30", "Tunai": "1000000", "Rekening": "5000000", "Dicatat": "2026-12-01 08:00:00"},
        {"Tanggal": "2026-11-30", "Tunai": "2000000", "Rekening": "5000000", "Dicatat": "2026-12-01 09:00:00"}])
    assert saldo == {"2026-11-30": 7_000_000}


def test_barang_dan_kategori():
    produk = {("SULFAT", "2026-11-24"): {"k1": ["Kopi", "kopi", 2, 4000, 3200, 0],
                                         "k2": ["Tempe", "lauk", 2, 10000, 0, 10000],
                                         "k3": ["Beras", "beras", 1, 60000, 62000, 0]}}
    b = L.barang_periode(produk, "SULFAT", date(2026, 11, 24), date(2026, 11, 30))
    assert [x["Kode"] for x in b] == ["k2", "k1", "k3"] and b[-1]["Laba Kotor"] == -2000
    k = {x["Kategori"]: x for x in L.per_kategori(b)}
    assert round(k["kopi"]["Margin %"]) == 20


def test_nilai_stok_so_dari_hasil_terakhir():
    rows = [{"Session ID": "a", "Tanggal Hitung": "2026-12-28", "Cabang": "SULFAT", "Kode": "x", "Seharusnya": "10",
             "Harga Beli": "1000", "Timestamp": "2026-12-28 21:00:00"},
            {"Session ID": "b", "Tanggal Hitung": "2026-12-28", "Cabang": "SULFAT", "Kode": "x", "Seharusnya": "12",
             "Harga Beli": "1000", "Timestamp": "2026-12-28 21:30:00"},
            {"Session ID": "b", "Tanggal Hitung": "2026-12-28", "Cabang": "SULFAT", "Kode": "y", "Seharusnya": "-1",
             "Harga Beli": "500", "Timestamp": "2026-12-28 21:30:00"}]
    v = L.nilai_stok_so(rows, "SULFAT", "2026-12")
    assert v["Nilai"] == 12000 and v["Barang"] == 1
    assert L.nilai_stok_so(rows, "PIRANHA", "2026-12") is None


def beras(tanggal, jam, jumlah, hb, hj, trx_id="T"):
    return trx(f"{trx_id}{tanggal}{jam}", f"{tanggal} {jam}", "B5", "BERAS LAHAP 5KG", jumlah, hb, jumlah * hj, "beras", hj)


def unggah(rows, cabang="SULFAT"):
    g = L.gabung_file([(cabang, "f.xls", L.olah_laporan(rows))])
    return g, set(g["hari"])


def test_harga_dominan_per_hari_abaikan_ketikan_sekali():
    rows = [beras("2026-12-07", "07:00", 4, 79000, 81000), beras("2026-12-07", "09:00", 1, 79000, 70000),
            # harga sama banyak: yang terjual paling akhir dipakai
            beras("2026-12-08", "07:00", 2, 79000, 81000), beras("2026-12-08", "15:00", 2, 80000, 81000)]
    h = L.olah_laporan(rows)["harga"]
    assert h["2026-12-07"]["B5"] == (79000, 81000)
    assert h["2026-12-08"]["B5"] == (80000, 81000)


def test_beras_79_ke_80_senin_tercatat_sebagai_tambahan_modal():
    # minggu 30/11–06/12 harga beli 79.000, Senin 07/12 naik ke 80.000, harga jual tetap 81.000
    lalu = [beras(f"2026-12-0{d}", "08:00", 5, 79000, 81000) for d in range(1, 7)] + \
           [beras("2026-11-30", "08:00", 5, 79000, 81000)]
    g, hari = unggah(lalu)
    awal = L.harga_untuk_disimpan({}, g, hari, "2026-12-07 08:00:00")
    assert [(r["Tanggal"], r["Harga Beli"]) for r in awal] == [("2026-11-30", 79000)]   # hanya baris awal
    assert awal[0]["Qty per Minggu"] == 35.0 and awal[0]["Kategori"] == "beras"
    riwayat = L.riwayat_harga(awal)
    # unggah ulang file yang sama tidak menambah baris
    assert L.harga_untuk_disimpan(riwayat, g, hari, "2026-12-07 09:00:00") == []

    minggu_ini = [beras(f"2026-12-{d:02d}", "08:00", 5, 80000, 81000) for d in range(7, 14)]
    g, hari = unggah(minggu_ini)
    baru = L.harga_untuk_disimpan(riwayat, g, hari, "2026-12-14 08:00:00")
    assert [(r["Tanggal"], r["Harga Beli"], r["Harga Jual"]) for r in baru] == [("2026-12-07", 80000, 81000)]
    riwayat = L.riwayat_harga(awal + baru)

    u = L.perubahan_harga(riwayat, ["SULFAT"], date(2026, 12, 7), date(2026, 12, 13))
    assert len(u) == 1
    u = u[0]
    assert (u["HB Awal"], u["HB Akhir"], u["Sejak"]) == (79000, 80000, date(2026, 12, 7))
    assert (u["Untung Awal"], u["Untung Akhir"]) == (2000, 1000)
    # beras dikulak 2× seminggu: modal tambahan = stok 3,5 hari (17,5 sak) × 1.000, sekali saja;
    # dampak laba tetap per minggu
    assert u["Hari Stok"] == 3.5 and u["Tambah Modal"] == 17.5 * 1000 and u["Dampak Laba"] == -35 * 1000
    assert u["Tanda"] == "⚠️ harga jual belum ikut naik"
    s = L.ringkas_perubahan([u])
    assert s["Naik"] == 1 and s["Tanda"] == 1 and s["Tambah Modal"] == 17500
    # minggu sebelumnya tidak ada perubahan
    assert L.perubahan_harga(riwayat, ["SULFAT"], date(2026, 11, 30), date(2026, 12, 6)) == []

    # harga jual ikut naik 1.000 di hari Rabu: modal tetap bertambah, laba kembali utuh
    ikut = L.riwayat_harga(awal + baru + [dict(baru[0], Tanggal="2026-12-09", **{"Harga Jual": 82000})])
    u = L.perubahan_harga(ikut, ["SULFAT"], date(2026, 12, 7), date(2026, 12, 13))[0]
    assert u["Tambah Modal"] == 17500 and u["Dampak Laba"] == 0 and u["Tanda"] == ""
    assert u["Sejak"] == date(2026, 12, 7)   # tanggal harga BELI berubah


def test_tambah_modal_sekali_sebesar_stok_sekali_belanja():
    # owner 2027-01-01: tomat 5.000 -> 18.000, laku 79 kg/minggu. Sayur dibeli 2 hari sekali,
    # jadi modal tambahannya 79/7 x 2 x 13.000 sekali, bukan 79 x 13.000 tiap minggu.
    rows = [{"Cabang": "SULFAT", "Kode": "T", "Nama": "TOMAT", "Tanggal": "2026-11-28", "Harga Beli": "5000",
             "Harga Jual": "9000", "Qty per Minggu": "79", "Dicatat": "x"},   # baris lama tanpa Kategori
            {"Cabang": "SULFAT", "Kode": "T", "Nama": "TOMAT", "Tanggal": "2026-12-30", "Harga Beli": "18000",
             "Harga Jual": "23000", "Qty per Minggu": "79", "Dicatat": "x", "Kategori": "Sayuran"},
            {"Cabang": "SULFAT", "Kode": "G", "Nama": "GULA", "Tanggal": "2026-11-28", "Harga Beli": "16500",
             "Harga Jual": "17500", "Qty per Minggu": "70", "Dicatat": "x", "Kategori": "penyedap makanan"},
            {"Cabang": "SULFAT", "Kode": "G", "Nama": "GULA", "Tanggal": "2026-12-28", "Harga Beli": "16000",
             "Harga Jual": "17000", "Qty per Minggu": "70", "Dicatat": "x"}]
    u = {x["Kode"]: x for x in L.perubahan_harga(L.riwayat_harga(rows), ["SULFAT"], date(2026, 12, 1), date(2026, 12, 31))}
    assert u["T"]["Hari Stok"] == 2 and round(u["T"]["Tambah Modal"]) == round(79 / 7 * 2 * 13000)
    # kategori lain tetap seminggu; baris terakhir tanpa kategori memakai yang tercatat sebelumnya
    assert u["G"]["Hari Stok"] == 7 and u["G"]["Tambah Modal"] == -70 * 500
    assert L.hari_stok("beras") == 3.5 and L.hari_stok("") == 7 and L.hari_stok(None) == 7
    # harga gula turun: uangnya lepas dan menambah yang bisa ditabung
    t = L.ringkas_perubahan(list(u.values()))["Tambah Modal"]
    assert L.bisa_ditabung({"Laba Bersih": 1_000_000}, t) == 700_000 - t


def test_riwayat_unggahan_beririsan_dan_tidak_berurutan():
    # file pertama diunduh sebelum tutup: 03/12 tercatat masih 79.000
    a = [beras("2026-12-01", "08:00", 5, 79000, 81000), beras("2026-12-03", "08:00", 1, 79000, 81000)]
    g, hari = unggah(a)
    r1 = L.harga_untuk_disimpan({}, g, hari, "2026-12-04 08:00:00")
    # file lengkap: 03/12 sebenarnya sudah 80.000 → hari itu dikoreksi
    b = a + [beras("2026-12-03", "15:00", 6, 80000, 82000)]
    g, hari = unggah(b)
    r2 = L.harga_untuk_disimpan(L.riwayat_harga(r1), g, hari, "2026-12-04 09:00:00")
    assert [(r["Tanggal"], r["Harga Beli"]) for r in r2] == [("2026-12-03", 80000)]
    # minggu sebelumnya diunggah belakangan, harganya sama dengan 01/12: tidak ada perubahan baru
    c = [beras("2026-11-25", "08:00", 5, 78000, 80000), beras("2026-11-28", "08:00", 5, 79000, 81000)]
    g, hari = unggah(c)
    r3 = L.harga_untuk_disimpan(L.riwayat_harga(r1 + r2), g, hari, "2026-12-05 08:00:00")
    assert [(r["Tanggal"], r["Harga Beli"]) for r in r3] == [("2026-11-25", 78000), ("2026-11-28", 79000)]
    ev = L.riwayat_harga(r1 + r2 + r3)[("SULFAT", "B5")]
    # 01/12 sama dengan 28/11, jadi tidak dihitung sebagai perubahan
    assert [(e["Tanggal"].isoformat(), e["HB"]) for e in ev] == [
        ("2026-11-25", 78000), ("2026-11-28", 79000), ("2026-12-03", 80000)]


def test_harga_beli_beku_hanya_kalau_riwayat_cukup_panjang():
    rows = [{"Cabang": "SULFAT", "Kode": "K", "Nama": "BERAS LAHAP KG AN", "Tanggal": "2026-10-01",
             "Harga Beli": "15500", "Harga Jual": "16500", "Qty per Minggu": "190", "Dicatat": "x"},
            {"Cabang": "SULFAT", "Kode": "T", "Nama": "tomat", "Tanggal": "2026-10-01",
             "Harga Beli": "8000", "Harga Jual": "10000", "Qty per Minggu": "60", "Dicatat": "x"},
            {"Cabang": "SULFAT", "Kode": "T", "Nama": "tomat", "Tanggal": "2026-11-20",
             "Harga Beli": "9000", "Harga Jual": "11000", "Qty per Minggu": "60", "Dicatat": "x"}]
    r = L.riwayat_harga(rows)
    assert L.harga_beli_beku(r, "SULFAT", date(2026, 11, 1)) is None          # baru 4 minggu
    b = L.harga_beli_beku(r, "SULFAT", date(2026, 11, 30))
    assert [x["Nama"] for x in b] == ["BERAS LAHAP KG AN"] and b[0]["Dari Awal"]
    assert L.harga_beli_beku(r, "PIRANHA", date(2026, 11, 30)) is None


def test_dipindahkan_senin_operasional_dan_70_persen_laba():
    total = {"Biaya Operasional": 9_300_000, "Laba Bersih": 7_500_000, "Laba Kotor": 19_200_000,
             "Dilaporkan": 155_000_000, "Tidak Dilaporkan": 1_800_000, "Laci Keluar": 50_000_000}
    a = L.boleh_diambil(total)
    assert a["Operasional"] == 9_300_000 and a["Cadangan"] == 5_250_000 and a["Jumlah"] == 14_550_000
    assert round(a["Persen Margin"]) == 76
    # penjualan 19.30–20.00 diterima owner langsung: ikut uang masuk
    assert a["Setoran"] == 105_000_000 and a["Uang Masuk"] == 106_800_000
    assert a["Untuk Belanja"] == 106_800_000 - 14_550_000
    # harga beli naik Rp978 rb per minggu: cadangan dikurangi sebesar itu
    assert L.boleh_diambil(total, tambah_modal=978_000)["Cadangan"] == 5_250_000 - 978_000
    # harga turun: uang yang lepas menambah cadangan; minggu rugi = tanpa cadangan
    assert L.boleh_diambil(total, tambah_modal=-500_000)["Cadangan"] == 5_750_000
    rugi = dict(total, **{"Laba Bersih": -1_000_000})
    assert L.boleh_diambil(rugi)["Cadangan"] == 0 and L.boleh_diambil(rugi)["Operasional"] == 9_300_000


def test_bisa_ditabung_tetap_ditulis_kalau_minus():
    t = L.tabungan([
        {"Laba Bersih": 8_700_000, "Tambah Modal": 3_300_000, "Pribadi": 0, "Peralatan": 0},
        # harga beli turun menambah; uang pribadi lebih besar dari yang bisa ditabung
        {"Laba Bersih": 9_500_000, "Tambah Modal": -1_300_000, "Pribadi": 25_200_000, "Peralatan": 0},
        # minggu rugi: bisa ditabung minus, tidak dibatasi 0
        {"Laba Bersih": -1_000_000, "Tambah Modal": 0, "Pribadi": 0, "Peralatan": 4_160_000},
    ])
    assert round(t[0]["Bisa Ditabung"]) == 2_790_000 and t[0]["Sisa"] == t[0]["Bisa Ditabung"]
    assert t[1]["Kenaikan Modal"] == -1_300_000 and round(t[1]["Bisa Ditabung"]) == 7_950_000
    assert round(t[1]["Sisa"]) == 7_950_000 - 25_200_000
    assert round(t[2]["Bisa Ditabung"]) == -700_000 and round(t[2]["Sisa"]) == -4_860_000
    assert round(t[2]["Dijumlah"]) == 2_790_000 + 7_950_000 - 25_200_000 - 700_000 - 4_160_000
    # kantong cadangan yang dipindahkan Senin tetap tidak pernah minus
    assert L.boleh_diambil({"Biaya Operasional": 0, "Laba Bersih": -1_000_000, "Laba Kotor": 0, "Dilaporkan": 0,
                            "Tidak Dilaporkan": 0, "Laci Keluar": 0})["Cadangan"] == 0


def test_perkiraan_laba_per_cabang_per_hari():
    rk = {"SULFAT": {"Hari KP": list(range(13)), "Laba Bersih": 2_600_000},
          "PIRANHA": {"Hari KP": list(range(10)), "Laba Bersih": 1_000_000}}
    assert L.perkiraan_laba(rk, ["SULFAT", "PIRANHA"], 31) == 2_600_000 / 13 * 31 + 1_000_000 / 10 * 31
    assert L.perkiraan_laba({"SULFAT": {"Hari KP": [], "Laba Bersih": 0.0}}, ["SULFAT"], 31) is None


def test_saldo_kantong_cadangan_dibanding_seharusnya():
    # saldo per tutup toko hari Minggu (13/12 dan 20/12)
    rows = [
        {"Tanggal": "2026-12-13", "Tunai": "5000000", "Rekening": "20000000", "Cadangan": "",
         "Dicatat": "2026-12-13 21:00:00"},
        # isian cadangan saja tidak menimpa tunai + rekening tanggal yang sama
        {"Tanggal": "2026-12-13", "Tunai": "", "Rekening": "", "Cadangan": "0", "Dicatat": "2026-12-13 21:05:00"},
        {"Tanggal": "2026-12-20", "Tunai": "4000000", "Rekening": "22000000", "Cadangan": "2500000",
         "Dicatat": "2026-12-20 21:00:00"},
    ]
    assert L.saldo_per_tanggal(rows) == {"2026-12-13": 25_000_000, "2026-12-20": 26_000_000}
    cad = L.saldo_cadangan(rows)
    assert cad == {"2026-12-13": 0, "2026-12-20": 2_500_000}
    minggu = [{"Sampai": date(2026, 12, 13), "Bisa Ditabung": 2_790_000},
              {"Sampai": date(2026, 12, 20), "Bisa Ditabung": 3_000_000}]
    keluar = L.keluar_tabungan([ops("2026-12-13", "SULFAT", "Pribadi", 1_000_000, "x"),
                                ops("2026-12-16", "SULFAT", "Pribadi", 500_000, "y"),
                                ops("2026-12-16", "SULFAT", "Plastik", 900_000)])
    assert [k[2] for k in keluar] == [1_000_000, 500_000]
    b = L.banding_cadangan(cad, minggu, keluar)
    # 7–13 Des dipindahkan Senin 14/12: sesudah saldo pertama, ikut. 14–20 Des baru dipindahkan Senin 21/12,
    # sesudah saldo terakhir. Uang pribadi 13/12 sudah ada di saldo 13/12, jadi tidak dihitung lagi.
    assert b["Masuk"] == 2_790_000 and b["Keluar"] == 500_000 and b["Seharusnya"] == 2_290_000
    assert b["Selisih"] == 210_000
    assert L.banding_cadangan({}, minggu, keluar) is None



def test_tabungan_per_bulan_minggu_1_2_3():
    # minggu yang melewati dua bulan ikut bulan yang kebagian hari lebih banyak (bulan hari Kamisnya)
    assert L.minggu_ke(date(2026, 11, 30)) == ("2026-12", 1)
    assert L.minggu_ke(date(2026, 12, 28)) == ("2026-12", 5)
    assert L.minggu_ke(date(2026, 10, 26)) == ("2026-10", 5)
    assert L.minggu_ke(date(2026, 11, 2)) == ("2026-11", 1)
    assert L.minggu_ke(date(2026, 9, 28)) == ("2026-10", 1)
    assert len(L.minggu_bulan("2026-11")) == 4 and len(L.minggu_bulan("2026-12")) == 5
    assert L.minggu_bulan("2026-12")[0] == date(2026, 11, 30)
    minggu = L.tabungan([
        {"Dari": date(2026, 10, 26), "Laba Bersih": 10_000_000, "Tambah Modal": 0, "Pribadi": 16_800_000,
         "Peralatan": 0},
        {"Dari": date(2026, 11, 2), "Laba Bersih": 5_000_000, "Tambah Modal": 500_000, "Pribadi": 0, "Peralatan": 0},
        {"Dari": date(2026, 11, 9), "Laba Bersih": 4_000_000, "Tambah Modal": 0, "Pribadi": 0, "Peralatan": 0,
         "Lengkap": False},
        {"Dari": date(2026, 11, 30), "Laba Bersih": 8_000_000, "Tambah Modal": 3_600_000, "Pribadi": 0,
         "Peralatan": 0},
    ])
    b = L.tabungan_per_bulan(minggu)
    assert [x["Bulan"] for x in b] == ["2026-12", "2026-11", "2026-10"]
    des, nov, okt = b
    assert round(des["Minggu"][1]) == 2_000_000 and round(des["Total"]) == 2_000_000
    assert round(nov["Minggu"][1]) == 3_000_000 and round(nov["Minggu"][2]) == 2_800_000
    assert round(nov["Total"]) == 5_800_000 and nov["Lengkap"][2] is False
    assert round(okt["Minggu"][5]) == 7_000_000 and round(okt["Sisa"]) == 7_000_000 - 16_800_000


if __name__ == "__main__":
    lulus = 0
    for nama, fn in list(globals().items()):
        if nama.startswith("test_") and callable(fn):
            fn()
            print("ok ", nama)
            lulus += 1
    print(f"\n{lulus} tes lulus")
