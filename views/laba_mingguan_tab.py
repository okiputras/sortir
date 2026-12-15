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


def rp(v: float) -> str:
    """Rp81,7 jt / Rp860 rb / −Rp1,2 jt -- cukup teliti untuk dibaca owner."""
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
rk = LM.rekap_periode(dari, sampai, cabang_list, kp, sortir_hari, laci, ops, hari_ini)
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
ambil = LM.boleh_diambil(t, tambah_modal) if jenis == "Per minggu" else None
harian = LM.selisih_laporan_harian(dari, sampai, cabang_list, kp, laci)
tak_lapor = {c: sum(h["Selisih"] for h in harian if h["Cabang"] == c) for c in cabang_list}
# hari dengan laporan hilang/dobel/salah cabang ikut di total, tapi bukan penjualan 19.30–20.00
janggal = [h for h in harian if h["Catatan"]]
tak_lapor_biasa = sum(h["Selisih"] for h in harian if not h["Catatan"])
i_p = pilihan.index(p)
sebelum = None
if i_p + 1 < len(pilihan):
    a_s, b_s = rentang[pilihan[i_p + 1]]
    sebelum = LM.rekap_periode(a_s, b_s, cabang_list, kp, sortir_hari, laci, ops, hari_ini)["Total"]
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
    a, b = rentang[q]
    r = LM.rekap_periode(a, b, cabang_list, kp, sortir_hari, laci, ops, hari_ini)["Total"]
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
              help="Operasional + cadangan; rinciannya di kotak Dipindahkan Senin di bawah.")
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
         "Tagihan toko: gaji, sewa, listrik, plastik, dll. Dipindahkan Senin, dibayar akhir bulan."),
        ("Sortir, laci,\npenyusutan", -lain, "Biaya lain",
         "Barang terbuang, biaya kecil dari laci, dan cicilan peralatan (1/48 per bulan)."),
        ("Laba bersih", t["Laba Bersih"], "Laba", "Untung Anda setelah semua tagihan."),
    ]
    if ambil:
        langkah += [
            ("Ke kantong\ncadangan", -ambil["Cadangan"], "Dipindahkan ke kantong",
             f"{LM.PERSEN_CADANGAN}% laba bersih dikurangi kenaikan modal. Dipindahkan Senin."),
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
          "bersih Anda." + (" Dari laba bersih, sebagian dipindahkan ke kantong cadangan; sisanya tetap di uang "
                            "belanja." if ambil else ""))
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
        "Biaya operasional = biaya sebulan dibagi jumlah hari (" + "; ".join(sumber) + "). Pribadi, peralatan, "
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
                  help="Jatah gaji, sewa, listrik, wifi, dan bonus untuk minggu ini. Dibayar akhir bulan dari kantong ini.")
        a2.metric("Ke kantong cadangan", rp(ambil["Cadangan"]),
                  help=f"{LM.PERSEN_CADANGAN}% laba bersih, dikurangi kenaikan modal kalau harga beli naik.")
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
                "Laba bersih minggu ini tidak positif, jadi tidak ada cadangan. Cek penjualan, kenaikan harga beli, "
                "atau biaya besar minggu ini."
            )
        elif ambil["Kenaikan Modal"] > 0:
            st.caption(
                f"Cadangan sudah dikurangi {rp(ambil['Kenaikan Modal'])} karena harga beli naik (bagian Perubahan "
                "harga): membeli ulang barang yang sama butuh uang lebih banyak."
            )
        st.caption(
            f"Cadangan {LM.PERSEN_CADANGAN}% laba bersih; sisanya tetap di uang belanja sebagai bantalan, karena "
            "kenaikan stok tidak terlihat di laba. Uang belanja kurang di tengah minggu: pakai kantong cadangan "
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
                "Modal/minggu": round(u["Tambah Modal"]), "Laba/minggu": round(u["Dampak Laba"]),
                "Terjual/minggu": u["Qty per Minggu"],
            } for u in daftar])

        kolom_harga = {"Barang": st.column_config.TextColumn(pinned=True),
                       "Catatan": st.column_config.TextColumn(width="medium"), "Modal/minggu": RUPIAH,
                       "Laba/minggu": RUPIAH, "Terjual/minggu": st.column_config.NumberColumn(format="%.1f")}
        if not beli:
            st.caption("Tidak ada harga beli yang berubah di periode ini (untuk hari yang laporannya sudah diunggah).")
        else:
            h1, h2, h3, h4 = st.columns(4)
            h1.metric("Harga beli naik", f"{s_harga['Naik']} barang")
            h2.metric("Harga beli turun", f"{s_harga['Turun']} barang")
            h3.metric("Modal per minggu", rp_tanda(s_harga["Tambah Modal"]),
                      help="Uang tambahan untuk membeli jumlah barang yang sama tiap minggu, kalau harga baru bertahan.")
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
                    st.dataframe(tabel_harga(jual).drop(columns=["Modal/minggu"]), hide_index=True, width="stretch",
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
        st.markdown("**Isi saldo uang** (per tutup toko: tunai + rekening, semua kantong)")
        bawaan = min(sampai, hari_ini - timedelta(days=1))
        c1, c2, c3 = st.columns(3)
        with c1:
            tgl_saldo = ingat_pilihan.date_input("Tanggal", key="lm_saldo_tgl", nilai_awal=bawaan)
        with c2:
            tunai = st.number_input("Tunai (Rp)", min_value=0, step=10000, value=None, format="%d",
                                    key=f"lm_tunai_{versi}")
        with c3:
            rekening = st.number_input("Rekening (Rp)", min_value=0, step=10000, value=None, format="%d",
                                       key=f"lm_rek_{versi}")
        catatan = st.text_input("Catatan (opsional)", placeholder="mis. belum termasuk setoran malam ini",
                                key=f"lm_cat_{versi}")
        if st.form_submit_button("Simpan saldo", type="primary"):
            if tunai is None and rekening is None:
                st.error("Isi tunai atau saldo rekening dulu.")
            else:
                append_saldo([{"Tanggal": tgl_saldo.isoformat(), "Tunai": tunai or 0, "Rekening": rekening or 0,
                               "Catatan": catatan, "Dicatat": sekarang.strftime("%Y-%m-%d %H:%M:%S")}])
                st.session_state.lm_pesan = f"Saldo {tg(tgl_saldo)} tersimpan: {rp((tunai or 0) + (rekening or 0))}."
                st.session_state.lm_saldo_v += 1
                st.rerun()
    if saldo:
        with st.expander("Saldo yang sudah diisi"):
            st.dataframe(pd.DataFrame([{"Tanggal": k, "Tunai + rekening": round(v)}
                                       for k, v in sorted(saldo.items(), reverse=True)]),
                         hide_index=True, width="stretch", column_config={"Tunai + rekening": RUPIAH})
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
