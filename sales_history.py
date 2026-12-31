"""
Histori penjualan bulanan per cabang & produk -- dipakai utk:
  1. Proyeksi Stok Habis (stok real-time Olshopin vs rata-rata penjualan
     harian) -- pakai Periode "Total" (semua jam digabung).
  2. Jadwal Sayur Pagi/Siang (berapa banyak sayur disiapkan jam 4 pagi vs
     ditambah jam 12 siang) -- pakai Periode "Pagi" (<jam 12) / "Siang"
     (>=jam 12), khusus produk yg ada di tab Produk (sayur sortir).

Data disimpan teragregasi per (Cabang, Bulan, Periode, Produk): total qty
terjual + jumlah hari yang tercakup pada bulan itu (dari rentang tanggal
sumber data yang diupload -- SAMA utk ketiga periode, krn ini soal berapa
hari kalender yang datanya ada, bukan soal jam laris/tidaknya). Upload ulang
utk cabang+bulan+periode yang sama akan MENIMPA data itu (bukan menumpuk),
supaya aman diupload ulang kalau ada koreksi.

Rata-rata harian dihitung dari total qty semua bulan terpilih dibagi TOTAL
hari cakupan semua bulan itu (bukan per-produk) -- supaya produk yang
kebetulan tidak laku sama sekali di suatu bulan tetap kehitung "0" di bulan
itu, tidak bikin rata-ratanya kelihatan lebih tinggi dari yang sebenarnya.

trend_avg_qty() menambahkan rata-rata bertren (regresi linear per bulan,
lihat fungsi itu) di atas rata-rata flat -- dipakai supaya cabang yang
penjualannya lagi naik/turun (bukan stagnan) tidak salah diproyeksikan pakai
rata-rata lama yang sudah tidak mewakili kondisi sekarang.

Begitu tab "PenjualanBulanan" dibuat pertama kali (belum pernah ada), otomatis
diisi dari sales_history_seed.json kalau file itu ada -- hasil belajar dari
histori transaksi (data-sulfat/, data-piranha/) yang sudah diproses sekali
di lokal, supaya begitu di-deploy datanya langsung ada tanpa perlu upload
manual dulu. Kalau sheet-nya sudah ada dari SEBELUM Periode Pagi/Siang
ditambahkan (jadi cuma punya baris Total), panggil ensure_periode_seeded()
utk isi susulan -- lihat fungsi itu. Upload lewat UI tetap jalan seperti
biasa utk nambah bulan/cabang berikutnya (ketiga periode sekaligus).
"""
import json
import math
import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

from gsheet_client import get_spreadsheet
from olshopin_sync import norm  # normalizer sama dgn yg dipakai cocokkan nama katalog Olshopin

JAKARTA = ZoneInfo("Asia/Jakarta")
SHEET_NAME = "PenjualanBulanan"
# "Periode" sengaja di PALING AKHIR (bukan disisipkan di tengah): baris lama
# dari sblm kolom ini ada (6 kolom, urutan Cabang..Timestamp) tetap kebaca
# benar apa adanya (zip berhenti di kolom ke-6, Periode dianggap kosong ->
# "Total" lewat _periode_of) -- kalau disisipkan di tengah, baris lama jadi
# geser kolom dan datanya rusak waktu dibaca ulang.
HEADER = ["Cabang", "Bulan", "Produk", "Qty", "Hari", "Timestamp", "Periode", "Nama Lain"]
# "Nama Lain" (1 Jan 2027, juga di ujung): nama-nama lama barang yang sama
# (kode Kasir Pintar sama), dipisah PEMISAH_NAMA. Desember 2026 SULFAT
# mengganti 545 nama barang ("lombok rawit kg an" -> "CABAI RAWIT KG AN"):
# katalog Olshopin ikut nama baru, tab Produk (Jadwal Sayur) dan PIRANHA masih
# nama lama. Penjualan dijumlahkan per kode dengan nama terakhir sebagai
# Produk; pembaca di bawah menganggap nama lama sebagai barang yang sama.
PEMISAH_NAMA = " | "
SEED_FILE = os.path.join(os.path.dirname(__file__), "sales_history_seed.json")


def _periode_of(r: dict) -> str:
    return r.get("Periode") or "Total"  # baris lama (sblm kolom ini ada) = Total


_AWAL_TANGGAL_SHEETS = datetime(1899, 12, 30)  # nomor seri tanggal 0 di Google Sheets


def _bulan_rapi(nilai):
    """Bulan selalu 'YYYY-MM', apa pun format sel yang kebetulan terbaca.

    Kolom Bulan ditulis USER_ENTERED, jadi Sheets menyimpan '2026-09' sebagai
    TANGGAL dan teks yang terbaca balik ikut format selnya -- clear() tidak
    menghapus format, jadi format lama menempel ke baris baru. Kejadian 1 Nov
    2026: sel berformat 'yyyy-m' bikin sebagian September PIRANHA terbaca
    '2026-9'. Bulan diurutkan sbg teks, jadi '2026-9' dianggap bulan TERBARU
    (lebih besar dari '2026-10') dgn qty 0 utk kebanyakan produk -- angka siang
    Jadwal Sayur PIRANHA sepertiga terlalu kecil sampai 20 Nov. Yang dirapikan:
    '2026-9', '2026-09-01', dan nomor seri tanggal (kalau formatnya jadi angka)."""
    if isinstance(nilai, (int, float)) and not isinstance(nilai, bool) and nilai > 0:
        return (_AWAL_TANGGAL_SHEETS + timedelta(days=nilai)).strftime("%Y-%m")
    m = re.fullmatch(r"\s*(\d{4})-(\d{1,2})(?:-\d{1,2})?\s*", str(nilai))
    return f"{m.group(1)}-{int(m.group(2)):02d}" if m else nilai


def _rapikan(rows: list[dict]) -> list[dict]:
    for r in rows:
        if "Bulan" in r:
            r["Bulan"] = _bulan_rapi(r["Bulan"])
    return rows


# ------------------------------------------------------------ satu barang = satu kode
def kunci_barang(kode, nama) -> str:
    """Kunci satu barang di transaksi: kode Kasir Pintar; nama (dinormalkan)
    kalau kodenya kosong. Kode angka yang terbaca float ("8992770011060.0")
    dirapikan dulu."""
    k = str(kode if kode is not None else "").strip()
    if re.fullmatch(r"\d+\.0", k):
        k = k[:-2]
    return k if k and k.lower() != "nan" else "nama:" + norm(nama)


def tambah_transaksi(agg: dict, nama_info: dict, df) -> None:
    """Jumlahkan transaksi (DataFrame parse_transaksi, sudah bebas duplikat)
    per barang ke `agg` {bulan: {"tanggal": set, "Total"/"Pagi"/"Siang":
    {kunci: qty}}}. `nama_info` {kunci: [waktu_terakhir, nama_terakhir,
    semua_nama]} dikumpulkan lintas file, supaya nama yang ditulis adalah nama
    TERAKHIR barang itu dan nama-nama lamanya tidak hilang."""
    if df.empty:
        return
    df = df.assign(_kunci=[kunci_barang(k, n) for k, n in zip(df["Kode"], df["Nama"])])
    akhir = df.sort_values("Timestamp").groupby("_kunci").tail(1)
    for k, waktu, nama in zip(akhir["_kunci"], akhir["Timestamp"], akhir["Nama"]):
        info = nama_info.setdefault(k, [waktu, nama, set()])
        if waktu >= info[0]:
            info[0], info[1] = waktu, nama
    for k, nama_nama in df.groupby("_kunci")["Nama"].unique().items():
        nama_info[k][2].update(str(n) for n in nama_nama)
    for bulan, grp in df.groupby(df["Timestamp"].dt.strftime("%Y-%m")):
        slot = agg.setdefault(bulan, {"tanggal": set(), "Total": {}, "Pagi": {}, "Siang": {}})
        slot["tanggal"].update(grp["Timestamp"].dt.date)
        potongan = {
            "Total": grp,
            "Pagi": grp[grp["Timestamp"].dt.hour < 12],
            "Siang": grp[grp["Timestamp"].dt.hour >= 12],
        }
        for periode, bagian in potongan.items():
            for k, qty in bagian.groupby("_kunci")["Jumlah"].sum().items():
                slot[periode][k] = slot[periode].get(k, 0) + qty


def per_nama(qty_per_kunci: dict, nama_info: dict) -> tuple:
    """{kunci: qty} -> ({nama_terakhir: qty}, {nama_terakhir: "nama lama | ..."}).
    Dua kode yang kebetulan bernama sama dijumlahkan, sama seperti dulu saat
    penjualan dijumlahkan per nama."""
    qty, lain = {}, {}
    for k, q in qty_per_kunci.items():
        _, label, semua = nama_info[k]
        qty[label] = qty.get(label, 0) + q
        lain.setdefault(label, set()).update(n for n in semua if norm(n) != norm(label))
    return qty, {label: PEMISAH_NAMA.join(sorted(s)) for label, s in lain.items() if s}


class _PetaNama(dict):
    """{nama_norm: nilai} yang juga mengenali nama lama barang (kolom Nama
    Lain): .get / [] / in lewat nama lama memberi isi yang sama dengan nama
    terakhirnya. Iterasinya tetap satu kunci per barang, jadi tidak ada barang
    yang terhitung dua kali."""

    def __init__(self, isi=(), alias=None):
        super().__init__(isi)
        self.alias = alias or {}

    def get(self, k, default=None):
        return super().get(self.alias.get(k, k), default)

    def __getitem__(self, k):
        return super().__getitem__(self.alias.get(k, k))

    def __contains__(self, k):
        return super().__contains__(self.alias.get(k, k))


def _kelompok_nama(rows) -> tuple:
    """(kanon, tampil). kanon {nama_norm: nama_norm kanonik}: Produk dan Nama
    Lain di baris mana pun yang saling terhubung = satu barang, dengan kunci
    nama Produk di bulan TERBARU. tampil {kanonik: nama aslinya}. Upload lama
    yang belum punya Nama Lain tetap tergabung lewat baris yang punya."""
    induk = {}

    def akar(x):
        induk.setdefault(x, x)
        while induk[x] != x:
            induk[x] = induk[induk[x]]
            x = induk[x]
        return x

    for r in rows:
        utama = norm(r.get("Produk", ""))
        if not utama:
            continue
        akar(utama)
        for a in str(r.get("Nama Lain") or "").split(PEMISAH_NAMA.strip()):
            a = norm(a)
            if a and akar(a) != akar(utama):
                induk[akar(a)] = akar(utama)
    terbaru = {}
    for r in rows:
        nama = str(r.get("Produk", "")).strip()
        if not nama:
            continue
        g, b = akar(norm(nama)), str(r.get("Bulan") or "")
        if g not in terbaru or b > terbaru[g][0]:
            terbaru[g] = (b, nama)
    kanon = {x: norm(terbaru[akar(x)][1]) for x in list(induk) if akar(x) in terbaru}
    return kanon, {norm(nama): nama for _, nama in terbaru.values()}


def _load_seed_json() -> dict:
    if not os.path.exists(SEED_FILE):
        return {}
    with open(SEED_FILE, encoding="utf-8") as f:
        return json.load(f)


def _seed_rows() -> list[dict]:
    seed = _load_seed_json()
    ts = datetime.now(JAKARTA).strftime("%Y-%m-%d %H:%M:%S")
    return [
        {"Cabang": cabang, "Bulan": bulan, "Periode": periode, "Produk": nama,
         "Qty": qty, "Hari": info["hari"], "Timestamp": ts}
        for cabang, bulan_map in seed.items()
        for bulan, periode_map in bulan_map.items()
        for periode, info in periode_map.items()
        for nama, qty in info["qty"].items()
    ]


def _ws():
    sh = get_spreadsheet()
    titles = {w.title for w in sh.worksheets()}
    if SHEET_NAME not in titles:
        w = sh.add_worksheet(title=SHEET_NAME, rows=100, cols=len(HEADER))
        w.update([HEADER], "A1")
        seed = _seed_rows()
        if seed:
            w.append_rows([[r.get(c, "") for c in HEADER] for r in seed],
                           value_input_option="USER_ENTERED")
        return w
    w = sh.worksheet(SHEET_NAME)
    if w.col_count < len(HEADER):  # sheet lama dibuat sebelum kolom Nama Lain ada
        w.add_cols(len(HEADER) - w.col_count)
    return w


@st.cache_resource(ttl=600, show_spinner=False)
def load_all() -> list[dict]:
    """Disimpan 10 menit. Jadwal Sayur & Proyeksi Stok Habis memanggil ini
    3-4 kali per klik (tiap kali = 3 request baca + puluhan ribu baris), dan
    dulu itulah yang menghabiskan kuota baca Google per menit. Isinya cuma
    berubah saat upload/backfill; tulisan lewat aplikasi membersihkan cache
    ini sendiri (replace_month, ensure_periode_seeded). Sesudah
    backfill_penjualan.py dari lokal, angka baru muncul paling lambat 10 menit.

    cache_resource, bukan cache_data: semua pemanggil memakai SATU list yang
    sama. cache_data membuat salinan baru tiap panggilan, ±40 MB untuk 60 rb
    baris (Des 2026), dan satu klik Jadwal Sayur memanggil ini 6 kali. Itulah
    penyebab RAM Railway naik ke ±1 GB. Akibatnya hasil ini JANGAN diubah:
    saring ke list baru, jangan append/ubah dict-nya."""
    return _rapikan(_ws().get_all_records())


def ensure_periode_seeded(cabang: str) -> None:
    """Backfill baris Pagi/Siang dari seed file utk cabang ini, KALAU sheet-nya
    sudah ada dari sebelum kolom Periode ditambahkan (jadi belum pernah punya
    baris Pagi/Siang sama sekali). Aman dipanggil berkali-kali -- begitu ada
    baris Pagi/Siang (dari seed ataupun upload manual), tidak akan menimpa
    atau menambah dobel lagi."""
    rows = load_all()
    if any(r.get("Cabang") == cabang and _periode_of(r) in ("Pagi", "Siang") for r in rows):
        return
    seed_cabang = _load_seed_json().get(cabang, {})
    if not seed_cabang:
        return
    ts = datetime.now(JAKARTA).strftime("%Y-%m-%d %H:%M:%S")
    new_rows = []
    for bulan, periode_map in seed_cabang.items():
        for periode in ("Pagi", "Siang"):
            info = periode_map.get(periode)
            if not info:
                continue
            for nama, qty in info["qty"].items():
                new_rows.append({"Cabang": cabang, "Bulan": bulan, "Periode": periode,
                                  "Produk": nama, "Qty": qty, "Hari": info["hari"], "Timestamp": ts})
    if new_rows:
        ws = _ws()
        ws.update([HEADER], "A1")  # refresh header (sheet lama mungkin blm punya kolom Periode)
        ws.append_rows([[r.get(c, "") for c in HEADER] for r in new_rows],
                        value_input_option="USER_ENTERED")
        load_all.clear()


def bulan_terupload(cabang: str, periode: str = "Total") -> set:
    """Set bulan ('YYYY-MM') yang sudah ada datanya utk cabang+periode ini."""
    return {r["Bulan"] for r in load_all()
            if r.get("Cabang") == cabang and _periode_of(r) == periode and r.get("Bulan")}


def replace_month(cabang: str, bulan: str, qty_per_produk: dict, hari: int,
                   periode: str = "Total", nama_lain: dict = None) -> None:
    """Timpa data (cabang, bulan, periode) ini dengan hasil parse baru --
    periode lain (mis. Total tetap utuh saat yang ditimpa cuma Pagi) tidak
    kesenggol. qty_per_produk: {nama_produk_asli: qty_total}; nama_lain:
    {nama_produk_asli: "nama lama | ..."} (lihat per_nama)."""
    nama_lain = nama_lain or {}
    bulan = _bulan_rapi(bulan)
    ws = _ws()
    existing = _rapikan(ws.get_all_records())  # '2026-9' lama ikut tertimpa, bukan tertinggal dobel
    ts = datetime.now(JAKARTA).strftime("%Y-%m-%d %H:%M:%S")
    kept = [r for r in existing
            if not (r.get("Cabang") == cabang and r.get("Bulan") == bulan
                    and _periode_of(r) == periode)]
    new_rows = [
        {"Cabang": cabang, "Bulan": bulan, "Periode": periode, "Produk": nama,
         "Qty": qty, "Hari": hari, "Timestamp": ts, "Nama Lain": nama_lain.get(nama, "")}
        for nama, qty in qty_per_produk.items()
    ]
    all_rows = kept + new_rows
    # clear() tidak mengecilkan grid sheet, cuma isinya -- lalu tulis header
    # (1 baris, selalu muat) & append_rows utk isinya (auto-grow sheet kalau
    # perlu, pola yang sama dipakai gsheet_client._append_rows), supaya tidak
    # kejegal batas baris awal saat datanya sudah tumbuh lewat dari itu.
    ws.clear()
    ws.update([HEADER], "A1")
    if all_rows:
        ws.append_rows([[r.get(c, "") for c in HEADER] for r in all_rows],
                        value_input_option="USER_ENTERED")
    load_all.clear()


def avg_daily_qty(cabang: str, months: int = 6, periode: str = "Total",
                   exclude_bulan=None) -> dict:
    """{nama_norm: (nama_display, rata2_qty_per_hari)} dari <=`months` bulan
    TERBARU yang ada datanya utk cabang+periode ini (bulan di `exclude_bulan`
    tidak ikut dipilih sama sekali, mis. buat buang bulan puasa/anomali)."""
    exclude_bulan = set(exclude_bulan or ())
    rows = [r for r in load_all() if r.get("Cabang") == cabang and _periode_of(r) == periode]
    if not rows:
        return {}

    hari_per_bulan = {}
    for r in rows:
        b = r.get("Bulan")
        if b and b not in exclude_bulan and b not in hari_per_bulan:
            hari_per_bulan[b] = float(r.get("Hari") or 0)
    bulan_terpilih = set(sorted(hari_per_bulan, reverse=True)[:months])
    total_hari = sum(hari_per_bulan[b] for b in bulan_terpilih)
    if total_hari <= 0:
        return {}

    kanon, tampil = _kelompok_nama(rows)
    qty_per_produk = {}  # nama_norm -> [qty_total, nama_display, bulan_paling_awal]
    for r in rows:
        if r.get("Bulan") not in bulan_terpilih:
            continue
        nama = str(r.get("Produk", "")).strip()
        if not nama:
            continue
        n = kanon.get(norm(nama), norm(nama))
        b = r.get("Bulan")
        slot = qty_per_produk.setdefault(n, [0.0, tampil.get(n, nama), b])
        slot[0] += float(r.get("Qty") or 0)
        if b < slot[2]:
            slot[2] = b

    # Pembagi dihitung PER PRODUK: cuma hari sejak produk itu pertama muncul,
    # bukan seluruh jendela. Produk yang baru masuk bulan lalu kalau dibagi
    # 6 bulan hari akan terlihat 6x lebih lambat dari sebenarnya -- dan karena
    # histori 1-2 bulan belum cukup buat regresi tren, angka inilah yang dipakai
    # Proyeksi Stok Habis. Akibatnya produk baru yang justru laris tidak pernah
    # muncul di "Segera order" sampai benar-benar kehabisan.
    # Bulan kosong SESUDAH kemunculan pertama tetap ikut dibagi -- itu memang
    # hari jualan yang produknya ada tapi tidak laku (sama seperti monthly_series).
    out = _PetaNama(alias=kanon)
    for n, (qty, nama, bulan_mulai) in qty_per_produk.items():
        hari_hidup = sum(h for b, h in hari_per_bulan.items()
                         if b in bulan_terpilih and b >= bulan_mulai)
        out[n] = (nama, qty / hari_hidup if hari_hidup > 0 else 0.0)
    return out


def monthly_series(cabang: str, months: int = 6, periode: str = "Total",
                    exclude_bulan=None) -> dict:
    """{nama_norm: (nama_display, [(bulan_index, rata2_qty_per_hari_bulan_itu), ...])}
    dari <=`months` bulan TERBARU (dikurangi `exclude_bulan`), diurutkan
    kronologis lama->baru (bulan_index 0,1,2,...) -- dipakai regresi tren.
    Tiap bulan yg dipakai SELALU ada titiknya per produk (0 kalau produk itu
    nol laku bulan itu), sama spt prinsip avg_daily_qty -- bulan sepi tetap
    kehitung, bukan diabaikan begitu saja dari garis trennya."""
    exclude_bulan = set(exclude_bulan or ())
    rows = [r for r in load_all() if r.get("Cabang") == cabang and _periode_of(r) == periode]
    if not rows:
        return {}

    hari_per_bulan = {}
    for r in rows:
        b = r.get("Bulan")
        if b and b not in exclude_bulan and b not in hari_per_bulan:
            hari_per_bulan[b] = float(r.get("Hari") or 0)
    bulan_urut = sorted(sorted(hari_per_bulan, reverse=True)[:months])  # kronologis lama->baru
    if not bulan_urut:
        return {}
    bulan_terpilih = set(bulan_urut)
    idx_bulan = {b: i for i, b in enumerate(bulan_urut)}

    kanon, tampil = _kelompok_nama(rows)
    qty_per_produk_per_bulan = {}  # nama_norm -> [nama_display, {bulan: qty}]
    for r in rows:
        b = r.get("Bulan")
        if b not in bulan_terpilih:
            continue
        nama = str(r.get("Produk", "")).strip()
        if not nama:
            continue
        n = kanon.get(norm(nama), norm(nama))
        slot = qty_per_produk_per_bulan.setdefault(n, [tampil.get(n, nama), {}])
        slot[1][b] = slot[1].get(b, 0.0) + float(r.get("Qty") or 0)

    out = _PetaNama(alias=kanon)
    for n, (nama, qty_bulan) in qty_per_produk_per_bulan.items():
        # Buang bulan SEBELUM kemunculan pertama produk ini -- itu artinya
        # produknya belum ada/belum dijual, bukan "terjual 0" (beda makna).
        # Bulan kosong SETELAH kemunculan pertama tetap dihitung sbg titik 0,
        # itu histori asli (produk pernah ada tapi lagi sepi/nol bulan itu).
        bulan_mulai = min(qty_bulan)
        bulan_dipakai = [b for b in bulan_urut if b >= bulan_mulai]
        seri = [(idx_bulan[b], qty_bulan.get(b, 0.0) / hari_per_bulan[b]) for b in bulan_dipakai]
        out[n] = (nama, seri)
    return out


def laju_saat_ada_barang(seri) -> float:
    """Median qty/hari dari bulan-bulan yang ADA penjualannya (seri dari
    monthly_series). Untuk produk yang stoknya habis: bulan kosong sesudah
    stok habis bukan tanda tidak laku, jadi tidak ikut dihitung. Median, bukan
    rata-rata, supaya bulan stok habis di tengah bulan (penjualan setengah)
    tidak menarik angkanya ke bawah."""
    pos = sorted(y for _, y in seri if y > 0)
    if not pos:
        return 0.0
    m = len(pos) // 2
    return pos[m] if len(pos) % 2 else (pos[m - 1] + pos[m]) / 2


def bulan_terakhir_laku(seri):
    """bulan_index terakhir yang ada penjualannya, atau None."""
    idx = [x for x, y in seri if y > 0]
    return max(idx) if idx else None


def _linreg_nilai_terakhir(titik):
    """titik: [(x, y), ...]. Regresi least-squares sederhana (tanpa numpy),
    kembalikan (y_prediksi_di_x_terbesar, slope) -- y DIHALUSKAN di titik
    TERAKHIR yg diamati, BUKAN diekstrapolasi lewat data yg ada (lebih aman,
    tidak gampang meleset kalau trennya sebenarnya tidak linear terus).
    None kalau titik x-nya kurang dari 2 nilai berbeda (regresi tak bermakna)."""
    xs_unik = set(x for x, _ in titik)
    if len(xs_unik) < 2:
        return None
    n = len(titik)
    mean_x = sum(x for x, _ in titik) / n
    mean_y = sum(y for _, y in titik) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in titik)
    den = sum((x - mean_x) ** 2 for x, _ in titik)
    if den == 0:
        return None
    slope = num / den
    intercept = mean_y - slope * mean_x
    x_terakhir = max(x for x, _ in titik)
    return max(0.0, intercept + slope * x_terakhir), slope


def trend_avg_qty(cabang: str, months: int = 6, periode: str = "Total",
                   exclude_bulan=None, min_bulan_tren: int = 3) -> dict:
    """{nama_norm: (nama_display, rata2_flat, rata2_tren, slope_per_bulan)}.

    rata2_flat = sama persis dgn avg_daily_qty() (total qty / total hari).
    rata2_tren = hasil regresi linear di bulan TERAKHIR yg dipakai, supaya
    produk yg lagi tren naik/turun tidak ketarik ke rata-rata lama yg sudah
    tidak relevan (mis. cabang yang jualannya lagi tumbuh, 7 bulan lalu vs
    sekarang beda jauh -- rata-rata flat meremehkan kondisi sekarang).
    Fallback ke rata2_flat (slope=0.0) kalau datanya < `min_bulan_tren`
    bulan -- regresi butuh cukup titik biar tidak asal nebak dari noise."""
    flat_map = avg_daily_qty(cabang, months=months, periode=periode, exclude_bulan=exclude_bulan)
    seri_map = monthly_series(cabang, months=months, periode=periode, exclude_bulan=exclude_bulan)

    out = _PetaNama(alias=getattr(flat_map, "alias", {}))
    for n, (nama, rata2_flat) in flat_map.items():
        seri = seri_map.get(n, (nama, []))[1]
        hasil = _linreg_nilai_terakhir(seri) if len(seri) >= min_bulan_tren else None
        if hasil is None:
            out[n] = (nama, rata2_flat, rata2_flat, 0.0)
        else:
            nilai_tren, slope = hasil
            out[n] = (nama, rata2_flat, nilai_tren, slope)
    return out


def bulan_histori(cabang: str, months: int = 6, periode: str = "Total",
                   exclude_bulan=None) -> dict:
    """{nama_norm: jumlah_bulan_histori} di jendela yang sama dengan
    trend_avg_qty(). Dipakai untuk menandai produk yang taksirannya berdiri
    di atas data tipis: di bawah `min_bulan_tren` regresi tidak jalan sama
    sekali dan yang dipakai cuma rata-rata, jadi angkanya jauh lebih goyah."""
    seri_map = monthly_series(cabang, months=months, periode=periode, exclude_bulan=exclude_bulan)
    return _PetaNama({n: len(seri) for n, (_, seri) in seri_map.items()},
                     alias=getattr(seri_map, "alias", {}))


def hari_habis(stok, avg_qty_per_hari):
    """Proyeksi berapa hari lagi stok habis. None kalau tidak ada histori
    penjualan (avg 0 / tidak ada data) -- artinya tidak bisa diproyeksikan."""
    if not avg_qty_per_hari or avg_qty_per_hari <= 0:
        return None
    return stok / avg_qty_per_hari


# Cadangan Proyeksi Stok Habis untuk barang satuan (bukan kg-an), sejak
# 2026-12-22. Stok target = laju*hari + z*akar(laju*hari): cadangan tumbuh
# dengan akar jumlah yang diharapkan terjual, seperti naik-turun penjualan
# barang eceran yang dibeli satu-satu. Uji mundur (tebak 1-20 Des 2026 dari data
# s/d 30 Nov, stok untuk 10 hari, total stok disamakan dengan cara lama):
# barang yang kehabisan SULFAT 27,8% -> 19,6%, PIRANHA 37,3% -> 28,6%. Cadangan
# rata 20% memberi barang laris cadangan terlalu besar dan barang lambat
# terlalu kecil. Cadangan dari naik-turun harian kalah (21,4% / 31,7%) dan
# butuh data harian per barang yang tidak disimpan. z=1,28: SULFAT total stok
# sama dengan cara lama (kehabisan 19,2%), PIRANHA +3,6% stok (kehabisan 24,6%).
# Barang kg-an tetap cadangan persen: akar laju bergantung satuan (kg vs gram).
KEKUATAN_CADANGAN = 1.28


def laju_aman(laju, hari, z=KEKUATAN_CADANGAN) -> float:
    """Laju per hari ditambah cadangan, sehingga laju_aman*hari = stok target
    laju*hari + z*akar(laju*hari). 0 kalau tidak ada laju."""
    if not laju or laju <= 0 or not hari or hari <= 0:
        return 0.0
    return laju + z * math.sqrt(laju / hari)


def order_kemasan(perlu, isi):
    """(jumlah kemasan, jumlah satuan) untuk menutup `perlu` satuan kalau barang
    dibeli per kemasan isi `isi`. Dibulatkan ke ATAS: kurang satu biji pun butuh
    satu kemasan utuh. Isi tidak diketahui atau <= 1: (None, perlu)."""
    if not isi or isi <= 1:
        return None, perlu
    if not perlu or perlu <= 0:
        return 0, 0
    k = math.ceil(perlu / isi - 1e-9)
    return k, k * isi


def isi_kemasan_terbaru(rows) -> dict:
    """{(cabang, nama_norm): (isi, satuan_beli)} dari tab Isi Kemasan. Baris
    dengan Dicatat paling baru menang, jadi koreksi cukup menambah baris. Isi
    1 atau kosong = dibeli satuan, tidak dibulatkan."""
    out, kapan = {}, {}
    for r in rows:
        try:
            isi = float(str(r.get("Isi", "")).replace(",", "."))
        except ValueError:
            continue
        key = ((r.get("Cabang") or "").strip(), norm(r.get("Barang") or ""))
        t = r.get("Dicatat") or ""
        if key in kapan and t < kapan[key]:
            continue
        kapan[key] = t
        out[key] = (isi, (r.get("Satuan Beli") or "").strip())
    return out
