"""
Tab Laba Mingguan di halaman Laporan Operasional (khusus owner) -- laba asli
dari laporan transaksi Kasir Pintar, per cabang, per minggu (Senin–Minggu)
atau per bulan, dan ke mana uangnya.

Bukan halaman sendiri: views/laporan_operasional.py menjalankan skrip ini
(runpy) sesudah login, hanya kalau tab ini yang dipilih.

Pertanyaan owner (2026-12-11): laba bersih ±Rp31 juta sebulan, tapi uang
tunai + rekening di akhir bulan tidak sampai Rp10 juta. Rumus dan alasannya
ada di laba_mingguan.py; tab ini hanya menampilkan.

Alur mingguan owner:
1. Senin, unduh laporan transaksi minggu lalu dari Kasir Pintar, satu file per
   cabang, lalu unggah di sini dan simpan. Yang disimpan hanya ringkasan per
   cabang per hari (tab "KP Harian"), jadi minggu-minggu lama tetap terbaca
   tanpa mengunggah ulang. Begitu disimpan, file mentahnya dibuang dari RAM
   (hemat_memori.buang_unggahan); rincian per barang tetap tampil dari
   ringkasannya sampai tab browser ditutup.
2. Isi saldo uang tunai + rekening per tutup toko hari Minggu (dan di akhir
   bulan, malam stok opname). Dari dua saldo berturut-turut terlihat berapa
   laba yang benar-benar jadi uang.
3. Biaya dicatat di Pengeluaran Operasional per cabang; Pribadi, Peralatan,
   dan Belanja Barang (Transfer) dicatat tapi bukan biaya (lihat
   laba_mingguan.KATEGORI_DI_LUAR_LABA).

Tata letak untuk laptop (halaman ini lebar, lihat app.py): unggah dilipat
begitu data ada, pilihan periode satu baris, empat kartu angka utama, lalu
bagian yang saling terkait berdampingan. Tidak ada st.tabs: tabel di tab
tersembunyi bisa tergambar 52 px (CLAUDE.md).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

import hemat_memori
import ingat_pilihan
import laba_mingguan as LM
import stok_opname as SO
from gsheet_client import append_kp_harian, append_riwayat_harga, append_saldo, load_all_laba

JAKARTA = ZoneInfo("Asia/Jakarta")
RUPIAH = st.column_config.NumberColumn(format="localized")
PERSEN = st.column_config.NumberColumn(format="%.1f%%")
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus",
         "September", "Oktober", "November", "Desember"]
# Toko tutup ±20.00; laporan yang transaksi terakhirnya jauh sebelum itu
# kemungkinan diunduh sebelum toko tutup.
JAM_TUTUP_MINIMAL = "19:30"
# Owner sempat mengira gaji akhir bulan diambil dari laba bersih yang disisihkan
# (2026-12-15); jatah gajinya sudah dipotong tiap Senin sebelum laba bersih.
GAJI_DARI_OPERASIONAL = ("Gaji, sewa, listrik, dan uang rumah tangga akhir bulan dibayar dari kantong operasional, "
                         "bukan dari laba bersih.")


def rp(v: float) -> str:
    """Rp81,7 jt / Rp860 rb / −Rp1,2 jt -- cukup teliti untuk dibaca owner."""
    if abs(v) < 500:
        return "Rp0"
    tanda = "−" if v < 0 else ""
    v = abs(v)
    if v >= 1_000_000:
        return f"{tanda}Rp{v / 1e6:,.1f} jt".replace(",", "#").replace(".", ",").replace("#", ".")
    return f"{tanda}Rp{v / 1e3:,.0f} rb".replace(",", ".")


def tg(d: date) -> str:
    return f"{d:%d/%m}"


# Railway menagih RAM per menit (hemat_memori.py): yang disimpan di cache hanya
# ringkasan per hari/produk (±0,4 MB per file), bukan ±11 ribu baris transaksi.
# Cukup untuk mengisi riwayat 3 bulan dua cabang sekaligus tanpa membaca ulang
# file tiap klik; dikosongkan begitu Simpan ditekan.
@st.cache_data(max_entries=30, ttl=900, show_spinner=False)
def olah_file(isi: bytes) -> dict:
    return LM.olah_laporan(LM.baca_laporan_kp(isi))


# Login sudah dicek di views/laporan_operasional.py; ini hanya pengaman
# kalau skrip ini suatu saat dijalankan dari tempat lain.
if not st.session_state.get("ops_authenticated"):
    st.stop()

if st.session_state.get("lm_pesan"):
    st.success(st.session_state.pop("lm_pesan"))

try:
    with st.spinner("Memuat data..."):
        data = load_all_laba()
except RuntimeError as e:
    st.error(str(e))
    st.stop()

sekarang = datetime.now(JAKARTA).replace(tzinfo=None)
hari_ini = sekarang.date()
cabang_list = sorted({r["Nama Cabang"] for r in data["cabang"] if r.get("Nama Cabang")})
kp = LM.kp_terbaru(data["kp"])
ops = LM.ringkas_operasional(data["operasional"])
laci = LM.laci_per_hari(data["laporan"])
sortir_hari = LM.sortir_per_hari(data["sortir"])
saldo = LM.saldo_per_tanggal(data["saldo"])
riwayat = LM.riwayat_harga(data["harga"])


def harga(v: float) -> str:
    """79.000 / −6.000 -- harga per unit ditulis penuh, bukan Rp79 rb."""
    return ("−" if v < 0 else "") + f"{abs(v):,.0f}".replace(",", ".")


def persen(v: float) -> str:
    return ("−" if v < 0 else "+") + f"{abs(v):.1f}%".replace(".", ",")


def rp_tanda(v: float) -> str:
    return ("+" if round(v / 1000) > 0 else "") + rp(v)


def judul(teks: str, ket: str = "") -> None:
    st.markdown(f"#### {teks}")
    if ket:
        st.caption(ket)


# ====================================================================== unggah
terakhir = {c: max((d for (cab, d) in kp if cab == c), default=None) for c in cabang_list}
status_simpan = ", ".join(f"{c} {tg(date.fromisoformat(d)) if d else 'belum ada'}" for c, d in terakhir.items())
kunci_unggah = f"lm_unggah_{st.session_state.setdefault('lm_unggah_v', 0)}"
with st.expander(f"📤 Unggah laporan transaksi · tersimpan sampai {status_simpan}",
                 expanded=not kp or bool(st.session_state.get(kunci_unggah))):
    st.caption(
        "Tiap Senin: unduh laporan transaksi Senin–Minggu dari Kasir Pintar, satu file per cabang, lalu unggah dan "
        "simpan. Untuk mengisi riwayat lama, pilih banyak file sekaligus; lebih ringan dari laptop."
    )
    # Key berganti sesudah Simpan, supaya kotak unggah kosong lagi (hemat_memori.buang_unggahan).
    files = st.file_uploader(
        "Laporan_….xls (berisi sheet TransaksiBarang); boleh dua cabang sekaligus",
        type=["xls"], accept_multiple_files=True, key=kunci_unggah,
    )
    per_file = []
    for f in files or []:
        isi = f.getvalue()
        jenis_f = SO.jenis_file(isi)
        if jenis_f != SO.FILE_LAPORAN:
            st.error(f"**{f.name}**: " + SO.pesan_salah_file(jenis_f, SO.FILE_LAPORAN))
            continue
        cab = SO.cabang_dari_nama_file(f.name)
        if cab not in cabang_list:
            st.error(
                f"**{f.name}**: cabangnya tidak terbaca dari nama file. Unggah dengan nama asli dari Kasir Pintar "
                f"({', '.join(f'Laporan_{k}_… = {v}' for k, v in SO.KP_ID.items())})."
            )
            continue
        try:
            per_file.append((cab, f.name, olah_file(isi)))
        except ValueError as e:
            st.error(f"**{f.name}**: {e}")
    unggahan = LM.gabung_file(per_file) if per_file else None

    if unggahan:
        baris_tabel, simpan = [], []
        for (cab, d), h in sorted(unggahan["hari"].items()):
            tanggal = date.fromisoformat(d)
            if tanggal >= hari_ini:
                status = "hari ini belum selesai, tidak disimpan"
            else:
                status = "menggantikan data lama" if (cab, d) in kp else "baru"
                if h["Terakhir"] < JAM_TUTUP_MINIMAL:
                    status += f" · transaksi terakhir {h['Terakhir']}, diunduh sebelum tutup?"
                simpan.append((cab, d, h))
            baris_tabel.append({"Cabang": cab, "Tanggal": tanggal, "Omzet": round(h["Omzet"]),
                                "Struk": h["Struk"], "Terakhir": h["Terakhir"], "Status": status})
        st.dataframe(pd.DataFrame(baris_tabel), hide_index=True, width="stretch", height=min(400, 38 + 35 * len(baris_tabel)),
                     column_config={"Omzet": RUPIAH, "Tanggal": st.column_config.DateColumn(format="DD/MM/YYYY")})
        if simpan and st.button(f"Simpan {len(simpan)} hari", type="primary", key="lm_simpan_kp"):
            waktu = sekarang.strftime("%Y-%m-%d %H:%M:%S")
            rows = []
            for cab, d, h in simpan:
                form, modal = LM.nilai_sortir(data["sortir"], cab, d, unggahan["harga_beli"].get(cab, {}))
                rows.append({
                    "Cabang": cab, "Tanggal": d, "Omzet": round(h["Omzet"]), "HPP": round(h["HPP"]),
                    "Struk": h["Struk"], "Omzet HB Kosong": round(h["Omzet HB Kosong"]), "Baris": h["Baris"],
                    "Sortir Form": round(form), "Sortir Modal": round(modal),
                    "File": unggahan["sumber"][(cab, d)], "Diunggah": waktu,
                })
            harga_baru = LM.harga_untuk_disimpan(riwayat, unggahan, {(c, d) for c, d, _ in simpan}, waktu)
            with st.spinner("Menyimpan..."):
                # harga dulu: kalau KP Harian gagal lalu diulang, harga yang sama tidak tercatat dua kali
                if harga_baru:
                    append_riwayat_harga(harga_baru)
                append_kp_harian(rows)
            # rincian per barang tetap untuk bagian Barang; file mentah dan cache-nya dibuang
            st.session_state.lm_rincian = unggahan
            hemat_memori.buang_unggahan(files)
            olah_file.clear()
            st.session_state.lm_unggah_v += 1
            st.session_state.lm_pesan = (
                f"{len(rows)} hari tersimpan, {len(harga_baru)} catatan harga baru. "
                "File laporannya sudah dilepas dari memori."
            )
            st.rerun()

if not kp:
    st.info("Belum ada laporan yang tersimpan. Unggah laporan transaksi minggu lalu di atas.")
    st.stop()

# ====================================================================== periode
tanggal_kp = sorted({date.fromisoformat(d) for (_, d) in kp})
k_jenis, k_periode, k_ket = st.columns([1.7, 2.6, 3], vertical_alignment="bottom")
with k_jenis:
    jenis = st.segmented_control("Lihat", ["Per minggu", "Per bulan"], default="Per minggu", key="lm_jenis") or "Per minggu"
if jenis == "Per bulan":
    pilihan = sorted({d.replace(day=1) for d in tanggal_kp}, reverse=True)
    rentang = {p: (p, LM.akhir_bulan(p)) for p in pilihan}

    def label(p):
        return f"{BULAN[p.month - 1]} {p.year}"
else:
    pilihan = sorted({LM.senin(d) for d in tanggal_kp}, reverse=True)
    rentang = {p: (p, p + timedelta(days=6)) for p in pilihan}

    def label(p):
        return f"{tg(p)} – {tg(p + timedelta(days=6))}/{(p + timedelta(days=6)).year}"


def kelengkapan(p) -> str:
    hari = LM.daftar_hari(*rentang[p])
    ada = sum((c, d.isoformat()) in kp for d in hari for c in cabang_list)
    perlu = len(hari) * len(cabang_list)
    return "lengkap" if ada == perlu else f"{ada} dari {perlu} hari-cabang"


# Senin dibuka untuk minggu lalu: yang terpilih pertama kali periode lengkap terakhir, bukan yang masih berjalan
i_awal = next((i for i, q in enumerate(pilihan) if rentang[q][1] < hari_ini and kelengkapan(q) == "lengkap"), 0)
with k_periode:
    p = st.selectbox("Periode", pilihan, index=i_awal, format_func=lambda p: f"{label(p)} · {kelengkapan(p)}",
                     key=f"lm_p_{jenis}")
dari, sampai = rentang[p]
_rekap, _modal = {}, {}


def rekap(a: date, b: date) -> dict:
    """rekap_periode sekali per rentang per run (dipakai kartu, tren, dan Bisa ditabung)."""
    if (a, b) not in _rekap:
        _rekap[(a, b)] = LM.rekap_periode(a, b, cabang_list, kp, sortir_hari, laci, ops, hari_ini)
    return _rekap[(a, b)]


def modal_naik(a: date, b: date) -> float:
    """Tambahan modal (minus = uang lepas) karena harga beli berubah di rentang itu, sebesar stok sekali
    belanja tiap barang (LM.HARI_STOK; bagian Perubahan harga)."""
    if (a, b) not in _modal:
        _modal[(a, b)] = (LM.ringkas_perubahan(LM.perubahan_harga(riwayat, cabang_list, a, b))["Tambah Modal"]
                          if riwayat else 0.0)
    return _modal[(a, b)]


rk = rekap(dari, sampai)
t = rk["Total"]
with k_ket:
    if sampai >= hari_ini:
        st.caption(f"⏳ Periode ini masih berjalan sampai {tg(sampai)}; angkanya untuk hari yang sudah diunggah saja.")

catatan_atas = []
hari_kosong = [f"{c} " + ", ".join(tg(d) for d in rk[c]["Hari Kosong"] if d < hari_ini)
               for c in cabang_list if any(d < hari_ini for d in rk[c]["Hari Kosong"])]
if hari_kosong:
    catatan_atas.append(
        "Belum semua hari diunggah (" + "; ".join(hari_kosong) + "); laba hanya untuk hari yang sudah ada "
        "laporannya, omzet dan biayanya sama-sama."
    )
if t["Gaji Sekaligus"]:
    catatan_atas.append(
        "Gaji " + ", ".join(f"{BULAN[int(m[5:]) - 1]} {m[:4]}" for m in t["Gaji Sekaligus"])
        + " tercatat sekaligus di satu cabang, jadi **laba per cabang belum bisa dibaca** (total tetap benar). "
        "Catat gaji di cabang tempat orangnya bekerja."
    )
rt_kosong = LM.rumah_tangga_belum_dicatat(ops, dari, sampai, hari_ini)
if rt_kosong:
    catatan_atas.append(
        "Uang rumah tangga " + ", ".join(f"{BULAN[int(m[5:]) - 1]} {m[:4]}" for m in rt_kosong)
        + " belum dicatat, jadi biaya operasional dan kantong operasional terhitung terlalu kecil. Catat di "
        f"Pengeluaran Operasional dengan kategori **{LM.RUMAH_TANGGA}**."
    )
if t["Omzet HB Kosong"] > 0.005 * t["Omzet"]:
    catatan_atas.append(
        f"Penjualan {rp(t['Omzet HB Kosong'])} harga belinya kosong di Kasir Pintar, jadi seluruhnya terhitung "
        "untung. Isi harga belinya; daftarnya di bagian Barang saat filenya diunggah."
    )
if catatan_atas:
    st.warning("\n".join(f"- {c}" for c in catatan_atas))

# ---------------------------------------------------------------- hitungan dulu, tampil sesudahnya
ubah = LM.perubahan_harga(riwayat, cabang_list, dari, sampai) if riwayat else []
beli = [u for u in ubah if u["Harga Beli Berubah"]]
jual = [u for u in ubah if not u["Harga Beli Berubah"]]
s_harga = LM.ringkas_perubahan(ubah)
tambah_modal = s_harga["Tambah Modal"] if beli else 0.0
_modal[(dari, sampai)] = tambah_modal
ambil = LM.boleh_diambil(t, tambah_modal) if jenis == "Per minggu" else None
harian = LM.selisih_laporan_harian(dari, sampai, cabang_list, kp, laci)
tak_lapor = {c: sum(h["Selisih"] for h in harian if h["Cabang"] == c) for c in cabang_list}
# hari dengan laporan hilang/dobel/salah cabang ikut di total, tapi bukan penjualan 19.30–20.00
janggal = [h for h in harian if h["Catatan"]]
tak_lapor_biasa = sum(h["Selisih"] for h in harian if not h["Catatan"])
i_p = pilihan.index(p)
sebelum = None
if i_p + 1 < len(pilihan):
    sebelum = rekap(*rentang[pilihan[i_p + 1]])["Total"]
banding = sebelum is not None and t["Lengkap"] and sebelum["Lengkap"]


def beda(kunci: str):
    """Perubahan dari periode sebelumnya untuk delta st.metric. Streamlit hanya
    membaca tanda minus ASCII "-" di depan teks sebagai turun (panah ke bawah,
    merah); minus tipografi "−" dari persen() terbaca naik dan hijau."""
    if not banding or not sebelum[kunci]:
        return None
    teks = persen((t[kunci] / sebelum[kunci] - 1) * 100).replace("−", "-")
    return f"{teks} vs {'minggu' if jenis == 'Per minggu' else 'bulan'} lalu"


# 8 periode terakhir sampai periode yang dipilih, untuk tabel tren dan grafik mini di kartu
tren = []
for q in sorted(q for q in pilihan if q <= p)[-8:]:
    r = rekap(*rentang[q])["Total"]
    tren.append({"Periode": label(q), "Omzet": round(r["Omzet"]), "Laba kotor": round(r["Laba Kotor"]),
                 "Laba bersih": round(r["Laba Bersih"]), "Lengkap": "ya" if r["Lengkap"] else "belum"})
mini = {"chart_type": "bar"} if len(tren) > 2 else {}
# kartu sama tinggi walau hanya dua yang punya grafik mini
setinggi = {"border": True, "height": "stretch"}

# ====================================================================== kartu angka utama
m1, m2, m3, m4 = st.columns(4)
m1.metric("Omzet", rp(t["Omzet"]), delta=beda("Omzet"), **setinggi,
          **({"chart_data": [x["Omzet"] for x in tren], **mini} if mini else {}))
m2.metric("Laba kotor", rp(t["Laba Kotor"]), **setinggi, delta_color="off",
          delta=f"margin {t['Laba Kotor'] / t['Omzet'] * 100:.1f}%".replace(".", ",") if t["Omzet"] else None)
m3.metric("Laba bersih", rp(t["Laba Bersih"]), **setinggi,
          **({"chart_data": [x["Laba bersih"] for x in tren], **mini} if mini else {}),
          delta=(f"{t['Laba Bersih'] / t['Omzet'] * 100:.1f}% dari omzet".replace(".", ",") if t["Omzet"] else None),
          delta_color="normal")
if ambil:
    m4.metric("Dipindahkan Senin", rp(ambil["Jumlah"]), **setinggi, delta_color="off",
              delta=f"{ambil['Persen Margin']:.0f}% dari margin" if ambil["Persen Margin"] is not None else None,
              help="Operasional + tabungan; rinciannya di kotak Dipindahkan Senin di bawah.")
else:
    m4.metric("Penjualan 19.30–20.00", rp(tak_lapor_biasa), **setinggi, delta_color="off",
              delta=(f"{len(janggal)} hari laporannya perlu dicek" if janggal else "sesudah laporan kasir")
              if harian else None,
              help="Penjualan Kasir Pintar sesudah kasir menghitung, diterima owner langsung. Hari yang laporannya "
                   "hilang, dobel, atau salah cabang tidak ikut; daftarnya di bagian Penjualan sesudah laporan kasir.")

# ====================================================================== air terjun laba
# Owner bingung membedakan laba bersih dan kantong operasional (2026-12-15).
# Dimulai dari laba kotor, bukan omzet: dengan omzet Rp169 jt di sumbu yang
# sama, batang Rp1–8 jt yang ditanyakan jadi terlalu kecil dibaca. Warna
# mengikuti peran (palet dataviz, slot 1–2 + abu netral): biru = laba, oranye =
# dipindahkan Senin ke kantong, abu = biaya lain. Label angka pakai warna teks,
# yang di tema gelap harus terang (st.context.theme ada di 1.50 dan 1.59.2;
# tanpa ini angka tampil hitam di atas latar gelap).
WARNA_AIR = {"Laba": "#2a78d6", "Dipindahkan ke kantong": "#eb6834", "Biaya lain": "#9a9890"}
WARNA_AIR_GELAP = {"Laba": "#3987e5", "Dipindahkan ke kantong": "#d95926", "Biaya lain": "#8a8984"}


def air_terjun(t: dict, ambil, gelap: bool = False) -> alt.Chart:
    warna = WARNA_AIR_GELAP if gelap else WARNA_AIR
    lain = t["Sortir"] + t["Biaya Laci"] + t["Penyusutan"]
    langkah = [
        ("Laba kotor", t["Laba Kotor"], "Laba", "Penjualan dikurangi modal barang yang terjual."),
        ("Ke kantong\noperasional", -t["Biaya Operasional"], "Dipindahkan ke kantong",
         "Tagihan toko dan uang rumah tangga: gaji, sewa, listrik, plastik, dll. Dipindahkan Senin, dibayar "
         "akhir bulan."),
        ("Sortir, laci,\npenyusutan", -lain, "Biaya lain",
         "Barang terbuang, biaya kecil dari laci, dan cicilan peralatan (1/48 per bulan)."),
        ("Laba bersih", t["Laba Bersih"], "Laba", "Untung Anda setelah semua tagihan."),
    ]
    if ambil:
        langkah += [
            ("Ke kantong\ntabungan", -ambil["Cadangan"], "Dipindahkan ke kantong",
             f"{LM.PERSEN_CADANGAN}% laba bersih, dikurangi tambah modal kalau harga beli naik (ditambah kalau "
             "turun). Dipindahkan Senin; milik Anda."),
            ("Tetap di\nuang belanja", t["Laba Bersih"] - ambil["Cadangan"], "Laba",
             "Sisa laba bersih: modal tambahan karena harga beli naik, dan bantalan belanja."),
        ]
    baris, level = [], 0.0
    for nama, nilai, jenis_, ket in langkah:
        dari, ke = (0.0, nilai) if jenis_ == "Laba" else (level, level + nilai)
        level = ke
        baris.append({"Langkah": nama, "Dari": dari, "Ke": ke, "Atas": max(dari, ke), "Jenis": jenis_,
                      "Label": (rp(nilai) if nilai >= 0 or jenis_ == "Laba" else "−" + rp(-nilai)),
                      "Nilai": rp(nilai), "Keterangan": ket})
    df_air = pd.DataFrame(baris)
    x = alt.X("Langkah:N", sort=None, title=None,
              scale=alt.Scale(paddingInner=0.35, paddingOuter=0.2),
              axis=alt.Axis(labelAngle=0, labelExpr="split(datum.label, '\\n')", labelPadding=8,
                            labelFontSize=12, ticks=False, domain=False))
    tip = [alt.Tooltip("Langkah:N", title="Langkah"), alt.Tooltip("Nilai:N", title="Nilai"),
           alt.Tooltip("Keterangan:N", title="Artinya")]
    batang = alt.Chart(df_air).mark_bar(cornerRadius=4).encode(
        x=x,
        y=alt.Y("Dari:Q", title=None, axis=alt.Axis(labelExpr="format(datum.value / 1e6, '.0f') + ' jt'",
                                                   tickCount=5, domain=False, ticks=False)),
        y2="Ke:Q",
        color=alt.Color("Jenis:N", title=None, legend=alt.Legend(orient="top", direction="horizontal"),
                        scale=alt.Scale(domain=list(warna), range=list(warna.values()))),
        tooltip=tip,
    )
    angka = alt.Chart(df_air).mark_text(dy=-9, fontSize=13, fontWeight=600,
                                        color="#fafafa" if gelap else "#0b0b0b").encode(
        x=x, y=alt.Y("Atas:Q"), text="Label:N", tooltip=tip)   # tanpa ini angka menampilkan kolom mentah
    return (batang + angka).properties(height=300, width="container")


with st.container(border=True):
    judul("🌊 Ke mana laba kotor minggu ini" if ambil else "🌊 Ke mana laba kotor periode ini",
          f"Omzet {rp(t['Omzet'])} − modal barang yang terjual {rp(t['HPP'])} = laba kotor {rp(t['Laba Kotor'])}. "
          "Laba kotor dibagi tiga: tagihan toko (kantong operasional), barang terbuang dan biaya kecil, dan laba "
          "bersih Anda." + (" Dari laba bersih, sebagian dipindahkan ke kantong tabungan; sisanya tetap di uang "
                            "belanja." if ambil else "") + " " + GAJI_DARI_OPERASIONAL)
    st.altair_chart(air_terjun(t, ambil, gelap=getattr(st.context.theme, "type", None) == "dark"))

# ====================================================================== laba | dipindahkan Senin
kiri, kanan = st.columns([3, 2], gap="medium")
with kiri, st.container(border=True):
    judul("💰 Laba per cabang")

    def baris_laba(nama, fn, persen_=False):
        out = {"Pos": nama}
        for c in cabang_list + ["Total"]:
            v = fn(rk[c])
            out[c] = (f"{v:.1f}%".replace(".", ",") if v is not None else "–") if persen_ else rp(v)
        return out

    tabel = [
        baris_laba("Omzet", lambda r: r["Omzet"]),
        baris_laba("− Modal barang terjual", lambda r: -r["HPP"]),
        baris_laba("= Laba kotor", lambda r: r["Laba Kotor"]),
        baris_laba("   margin kotor", lambda r: r["Laba Kotor"] / r["Omzet"] * 100 if r["Omzet"] else None, True),
        baris_laba("− Sortir (nilai modal)", lambda r: -r["Sortir"]),
        baris_laba("− Biaya operasional", lambda r: -r["Biaya Operasional"]),
        baris_laba("− Biaya kecil dari laci", lambda r: -r["Biaya Laci"]),
        baris_laba("− Penyusutan peralatan", lambda r: -r["Penyusutan"]),
        baris_laba("= Laba bersih", lambda r: r["Laba Bersih"]),
        baris_laba("   margin bersih", lambda r: r["Laba Bersih"] / r["Omzet"] * 100 if r["Omzet"] else None, True),
    ]
    st.dataframe(pd.DataFrame(tabel), hide_index=True, width="stretch", height=38 + 35 * len(tabel))
    sumber = sorted({s for c in cabang_list for s in rk[c]["Sumber Biaya"]})
    st.caption(
        "Modal barang = harga beli di Kasir Pintar saat terjual; sortir dinilai dengan harga beli yang sama. "
        "Biaya operasional = biaya sebulan dibagi jumlah hari (" + "; ".join(sumber) + "), termasuk uang rumah "
        "tangga (bulan berjalan memakai angka bulan lalu). Pribadi, peralatan, "
        "dan belanja transfer bukan biaya; peralatan dibebankan 1/48 per bulan."
    )
    if len(tren) > 1:
        with st.expander(f"Periode sebelumnya ({len(tren)} terakhir; grafik mini di kartu Omzet dan Laba bersih)"):
            st.dataframe(pd.DataFrame(tren[::-1]), hide_index=True, width="stretch",
                         column_config={"Omzet": RUPIAH, "Laba kotor": RUPIAH, "Laba bersih": RUPIAH})

with kanan, st.container(border=True):
    if ambil:
        judul("📅 Dipindahkan Senin", "Dari uang belanja ke dua kantong, sekali seminggu untuk minggu yang lalu.")
        a1, a2 = st.columns(2)
        a1.metric("Ke kantong operasional", rp(ambil["Operasional"]),
                  help="Jatah gaji, sewa, listrik, wifi, bonus, dan uang rumah tangga untuk minggu ini. Dibayar akhir "
                       "bulan dari kantong ini.")
        a2.metric("Ke kantong tabungan", rp(ambil["Cadangan"]),
                  help=f"{LM.PERSEN_CADANGAN}% laba bersih, dikurangi tambah modal kalau harga beli naik, ditambah "
                       "kalau harga beli turun.")
        st.markdown(f"💡 {GAJI_DARI_OPERASIONAL}")
        st.markdown(
            f"Uang masuk **{rp(ambil['Uang Masuk'])}** (setoran Laporan Harian {rp(ambil['Setoran'])} + penjualan "
            f"19.30–20.00 {rp(ambil['Penjualan Malam'])}) − dipindahkan **{rp(ambil['Jumlah'])}** "
            f"= **{rp(ambil['Untuk Belanja'])}** tetap untuk belanja."
            + (f" ({ambil['Persen Margin']:.0f}% dari margin.)" if ambil["Persen Margin"] is not None else "")
        )
        if not t["Lengkap"]:
            st.warning("Laporan minggu ini belum lengkap: angkanya hanya untuk hari yang sudah diunggah.")
        if ambil["Laba Bersih"] <= 0:
            st.warning(
                "Laba bersih minggu ini tidak positif, jadi tidak ada yang masuk kantong tabungan. Cek penjualan, kenaikan harga beli, "
                "atau biaya besar minggu ini."
            )
        elif ambil["Kenaikan Modal"] >= 500:
            st.caption(
                f"Tabungan sudah dikurangi {rp(ambil['Kenaikan Modal'])} karena harga beli naik (bagian Perubahan "
                "harga): membeli ulang stok sekali belanja butuh uang lebih banyak."
            )
        elif ambil["Kenaikan Modal"] <= -500:
            st.caption(
                f"Tabungan sudah ditambah {rp(-ambil['Kenaikan Modal'])} karena harga beli turun (bagian Perubahan "
                "harga): membeli ulang stok sekali belanja butuh uang lebih sedikit."
            )
        st.caption(
            f"Kantong tabungan {LM.PERSEN_CADANGAN}% laba bersih; sisanya tetap di uang belanja sebagai bantalan, "
            "karena kenaikan stok tidak terlihat di laba. Uang belanja kurang di tengah minggu: pakai kantong tabungan "
            "dulu, kantong operasional paling akhir."
        )
    else:
        judul("📦 Nilai stok hasil stok opname")
        bulan_ini, bulan_lalu = f"{dari:%Y-%m}", f"{(dari - timedelta(days=1)):%Y-%m}"
        baris_so = []
        for c in cabang_list:
            a = LM.nilai_stok_so(data["so_hasil"], c, bulan_ini)
            b = LM.nilai_stok_so(data["so_hasil"], c, bulan_lalu)
            baris_so.append({"Cabang": c, "Bulan ini": round(a["Nilai"]) if a else None,
                             "Barang": a["Barang"] if a else None,
                             "Bulan lalu": round(b["Nilai"]) if b else None,
                             "Berubah": round(a["Nilai"] - b["Nilai"]) if a and b else None})
        if any(b["Bulan ini"] for b in baris_so):
            st.dataframe(pd.DataFrame(baris_so), hide_index=True, width="stretch",
                         column_config={"Bulan ini": RUPIAH, "Bulan lalu": RUPIAH, "Berubah": RUPIAH})
            st.caption(
                "Jumlah seharusnya × harga beli Kasir Pintar, dari hasil Proses malam terakhir tiap barang. Hanya "
                "barang yang ikut stok opname, ±40–45% modal barang terjual: sayur, buah, lauk, frozen, beras "
                "kiloan, dll. tidak ikut. Beras kemasan ikut sejak 11/12."
            )
        else:
            st.caption("Belum ada hasil stok opname yang diproses bulan ini.")
        st.caption("Pilih **Per minggu** untuk melihat yang dipindahkan tiap Senin.")

# ====================================================================== bisa ditabung
# Permintaan owner 2026-12-15: yang bisa ditabung tiap minggu/bulan, tetap
# ditulis kalau minus, dan perkiraan dibanding yang terjadi, supaya terlihat ke
# mana uangnya mengalir. Hitungannya di laba_mingguan (tabungan,
# perkiraan_laba, banding_cadangan). Uang pribadi dan peralatan dihitung per
# tanggal bayar di Pengeluaran Operasional, semua hari.
satuan = "minggu" if jenis == "Per minggu" else "bulan"
keluar_semua = LM.keluar_tabungan(data["operasional"])


def untuk_apa(a: date, b: date) -> str:
    return "; ".join(f"{k[3] or k[1]} {rp(k[2])}" for k in keluar_semua if a <= k[0] <= b)


def label_pendek(q) -> str:
    return tg(q) if jenis == "Per minggu" else f"{BULAN[q.month - 1][:3]} {q:%y}"


periode_tab = []
for q in sorted(q for q in pilihan if q <= p):
    a, b = rentang[q]
    r = rekap(a, b)
    berjalan = b >= hari_ini
    periode_tab.append({
        "Periode": label(q), "Pendek": label_pendek(q), "Dari": a, "Sampai": b, "Berjalan": berjalan,
        "Laba Bersih": r["Total"]["Laba Bersih"], "Tambah Modal": modal_naik(a, b),
        "Pribadi": r["Total"]["Pribadi"], "Peralatan": r["Total"]["Peralatan"], "Untuk Apa": untuk_apa(a, b),
        "Perkiraan Laba": LM.perkiraan_laba(r, cabang_list, (b - a).days + 1) if berjalan else None,
    })
tabung = LM.tabungan(periode_tab)
for x in tabung:
    x["Perkiraan"] = (LM.bisa_ditabung({"Laba Bersih": x["Perkiraan Laba"]}, x["Tambah Modal"])
                      if x["Perkiraan Laba"] is not None else None)
ini = tabung[-1]
mulai_tabung = max(tabung[0]["Dari"], tanggal_kp[0])

# Bulan yang masih berjalan: yang sudah terjadi dibanding perkiraan sebulan dan bulan lalu.
bulan_jalan = tanggal_kp[-1].replace(day=1)
akhir_jalan = LM.akhir_bulan(bulan_jalan)
banding_bulan = None
if akhir_jalan >= hari_ini:
    r_j = rekap(bulan_jalan, akhir_jalan)
    perk_lb = LM.perkiraan_laba(r_j, cabang_list, akhir_jalan.day)
    if perk_lb is not None:
        modal_j = modal_naik(bulan_jalan, akhir_jalan)
        bisa_j = LM.bisa_ditabung(r_j["Total"], modal_j)
        perk_bisa = LM.bisa_ditabung({"Laba Bersih": perk_lb}, modal_j)
        keluar_j = r_j["Total"]["Pribadi"] + r_j["Total"]["Peralatan"]
        hari_akhir = max(d for d in tanggal_kp if d >= bulan_jalan)
        kolom = {
            f"Sampai {tg(hari_akhir)}": (r_j["Total"]["Laba Bersih"], bisa_j, keluar_j),
            "Perkiraan sebulan": (perk_lb, perk_bisa, keluar_j),
        }
        bulan_lalu = (bulan_jalan - timedelta(days=1)).replace(day=1)
        if any(bulan_lalu <= d < bulan_jalan for d in tanggal_kp):
            r_l = rekap(bulan_lalu, LM.akhir_bulan(bulan_lalu))["Total"]
            kolom[f"{BULAN[bulan_lalu.month - 1]}" + ("" if r_l["Lengkap"] else " (belum lengkap)")] = (
                r_l["Laba Bersih"], LM.bisa_ditabung(r_l, modal_naik(bulan_lalu, LM.akhir_bulan(bulan_lalu))),
                r_l["Pribadi"] + r_l["Peralatan"])
        banding_bulan = [
            {"Pos": "Laba bersih", **{k: rp(v[0]) for k, v in kolom.items()}},
            {"Pos": "Bisa ditabung", **{k: rp(v[1]) for k, v in kolom.items()}},
            {"Pos": "− Pribadi & peralatan", **{k: rp(-v[2]) for k, v in kolom.items()}},
            {"Pos": "= Sisa", **{k: rp(v[1] - v[2]) for k, v in kolom.items()}},
        ]

# Semua minggu yang ada datanya, untuk tabel minggu 1, 2, 3 per bulan dan
# perbandingan kantong tabungan (dipindahkan tiap Senin). Di tampilan per
# minggu rekap/modal_naik-nya sudah tersimpan dari periode di atas.
mingguan_rows = []
for s_ in sorted({LM.senin(d) for d in tanggal_kp}):
    e_ = s_ + timedelta(days=6)
    r_ = rekap(s_, e_)["Total"]
    mingguan_rows.append({"Dari": s_, "Sampai": e_, "Laba Bersih": r_["Laba Bersih"],
                          "Tambah Modal": modal_naik(s_, e_), "Pribadi": r_["Pribadi"],
                          "Peralatan": r_["Peralatan"], "Lengkap": r_["Lengkap"]})
mingguan_tab = LM.tabungan(mingguan_rows)

# Saldo kantong tabungan yang diisi owner, dibanding seharusnya.
cadangan_isi = LM.saldo_cadangan(data["saldo"])
cek_cadangan = LM.banding_cadangan(cadangan_isi, mingguan_tab, keluar_semua) if cadangan_isi else None


def tabel_minggu_bulan() -> pd.DataFrame:
    """Satu baris per bulan: bisa ditabung minggu 1, 2, 3, … dan totalnya.
    Minggu yang belum selesai ditulis "belum", yang sudah lewat tapi belum
    diunggah "belum diunggah"."""
    baris = []
    per_bulan = LM.tabungan_per_bulan(mingguan_tab)
    maks = max(len(LM.minggu_bulan(b["Bulan"])) for b in per_bulan)
    for b in per_bulan:
        y, m = map(int, b["Bulan"].split("-"))
        senin_bulan = LM.minggu_bulan(b["Bulan"])
        berjalan = senin_bulan[-1] + timedelta(days=6) >= hari_ini
        row = {"Bulan": f"{BULAN[m - 1]} {y}" + (" (berjalan)" if berjalan else "")}
        for k in range(1, maks + 1):
            if k in b["Minggu"]:
                isi = rp(b["Minggu"][k]) + ("" if b["Lengkap"][k] else "*")
            elif k <= len(senin_bulan):
                isi = "belum" if senin_bulan[k - 1] + timedelta(days=6) >= hari_ini else "belum diunggah"
            else:
                isi = ""
            row[f"Minggu {k}"] = isi
        row["Total"] = rp(b["Total"]) + (" sejauh ini" if berjalan else "")
        row["Pribadi & peralatan"] = rp(-b["Keluar"])
        row["Sisa"] = rp(b["Sisa"])
        baris.append(row)
    return pd.DataFrame(baris)


def grafik_tabungan(baris: list, gelap: bool = False) -> alt.Chart:
    """Batang ke atas = bisa ditabung, ke bawah = uang pribadi & peralatan,
    garis = sisanya dijumlah sejak awal. Satu sumbu (Rupiah). Warna sama
    dengan air terjun: oranye = kantong, abu = keluar, biru = yang tersisa.
    Perkiraan sampai akhir periode berjalan: oranye pucat bergaris putus-putus."""
    warna = WARNA_AIR_GELAP if gelap else WARNA_AIR
    oranye, abu, biru = warna["Dipindahkan ke kantong"], warna["Biaya lain"], warna["Laba"]
    seri = {"Bisa ditabung": oranye, "Perkiraan": "#69311e" if gelap else "#f6bba4",
            "Pribadi & peralatan": abu, "Dijumlah": biru}
    if all(x["Perkiraan"] is None for x in baris):
        del seri["Perkiraan"]
    batang, garis = [], []
    for x in baris:
        info = {"Periode": x["Periode"] + (" (berjalan)" if x["Berjalan"] else ""), "Pendek": x["Pendek"],
                "Laba bersih": rp(x["Laba Bersih"]), "Bisa ditabung": rp(x["Bisa Ditabung"]),
                "Keluar": rp(-x["Keluar"]), "Untuk apa": x["Untuk Apa"] or "–",
                "Sisa": rp(x["Sisa"]), "Dijumlah": rp(x["Dijumlah"]),
                "Perkiraan": rp(x["Perkiraan"]) if x["Perkiraan"] is not None else "–"}
        bawah = min(0.0, x["Bisa Ditabung"])
        batang.append({**info, "Seri": "Bisa ditabung", "Dari": 0.0, "Ke": x["Bisa Ditabung"]})
        if x["Keluar"]:
            batang.append({**info, "Seri": "Pribadi & peralatan", "Dari": bawah, "Ke": bawah - x["Keluar"]})
        if x["Perkiraan"] is not None and x["Perkiraan"] > max(0.0, x["Bisa Ditabung"]):
            batang.append({**info, "Seri": "Perkiraan", "Dari": max(0.0, x["Bisa Ditabung"]),
                           "Ke": x["Perkiraan"]})
        garis.append({**info, "Seri": "Dijumlah", "Nilai": x["Dijumlah"]})
    sumbu_x = alt.X("Pendek:N", sort=[x["Pendek"] for x in baris], title=None,
                    axis=alt.Axis(labelAngle=0, ticks=False, domain=False, labelFontSize=12, labelPadding=8))
    warna_seri = alt.Color("Seri:N", title=None, scale=alt.Scale(domain=list(seri), range=list(seri.values())),
                           legend=alt.Legend(orient="top", direction="horizontal"))
    tip = [alt.Tooltip("Periode:N"), alt.Tooltip("Laba bersih:N"), alt.Tooltip("Bisa ditabung:N"),
           alt.Tooltip("Keluar:N", title="Pribadi & peralatan"), alt.Tooltip("Untuk apa:N"),
           alt.Tooltip("Sisa:N"), alt.Tooltip("Dijumlah:N", title="Dijumlah sejak awal")]
    if any(x["Perkiraan"] is not None for x in baris):
        tip.insert(3, alt.Tooltip("Perkiraan:N", title="Perkiraan bisa ditabung"))
    nol = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=abu, strokeWidth=1).encode(y="y:Q")
    b = alt.Chart(pd.DataFrame(batang)).mark_bar(cornerRadius=3).encode(
        x=sumbu_x,
        y=alt.Y("Dari:Q", title=None, axis=alt.Axis(labelExpr="format(datum.value / 1e6, '.0f') + ' jt'",
                                                   tickCount=6, domain=False, ticks=False)),
        y2="Ke:Q", color=warna_seri, tooltip=tip,
        stroke=alt.condition(alt.datum.Seri == "Perkiraan", alt.value(oranye), alt.value(None)),
        strokeDash=alt.condition(alt.datum.Seri == "Perkiraan", alt.value([4, 3]), alt.value([])),
    )
    df_g = pd.DataFrame(garis)
    g = alt.Chart(df_g).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=64, filled=True)).encode(
        x=sumbu_x, y=alt.Y("Nilai:Q"), color=warna_seri, tooltip=tip)
    akhir = alt.Chart(df_g.tail(1)).mark_text(dy=-14, fontSize=13, fontWeight=600,
                                              color="#fafafa" if gelap else "#0b0b0b").encode(
        x=sumbu_x, y="Nilai:Q", text="Dijumlah:N", tooltip=tip)
    return (nol + b + g + akhir).properties(height=320, width="container")


with st.container(border=True):
    judul("🐷 Bisa ditabung",
          f"Bisa ditabung = {LM.PERSEN_CADANGAN}% laba bersih − tambah modal (minus kalau harga beli turun): jatah "
          "kantong tabungan yang dipindahkan Senin. Uang yang keluar untuk pribadi dan peralatan (Pengeluaran "
          "Operasional) dikurangkan, karena uangnya tidak lagi di toko. Minus tetap ditulis: periode itu lebih banyak yang keluar daripada yang bisa ditabung.")
    n1, n2, n3, n4 = st.columns(4)
    n1.metric(f"Bisa ditabung {satuan} ini", rp(ini["Bisa Ditabung"]), **setinggi,
              help=f"{LM.PERSEN_CADANGAN}% × laba bersih {rp(ini['Laba Bersih'])} − tambah modal "
                   f"{rp(ini['Kenaikan Modal'])}.")
    n2.metric("Keluar: pribadi & peralatan", rp(-ini["Keluar"]), **setinggi,
              help=ini["Untuk Apa"] or "Tidak ada uang pribadi atau peralatan yang dicatat di periode ini.")
    n3.metric(f"Sisa {satuan} ini", rp(ini["Sisa"]), **setinggi,
              help="Bisa ditabung − pribadi & peralatan. Minus: lebih banyak yang keluar daripada yang bisa ditabung.")
    n4.metric(f"Dijumlah sejak {tg(mulai_tabung)}", rp(ini["Dijumlah"]), **setinggi,
              help="Sisa semua periode sejak laporan Kasir Pintar pertama, kalau aturan kantong tabungan sekarang dipakai. "
                   "Sebelum Desember tabungan belum dipisah ke kantong, jadi uangnya ikut terpakai belanja/stok. "
                   "Per minggu dan per bulan bisa beda sedikit: tambah modal dibandingkan awal dan akhir "
                   "periodenya masing-masing.")
    st.markdown("**Bisa ditabung per minggu, dijumlah per bulan**")
    st.dataframe(tabel_minggu_bulan(), hide_index=True, width="stretch",
                 column_config={"Bulan": st.column_config.TextColumn(pinned=True)})
    st.caption(
        "Minggu = Senin–Minggu, sama dengan yang dipindahkan tiap Senin. Minggu yang melewati dua bulan ikut bulan "
        "yang kebagian hari lebih banyak (Minggu 1 Desember = 30/11–6/12). * laporan minggu itu belum lengkap. "
        "Tampilan Per bulan menghitung tanggal 1 sampai akhir bulan, jadi totalnya bisa beda sedikit."
    )
    if ini["Perkiraan"] is not None:
        st.caption(f"⏳ {satuan.capitalize()} ini masih berjalan: kalau sisa harinya sama, bisa ditabung "
                   f"±{rp(ini['Perkiraan'])} sampai {tg(ini['Sampai'])}.")
    # dibagi rata: tabel bulan berjalan punya 4 kolom dan terpotong kalau kolomnya 2/5
    kiri, kanan = st.columns(2, gap="medium")
    with kiri:
        st.altair_chart(grafik_tabungan(tabung[-16:], gelap=getattr(st.context.theme, "type", None) == "dark"))
    with kanan:
        if banding_bulan:
            st.markdown(f"**{BULAN[bulan_jalan.month - 1]}: yang sudah terjadi vs perkiraan sebulan**")
            st.dataframe(pd.DataFrame(banding_bulan), hide_index=True, width="stretch")
            st.caption(
                "Perkiraan = laba bersih per hari yang sudah diunggah × jumlah hari sebulan. Biaya operasional bulan "
                "berjalan masih rata-rata 3 bulan terakhir; pribadi dan peralatan hanya yang sudah keluar."
            )
        st.markdown("**Kantong tabungan: seharusnya vs sebenarnya**")
        if cek_cadangan is None:
            st.caption(
                "Isi saldo kantong tabungan tiap Minggu malam di **Isi saldo uang** (bagian Ke mana uangnya). Mulai "
                "saldo kedua, terlihat apakah isinya sama dengan yang seharusnya dipindahkan."
            )
        elif cek_cadangan["Dari"] == cek_cadangan["Sampai"]:
            st.caption(
                f"Saldo kantong tabungan {tg(cek_cadangan['Dari'])}: **{rp(cek_cadangan['Awal'])}**. Isi lagi Minggu "
                "depan; dari dua saldo terlihat apakah isinya sesuai yang dipindahkan."
            )
        else:
            c = cek_cadangan
            st.dataframe(pd.DataFrame([{"Pos": a, "Nilai": rp(v)} for a, v in [
                (f"Saldo {tg(c['Dari'])}", c["Awal"]),
                ("+ Bisa ditabung yang dipindahkan sesudahnya", c["Masuk"]),
                ("− Pribadi & peralatan sesudahnya", -c["Keluar"]),
                (f"= Seharusnya {tg(c['Sampai'])}", c["Seharusnya"]),
                (f"Sebenarnya {tg(c['Sampai'])}", c["Aktual"]),
                ("Selisih", c["Selisih"]),
            ]]), hide_index=True, width="stretch")
            if c["Selisih"] < -50_000:
                st.caption("Kurang dari seharusnya: terpakai menutup uang belanja, atau belum semua dipindahkan.")
            elif c["Selisih"] > 50_000:
                st.caption("Lebih dari seharusnya: pribadi/peralatan dibayar dari uang lain, atau dipindahkan lebih.")
    ada_perkiraan = any(x["Perkiraan"] is not None for x in tabung)
    with st.expander(f"Rincian per {satuan} ({len(tabung)} {satuan} sejak {tg(mulai_tabung)})"):
        rinci = pd.DataFrame([{
            "Periode": x["Periode"] + (" · berjalan" if x["Berjalan"] else ""),
            "Laba bersih": round(x["Laba Bersih"]), "Tambah modal": round(x["Kenaikan Modal"]),
            "Bisa ditabung": round(x["Bisa Ditabung"]),
            "Perkiraan": round(x["Perkiraan"]) if x["Perkiraan"] is not None else None,
            "Pribadi & peralatan": -round(x["Keluar"]), "Untuk apa": x["Untuk Apa"],
            "Sisa": round(x["Sisa"]), "Dijumlah": round(x["Dijumlah"]),
        } for x in reversed(tabung)])
        if not ada_perkiraan:
            rinci = rinci.drop(columns=["Perkiraan"])
        st.dataframe(rinci, hide_index=True, width="stretch", column_config={
            "Periode": st.column_config.TextColumn(pinned=True), "Laba bersih": RUPIAH, "Tambah modal": RUPIAH,
            "Bisa ditabung": RUPIAH, "Perkiraan": RUPIAH, "Pribadi & peralatan": RUPIAH, "Sisa": RUPIAH,
            "Dijumlah": RUPIAH, "Untuk apa": st.column_config.TextColumn(width="medium")})

# ====================================================================== perubahan harga
with st.container(border=True):
    judul("🏷️ Perubahan harga",
          "Harga beli dan harga jual yang paling banyak terjual hari itu di Kasir Pintar: awal = yang berlaku sebelum "
          "periode ini, akhir = harga terakhir di periode ini. Hanya tercatat kalau harga beli di Kasir Pintar "
          "diperbarui.")
    if not riwayat:
        st.caption("Riwayat harga mulai tercatat saat laporan transaksi diunggah dan disimpan.")
    else:

        def tabel_harga(daftar):
            return pd.DataFrame([{
                "Barang": u["Nama"], "Catatan": u["Tanda"], "Cabang": u["Cabang"],
                "Sejak": tg(u["Sejak"]) + (f" ({u['Kali']}×)" if u["Kali"] > 1 else ""),
                "Harga beli": f"{harga(u['HB Awal'])} → {harga(u['HB Akhir'])}"
                              + (f" ({persen((u['HB Akhir'] / u['HB Awal'] - 1) * 100)})" if u["HB Awal"] else ""),
                "Harga jual": f"{harga(u['HJ Awal'])} → {harga(u['HJ Akhir'])}",
                "Untung/unit": f"{harga(u['Untung Awal'])} → {harga(u['Untung Akhir'])}",
                "Tambah modal": round(u["Tambah Modal"]), "Laba/minggu": round(u["Dampak Laba"]),
                "Terjual/minggu": u["Qty per Minggu"], "Stok (hari)": u["Hari Stok"],
            } for u in daftar])

        kolom_harga = {"Barang": st.column_config.TextColumn(pinned=True),
                       "Catatan": st.column_config.TextColumn(width="medium"), "Tambah modal": RUPIAH,
                       "Laba/minggu": RUPIAH, "Terjual/minggu": st.column_config.NumberColumn(format="%.1f"),
                       "Stok (hari)": st.column_config.NumberColumn(format="%.1f")}
        if not beli:
            st.caption("Tidak ada harga beli yang berubah di periode ini (untuk hari yang laporannya sudah diunggah).")
        else:
            h1, h2, h3, h4 = st.columns(4)
            h1.metric("Harga beli naik", f"{s_harga['Naik']} barang")
            h2.metric("Harga beli turun", f"{s_harga['Turun']} barang")
            h3.metric("Tambah modal", rp_tanda(s_harga["Tambah Modal"]),
                      help="Uang tambahan, sekali saja, untuk membeli ulang stok sekali belanja dengan harga baru: "
                           "sayur dan buah 2 hari penjualan, beras 3,5 hari (kulak 2× seminggu), barang lain "
                           "seminggu. Minus = harga turun, uangnya lepas dan menambah tabungan.")
            h4.metric("Laba per minggu", rp_tanda(s_harga["Dampak Laba Beli"]),
                      help="Perubahan untung kalau penjualan tetap: nol kalau harga jual naik sama besar dengan harga beli.")
            if len(cabang_list) > 1:
                st.caption(" · ".join(
                    f"**{c}**: {sum(u['HB Akhir'] > u['HB Awal'] for u in beli if u['Cabang'] == c)} naik, "
                    f"{sum(u['HB Akhir'] < u['HB Awal'] for u in beli if u['Cabang'] == c)} turun, modal "
                    f"{rp_tanda(sum(u['Tambah Modal'] for u in beli if u['Cabang'] == c))}, laba "
                    f"{rp_tanda(sum(u['Dampak Laba'] for u in beli if u['Cabang'] == c))} per minggu"
                    for c in cabang_list))
            if s_harga["Tanda"]:
                st.warning(
                    f"{s_harga['Tanda']} barang untung per unitnya menyusut setelah harga beli berubah (⚠️/🔴 di tabel). "
                    "Kalau harga beli naik, naikkan harga jualnya sebesar kenaikan itu; barang yang dibandingkan "
                    "pembeli boleh ditahan, asal disengaja."
                )
            st.dataframe(tabel_harga(beli), hide_index=True, width="stretch", height=min(420, 38 + 35 * len(beli)),
                         column_config=kolom_harga)
        e1, e2 = st.columns(2)
        with e1:
            if jual:
                with st.expander(f"Harga jual berubah tanpa perubahan harga beli: {len(jual)} barang, laba "
                                 f"{rp_tanda(sum(u['Dampak Laba'] for u in jual))}/minggu"):
                    st.dataframe(tabel_harga(jual).drop(columns=["Tambah modal", "Stok (hari)"]), hide_index=True,
                                 width="stretch",
                                 column_config=kolom_harga)
        with e2:
            beku_cab = [LM.harga_beli_beku(riwayat, c, sampai) for c in cabang_list]
            beku = sorted((b for daftar in beku_cab for b in daftar or []), key=lambda b: -b["Omzet per Minggu"])
            if beku:
                with st.expander(f"Barang laris yang harga belinya tidak berubah {LM.MINGGU_HARGA_BEKU} minggu atau lebih"):
                    st.caption(
                        "Wajar untuk barang yang harganya memang tetap (tahu, tempe, minyak). Untuk beras, bawang, "
                        "kentang, dan sayur, cocokkan dengan nota supplier: kalau supplier sudah menaikkan harga tapi "
                        "Kasir Pintar belum, modal terhitung terlalu kecil dan laba terlihat lebih besar."
                    )
                    st.dataframe(pd.DataFrame([{
                        "Barang": b["Nama"], "Cabang": b["Cabang"], "Harga beli": harga(b["Harga Beli"]),
                        "Harga jual": harga(b["Harga Jual"]),
                        "Tidak berubah sejak": tg(b["Sejak"]) + (" (awal riwayat)" if b["Dari Awal"] else ""),
                        "Omzet/minggu": round(b["Omzet per Minggu"]),
                    } for b in beku]), hide_index=True, width="stretch",
                        column_config={"Barang": st.column_config.TextColumn(pinned=True), "Omzet/minggu": RUPIAH})
            elif all(daftar is None for daftar in beku_cab):
                mulai = min(ev[0]["Tanggal"] for ev in riwayat.values())
                st.caption(
                    f"Daftar barang yang harga belinya lama tidak berubah muncul setelah riwayat harga mencapai "
                    f"{LM.MINGGU_HARGA_BEKU} minggu (riwayat mulai {tg(mulai)}/{mulai.year})."
                )

# ====================================================================== tidak dilaporkan | ke mana uangnya
kiri, kanan = st.columns(2, gap="medium")
with kiri, st.container(border=True):
    judul("🧾 Penjualan sesudah laporan kasir (19.30–20.00)")
    if not harian:
        st.caption("Belum ada hari yang bisa dicek.")
    else:
        st.markdown(
            " · ".join(f"**{c}** {rp(v)}" for c, v in tak_lapor.items())
            + f" · **total {rp(sum(tak_lapor.values()))}** penjualan Kasir Pintar yang tidak ada di laporan kasir."
            + (f" Tanpa hari yang perlu dicek: **{rp(tak_lapor_biasa)}**." if janggal else "")
        )
        st.caption(
            "Laporan Harian hanya mencatat uang yang keluar dari laci (penitip, tagihan yang dibayar karyawan) dan "
            "dihitung mulai 19.30, padahal toko tutup 20.00. Penjualan sesudahnya diterima owner langsung dan sudah "
            "ikut sebagai uang masuk di Dipindahkan Senin. Hari dengan selisih jutaan biasanya laporan yang hilang "
            "atau tersimpan di tanggal atau cabang lain."
        )
        if janggal:
            st.warning("Hari yang perlu dicek:\n" + "\n".join(
                f"- {h['Cabang']} {tg(h['Tanggal'])} {rp(h['Selisih'])} ({h['Catatan']})" for h in janggal))
        with st.expander("Rincian per hari"):
            st.dataframe(pd.DataFrame(harian), hide_index=True, width="stretch", column_config={
                "Kasir Pintar": RUPIAH, "Dilaporkan": RUPIAH, "Selisih": RUPIAH,
                "Tanggal": st.column_config.DateColumn(format="DD/MM/YYYY")})

with kanan, st.container(border=True):
    judul("💸 Ke mana uangnya")
    awal_key, akhir_key = (dari - timedelta(days=1)).isoformat(), sampai.isoformat()
    if awal_key in saldo and akhir_key in saldo:
        j = LM.jembatan_uang(t, saldo[awal_key], saldo[akhir_key])
        if not t["Lengkap"]:
            st.warning("Laporan Kasir Pintar periode ini belum lengkap, jadi hitungan di bawah belum bisa dipegang.")
        pos = [
            ("Laba bersih", j["Laba Bersih"]),
            ("− Uang pribadi", -j["Pribadi"]),
            ("− Peralatan dibeli", -j["Peralatan"]),
            ("± Beda waktu bayar biaya (gaji, sewa sebulan sekali)", j["Beda Waktu"]),
            ("= Uang seharusnya bertambah, kalau stok tetap", j["Seharusnya"]),
            (f"Uang bertambah sebenarnya (saldo {tg(sampai)} − {tg(dari - timedelta(days=1))})", j["Aktual"]),
            ("= Terserap / tidak tercatat", j["Terserap"]),
        ]
        if j["Ada Transfer"]:
            pos.append(("   · stok bertambah (belanja dibayar − modal terjual − sortir)", j["Stok"]))
            pos.append(("   · sisa: keluar tanpa catatan", j["Sisa"]))
        else:
            pos.append(("   · sisa: belanja transfer + stok + keluar tanpa catatan", j["Sisa"]))
        st.dataframe(pd.DataFrame([{"Pos": a, "Nilai": rp(b)} for a, b in pos]), hide_index=True, width="stretch")
        if not j["Ada Transfer"]:
            st.caption(
                f"Belanja ke supplier lewat transfer belum dicatat. Catat di Pengeluaran Operasional dengan kategori "
                f"**{LM.BELANJA_TRANSFER}**, supaya yang terserap ke stok terpisah dari uang yang keluar tanpa catatan."
            )
    else:
        perlu = [tg(dari - timedelta(days=1)) if awal_key not in saldo else None,
                 tg(sampai) if akhir_key not in saldo else None]
        st.info(
            "Untuk melihat berapa laba yang benar-benar jadi uang, isi saldo per tutup toko tanggal "
            + " dan ".join(x for x in perlu if x) + "."
        )
    versi = st.session_state.setdefault("lm_saldo_v", 0)
    with st.form("lm_saldo"):
        st.markdown("**Isi saldo uang** (per tutup toko, tiap Minggu: tunai + rekening semua kantong, dan berapa "
                    "yang ada di kantong tabungan)")
        bawaan = min(sampai, hari_ini - timedelta(days=1))
        c1, c2, c3 = st.columns(3)
        with c1:
            tgl_saldo = ingat_pilihan.date_input("Tanggal", key="lm_saldo_tgl", nilai_awal=bawaan)
        with c2:
            tunai = st.number_input("Tunai (Rp)", min_value=0, step=10000, value=None, format="%d",
                                    key=f"lm_tunai_{versi}")
        with c3:
            rekening = st.number_input("Rekening, semua kantong (Rp)", min_value=0, step=10000, value=None,
                                       format="%d", key=f"lm_rek_{versi}")
        c4, c5 = st.columns([1, 2])
        with c4:
            di_cadangan = st.number_input("Di kantong tabungan (Rp)", min_value=0, step=10000, value=None,
                                          format="%d", key=f"lm_cad_{versi}",
                                          help="Bagian dari rekening; untuk bagian Bisa ditabung.")
        with c5:
            catatan = st.text_input("Catatan (opsional)", placeholder="mis. belum termasuk setoran malam ini",
                                    key=f"lm_cat_{versi}")
        if st.form_submit_button("Simpan saldo", type="primary"):
            if tunai is None and rekening is None and di_cadangan is None:
                st.error("Isi tunai, rekening, atau kantong tabungan dulu.")
            else:
                # yang tidak diisi disimpan kosong, bukan 0: isian kantong tabungan saja tidak
                # menimpa tunai + rekening tanggal itu (laba_mingguan.saldo_per_tanggal)
                append_saldo([{"Tanggal": tgl_saldo.isoformat(), "Tunai": "" if tunai is None else tunai,
                               "Rekening": "" if rekening is None else rekening,
                               "Cadangan": "" if di_cadangan is None else di_cadangan,
                               "Catatan": catatan, "Dicatat": sekarang.strftime("%Y-%m-%d %H:%M:%S")}])
                isi = ([f"tunai + rekening {rp((tunai or 0) + (rekening or 0))}"]
                       if tunai is not None or rekening is not None else [])
                isi += [f"kantong tabungan {rp(di_cadangan)}"] if di_cadangan is not None else []
                st.session_state.lm_pesan = f"Saldo {tg(tgl_saldo)} tersimpan: {', '.join(isi)}."
                st.session_state.lm_saldo_v += 1
                st.rerun()
    if saldo or cadangan_isi:
        with st.expander("Saldo yang sudah diisi"):
            st.dataframe(pd.DataFrame([{"Tanggal": k, "Tunai + rekening": saldo.get(k),
                                        "Kantong tabungan": cadangan_isi.get(k)}
                                       for k in sorted(set(saldo) | set(cadangan_isi), reverse=True)]),
                         hide_index=True, width="stretch",
                         column_config={"Tunai + rekening": RUPIAH, "Kantong tabungan": RUPIAH})
    st.caption(
        "Uang = tunai yang dipegang + saldo rekening toko, tidak termasuk modal laci. Selisih positif berarti uang "
        "terserap atau keluar; negatif berarti ada uang masuk yang tidak tercatat (mis. tambahan modal)."
    )

# ====================================================================== barang
with st.container(border=True):
    rincian = unggahan or st.session_state.get("lm_rincian")
    if not rincian:
        judul("🛍️ Barang", "Laba per kategori dan per barang tampil setelah laporan transaksi diunggah di atas "
                           "(rinciannya tidak disimpan, hanya sampai tab browser ditutup).")
    else:
        cab_ada = sorted({c for (c, _) in rincian["hari"]})
        b1, b2 = st.columns([3, 2], vertical_alignment="bottom")
        with b1:
            judul("🛍️ Barang")
        with b2:
            cab_b = st.segmented_control("Cabang", cab_ada, default=cab_ada[0], key="lm_cab_barang") or cab_ada[0]
        hari_b = sorted(date.fromisoformat(d) for (c, d) in rincian["hari"] if c == cab_b)
        barang = LM.barang_periode(rincian["produk"], cab_b, hari_b[0], hari_b[-1])
        st.caption(f"{cab_b}, {tg(hari_b[0])} – {tg(hari_b[-1])}: {len(barang)} barang terjual.")
        angka = {"Omzet": RUPIAH, "Laba Kotor": RUPIAH, "Modal": RUPIAH, "Omzet HB Kosong": RUPIAH, "Margin %": PERSEN,
                 "Nama": st.column_config.TextColumn("Barang", pinned=True)}
        g1, g2 = st.columns(2, gap="medium")
        with g1:
            st.markdown("**Per kategori**")
            st.dataframe(pd.DataFrame(LM.per_kategori(barang)), hide_index=True, width="stretch", height=420,
                         column_config=angka)
        with g2:
            st.markdown("**Penyumbang laba kotor terbesar**")
            st.dataframe(pd.DataFrame(barang[:30])[["Nama", "Kategori", "Qty", "Omzet", "Laba Kotor", "Margin %"]],
                         hide_index=True, width="stretch", height=420, column_config=angka)
        rugi = [b for b in barang if b["Laba Kotor"] < 0 and b["Omzet HB Kosong"] == 0]
        hb_kosong = [b for b in barang if b["Omzet HB Kosong"] > 0]
        if rugi or hb_kosong:
            g1, g2 = st.columns(2, gap="medium")
            with g1:
                if rugi:
                    st.markdown("**Terjual di bawah harga beli** (harga jual salah, atau harga beli di Kasir Pintar salah)")
                    st.dataframe(pd.DataFrame(sorted(rugi, key=lambda b: b["Laba Kotor"]))[
                        ["Nama", "Qty", "Omzet", "Modal", "Laba Kotor"]], hide_index=True, width="stretch",
                        column_config=angka)
            with g2:
                if hb_kosong:
                    st.markdown("**Harga beli kosong di Kasir Pintar** (seluruh penjualannya terhitung untung)")
                    st.dataframe(pd.DataFrame(sorted(hb_kosong, key=lambda b: -b["Omzet HB Kosong"]))[
                        ["Nama", "Qty", "Omzet HB Kosong"]], hide_index=True, width="stretch", column_config=angka)
