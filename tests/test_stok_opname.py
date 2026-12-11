"""
Uji hitungan Stok Opname (stok_opname.py). Tanpa Streamlit/Google Sheets.

Jalankan:
    python3 tests/test_stok_opname.py   (tanpa pytest)
    pytest tests/                        (kalau pytest terpasang)
"""

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import stok_opname as SO  # noqa: E402


def w(jam: str, tanggal: str = "2026-12-28") -> datetime:
    return datetime.strptime(f"{tanggal} {jam}", "%Y-%m-%d %H:%M")


def entri(kode, lokasi, jumlah, jam, tanggal="2026-12-28", cabang="SULFAT", nama=None):
    return {"Tanggal": tanggal, "Cabang": cabang, "Kode": kode, "Nama": nama or kode, "Lokasi": lokasi,
            "Jumlah": str(jumlah), "Timestamp": f"{tanggal} {jam}:00", "Petugas": "Asha"}


def test_angka_hitung_angka_dan_dus():
    assert SO.angka_hitung("30") == 30
    assert SO.angka_hitung("2x24+6") == 54
    assert SO.angka_hitung(" 2 × 24 + 6 ") == 54
    assert SO.angka_hitung("2*24") == 48
    assert SO.angka_hitung("0") == 0
    assert SO.angka_hitung("") is None and SO.angka_hitung(None) is None
    for salah in ("abc", "2x", "+5", "3-1", "1,5"):
        try:
            SO.angka_hitung(salah)
        except ValueError:
            continue
        raise AssertionError(f"{salah!r} seharusnya ditolak")


def test_ditimbang_bukan_beras_karung():
    for kemasan in ("BERAS LAHAP 5KG", "beras lahap 25kg", "TEPUNG PAYUNG 1KG", "GULA PASIR 1/2 KG",
                    "inaco nata de coco ember 1kg", "Beras lahap 10 kg"):
        assert not SO.ditimbang(kemasan), kemasan
    for timbang in ("GULA PASIR KG AN", "kunci kg an", "KRUPUK MENTAH KGAN", "telur kiloan", "kacang per kg"):
        assert SO.ditimbang(timbang), timbang


def test_alasan_dilewati():
    assert SO.alasan_dilewati({"Nama": "bayam", "Kategori": "sayuran"}) == "kategori sayuran"
    assert SO.alasan_dilewati({"Nama": "jamu", "Kategori": "Titipan"}) == "kategori titipan"
    assert SO.alasan_dilewati({"Nama": "GULA PASIR KG AN", "Kategori": "gula"}) == "dijual per kg"
    assert SO.alasan_dilewati({"Nama": "kaos", "Kategori": "x", "Tipe": "Varian"}) == "tipe varian"
    assert SO.alasan_dilewati({"Nama": "biaya admin", "Kategori": ""}) == "bukan barang"
    assert SO.alasan_dilewati({"Nama": "indomie goreng", "Kategori": "mie", "Tipe": "Default"}) is None
    assert SO.alasan_dilewati({"Nama": "TEPUNG PAYUNG 1KG", "Kategori": "tepung"}) is None
    # dikecualikan owner 2026-12-10
    for kategori in ("aice", "biji bijian", "bumbu pecel", "frozen", "ikan asin", "kerupuk", "media tanam"):
        assert SO.alasan_dilewati({"Nama": "x", "Kategori": kategori}) == f"kategori {kategori.lower()}"
    # beras dihitung lagi sejak 2026-12-11, kecuali kiloan yang ditimbang
    for kemasan in ("BERAS LAHAP 5KG", "beras lahap 25kg", "beras lombok 5kg"):
        assert SO.alasan_dilewati({"Nama": kemasan, "Kategori": "beras", "Tipe": "Default"}) is None, kemasan
    assert SO.alasan_dilewati({"Nama": "BERAS LAHAP KG AN", "Kategori": "beras"}) == "dijual per kg"


def test_bersih_kode():
    assert SO.bersih_kode(8997011931565.0) == "8997011931565"
    assert SO.bersih_kode("0000000000012") == "0000000000012"
    assert SO.bersih_kode("123.0") == "123"
    assert SO.bersih_kode(" geprek ") == "geprek"
    assert SO.bersih_kode(None) == ""


def test_nama_file_cabang_dan_jam_export():
    assert SO.cabang_dari_nama_file("DATA_BARANG_1647357_2026-12-28 20_31_05.xls") == "SULFAT"
    assert SO.cabang_dari_nama_file("Laporan_2577435_28_12_2026_28_12_2026.xls") == "PIRANHA"
    assert SO.cabang_dari_nama_file("barang.xls") is None
    assert SO.waktu_export("DATA_BARANG_1647357_2026-12-28 20_31_05.xls") == datetime(2026, 12, 28, 20, 31, 5)
    assert SO.waktu_export("barang.xls") is None


def test_hitungan_gudang_tambah_rak_angka_terakhir_dipakai():
    e = [
        entri("marinasi", SO.LOKASI_GUDANG, 30, "13:00"),
        entri("marinasi", SO.LOKASI_RAK, 9, "13:15"),
        entri("marinasi", SO.LOKASI_RAK, 10, "13:20"),     # dihitung lagi: ini yang berlaku
        entri("kecap", SO.LOKASI_RAK, 0, "13:25"),          # rak kosong, tidak ada di gudang
        entri("saos", SO.LOKASI_GUDANG, 12, "13:05"),       # rak belum dihitung: belum terhitung
        entri("marinasi", SO.LOKASI_RAK, 99, "13:20", cabang="PIRANHA"),
        entri("marinasi", SO.LOKASI_RAK, 99, "13:20", tanggal="2026-12-27"),
    ]
    h = SO.hitungan_per_produk(e, "SULFAT", "2026-12-28")
    assert set(h) == {"marinasi", "kecap"}
    assert (h["marinasi"]["Gudang"], h["marinasi"]["Rak"], h["marinasi"]["Total"]) == (30, 10, 40)
    assert h["marinasi"]["Jam"] == "2026-12-28 13:20:00" and not h["marinasi"]["Gudang sesudah rak"]
    assert h["kecap"]["Total"] == 0


def test_contoh_owner_marinasi_terjual_sesudah_dihitung():
    # gudang 30 + rak 10 = 40 jam 13.20; terjual 1 sebelumnya (sudah tidak di rak)
    # dan 3 sesudahnya sampai tutup -> seharusnya 37 saat Export Barang 20.30
    hitungan = SO.hitungan_per_produk(
        [entri("marinasi", SO.LOKASI_GUDANG, 30, "13:00"), entri("marinasi", SO.LOKASI_RAK, 10, "13:20")],
        "SULFAT", "2026-12-28")
    jual = SO.penjualan_per_kode([
        {"Timestamp": w("12:00"), "Kode": "marinasi", "Jumlah": 1},
        {"Timestamp": w("15:00"), "Kode": "marinasi", "Jumlah": 2},
        {"Timestamp": w("19:40"), "Kode": "marinasi", "Jumlah": 1},
        {"Timestamp": w("20:45"), "Kode": "marinasi", "Jumlah": 5},   # sesudah export: tidak dihitung
    ])
    cocok = SO.bandingkan(hitungan, jual, {"marinasi": {"Stok": 37, "Harga Beli": 9000}}, w("20:30"))
    assert cocok[0]["Terjual Sesudah"] == 3 and cocok[0]["Seharusnya"] == 37
    assert cocok[0]["Selisih"] == 0 and cocok[0]["Status"] == SO.STATUS_COCOK

    kurang = SO.bandingkan(hitungan, jual, {"marinasi": {"Stok": 45, "Harga Beli": 9000}}, w("20:30"))
    assert kurang[0]["Selisih"] == -8 and kurang[0]["Selisih Rp"] == -72000
    assert kurang[0]["Status"] == SO.STATUS_ULANG


def test_export_sebelum_hitung_penjualan_di_antaranya_ditambahkan():
    # stok KP diunduh 12.00 = 42; terjual 2 sebelum dihitung 13.20 (40) -> saat 12.00 ada 42
    jual = [(w("12:30"), 2), (w("14:00"), 1)]
    assert SO.koreksi_penjualan(jual, w("13:20"), w("12:00")) == -2
    assert SO.koreksi_penjualan(jual, w("13:20"), w("20:30")) == 1


def test_diproses_4_hari_kemudian_penjualan_semua_hari_dikurangkan():
    # marinasi dihitung 10/12 jam 13.20 (40); Export Barang diunduh 14/12 jam 20.30
    jual = [(w("15:00", "2026-12-10"), 3), (w("09:00", "2026-12-12"), 5), (w("19:00", "2026-12-14"), 2),
            (w("21:00", "2026-12-14"), 9)]          # sesudah export: tidak ikut
    assert SO.koreksi_penjualan(jual, w("13:20", "2026-12-10"), w("20:30", "2026-12-14")) == 10
    # laporan hanya 10 dan 12-14: tanggal 11 bolong
    from datetime import date
    ada = {date(2026, 12, 10), date(2026, 12, 12), date(2026, 12, 13), date(2026, 12, 14)}
    assert SO.tanggal_tanpa_transaksi(ada, date(2026, 12, 10), date(2026, 12, 14)) == [date(2026, 12, 11)]
    assert SO.tanggal_tanpa_transaksi(ada, date(2026, 12, 12), date(2026, 12, 14)) == []


def test_status_hitung_ulang_lalu_unggah_ambang_dan_tidak_ada():
    hitungan = {
        "a": {"Kode": "a", "Nama": "A", "Gudang": 0, "Rak": 5, "Total": 5, "Jam": "2026-12-28 13:00:00"},
        "b": {"Kode": "b", "Nama": "B", "Gudang": 0, "Rak": 5, "Total": 5, "Jam": "2026-12-28 13:00:00"},
        "c": {"Kode": "c", "Nama": "C", "Gudang": 0, "Rak": 5, "Total": 5, "Jam": "2026-12-28 13:00:00"},
        "d": {"Kode": "d", "Nama": "D", "Gudang": 0, "Rak": 1, "Total": 1, "Jam": "2026-12-28 13:00:00"},
        "x": {"Kode": "x", "Nama": "X", "Gudang": 0, "Rak": 1, "Total": 1, "Jam": "2026-12-28 13:00:00"},
    }
    stok = {"a": {"Stok": 7, "Harga Beli": 10000},   # selisih -20.000: hitung ulang
            "b": {"Stok": 7, "Harga Beli": 10000},   # sudah dihitung ulang: unggah
            "c": {"Stok": 6, "Harga Beli": 500},     # -500 < ambang 1.000: langsung unggah
            "d": {"Stok": 0, "Harga Beli": 1000}}    # terjual 3 sesudah dihitung 1: minus
    jual = {"d": [(w("14:00"), 3)]}
    hasil = {b["Kode"]: b for b in SO.bandingkan(hitungan, jual, stok, w("20:30"), ambang_rp=1000,
                                                  hitung_ulang_sebelumnya={"b", "d"})}
    assert hasil["a"]["Status"] == SO.STATUS_ULANG
    assert hasil["b"]["Status"] == SO.STATUS_UNGGAH and hasil["b"]["Seharusnya"] == 5
    assert hasil["c"]["Status"] == SO.STATUS_UNGGAH
    assert hasil["d"]["Status"] == SO.STATUS_PERIKSA and hasil["d"]["Seharusnya"] == -2
    assert hasil["x"]["Status"] == SO.STATUS_TIDAK_ADA


def hasil(kode, status, tanggal, sesi, ts):
    return {"Session ID": sesi, "Tanggal Hitung": tanggal, "Cabang": "SULFAT", "Kode": kode,
            "Status": status, "Timestamp": ts}


def test_proses_ulang_tanggal_sama_menggantikan_dan_daftar_hitung_ulang():
    rows = [
        hasil("a", SO.STATUS_ULANG, "2026-12-27", "s1", "2026-12-27 21:00:00"),
        hasil("b", SO.STATUS_ULANG, "2026-12-27", "s1", "2026-12-27 21:00:00"),
        # proses ulang tanggal 27 jam 21.30: a ternyata cocok, b tetap hitung ulang
        hasil("a", SO.STATUS_COCOK, "2026-12-27", "s2", "2026-12-27 21:30:00"),
        hasil("b", SO.STATUS_ULANG, "2026-12-27", "s2", "2026-12-27 21:30:00"),
        hasil("c", SO.STATUS_ULANG, "2026-12-27", "s2", "2026-12-27 21:30:00"),
        hasil("d", SO.STATUS_ULANG, "2026-12-10", "s0", "2026-12-10 21:00:00"),   # terlalu lama
    ]
    assert set(SO.menunggu_hitung_ulang(rows, "SULFAT", "2026-12-28")) == {"b", "c"}
    # c sudah dihitung ulang tanggal 28 tapi belum diproses: tanggal 29 tidak diminta lagi
    e = [entri("c", SO.LOKASI_RAK, 4, "13:00", tanggal="2026-12-28")]
    assert set(SO.perlu_hitung_ulang(rows, e, "SULFAT", "2026-12-29")) == {"b"}
    # pada hari hitung ulangnya sendiri, c tetap tampil (petugas melihat progres per lokasi)
    assert set(SO.perlu_hitung_ulang(rows, e, "SULFAT", "2026-12-28")) == {"b", "c"}


def test_tanggal_hitung_untuk_dipilih_owner():
    e = [
        # 24/12: marinasi saja, belum diproses
        entri("a", SO.LOKASI_GUDANG, 12, "13:00", tanggal="2026-12-24"),
        entri("a", SO.LOKASI_RAK, 5, "13:10", tanggal="2026-12-24"),
        entri("b", SO.LOKASI_RAK, 3, "13:15", tanggal="2026-12-24"),
        entri("b", SO.LOKASI_RAK, 4, "13:20", tanggal="2026-12-24"),   # hitung ulang = barang yang sama
        # 27/12: diproses 21.00, lalu ada yang menghitung lagi 21.30
        entri("c", SO.LOKASI_RAK, 2, "10:00", tanggal="2026-12-27"),
        entri("d", SO.LOKASI_RAK, 1, "21:30", tanggal="2026-12-27"),
        # 28/12: diproses sesudah hitungan terakhir; 26/12: gudang saja
        entri("e", SO.LOKASI_RAK, 7, "14:00", tanggal="2026-12-28"),
        entri("f", SO.LOKASI_GUDANG, 9, "15:00", tanggal="2026-12-26"),
        entri("g", SO.LOKASI_RAK, 1, "09:00", tanggal="2026-12-28", cabang="PIRANHA"),
    ]
    rows = [hasil("c", SO.STATUS_COCOK, "2026-12-27", "s1", "2026-12-27 21:00:00"),
            hasil("e", SO.STATUS_COCOK, "2026-12-28", "s2", "2026-12-28 20:45:00"),
            hasil("g", SO.STATUS_COCOK, "2026-12-24", "s3", "2026-12-24 20:00:00") | {"Cabang": "PIRANHA"}]
    t = SO.tanggal_hitung(e, rows, "SULFAT")
    assert [x["Tanggal"] for x in t] == ["2026-12-28", "2026-12-27", "2026-12-26", "2026-12-24"]
    per = {x["Tanggal"]: x for x in t}
    assert per["2026-12-24"]["Barang"] == 2 and per["2026-12-24"]["Diproses"] is None
    assert per["2026-12-27"]["Diproses"] == "2026-12-27 21:00:00" and per["2026-12-27"]["Hitungan baru"]
    assert per["2026-12-28"]["Barang"] == 1 and not per["2026-12-28"]["Hitungan baru"]
    assert per["2026-12-26"]["Barang"] == 0
    assert SO.tanggal_hitung(e, rows, "PIRANHA")[0]["Barang"] == 1


def test_rentang_laporan_dari_tanggal_hitung_sampai_export():
    from datetime import date

    # belum ada Export Barang: dianggap diproses hari ini
    assert SO.rentang_laporan(date(2026, 12, 8), None, date(2026, 12, 11)) == (date(2026, 12, 8), date(2026, 12, 11))
    assert SO.rentang_laporan(date(2026, 12, 11), None, date(2026, 12, 11)) == (date(2026, 12, 11),) * 2
    # Export Barang yang sudah diunggah menentukan ujungnya
    assert SO.rentang_laporan(date(2026, 12, 8), w("20:30", "2026-12-10"), date(2026, 12, 11)) == \
        (date(2026, 12, 8), date(2026, 12, 10))


def test_file_kasir_pintar_format_dan_kode_teks():
    import xlrd

    rows = [{"Kode": "0000000000012", "Nama": "DESAKU KUNYIT 12X7,5", "Kategori": "bumbu", "Tersedia Fisik": 37},
            {"Kode": "8997011931565", "Nama": "kecap: manis 'asli'", "Tersedia Fisik": 4.0},
            {"Kode": "geprek", "Nama": "indomie goreng ayam geprek", "Tersedia Fisik": 0}]
    (isi,) = SO.file_kasir_pintar(rows)
    book = xlrd.open_workbook(file_contents=isi)
    assert book.sheet_names() == ["stok_opname"]          # sama dengan "Unduh format" Kasir Pintar
    sh = book.sheet_by_index(0)
    assert [sh.cell_value(0, c) for c in range(sh.ncols)] == SO.KOLOM_KP
    # seperti file Kasir Pintar sendiri: berawalan 0 / huruf = teks, barcode angka = angka
    assert sh.cell_value(1, 0) == "0000000000012" and sh.cell_type(1, 0) == xlrd.XL_CELL_TEXT
    assert sh.cell_value(2, 0) == 8997011931565 and sh.cell_type(2, 0) == xlrd.XL_CELL_NUMBER
    assert sh.cell_value(3, 0) == "geprek" and sh.cell_type(3, 0) == xlrd.XL_CELL_TEXT
    assert sh.cell_value(1, 1) == "DESAKU KUNYIT 12X7 5" and sh.cell_value(1, 7) == 37
    assert sh.cell_value(1, 6) == "default"
    assert sh.cell_value(2, 1) == "kecap manis asli" and sh.cell_value(2, 7) == 4
    assert sh.cell_value(3, 7) == 0

    banyak = [{"Kode": str(i), "Nama": "x", "Tersedia Fisik": 1} for i in range(2001)]
    assert len(SO.file_kasir_pintar(banyak)) == 3


def test_baca_export_barang_dari_file_kasir_pintar():
    import xlwt

    wb = xlwt.Workbook()
    sh = wb.add_sheet("barang")
    judul = ["alasan_gagal", "kode_barang_edit", "nama_barang_edit", "harga_beli_edit", "stok_edit",
             "letak_rak", "kategori", "tipe_barang"]
    for c, j in enumerate(judul):
        sh.write(0, c, j)
        sh.write(1, c, "petunjuk")
    sh.write(2, 1, "0000000000012"); sh.write(2, 2, "RAGI TAPE"); sh.write(2, 3, 11200.0)
    sh.write(2, 4, 8.0); sh.write(2, 6, "Bumbu"); sh.write(2, 7, "Default")
    sh.write(3, 1, 8997011931565.0); sh.write(3, 2, "DESAKU KUNYIT"); sh.write(3, 4, 3.0)
    import io
    buf = io.BytesIO()
    wb.save(buf)
    b = SO.baca_export_barang(buf.getvalue())
    assert b[0] == {"Kode": "0000000000012", "Nama": "RAGI TAPE", "Kategori": "bumbu", "Harga Beli": 11200.0,
                    "Stok": 8.0, "Letak Rak": "", "Tipe": "Default"}
    assert b[1]["Kode"] == "8997011931565"


def test_jenis_file_dikenali_dari_sheet():
    import io

    import xlwt

    def buat(*sheet):
        wb = xlwt.Workbook()
        for s in sheet:
            wb.add_sheet(s).write(0, 0, "x")
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    assert SO.jenis_file(buat("barang")) == SO.FILE_EXPORT_BARANG
    assert SO.jenis_file(buat("Barang", "TransaksiBarang")) == SO.FILE_LAPORAN   # laporan juga punya "Barang"
    assert SO.jenis_file(buat("stok_opname")) == SO.FILE_FORMAT_SO
    assert SO.jenis_file(buat("lain")) is None
    assert SO.jenis_file(b"bukan excel") is None
    assert "DATA_BARANG" in SO.pesan_salah_file(SO.FILE_FORMAT_SO, SO.FILE_EXPORT_BARANG)
    assert "Laporan_" in SO.pesan_salah_file(SO.FILE_FORMAT_SO, SO.FILE_LAPORAN)


if __name__ == "__main__":
    lulus = 0
    for nama, fn in list(globals().items()):
        if nama.startswith("test_") and callable(fn):
            fn()
            lulus += 1
            print(f"ok  {nama}")
    print(f"\n{lulus} tes lulus")
