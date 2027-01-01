"""
Laba Mingguan (tab di Laporan Operasional, views/laba_mingguan_tab.py).
Fungsi murni, tanpa Streamlit/Google Sheets, supaya bisa diuji
(tests/test_laba_mingguan.py).

Pertanyaan owner (2026-12-11): laba bersih ±Rp31 juta sebulan, tapi di akhir
bulan uang tunai + rekening tidak sampai Rp10 juta. Halaman ini menjawabnya
per minggu (Senin–Minggu) dan per bulan, dari dua sisi:

  1. Laba (dari Kasir Pintar, bukan margin tebakan):
         omzet − modal barang terjual (harga beli KP) = laba kotor
         − sortir (dinilai harga beli KP, lihat nilai_sortir)
         − biaya operasional (jatah per hari, lihat jatah_biaya_harian)
         − penyusutan peralatan − biaya kecil dari laci
         = laba bersih
  2. Uang: laba bersih dibandingkan dengan perubahan saldo tunai + rekening
     yang owner isi. Selisihnya terserap ke stok atau keluar tanpa catatan
     (jembatan_uang).
  3. Perubahan harga: tiap barang, kapan harga beli/jualnya berubah, dan
     dampaknya ke modal (sebanyak stok yang dibeli sekali belanja, lihat
     HARI_STOK) dan ke laba per minggu (riwayat_harga, perubahan_harga).

Kategori Pengeluaran Operasional dibagi dua (keputusan owner 2026-12-11):
biaya yang mengurangi laba, dan tiga kategori yang dicatat tetapi BUKAN biaya
bulan itu (KATEGORI_DI_LUAR_LABA): peralatan (disusutkan 48 bulan), uang
pribadi owner, dan belanja barang lewat transfer.
"""

from __future__ import annotations

import calendar
import re
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

import stok_opname as SO

# ------------------------------------------------------------------ kategori
# Rumah Tangga (2026-12-16): uang kebutuhan rumah tangga owner, tetap ±Rp8 jt
# sebulan (Okt "istri", Nov "mama", dulu dicatat Pribadi). Pilihan owner:
# dihitung sebagai biaya operasional, jadi jatahnya ikut dipindahkan tiap Senin
# ke kantong operasional dan laba bersih = laba sesudah uang rumah tangga.
RUMAH_TANGGA = "Rumah Tangga"
KATEGORI_BIAYA = [
    "Gaji Karyawan", RUMAH_TANGGA, "Tenaga Harian", "Sewa", "Listrik", "PDAM", "Internet",
    "Plastik & Kemasan", "Perlengkapan Toko", "Bensin & Transport", "Sistem & Aplikasi",
    "Perawatan & Servis", "Sampah & Iuran", "Amal", "Lainnya",
]
PERALATAN = "Peralatan (Aset)"
PRIBADI = "Pribadi"
BELANJA_TRANSFER = "Belanja Barang (Transfer)"
KATEGORI_DI_LUAR_LABA = (PERALATAN, PRIBADI, BELANJA_TRANSFER)
KATEGORI_SEMUA = KATEGORI_BIAYA + list(KATEGORI_DI_LUAR_LABA)

# Freezer, printer, timbangan dipakai bertahun-tahun: dibebankan 1/48 per
# bulan, sama seperti Laporan Keuangan 2026.
UMUR_PERALATAN_BULAN = 48
HARI_PER_BULAN = 365.25 / 12

# Gaji sebulan yang dicatat sekaligus di satu cabang (Agustus–November 2026
# bergantian SULFAT/PIRANHA) membuat laba per cabang tidak bisa dibaca.
GAJI_SEKALIGUS = 10_000_000

# Biaya kecil yang dibayar dari laci kasir (Laporan Harian). Selebihnya di
# laci adalah belanja barang (telur, tempe, sales kanvas: ±Rp213 juta/bulan).
# Pakai batas kata: "kuli" ikut tertangkap di "kulit lumpia", "bon" di "abon".
BIAYA_LACI_RE = re.compile(
    r"\b(plastik|kresek|foam|thermal|bensin|parkir|sampah|iuran|servis|service|sapu|"
    r"xtra|extra|upah|gaji|listrik|pdam|wifi|amal)\b",
    re.I,
)

# Selisih Kasir Pintar vs laporan kasir sebesar ini dalam sehari hampir pasti
# laporan yang salah tanggal/cabang atau hilang, bukan penjualan sesudah
# laporan malam (yang biasanya Rp0–700 rb per hari).
SELISIH_JANGGAL = 2_000_000


def masuk_laba(kategori) -> bool:
    """Kategori Pengeluaran Operasional yang mengurangi laba bulan itu."""
    return str(kategori or "").strip() not in KATEGORI_DI_LUAR_LABA


def bagi_rata(nominal: float, n: int) -> list:
    """Nominal dibagi rata ke n cabang dalam rupiah bulat; sisa pembulatan ke
    cabang pertama, supaya jumlahnya tetap persis sama."""
    total = round(float(nominal))
    dasar = total // n
    return [dasar + (total - dasar * n)] + [dasar] * (n - 1)


# ------------------------------------------------------------------ angka & tanggal
def rp(v) -> float:
    """Rupiah dari sel sheet/xls: 1762500, "1762500", "1,762,500", ""."""
    try:
        return float(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def tgl(v) -> Optional[date]:
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        return None


def senin(d: date) -> date:
    return d - timedelta(days=d.weekday())


def daftar_hari(dari: date, sampai: date) -> list:
    return [dari + timedelta(days=i) for i in range((sampai - dari).days + 1)]


def akhir_bulan(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _bulan(d: date) -> str:
    return f"{d:%Y-%m}"


def _bulan_sebelum(b: str) -> str:
    y, m = map(int, b.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _hari_dalam_bulan(b: str) -> int:
    y, m = map(int, b.split("-"))
    return calendar.monthrange(y, m)[1]


def _mundur_bulan(d: date, n: int) -> date:
    y, m = d.year, d.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


# ------------------------------------------------------------------ laporan Kasir Pintar
def norm_produk(n) -> str:
    """Nama produk untuk mencocokkan sortir dengan transaksi. Aturannya sama
    dengan laporan_bulanan._norm_produk (tutup buku bulanan)."""
    n = re.sub(r"[^a-z0-9 ]", " ", str(n).lower())
    n = re.sub(r"\b(kg\s*an|kgan|kg|an|pack|pck)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def _waktu(v) -> Optional[datetime]:
    if isinstance(v, float) and v > 0:
        import xlrd

        try:
            return xlrd.xldate_as_datetime(v, 0)
        except Exception:
            return None
    try:
        return datetime.strptime(str(v).strip()[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def baca_laporan_kp(file_bytes: bytes) -> list:
    """Baris TransaksiBarang dari laporan transaksi Kasir Pintar (.xls).

    Baris "Total Semua" di kaki file tidak punya Timestamp, jadi terbuang di
    sini; kalau ikut, omzet jadi dua kali lipat. Harga Beli adalah harga beli
    di Kasir Pintar saat barang terjual (satu-satunya sumber modal asli)."""
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=file_bytes, ignore_workbook_corruption=True)
    except Exception as e:
        raise ValueError(f"File tidak bisa dibaca sebagai .xls Kasir Pintar ({e}).") from e
    nama = next((n for n in book.sheet_names() if n.replace(" ", "").lower() == "transaksibarang"), None)
    if nama is None:
        raise ValueError("Sheet TransaksiBarang tidak ada. Unggah laporan transaksi (Laporan_….xls).")
    sh = book.sheet_by_name(nama)
    if sh.nrows < 2:
        return []
    kepala = {str(sh.cell_value(0, c)).strip().lower(): c for c in range(sh.ncols)}
    wajib = ["kode transaksi", "timestamp", "nama barang", "jumlah", "harga beli", "total"]
    hilang = [k for k in wajib if k not in kepala]
    if hilang:
        raise ValueError("Kolom tidak ditemukan di laporan: " + ", ".join(hilang))

    def sel(r, k):
        c = kepala.get(k)
        return sh.cell_value(r, c) if c is not None else ""

    hasil = []
    for r in range(1, sh.nrows):
        waktu = _waktu(sel(r, "timestamp"))
        if waktu is None:
            continue
        jumlah, total = rp(sel(r, "jumlah")), rp(sel(r, "total"))
        hasil.append({
            "Trx": str(sel(r, "kode transaksi")).strip(),
            "Waktu": waktu,
            "Kategori": str(sel(r, "kategori") or "").strip().lower() or "(kosong)",
            "Kode": SO.bersih_kode(sel(r, "kode barang")),
            "Nama": str(sel(r, "nama barang")).strip(),
            "Jumlah": jumlah,
            "Harga Beli": rp(sel(r, "harga beli")),
            "Harga Jual": rp(sel(r, "harga jual")) if "harga jual" in kepala else (total / jumlah if jumlah else 0.0),
            "Total": total,
        })
    return hasil


def _catat_harga(per_harga: dict, harga: float, jumlah: float, waktu: datetime) -> None:
    q = per_harga.setdefault(harga, [0.0, waktu])
    q[0] += jumlah
    q[1] = max(q[1], waktu)


def _harga_dominan(per_harga: dict) -> float:
    """Harga dengan jumlah terjual terbanyak hari itu, supaya harga yang
    diketik kasir sekali-sekali tidak terbaca sebagai perubahan harga. Kalau
    sama banyak, yang terjual paling akhir (kemungkinan harga barunya)."""
    return max(per_harga.items(), key=lambda kv: (kv[1][0], kv[1][1]))[0]


def olah_laporan(rows: list) -> dict:
    """Ringkasan satu file laporan, cukup kecil untuk disimpan di cache:
    hari {tanggal: angka harian}, produk {tanggal: {kode: [...]}}, harga
    {tanggal: {kode: (harga beli, harga jual)}} yang paling banyak terjual
    hari itu, dan harga beli median per nama produk (untuk menilai sortir)."""
    hari = defaultdict(lambda: {"Omzet": 0.0, "HPP": 0.0, "Omzet HB Kosong": 0.0, "Baris": 0,
                                "Terakhir": "", "_trx": set()})
    produk = defaultdict(dict)
    hb = defaultdict(list)
    hb_qty = defaultdict(lambda: defaultdict(dict))
    hj_qty = defaultdict(lambda: defaultdict(dict))
    for t in rows:
        d = t["Waktu"].date().isoformat()
        h = hari[d]
        modal = t["Harga Beli"] * t["Jumlah"]
        h["Omzet"] += t["Total"]
        h["HPP"] += modal
        h["Baris"] += 1
        h["_trx"].add(t["Trx"])
        h["Terakhir"] = max(h["Terakhir"], t["Waktu"].strftime("%H:%M"))
        kosong = t["Total"] if t["Harga Beli"] <= 0 else 0.0
        h["Omzet HB Kosong"] += kosong
        kunci = t["Kode"] or t["Nama"].lower()
        p = produk[d].setdefault(kunci, [t["Nama"], t["Kategori"], 0.0, 0.0, 0.0, 0.0])
        p[2] += t["Jumlah"]
        p[3] += t["Total"]
        p[4] += modal
        p[5] += kosong
        if t["Harga Beli"] > 0 and t["Jumlah"] > 0:
            hb[norm_produk(t["Nama"])].append(t["Harga Beli"])
            if t["Harga Jual"] > 0:
                _catat_harga(hb_qty[d][kunci], t["Harga Beli"], t["Jumlah"], t["Waktu"])
                _catat_harga(hj_qty[d][kunci], t["Harga Jual"], t["Jumlah"], t["Waktu"])
    return {
        "hari": {d: {**{k: v for k, v in h.items() if k != "_trx"}, "Struk": len(h["_trx"])}
                 for d, h in hari.items()},
        "produk": dict(produk),
        # dibulatkan ke rupiah: yang tersimpan di Riwayat Harga juga bulat, jadi
        # harga 333,33 tidak terbaca berubah setiap kali diunggah
        "harga": {d: {k: (round(_harga_dominan(v)), round(_harga_dominan(hj_qty[d][k])))
                      for k, v in per_kode.items()}
                  for d, per_kode in hb_qty.items()},
        "harga_beli": {k: statistics.median(v) for k, v in hb.items()},
    }


def gabung_file(per_file: list) -> dict:
    """Beberapa file (dua cabang, rentang yang bisa beririsan) jadi satu.

    per_file: [(cabang, nama_file, hasil olah_laporan)]. Hari yang ada di dua
    file memakai file dengan baris terbanyak untuk hari itu, BUKAN membuang
    baris kembar: barang yang sama dua kali dalam satu struk itu sah."""
    hari, produk, harga_hari, sumber = {}, {}, {}, {}
    harga = defaultdict(dict)
    for cabang, nama, h in per_file:
        harga[cabang].update(h["harga_beli"])
        for d, angka_hari in h["hari"].items():
            kunci = (cabang, d)
            if kunci not in hari or angka_hari["Baris"] > hari[kunci]["Baris"]:
                hari[kunci] = angka_hari
                produk[kunci] = h["produk"].get(d, {})
                harga_hari[kunci] = h.get("harga", {}).get(d, {})
                sumber[kunci] = nama
    return {"hari": hari, "produk": produk, "harga": harga_hari, "sumber": sumber, "harga_beli": dict(harga)}


def nilai_sortir(sortir_rows: list, cabang: str, tanggal: str, harga_beli: dict) -> tuple:
    """(nilai formulir, nilai modal) sortir satu cabang satu hari.

    Harga di formulir Input Sortir sering di bawah modal (September 2026:
    12,7% terlalu rendah di SULFAT, 5,8% di PIRANHA), jadi dinilai ulang
    dengan harga beli Kasir Pintar minggu itu. Produk yang tidak ketemu di
    transaksi tetap memakai nilai formulir."""
    form = modal = 0.0
    for r in sortir_rows:
        if r.get("Cabang") != cabang or str(r.get("Tanggal", ""))[:10] != tanggal:
            continue
        sub = rp(r.get("Subtotal"))
        hb = harga_beli.get(norm_produk(r.get("Produk", "")))
        form += sub
        modal += SO.angka(r.get("Qty")) * hb if hb else sub
    return form, modal


def sortir_per_hari(sortir_rows: list) -> dict:
    """{(cabang, tanggal): nilai formulir}."""
    out = defaultdict(float)
    for r in sortir_rows:
        out[(r.get("Cabang"), str(r.get("Tanggal", ""))[:10])] += rp(r.get("Subtotal"))
    return dict(out)


def kp_terbaru(rows: list) -> dict:
    """{(cabang, tanggal): baris} dari tab KP Harian. Unggahan ulang hari yang
    sama menggantikan yang lama (Diunggah terakhir yang dipakai)."""
    out = {}
    for r in rows:
        kunci = (r.get("Cabang"), str(r.get("Tanggal", ""))[:10])
        if kunci not in out or str(r.get("Diunggah", "")) >= str(out[kunci].get("Diunggah", "")):
            out[kunci] = r
    return out


# ------------------------------------------------------------------ laporan kasir (laci)
def laci_per_hari(laporan_rows: list) -> dict:
    """{(cabang, tanggal): Dilaporkan, Keluar, Biaya, Sesi} dari Laporan Harian.

    Satu baris sheet = satu baris pengeluaran; Cash (total penjualan Kasir
    Pintar yang dibaca kasir) berulang di tiap baris sesinya, jadi dihitung
    sekali per Session ID."""
    out = defaultdict(lambda: {"Dilaporkan": 0.0, "Keluar": 0.0, "Biaya": 0.0, "Sesi": 0})
    sesi = set()
    for r in laporan_rows:
        kunci = (r.get("Cabang"), str(r.get("Tanggal", ""))[:10])
        o = out[kunci]
        sid = r.get("Session ID")
        if sid not in sesi:
            sesi.add(sid)
            o["Dilaporkan"] += rp(r.get("Cash"))
            o["Sesi"] += 1
        nominal = rp(r.get("Nominal"))
        if nominal > 0:
            o["Keluar"] += nominal
            if BIAYA_LACI_RE.search(str(r.get("Keterangan", ""))):
                o["Biaya"] += nominal
    return dict(out)


# ------------------------------------------------------------------ biaya operasional
def ringkas_operasional(ops_rows: list) -> dict:
    """Pengeluaran Operasional dipilah: biaya per (cabang, bulan), semua
    pembayaran per (cabang, tanggal, kategori), dan daftar peralatan."""
    biaya = defaultdict(float)
    rumah = defaultdict(float)
    bayar = defaultdict(lambda: defaultdict(float))
    alat = []
    gaji_sekaligus = set()
    bulan_ada = set()
    for r in ops_rows:
        d = tgl(r.get("Tanggal"))
        if d is None:
            continue
        cab = r.get("Cabang")
        kat = str(r.get("Kategori") or "Lainnya").strip()
        n = rp(r.get("Nominal"))
        bulan_ada.add(_bulan(d))
        bayar[(cab, d.isoformat())][kat] += n
        if kat == PERALATAN:
            alat.append((cab, d, n))
        elif kat == RUMAH_TANGGA:
            rumah[(cab, _bulan(d))] += n
        elif masuk_laba(kat):
            biaya[(cab, _bulan(d))] += n
            if kat == "Gaji Karyawan" and n >= GAJI_SEKALIGUS:
                gaji_sekaligus.add(_bulan(d))
    return {"biaya": dict(biaya), "rumah_tangga": dict(rumah), "bayar": bayar, "alat": alat,
            "gaji_sekaligus": gaji_sekaligus, "bulan_ada": bulan_ada}


def bulan_acuan(ops: dict, d: date, hari_ini: date, n: int = 3) -> tuple:
    """(bulan yang dipakai untuk jatah biaya hari d, keterangan).

    Bulan yang sudah lewat memakai biaya aslinya. Bulan berjalan belum
    lengkap (gaji dibayar di akhir bulan), jadi memakai rata-rata n bulan
    lengkap terakhir; begitu bulannya lewat, otomatis diganti angka asli."""
    b = _bulan(d)
    if akhir_bulan(d) < hari_ini:
        return [b], "aktual"
    awal = min(ops["bulan_ada"]) if ops["bulan_ada"] else b
    acuan, m = [], _bulan_sebelum(b)
    while len(acuan) < n and m >= awal:
        acuan.append(m)
        m = _bulan_sebelum(m)
    if not acuan:
        return [b], "tercatat sejauh ini"
    return acuan, f"perkiraan, rata-rata {len(acuan)} bulan terakhir"


def jatah_biaya_harian(ops: dict, cabang: str, d: date, hari_ini: date, n: int = 3) -> tuple:
    """(biaya operasional cabang per hari untuk hari d, keterangan sumbernya).

    Gaji dibayar akhir bulan dan sewa tanggal 20, jadi biaya yang dibayar di
    minggu itu naik-turun tajam. Yang dipakai: biaya sebulan dibagi jumlah
    harinya."""
    acuan, ket = bulan_acuan(ops, d, hari_ini, n)
    per_bulan = sum(ops["biaya"].get((cabang, b), 0.0) for b in acuan) / len(acuan)
    # uang rumah tangga jumlahnya tetap: bulan berjalan memakai bulan lengkap
    # terakhir, bukan rata-rata (September belum pernah dicatat)
    per_bulan += ops.get("rumah_tangga", {}).get((cabang, acuan[0]), 0.0)
    return per_bulan / _hari_dalam_bulan(_bulan(d)), ket


# Uang rumah tangga mulai dicatat Oktober 2026; bulan sebelumnya tidak diingatkan.
RUMAH_TANGGA_SEJAK = "2026-10"


def rumah_tangga_belum_dicatat(ops: dict, dari: date, sampai: date, hari_ini: date) -> list:
    """Bulan yang uang rumah tangganya dipakai untuk periode ini (bulan itu
    sendiri kalau sudah lewat, bulan lengkap terakhir kalau masih berjalan),
    tapi belum ada barisnya di cabang mana pun."""
    perlu = {bulan_acuan(ops, d, hari_ini)[0][0] for d in daftar_hari(dari, sampai)}
    ada = {b for (_, b), n in ops.get("rumah_tangga", {}).items() if n > 0}
    return sorted(b for b in perlu if b >= RUMAH_TANGGA_SEJAK and b not in ada)


def penyusutan_harian(ops: dict, cabang: str, d: date) -> float:
    """Peralatan yang dibeli dalam 48 bulan terakhir, dibebankan per hari."""
    batas = _mundur_bulan(d, UMUR_PERALATAN_BULAN)
    nilai = sum(n for cab, t, n in ops["alat"] if cab == cabang and batas < t <= d)
    return nilai / (UMUR_PERALATAN_BULAN * HARI_PER_BULAN)


def penyusutan_bulan(ops_rows: list, cabang: str, bulan: str) -> float:
    """Penyusutan peralatan satu cabang untuk satu bulan (tutup buku)."""
    y, m = map(int, bulan.split("-"))
    akhir = date(y, m, calendar.monthrange(y, m)[1])
    batas = _mundur_bulan(akhir, UMUR_PERALATAN_BULAN)
    nilai = 0.0
    for r in ops_rows:
        d = tgl(r.get("Tanggal"))
        if r.get("Cabang") == cabang and str(r.get("Kategori", "")).strip() == PERALATAN and d and batas < d <= akhir:
            nilai += rp(r.get("Nominal"))
    return nilai / UMUR_PERALATAN_BULAN


# ------------------------------------------------------------------ rekap periode
KOLOM_REKAP = [
    "Omzet", "HPP", "Laba Kotor", "Sortir", "Biaya Operasional", "Penyusutan", "Biaya Laci",
    "Laba Bersih", "Struk", "Omzet HB Kosong", "Dilaporkan", "Tidak Dilaporkan", "Laci Keluar",
    "Biaya Dibayar", "Pribadi", "Peralatan", "Belanja Transfer",
]


def rekap_periode(dari: date, sampai: date, cabang_list: list, kp: dict, sortir_hari: dict,
                  laci: dict, ops: dict, hari_ini: date) -> dict:
    """Angka satu periode per cabang + "Total".

    Laba hanya dihitung untuk hari yang laporan Kasir Pintar-nya sudah
    diunggah (omzet dan biayanya sama-sama), supaya hari yang belum diunggah
    tidak terbaca sebagai rugi. Pembayaran Pengeluaran Operasional (pribadi,
    peralatan, belanja transfer, biaya dibayar) dihitung untuk semua hari."""
    out = {}
    for cab in cabang_list:
        r = dict.fromkeys(KOLOM_REKAP, 0.0)
        hari_kp, hari_kosong, sumber = [], [], set()
        for d in daftar_hari(dari, sampai):
            iso = d.isoformat()
            for kat, n in ops["bayar"].get((cab, iso), {}).items():
                if kat == PRIBADI:
                    r["Pribadi"] += n
                elif kat == PERALATAN:
                    r["Peralatan"] += n
                elif kat == BELANJA_TRANSFER:
                    r["Belanja Transfer"] += n
                else:
                    r["Biaya Dibayar"] += n
            k = kp.get((cab, iso))
            if k is None:
                hari_kosong.append(d)
                continue
            hari_kp.append(d)
            for kol in ("Omzet", "HPP", "Struk", "Omzet HB Kosong"):
                r[kol] += rp(k.get(kol))
            form = sortir_hari.get((cab, iso), 0.0)
            form_unggah, modal_unggah = rp(k.get("Sortir Form")), rp(k.get("Sortir Modal"))
            # sortir yang ditambah/diubah sesudah diunggah ikut, dengan rasio modal/form hari itu
            r["Sortir"] += form * (modal_unggah / form_unggah) if form_unggah > 0 else form
            jatah, ket = jatah_biaya_harian(ops, cab, d, hari_ini)
            r["Biaya Operasional"] += jatah
            sumber.add(ket)
            r["Penyusutan"] += penyusutan_harian(ops, cab, d)
            l = laci.get((cab, iso))
            if l:
                r["Dilaporkan"] += l["Dilaporkan"]
                r["Laci Keluar"] += l["Keluar"]
                r["Biaya Laci"] += l["Biaya"]
        r["Laba Kotor"] = r["Omzet"] - r["HPP"]
        r["Laba Bersih"] = r["Laba Kotor"] - r["Sortir"] - r["Biaya Operasional"] - r["Penyusutan"] - r["Biaya Laci"]
        r["Tidak Dilaporkan"] = r["Omzet"] - r["Dilaporkan"]
        r["Hari KP"] = hari_kp
        r["Hari Kosong"] = hari_kosong
        r["Sumber Biaya"] = sorted(sumber)
        out[cab] = r
    total = dict.fromkeys(KOLOM_REKAP, 0.0)
    for r in out.values():
        for kol in KOLOM_REKAP:
            total[kol] += r[kol]
    total["Hari Kosong"] = sorted({d for r in out.values() for d in r["Hari Kosong"]})
    total["Lengkap"] = not total["Hari Kosong"]
    bulan_dipakai = set()
    for d in daftar_hari(dari, sampai):
        bulan_dipakai.update(bulan_acuan(ops, d, hari_ini)[0])
    total["Gaji Sekaligus"] = sorted(bulan_dipakai & ops["gaji_sekaligus"])
    out["Total"] = total
    return out


def selisih_laporan_harian(dari: date, sampai: date, cabang_list: list, kp: dict, laci: dict) -> list:
    """Per hari per cabang: penjualan Kasir Pintar vs yang dilaporkan kasir."""
    hasil = []
    for d in daftar_hari(dari, sampai):
        for cab in cabang_list:
            k = kp.get((cab, d.isoformat()))
            if k is None:
                continue
            l = laci.get((cab, d.isoformat()), {"Dilaporkan": 0.0, "Sesi": 0})
            selisih = rp(k.get("Omzet")) - l["Dilaporkan"]
            if l["Sesi"] == 0:
                catatan = "tidak ada laporan"
            elif selisih >= SELISIH_JANGGAL:
                catatan = "laporan kurang besar: hilang, salah tanggal, atau salah cabang?"
            elif selisih <= -SELISIH_JANGGAL / 4:
                catatan = "laporan lebih besar dari Kasir Pintar: dobel, salah tanggal, atau salah cabang?"
            else:
                catatan = ""
            hasil.append({"Tanggal": d, "Cabang": cab, "Kasir Pintar": rp(k.get("Omzet")),
                          "Dilaporkan": l["Dilaporkan"], "Selisih": selisih, "Laporan": l["Sesi"],
                          "Catatan": catatan})
    return hasil


# ------------------------------------------------------------------ saldo & jembatan uang
def _isian_terbaru(saldo_rows: list, kolom: tuple) -> dict:
    """{tanggal: baris terbaru} dari baris yang salah satu `kolom`-nya diisi.
    Baris yang hanya berisi saldo kantong cadangan tidak menimpa tunai +
    rekening tanggal itu, dan sebaliknya."""
    terakhir = {}
    for r in saldo_rows:
        t = str(r.get("Tanggal", ""))[:10]
        if not t or all(str(r.get(k, "")).strip() == "" for k in kolom):
            continue
        if t not in terakhir or str(r.get("Dicatat", "")) >= str(terakhir[t].get("Dicatat", "")):
            terakhir[t] = r
    return terakhir


def saldo_per_tanggal(saldo_rows: list) -> dict:
    """{tanggal: tunai + rekening}; isian ulang tanggal yang sama menggantikan."""
    return {t: rp(r.get("Tunai")) + rp(r.get("Rekening"))
            for t, r in _isian_terbaru(saldo_rows, ("Tunai", "Rekening")).items()}


def saldo_cadangan(saldo_rows: list) -> dict:
    """{tanggal: saldo kantong cadangan}, dari isian yang kolom Cadangan-nya diisi."""
    return {t: rp(r.get("Cadangan")) for t, r in _isian_terbaru(saldo_rows, ("Cadangan",)).items()}


def jembatan_uang(total: dict, saldo_awal: float, saldo_akhir: float) -> dict:
    """Dari laba bersih ke uang yang benar-benar bertambah.

        laba bersih − pribadi − peralatan + biaya yang dijatah tapi belum dibayar
          = uang seharusnya bertambah (kalau stok tetap dan semua penjualan dilaporkan)
        − uang bertambah sebenarnya (saldo akhir − saldo awal)
          = terserap: stok bertambah + tidak tercatat

    Penjualan sesudah laporan kasir (19.30–20.00) tidak dikurangkan di sini:
    uangnya diterima owner langsung, jadi sudah ada di saldo (dipastikan owner
    2026-12-15). Kalau suatu hari tidak sampai, kekurangannya muncul di "tidak
    tercatat".

    Stok bertambah = belanja barang dibayar (laci selain biaya + transfer)
    − modal barang terjual − sortir. Hanya bisa dipisah kalau belanja transfer
    dicatat; kalau tidak, belanja transfer ikut di "tidak tercatat"."""
    beda_waktu = total["Biaya Operasional"] + total["Penyusutan"] - total["Biaya Dibayar"]
    seharusnya = total["Laba Bersih"] - total["Pribadi"] - total["Peralatan"] + beda_waktu
    aktual = saldo_akhir - saldo_awal
    terserap = seharusnya - aktual
    ada_transfer = total["Belanja Transfer"] > 0
    stok = (total["Laci Keluar"] - total["Biaya Laci"] + total["Belanja Transfer"]
            - total["HPP"] - total["Sortir"]) if ada_transfer else None
    sisa = terserap - (stok or 0.0)
    return {
        "Laba Bersih": total["Laba Bersih"], "Pribadi": total["Pribadi"], "Peralatan": total["Peralatan"],
        "Beda Waktu": beda_waktu, "Seharusnya": seharusnya, "Aktual": aktual, "Terserap": terserap,
        "Stok": stok, "Sisa": sisa, "Ada Transfer": ada_transfer,
    }


# ------------------------------------------------------------------ barang (dari file yang diunggah)
def barang_periode(produk: dict, cabang: str, dari: date, sampai: date) -> list:
    """Per produk satu cabang: qty, omzet, modal, laba kotor, margin."""
    agg = {}
    for d in daftar_hari(dari, sampai):
        for kode, (nama, kat, qty, omzet, modal, kosong) in produk.get((cabang, d.isoformat()), {}).items():
            a = agg.setdefault(kode, {"Kode": kode, "Nama": nama, "Kategori": kat, "Qty": 0.0,
                                      "Omzet": 0.0, "Modal": 0.0, "Omzet HB Kosong": 0.0})
            a["Nama"], a["Kategori"] = nama, kat
            a["Qty"] += qty
            a["Omzet"] += omzet
            a["Modal"] += modal
            a["Omzet HB Kosong"] += kosong
    for a in agg.values():
        a["Laba Kotor"] = a["Omzet"] - a["Modal"]
        a["Margin %"] = a["Laba Kotor"] / a["Omzet"] * 100 if a["Omzet"] else 0.0
    return sorted(agg.values(), key=lambda a: -a["Laba Kotor"])


def per_kategori(barang: list) -> list:
    agg = defaultdict(lambda: {"Omzet": 0.0, "Modal": 0.0, "Produk": 0})
    for b in barang:
        a = agg[b["Kategori"]]
        a["Omzet"] += b["Omzet"]
        a["Modal"] += b["Modal"]
        a["Produk"] += 1
    hasil = []
    for kat, a in agg.items():
        laba = a["Omzet"] - a["Modal"]
        hasil.append({"Kategori": kat, "Produk": a["Produk"], "Omzet": a["Omzet"], "Laba Kotor": laba,
                      "Margin %": laba / a["Omzet"] * 100 if a["Omzet"] else 0.0})
    return sorted(hasil, key=lambda a: -a["Laba Kotor"])


# ------------------------------------------------------------------ stok opname bulanan
def nilai_stok_so(hasil_rows: list, cabang: str, bulan: str) -> Optional[dict]:
    """Nilai stok hasil stok opname satu bulan: jumlah seharusnya × harga beli
    Kasir Pintar, dari hasil terakhir tiap barang yang diproses bulan itu.
    Hanya barang yang ikut stok opname (sayur, frozen, beras kiloan, dll. tidak)."""
    rows = [r for r in hasil_rows if r.get("Cabang") == cabang and str(r.get("Tanggal Hitung", "")).startswith(bulan)]
    if not rows:
        return None
    akhir = SO.hasil_terakhir(rows, cabang)
    nilai, n, tanggal = 0.0, 0, set()
    for r in akhir.values():
        jumlah = SO.angka(r.get("Seharusnya"), None)
        if jumlah is None or jumlah < 0:
            continue
        nilai += jumlah * SO.angka(r.get("Harga Beli"))
        n += 1
        tanggal.add(str(r.get("Tanggal Hitung"))[:10])
    return {"Nilai": nilai, "Barang": n, "Tanggal": sorted(tanggal)}


# ------------------------------------------------------------------ perubahan harga
# Pertanyaan owner (2026-12-11): kalau harga beli beras naik 79.000 → 80.000
# hari Senin, apakah sistem menangkapnya sebagai kenaikan harga dan tambahan
# modal? Laba sudah ikut (modal = harga beli Kasir Pintar saat terjual), tapi
# KP Harian hanya menyimpan total per hari. Tab "Riwayat Harga" menyimpan
# harga tiap barang hanya saat berubah: harga beli dan harga jual yang paling
# banyak terjual hari itu, satu baris awal per barang, lalu satu baris tiap
# kali berbeda dari hari jual sebelumnya. Okt–Nov 2026: ±25 perubahan harga
# beli + ±30 harga jual per cabang per minggu.
#
# Semua ini hanya tercatat kalau harga beli di Kasir Pintar diperbarui. Kalau
# supplier menaikkan harga tapi Kasir Pintar tidak, modal tetap terhitung
# harga lama dan laba terlihat lebih besar (lihat harga_beli_beku).
MINGGU_HARGA_BEKU = 8


def riwayat_harga(rows: list) -> dict:
    """{(cabang, kode): [{Tanggal, HB, HJ, Qty, Nama}]} urut tanggal, dari tab
    Riwayat Harga. Baris tanggal yang sama: yang Dicatat terakhir menang.
    Harga yang sama dengan sebelumnya dilewati (sisa unggahan beririsan),
    tapi jumlah per minggu dan namanya yang lebih baru tetap dipakai."""
    per_tgl = {}
    for r in rows:
        d = tgl(r.get("Tanggal"))
        if d is None:
            continue
        kunci = ((r.get("Cabang"), str(r.get("Kode", ""))), d)
        if kunci not in per_tgl or str(r.get("Dicatat", "")) >= str(per_tgl[kunci].get("Dicatat", "")):
            per_tgl[kunci] = r
    out = defaultdict(list)
    for barang, d in sorted(per_tgl):
        r = per_tgl[(barang, d)]
        e = {"Tanggal": d, "HB": rp(r.get("Harga Beli")), "HJ": rp(r.get("Harga Jual")),
             "Qty": rp(r.get("Qty per Minggu")), "Nama": str(r.get("Nama", "")),
             "Kategori": str(r.get("Kategori", "") or "").strip().lower()}
        ev = out[barang]
        if ev and (ev[-1]["HB"], ev[-1]["HJ"]) == (e["HB"], e["HJ"]):
            ev[-1]["Qty"], ev[-1]["Nama"] = e["Qty"], e["Nama"]
            ev[-1]["Kategori"] = e["Kategori"] or ev[-1]["Kategori"]
            continue
        ev.append(e)
    return dict(out)


def harga_untuk_disimpan(riwayat: dict, unggahan: dict, hari_disimpan: set, waktu: str) -> list:
    """Baris baru untuk tab Riwayat Harga dari file yang diunggah.

    hari_disimpan: {(cabang, tanggal iso)} yang ikut disimpan (hari ini tidak).
    Dicatat: hari jual pertama tiap barang, hari yang harganya berbeda dari
    hari jual sebelumnya (riwayat tersimpan + unggahan ini), dan hari yang
    sudah tersimpan dengan harga lain (mis. file lama diunduh sebelum tutup).
    Mengunggah ulang file yang sama tidak menambah baris. Qty per Minggu =
    jumlah terjual di unggahan ini dibagi jumlah harinya × 7."""
    hari_cab = defaultdict(list)
    for cab, d in unggahan["harga"]:
        if (cab, d) in hari_disimpan:
            hari_cab[cab].append(d)
    baru = []
    for cab, hari in hari_cab.items():
        seri, qty, nama, kategori = defaultdict(dict), defaultdict(float), {}, {}
        for d in hari:
            for kode, hrg in unggahan["harga"][(cab, d)].items():
                seri[kode][date.fromisoformat(d)] = hrg
            for kode, p in unggahan["produk"].get((cab, d), {}).items():
                qty[kode] += p[2]
                nama[kode] = p[0]
                if p[1] and p[1] != "(kosong)":
                    kategori[kode] = p[1]
        for kode, dari_file in seri.items():
            tersimpan = {e["Tanggal"]: (e["HB"], e["HJ"]) for e in riwayat.get((cab, kode), [])}
            gabung = {**tersimpan, **dari_file}
            sebelum = None
            for d in sorted(gabung):
                hrg = gabung[d]
                if d in dari_file and (tersimpan[d] != hrg if d in tersimpan else hrg != sebelum):
                    baru.append({
                        "Cabang": cab, "Kode": kode, "Nama": nama.get(kode, kode), "Tanggal": d.isoformat(),
                        "Harga Beli": hrg[0], "Harga Jual": hrg[1],
                        "Qty per Minggu": round(qty[kode] / len(hari) * 7, 1), "Dicatat": waktu,
                        "Kategori": kategori.get(kode, ""),
                    })
                sebelum = hrg
    return baru


# Berapa hari penjualan yang dibeli sekali belanja, per kategori Kasir Pintar
# (owner 2027-01-01). Kenaikan harga beli hanya sekali menambah modal: sebanyak
# stok yang dibeli ulang dengan harga baru, bukan tiap hari, dan harga turun
# melepas uang sebesar itu lagi. Sayur dibeli Zahroni ke pasar tiap hari, tapi
# timun, sawi putih, kentang dll 2 hari sekali, jadi diambil 2 hari supaya aman.
# Beras dikulak 2× seminggu (Senin/Selasa dan Jumat/Sabtu) = 3,5 hari. Kategori
# lain (dan yang kategorinya kosong) tetap seminggu. Desember 2026: tambah modal
# Rp10,7 jt dengan seminggu untuk semua barang, ±Rp5,0 jt dengan aturan ini.
HARI_STOK = {"sayuran": 2, "buah": 2, "beras": 3.5}
HARI_STOK_LAIN = 7


def hari_stok(kategori) -> float:
    return HARI_STOK.get(str(kategori or "").strip().lower(), HARI_STOK_LAIN)


def perubahan_harga(riwayat: dict, cabang_list: list, dari: date, sampai: date) -> list:
    """Barang yang harganya berubah di periode: harga di awal periode (yang
    berlaku sebelum `dari`, atau hari jual pertamanya kalau riwayatnya baru
    mulai di periode ini) dibanding harga di akhir periode.

    Dengan jumlah terjual per minggu dari unggahan terakhir:
        tambahan modal = qty/minggu ÷ 7 × hari stok × (harga beli akhir − awal)
            uang tambahan untuk membeli ulang stok sekali belanja dengan
            harga baru (HARI_STOK); minus = harga turun, uangnya lepas
        dampak laba    = qty/minggu × (untung per unit akhir − awal)
            per minggu; nol kalau harga jual naik sama besar dengan harga beli"""
    hasil = []
    for (cab, kode), ev in riwayat.items():
        if cab not in cabang_list:
            continue
        sebelum = [e for e in ev if e["Tanggal"] < dari]
        di = [e for e in ev if dari <= e["Tanggal"] <= sampai]
        if not di:
            continue
        awal, akhir = (sebelum[-1] if sebelum else di[0]), di[-1]
        if (awal["HB"], awal["HJ"]) == (akhir["HB"], akhir["HJ"]):
            continue
        urut = ([awal] if sebelum else []) + di
        d_hb = akhir["HB"] - awal["HB"]
        berubah = [b for a, b in zip(urut, urut[1:])
                   if (b["HB"] != a["HB"] if d_hb else (b["HB"], b["HJ"]) != (a["HB"], a["HJ"]))]
        u0, u1 = awal["HJ"] - awal["HB"], akhir["HJ"] - akhir["HB"]
        if akhir["HJ"] < akhir["HB"]:
            tanda = "🔴 dijual di bawah harga beli"
        elif u1 < u0 and d_hb > 0:
            tanda = "⚠️ harga jual belum ikut naik" if akhir["HJ"] <= awal["HJ"] else "⚠️ harga jual naik lebih sedikit"
        elif u1 < u0:
            tanda = "⚠️ untung per unit turun"
        else:
            tanda = ""
        qty = akhir["Qty"]
        # baris lama (sebelum kolom Kategori ada) kosong: pakai kategori terakhir yang tercatat
        kategori = next((e["Kategori"] for e in reversed(ev) if e.get("Kategori")), "")
        hari = hari_stok(kategori)
        hasil.append({
            "Cabang": cab, "Kode": kode, "Nama": akhir["Nama"], "Sejak": berubah[-1]["Tanggal"], "Kali": len(berubah),
            "HB Awal": awal["HB"], "HB Akhir": akhir["HB"], "HJ Awal": awal["HJ"], "HJ Akhir": akhir["HJ"],
            "Untung Awal": u0, "Untung Akhir": u1, "Qty per Minggu": qty, "Kategori": kategori, "Hari Stok": hari,
            "Tambah Modal": qty / 7 * hari * d_hb, "Dampak Laba": qty * (u1 - u0),
            "Harga Beli Berubah": d_hb != 0, "Tanda": tanda,
        })
    return sorted(hasil, key=lambda h: (-abs(h["Tambah Modal"]), -abs(h["Dampak Laba"])))


def ringkas_perubahan(perubahan: list) -> dict:
    beli = [p for p in perubahan if p["Harga Beli Berubah"]]
    jual = [p for p in perubahan if not p["Harga Beli Berubah"]]
    return {
        "Naik": sum(p["HB Akhir"] > p["HB Awal"] for p in beli),
        "Turun": sum(p["HB Akhir"] < p["HB Awal"] for p in beli),
        "Tambah Modal": sum(p["Tambah Modal"] for p in beli),
        "Dampak Laba Beli": sum(p["Dampak Laba"] for p in beli),
        "Tanda": sum(bool(p["Tanda"]) for p in beli),
        "Jual": len(jual),
        "Dampak Laba Jual": sum(p["Dampak Laba"] for p in jual),
    }


def harga_beli_beku(riwayat: dict, cabang: str, sampai: date, minggu: int = MINGGU_HARGA_BEKU,
                    n: int = 15) -> Optional[list]:
    """Barang terlaris (omzet per minggu) yang harga belinya tidak berubah
    `minggu` minggu atau lebih sampai `sampai`. None kalau riwayat cabang itu
    belum sepanjang itu.

    Okt–Nov 2026: beras kiloan, beras lombok 5kg, beras lahap 25kg, bawang
    putih, dan kentang tidak pernah berubah harga belinya, padahal beras lahap
    5kg/10kg berubah 2–3 kali. Wajar untuk barang yang harganya memang tetap
    (tahu, tempe, minyak); untuk komoditas, cocokkan dengan nota supplier."""
    ev_cab = {kode: [e for e in ev if e["Tanggal"] <= sampai] for (c, kode), ev in riwayat.items() if c == cabang}
    ev_cab = {k: ev for k, ev in ev_cab.items() if ev}
    batas = sampai - timedelta(weeks=minggu)
    if not ev_cab or min(ev[0]["Tanggal"] for ev in ev_cab.values()) > batas:
        return None
    hasil = []
    for kode, ev in ev_cab.items():
        ubah = ev[0]["Tanggal"]
        for a, b in zip(ev, ev[1:]):
            if b["HB"] != a["HB"]:
                ubah = b["Tanggal"]
        if ubah > batas:
            continue
        akhir = ev[-1]
        hasil.append({"Cabang": cabang, "Kode": kode, "Nama": akhir["Nama"], "Harga Beli": akhir["HB"],
                      "Harga Jual": akhir["HJ"], "Sejak": ubah, "Dari Awal": ubah == ev[0]["Tanggal"],
                      "Omzet per Minggu": akhir["Qty"] * akhir["HJ"]})
    return sorted(hasil, key=lambda h: -h["Omzet per Minggu"])[:n]


# ------------------------------------------------------------------ dipindahkan Senin
# Owner memutar uang penjualan harian (tunai + QRIS/debit) untuk belanja, lalu
# tiap Senin memindahkan dua jatah ke kantong terpisah (keputusan 2026-12-11):
# operasional (gaji, sewa, listrik, wifi, bonus dibayar akhir bulan dari
# kantong ini) dan tabungan/laba. Di halaman namanya "kantong tabungan" sejak
# 2026-12-15 (sebelumnya "kantong cadangan"; owner memakai kata cadangan untuk
# bantalan). Di kode tetap bernama Cadangan / PERSEN_CADANGAN.
#
# Cadangan 70% laba bersih sejak 2026-12-15 (sebelumnya 50%). Laporan Harian
# hanya mencatat uang yang keluar dari laci (penitip, tagihan yang dibayar
# karyawan), dan kasir mulai menghitung 19.30 padahal toko tutup 20.00.
# Penjualan 19.30–20.00 (±Rp1,5–1,9 jt per minggu, Desember 2026) dulu dikira
# tidak sampai ke owner, jadi cadangan ditahan 50%. Owner memastikan uang itu
# ia terima, jadi uang masuk = penjualan Kasir Pintar − uang keluar dari laci,
# dan cadangan naik 20 poin, kira-kira sebesar uang malam itu. 30% sisanya
# tetap di uang belanja, karena kenaikan stok tidak terlihat di laba.
PERSEN_CADANGAN = 70


def boleh_diambil(total: dict, tambah_modal: float = 0.0, persen: float = PERSEN_CADANGAN) -> dict:
    """Yang dipindahkan dari uang belanja untuk satu periode (rekap_periode
    "Total"): jatah biaya operasional + persen × laba bersih. Kalau harga beli
    naik (perubahan_harga, tambah modal sebesar stok sekali belanja), cadangan
    dikurangi sebesar itu, karena membeli ulang barang yang sama butuh uang
    lebih banyak; kalau harga beli turun, uang yang lepas itu menambah
    cadangan (owner 2027-01-01). Cadangan tidak pernah minus: minggu rugi =
    tidak ada cadangan.

    Uang masuk = setoran Laporan Harian (Cash − uang keluar dari laci) +
    penjualan sesudah kasir menghitung (Tidak Dilaporkan), yang diterima owner
    langsung."""
    ops = total["Biaya Operasional"]
    naik = tambah_modal
    cadangan = max(0.0, bisa_ditabung(total, tambah_modal, persen))
    jumlah = ops + cadangan
    setoran = total["Dilaporkan"] - total["Laci Keluar"]
    malam = total["Tidak Dilaporkan"]
    return {
        "Operasional": ops, "Cadangan": cadangan, "Jumlah": jumlah, "Kenaikan Modal": naik,
        "Laba Bersih": total["Laba Bersih"],
        "Persen Margin": jumlah / total["Laba Kotor"] * 100 if total["Laba Kotor"] > 0 else None,
        "Setoran": setoran, "Penjualan Malam": malam, "Uang Masuk": setoran + malam,
        "Untuk Belanja": setoran + malam - jumlah,
    }


# ------------------------------------------------------------------ bisa ditabung
# Permintaan owner 2026-12-15: angka yang bisa ditabung tiap minggu/bulan,
# tetap ditulis kalau minus, dan perkiraan dibanding yang benar-benar terjadi.
# Bisa ditabung = jatah kantong cadangan sebelum dibatasi 0. Uang pribadi dan
# peralatan dikurangkan sebagai "keluar": uangnya tidak lagi ada di toko,
# walaupun bukan biaya (emas tetap tabungan, hanya di luar toko).
def bisa_ditabung(total: dict, tambah_modal: float = 0.0, persen: float = PERSEN_CADANGAN) -> float:
    """persen × laba bersih − tambah modal; minus kalau laba bersih minus
    atau harga beli naik lebih besar dari jatah cadangan. Tambah modal minus
    (harga beli turun) menambah, sama dengan boleh_diambil."""
    return persen / 100 * total["Laba Bersih"] - tambah_modal


def tabungan(periode: list, persen: float = PERSEN_CADANGAN) -> list:
    """Per periode (urut waktu; tiap baris berisi Laba Bersih, Tambah Modal,
    Pribadi, Peralatan): bisa ditabung, yang keluar, sisa, dan jumlah sisa
    sejak periode pertama. Tidak ada yang dibatasi 0."""
    hasil, jumlah = [], 0.0
    for p in periode:
        bisa = bisa_ditabung(p, p["Tambah Modal"], persen)
        keluar = p["Pribadi"] + p["Peralatan"]
        jumlah += bisa - keluar
        hasil.append({**p, "Kenaikan Modal": p["Tambah Modal"], "Bisa Ditabung": bisa,
                      "Keluar": keluar, "Sisa": bisa - keluar, "Dijumlah": jumlah})
    return hasil


def perkiraan_laba(rk: dict, cabang_list: list, hari_periode: int) -> Optional[float]:
    """Laba bersih sampai akhir periode yang masih berjalan: laba bersih per
    hari tiap cabang (hari yang laporannya sudah diunggah) × jumlah hari
    periode. None kalau belum ada hari yang diunggah."""
    total, ada = 0.0, False
    for c in cabang_list:
        n = len(rk[c]["Hari KP"])
        if n:
            total += rk[c]["Laba Bersih"] / n * hari_periode
            ada = True
    return total if ada else None


def keluar_tabungan(ops_rows: list) -> list:
    """[(tanggal, kategori, nominal, keterangan)] uang pribadi dan peralatan
    dari Pengeluaran Operasional, urut tanggal."""
    hasil = []
    for r in ops_rows:
        kat = str(r.get("Kategori", "")).strip()
        d = tgl(r.get("Tanggal"))
        if kat in (PRIBADI, PERALATAN) and d:
            hasil.append((d, kat, rp(r.get("Nominal")), str(r.get("Keterangan", "")).strip()))
    return sorted(hasil, key=lambda x: x[0])


def banding_cadangan(aktual: dict, minggu: list, keluar: list) -> Optional[dict]:
    """Saldo kantong cadangan yang diisi owner dibanding yang seharusnya.

    Dihitung dari saldo cadangan pertama, karena sebelum kantong itu ada
    tabungan tidak dipisah. Seharusnya = saldo pertama + bisa ditabung tiap
    minggu yang dipindahkan sesudahnya (Senin sesudah minggunya berakhir) −
    uang pribadi dan peralatan sesudahnya, sampai tanggal saldo terakhir.
    Saldo diisi per tutup toko, jadi sudah termasuk yang dipindahkan dan
    diambil hari itu. `minggu`: [{"Sampai": date, "Bisa Ditabung": float}];
    `keluar`: keluar_tabungan."""
    if not aktual:
        return None
    tgl_ada = sorted(aktual)
    a, z = date.fromisoformat(tgl_ada[0]), date.fromisoformat(tgl_ada[-1])
    masuk = sum(m["Bisa Ditabung"] for m in minggu if a < m["Sampai"] + timedelta(days=1) <= z)
    out = sum(k[2] for k in keluar if a < k[0] <= z)
    seharusnya = aktual[tgl_ada[0]] + masuk - out
    return {"Dari": a, "Sampai": z, "Awal": aktual[tgl_ada[0]], "Masuk": masuk, "Keluar": out,
            "Seharusnya": seharusnya, "Aktual": aktual[tgl_ada[-1]], "Selisih": aktual[tgl_ada[-1]] - seharusnya}


def minggu_ke(senin_: date) -> tuple:
    """(bulan "YYYY-MM", minggu ke-) untuk minggu Senin–Minggu. Minggu yang
    melewati dua bulan ikut bulan yang kebagian 4 hari atau lebih, yaitu
    bulan hari Kamisnya (seperti penomoran minggu ISO): Minggu 1 Desember
    2026 = 30 Nov – 6 Des, Minggu 1 November 2026 = 2–8 Nov."""
    kamis = senin_ + timedelta(days=3)
    return f"{kamis:%Y-%m}", (kamis.day - 1) // 7 + 1


def minggu_bulan(bulan: str) -> list:
    """Senin tiap minggu yang ikut bulan itu menurut minggu_ke, urut (4 atau 5)."""
    y, m = map(int, bulan.split("-"))
    d = date(y, m, 1)
    kamis = d + timedelta(days=(3 - d.weekday()) % 7)
    hasil = []
    while kamis.month == m:
        hasil.append(kamis - timedelta(days=3))
        kamis += timedelta(days=7)
    return hasil


def tabungan_per_bulan(mingguan: list) -> list:
    """Baris tabungan() per minggu (berisi "Dari" = Senin) dikelompokkan per
    bulan: bisa ditabung tiap minggu ke-, totalnya, uang pribadi & peralatan,
    dan sisanya. Bulan terbaru dulu. Permintaan owner 2026-12-17: "total yang
    bisa ditabung dari minggu 1, 2, 3"."""
    per = {}
    for w in mingguan:
        bulan, ke = minggu_ke(w["Dari"])
        b = per.setdefault(bulan, {"Bulan": bulan, "Minggu": {}, "Lengkap": {}, "Total": 0.0, "Keluar": 0.0})
        b["Minggu"][ke] = w["Bisa Ditabung"]
        b["Lengkap"][ke] = w.get("Lengkap", True)
        b["Total"] += w["Bisa Ditabung"]
        b["Keluar"] += w["Keluar"]
    for b in per.values():
        b["Sisa"] = b["Total"] - b["Keluar"]
    return [per[k] for k in sorted(per, reverse=True)]
