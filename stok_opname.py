"""
Hitungan Stok Opname (halaman views/stok_opname.py). Fungsi murni, tanpa
Streamlit/Google Sheets, supaya bisa diuji (tests/test_stok_opname.py).

Alurnya (keputusan owner 2026-12-10: tidak ada lembur, semua di jam kerja):
  * Petugas menghitung saat toko tetap buka. Per kategori: gudang lantai 2
    dulu, lalu langsung rak lantai 1. Aplikasi mencatat jam tiap simpan.
  * Malam, owner mengunggah Export Barang (stok Kasir Pintar saat diunduh)
    dan laporan transaksi hari itu. Penjualan di antara jam hitung dan jam
    Export Barang dikoreksi:
        seharusnya = gudang + rak − terjual sesudah jam hitung rak
    lalu dibandingkan dengan stok Kasir Pintar.
  * Yang selisih dihitung ulang besok. Hanya yang tetap selisih yang masuk
    file Stok Opname > Import Excel di Kasir Pintar.

Kenapa koreksi penjualan, bukan toko ditutup: dulu petugas mengedit stok
produk satu per satu tepat setelah menghitungnya, supaya penjualan tidak
sempat mengubah angkanya. Dengan jam hitung tercatat, penjualan sesudahnya
bisa dikurangkan belakangan dari laporan transaksi Kasir Pintar.
"""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Optional

LOKASI_GUDANG = "Gudang"
LOKASI_RAK = "Rak"

STATUS_COCOK = "Cocok"
STATUS_ULANG = "Hitung ulang"
STATUS_UNGGAH = "Unggah ke Kasir Pintar"
STATUS_PERIKSA = "Periksa manual"
STATUS_TIDAK_ADA = "Tidak ada di Kasir Pintar"

# ID akun Kasir Pintar per cabang; muncul di nama file export
# (DATA_BARANG_1647357_..., Laporan_2577435_...). Dipakai untuk menolak file
# cabang lain yang terunggah ke cabang yang salah.
KP_ID = {"1647357": "SULFAT", "2577435": "PIRANHA"}

# Tidak dihitung per biji: barang segar, titipan (dihitung bersama supplier di
# Kartu Konsinyasi), kantong/kemasan toko. Stoknya di Kasir Pintar memang
# tidak dipakai (mis. jeruk nipis tercatat 618 juta).
# Baris kedua: dikecualikan atas permintaan owner 2026-12-10, jadi kalau selisih
# stok frozen dll. perlu dikejar, kontrolnya di luar halaman ini.
# Beras dihitung lagi sejak 2026-12-11 (permintaan owner): 16% (SULFAT) dan
# 21% (PIRANHA) dari modal terjual Sep–Nov. Yang ikut beras kemasan/karung
# (11% dan 17%); beras kiloan (3–4%) tetap lewat karena ditimbang.
KATEGORI_DILEWATI = {"sayuran", "buah", "titipan", "pembungkus", "lauk", "roti", "ikan laut",
                     "aice", "biji bijian", "bumbu pecel", "frozen", "ikan asin", "kerupuk",
                     "media tanam"}

# Format Import Excel Stok Opname Kasir Pintar (dari "Unduh format" di menu
# Database > Stok Opname). Wajib: kode_barang & tersedia_fisik; maksimal 1000
# barang per file; tidak boleh ada karakter , : ; '
KOLOM_KP = ["kode_barang", "nama_barang", "berat_dan_satuan", "letak_rak",
            "keterangan", "kategori", "tipe_barang", "tersedia_fisik"]
MAKS_BARIS_KP = 1000


def angka(v, bawaan=0.0) -> float:
    """Angka dari sel sheet/xls yang bisa berupa teks ("1500", "-8", "")."""
    try:
        return float(str(v).replace(",", ".")) if str(v).strip() != "" else bawaan
    except ValueError:
        return bawaan


def bersih_kode(v) -> str:
    """Kode barang sebagai teks yang sama di semua file. Barcode yang tersimpan
    sebagai angka terbaca 8992696521834.0; kode berawalan nol tersimpan
    sebagai teks di file Kasir Pintar, jadi nolnya tidak hilang."""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    k = str(v if v is not None else "").strip()
    return k[:-2] if re.fullmatch(r"\d+\.0", k) else k


def ditimbang(nama: str) -> bool:
    """Dijual per kg (ditimbang), jadi tidak dihitung per biji.

    Sengaja TIDAK memakai olshopin_sync.is_kg: aturan itu menganggap "BERAS
    LAHAP 5KG" dan "TEPUNG PAYUNG 1KG" sebagai kg, padahal di sini keduanya
    barang kemasan yang justru harus dihitung (beras karung termasuk barang
    paling bernilai). Yang ditimbang ditandai "kg an"/"kiloan"/"per kg"."""
    n = re.sub(r"\s+", " ", str(nama).lower())
    return bool(re.search(r"\bkg\s*an\b|\bkgan\b|\bkiloan\b|\bper\s*kg\b|/\s*kg\b", n))


def alasan_dilewati(barang: dict) -> Optional[str]:
    """Kenapa barang ini tidak masuk daftar hitung, atau None kalau dihitung."""
    kategori = str(barang.get("Kategori", "")).strip().lower()
    if kategori in KATEGORI_DILEWATI:
        return f"kategori {kategori}"
    if ditimbang(barang.get("Nama", "")):
        return "dijual per kg"
    tipe = str(barang.get("Tipe", "")).strip().lower()
    if tipe and tipe != "default":
        # Stok Opname Kasir Pintar tidak bisa menyesuaikan varian & IMEI
        return f"tipe {tipe}"
    if re.search(r"\b(biaya|admin|ongkir)\b", str(barang.get("Nama", "")).lower()):
        return "bukan barang"
    return None


def cabang_dari_nama_file(nama_file: str) -> Optional[str]:
    for kp_id, cabang in KP_ID.items():
        if kp_id in str(nama_file):
            return cabang
    return None


def waktu_export(nama_file: str) -> Optional[datetime]:
    """Jam Export Barang diunduh, dari namanya: DATA_BARANG_1647357_2026-09-16 07_12_25.xls."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})[ _](\d{2})_(\d{2})_(\d{2})", str(nama_file))
    if not m:
        return None
    return datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}:{m.group(4)}", "%Y-%m-%d %H:%M:%S")


FILE_EXPORT_BARANG = "Export Barang"
FILE_LAPORAN = "Laporan transaksi"
FILE_FORMAT_SO = "Format Stok Opname"


def jenis_file(file_bytes: bytes) -> Optional[str]:
    """Jenis file Kasir Pintar dari nama sheet-nya. Laporan transaksi juga
    punya sheet "Barang", jadi TransaksiBarang dicek lebih dulu."""
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=file_bytes, on_demand=True, ignore_workbook_corruption=True)
        sheet = {n.replace(" ", "").lower() for n in book.sheet_names()}
    except Exception:
        return None
    if "transaksibarang" in sheet:
        return FILE_LAPORAN
    if "stok_opname" in sheet:
        return FILE_FORMAT_SO
    if "barang" in sheet:
        return FILE_EXPORT_BARANG
    return None


def pesan_salah_file(jenis: Optional[str], diharapkan: str) -> str:
    """Penjelasan kalau file yang diunggah bukan yang diminta kotak unggah itu."""
    if jenis == FILE_FORMAT_SO:
        return (
            "Ini file **format impor Stok Opname** (Data_Stok_Opname_…). Isinya hanya daftar barang tanpa "
            "stok, jadi tidak bisa dipakai di sini; file seperti ini justru yang dibuat aplikasi di langkah 2 "
            "untuk diimpor ke Kasir Pintar. Yang diunggah di sini: " + (
                "**Export Barang** (DATA_BARANG_….xls) dari Database › Barang atau Jasa › Export/Import Edit "
                "Produk › Export Barang." if diharapkan == FILE_EXPORT_BARANG else
                "**laporan transaksi** (Laporan_….xls) yang berisi sheet TransaksiBarang."
            )
        )
    if jenis and jenis != diharapkan:
        return f"Ini file **{jenis}**; unggah di kotak {jenis} (kotak lainnya)."
    return f"File ini tidak dikenali sebagai {diharapkan} Kasir Pintar."


def baca_export_barang(file_bytes: bytes) -> list:
    """Isi Export Barang Kasir Pintar (.xls, sheet "barang"): baris 1 judul
    kolom, baris 2 petunjuk pengisian, data mulai baris 3."""
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=file_bytes, ignore_workbook_corruption=True)
        sh = book.sheet_by_name("barang")
    except Exception as e:
        raise ValueError(
            "File ini bukan Export Barang Kasir Pintar (sheet 'barang' tidak ada). Unduh dari "
            f"Database > Barang atau Jasa > Export/Import Edit Produk > Export Barang. (detail: {e})"
        ) from e
    kolom = {str(sh.cell_value(0, c)).strip(): c for c in range(sh.ncols)}
    hilang = [k for k in ("kode_barang_edit", "nama_barang_edit", "stok_edit") if k not in kolom]
    if hilang:
        raise ValueError("Kolom Export Barang tidak lengkap: " + ", ".join(hilang))

    def sel(r, nama):
        c = kolom.get(nama)
        return sh.cell_value(r, c) if c is not None else ""

    hasil = []
    for r in range(2, sh.nrows):
        kode = bersih_kode(sel(r, "kode_barang_edit"))
        nama = str(sel(r, "nama_barang_edit")).strip()
        if not kode or not nama:
            continue
        hasil.append({
            "Kode": kode,
            "Nama": nama,
            "Kategori": str(sel(r, "kategori")).strip().lower(),
            "Harga Beli": angka(sel(r, "harga_beli_edit")),
            "Stok": angka(sel(r, "stok_edit")),
            "Letak Rak": str(sel(r, "letak_rak")).strip(),
            "Tipe": str(sel(r, "tipe_barang")).strip(),
        })
    if not hasil:
        raise ValueError("Export Barang kosong.")
    return hasil


def urut_rak(barang: list) -> list:
    """Urutan di layar petugas: letak rak (kalau diisi di Kasir Pintar), lalu nama."""
    return sorted(barang, key=lambda b: (str(b.get("Letak Rak") or "~"), str(b.get("Nama", "")).lower()))


def angka_hitung(teks) -> Optional[int]:
    """Jumlah yang diketik petugas. Boleh angka biasa ("30") atau dus:
    "2x24+6" = 2 dus isi 24 ditambah 6 biji. Kosong = belum dihitung (None)."""
    s = str(teks if teks is not None else "").strip().lower()
    s = s.replace("×", "x").replace("*", "x").replace(" ", "")
    if not s:
        return None
    if not re.fullmatch(r"\d+(x\d+)*(\+\d+(x\d+)*)*", s):
        raise ValueError(f"'{teks}' bukan jumlah. Tulis angka, atau dus seperti 2x24+6.")
    total = 0
    for bagian in s.split("+"):
        kali = 1
        for f in bagian.split("x"):
            kali *= int(f)
        total += kali
    return total


def _terbaru(rows: list, kunci) -> dict:
    out = {}
    for r in rows:
        k = kunci(r)
        if k not in out or str(r.get("Timestamp", "")) >= str(out[k].get("Timestamp", "")):
            out[k] = r
    return out


def hitungan_per_produk(entri: list, cabang: str, tanggal: str) -> dict:
    """Hitungan satu cabang pada satu tanggal, per kode barang.

    Angka terakhir per (kode, lokasi) yang dipakai: salah hitung dikoreksi
    dengan menghitung lagi. Produk dianggap terhitung kalau raknya sudah
    dihitung (rak kosong ditulis 0); gudang yang tidak diisi = 0, karena di
    gudang petugas hanya mengisi barang yang memang ada."""
    hari = [e for e in entri if e.get("Cabang") == cabang and str(e.get("Tanggal")) == tanggal]
    akhir = _terbaru(hari, lambda e: (str(e.get("Kode")), e.get("Lokasi")))
    hasil = {}
    for (kode, lokasi), rak in akhir.items():
        if lokasi != LOKASI_RAK:
            continue
        gudang = akhir.get((kode, LOKASI_GUDANG))
        g = int(angka(gudang.get("Jumlah"))) if gudang else 0
        k = int(angka(rak.get("Jumlah")))
        hasil[kode] = {
            "Kode": kode,
            "Nama": rak.get("Nama", ""),
            "Gudang": g,
            "Rak": k,
            "Total": g + k,
            "Jam": str(rak.get("Timestamp", "")),
            "Petugas": rak.get("Petugas", ""),
            # gudang dihitung sesudah rak: barang yang sempat diturunkan di
            # antaranya terhitung dua kali
            "Gudang sesudah rak": bool(gudang and str(gudang.get("Timestamp")) > str(rak.get("Timestamp"))),
        }
    return hasil


def penjualan_per_kode(transaksi) -> dict:
    """{kode: [(waktu, jumlah), ...]} dari baris TransaksiBarang
    (sales_upload.parse_transaksi: Timestamp, Kode, Nama, Jumlah)."""
    out: dict = {}
    for t in transaksi:
        kode = bersih_kode(t.get("Kode"))
        if not kode:
            continue
        waktu = t.get("Timestamp")
        if hasattr(waktu, "to_pydatetime"):
            waktu = waktu.to_pydatetime()
        out.setdefault(kode, []).append((waktu, angka(t.get("Jumlah"))))
    return out


def koreksi_penjualan(jual: list, jam_hitung: datetime, jam_stok: datetime) -> float:
    """Yang dikurangkan dari hitungan supaya sejajar dengan stok saat Export
    Barang: terjual sesudah dihitung dan sebelum export. Kalau export justru
    lebih dulu, penjualan di antaranya sudah mengurangi stok Kasir Pintar
    tapi belum mengurangi hitungan, jadi ditambahkan (hasilnya minus)."""
    if jam_stok >= jam_hitung:
        return sum(q for w, q in jual if jam_hitung < w <= jam_stok)
    return -sum(q for w, q in jual if jam_stok < w <= jam_hitung)


def tanggal_tanpa_transaksi(tanggal_ada, dari, sampai) -> list:
    """Tanggal dari hari hitung sampai hari Export Barang yang tidak punya satu
    pun transaksi di laporan yang diunggah. Penjualan di hari itu tidak akan
    terkoreksi; biasanya berarti laporannya kurang panjang (atau toko tutup)."""
    ada = set(tanggal_ada)
    hasil, d = [], dari
    while d <= sampai:
        if d not in ada:
            hasil.append(d)
        d = d.fromordinal(d.toordinal() + 1)
    return hasil


def tanggal_hitung(entri: list, hasil_rows: list, cabang: str) -> list:
    """Tanggal yang ada hitungannya di satu cabang, terbaru dulu, supaya owner
    tidak perlu mengingat sendiri hari-hari petugas menghitung.

    Per tanggal: jumlah barang yang raknya dihitung (sama dengan
    hitungan_per_produk), jam simpan terakhir, jam terakhir hasilnya diproses
    (None = belum), dan apakah ada hitungan yang disimpan sesudah diproses.
    Timestamp dibandingkan sebagai teks: halaman menulisnya %Y-%m-%d %H:%M:%S
    dengan RAW, jadi jamnya selalu dua digit."""
    per_tgl: dict = {}
    for e in entri:
        tgl = str(e.get("Tanggal") or "")
        if e.get("Cabang") != cabang or not tgl:
            continue
        d = per_tgl.setdefault(tgl, {"rak": set(), "jam": "", "diproses": None})
        if e.get("Lokasi") == LOKASI_RAK:
            d["rak"].add(str(e.get("Kode")))
        d["jam"] = max(d["jam"], str(e.get("Timestamp") or ""))
    for r in hasil_rows:
        d = per_tgl.get(str(r.get("Tanggal Hitung") or ""))
        if r.get("Cabang") == cabang and d is not None:
            d["diproses"] = max(d["diproses"] or "", str(r.get("Timestamp") or ""))
    return [
        {"Tanggal": tgl, "Barang": len(d["rak"]), "Jam hitung": d["jam"], "Diproses": d["diproses"],
         "Hitungan baru": bool(d["diproses"]) and d["jam"] > d["diproses"]}
        for tgl, d in sorted(per_tgl.items(), reverse=True)
    ]


def rentang_laporan(tanggal, jam_export: Optional[datetime], hari_ini):
    """(dari, sampai): tanggal laporan transaksi yang harus diunggah, yaitu
    dari tanggal hitung sampai hari Export Barang diunduh. Sebelum Export
    Barang diunggah, dianggap diunduh hari ini (diproses malam ini)."""
    sampai = jam_export.date() if jam_export else hari_ini
    return tanggal, max(tanggal, sampai)


def _bulat(x: float):
    return int(x) if float(x).is_integer() else round(x, 2)


def bandingkan(hitungan: dict, penjualan: dict, stok_kp: dict, jam_stok: datetime,
               ambang_rp: float = 0, hitung_ulang_sebelumnya=frozenset()) -> list:
    """Satu baris per produk yang dihitung, dengan status:
    - Cocok: tidak perlu apa-apa.
    - Hitung ulang: selisih pada hitungan pertama; dihitung ulang besok.
    - Unggah ke Kasir Pintar: selisih yang sudah dihitung ulang, atau nilai
      selisihnya di bawah ambang_rp (tidak sepadan dihitung ulang).
    - Periksa manual: hitungan ulang tapi "seharusnya" minus (terjual sesudah
      dihitung lebih banyak dari hitungannya) -- tidak diunggah.
    """
    hasil = []
    for kode, h in hitungan.items():
        jam = datetime.strptime(h["Jam"][:19], "%Y-%m-%d %H:%M:%S")
        terjual = koreksi_penjualan(penjualan.get(kode, []), jam, jam_stok)
        seharusnya = h["Total"] - terjual
        kp = stok_kp.get(kode)
        baris = {**h, "Terjual Sesudah": _bulat(terjual), "Seharusnya": _bulat(seharusnya),
                 "Stok KP": None, "Selisih": None, "Harga Beli": 0, "Selisih Rp": 0}
        if kp is None:
            baris["Status"] = STATUS_TIDAK_ADA
        else:
            selisih = seharusnya - kp["Stok"]
            baris.update({
                "Nama": kp.get("Nama") or h["Nama"],
                "Stok KP": _bulat(kp["Stok"]),
                "Selisih": _bulat(selisih),
                "Harga Beli": kp.get("Harga Beli", 0),
                "Selisih Rp": round(selisih * kp.get("Harga Beli", 0)),
            })
            ulang = kode in hitung_ulang_sebelumnya
            if abs(selisih) < 1e-9:
                baris["Status"] = STATUS_COCOK
            elif seharusnya < 0:
                baris["Status"] = STATUS_PERIKSA if ulang else STATUS_ULANG
            elif ulang or abs(baris["Selisih Rp"]) < ambang_rp:
                baris["Status"] = STATUS_UNGGAH
            else:
                baris["Status"] = STATUS_ULANG
        hasil.append(baris)
    urutan = {STATUS_UNGGAH: 0, STATUS_ULANG: 1, STATUS_PERIKSA: 2, STATUS_TIDAK_ADA: 3, STATUS_COCOK: 4}
    return sorted(hasil, key=lambda b: (urutan[b["Status"]], -abs(b["Selisih Rp"]), str(b["Nama"]).lower()))


def hasil_terakhir(hasil_rows: list, cabang: str, sebelum: Optional[str] = None) -> dict:
    """{kode: baris hasil terakhir} untuk satu cabang. Memproses ulang tanggal
    yang sama menggantikan proses sebelumnya (yang dipakai Session ID dengan
    Timestamp terakhir per tanggal). `sebelum`: hanya tanggal hitung < itu."""
    rows = [r for r in hasil_rows if r.get("Cabang") == cabang
            and (sebelum is None or str(r.get("Tanggal Hitung")) < sebelum)]
    sesi = _terbaru(rows, lambda r: str(r.get("Tanggal Hitung")))
    berlaku = {s.get("Session ID") for s in sesi.values()}
    out = {}
    for r in sorted((r for r in rows if r.get("Session ID") in berlaku), key=lambda r: str(r.get("Tanggal Hitung"))):
        out[str(r.get("Kode"))] = r
    return out


def menunggu_hitung_ulang(hasil_rows: list, cabang: str, tanggal: str, hari: int = 7) -> dict:
    """Produk yang hasil terakhirnya (sebelum `tanggal`, paling lama `hari`
    hari lalu) berstatus Hitung ulang: hitungan pada `tanggal` adalah hitungan
    ulangnya."""
    batas = (datetime.strptime(tanggal, "%Y-%m-%d").toordinal() - hari)
    return {
        k: r for k, r in hasil_terakhir(hasil_rows, cabang, sebelum=tanggal).items()
        if r.get("Status") == STATUS_ULANG
        and datetime.strptime(str(r.get("Tanggal Hitung"))[:10], "%Y-%m-%d").toordinal() >= batas
    }


def perlu_hitung_ulang(hasil_rows: list, entri: list, cabang: str, hari_ini: str, hari: int = 7) -> dict:
    """Daftar hitung ulang untuk petugas hari ini: menunggu hitung ulang, dan
    raknya belum dihitung lagi di hari sesudah hasil itu (yang dihitung ulang
    kemarin tapi belum diproses owner tidak diminta lagi)."""
    tunggu = menunggu_hitung_ulang(hasil_rows, cabang, hari_ini, hari)
    sudah = {
        (str(e.get("Kode")), str(e.get("Tanggal"))) for e in entri
        if e.get("Cabang") == cabang and e.get("Lokasi") == LOKASI_RAK and str(e.get("Tanggal")) < hari_ini
    }
    return {
        k: r for k, r in tunggu.items()
        if not any(kode == k and tgl > str(r.get("Tanggal Hitung")) for kode, tgl in sudah)
    }


def _teks_kp(s) -> str:
    """Kasir Pintar menolak file yang berisi , : ; ' """
    return re.sub(r"\s+", " ", re.sub(r"[,:;']", " ", str(s or ""))).strip()


def _sel_kode(kode: str):
    """Kode seperti di format "Unduh format" Kasir Pintar sendiri (dicek dari
    file asli kedua cabang, 2026-12-10): kode yang seluruhnya angka dan tidak
    berawalan 0 ditulis sebagai angka (paling panjang 13 digit, aman di
    float); selain itu teks, jadi "0000000000012" tetap utuh."""
    k = str(kode)
    return int(k) if re.fullmatch(r"[1-9]\d{0,14}", k) else k


def file_kasir_pintar(rows: list) -> list:
    """File .xls untuk Stok Opname > Import Excel, dipecah per 1000 barang,
    meniru format "Unduh format" Kasir Pintar: sheet "stok_opname", kolom
    KOLOM_KP, tipe_barang "default". rows: [{"Kode", "Nama", "Kategori"?,
    "Tersedia Fisik"}]."""
    import xlwt

    files = []
    for i in range(0, len(rows), MAKS_BARIS_KP):
        wb = xlwt.Workbook(encoding="utf-8")
        sh = wb.add_sheet("stok_opname")
        for c, judul in enumerate(KOLOM_KP):
            sh.write(0, c, judul)
        for r, b in enumerate(rows[i:i + MAKS_BARIS_KP], start=1):
            sh.write(r, 0, _sel_kode(b["Kode"]))
            sh.write(r, 1, _teks_kp(b.get("Nama")))
            sh.write(r, 5, _teks_kp(b.get("Kategori")))
            sh.write(r, 6, "default")
            sh.write(r, 7, _bulat(float(b["Tersedia Fisik"])))
        buf = io.BytesIO()
        wb.save(buf)
        files.append(buf.getvalue())
    return files
