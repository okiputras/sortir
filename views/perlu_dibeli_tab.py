"""
Tab Perlu Dibeli di halaman Laporan Operasional (khusus owner): berapa yang
perlu dibeli minggu ini per barang, dari yang terjual dan stok sekarang, plus
stok yang tertahan (berlebih / tidak laku) supaya tidak dibeli lagi. Rumus dan
aturannya di perlu_dibeli.py; tab ini hanya menampilkan.

Bukan halaman sendiri: views/laporan_operasional.py menjalankan skrip ini
(runpy) sesudah login, hanya kalau tab ini yang dipilih.

Alur owner tiap Senin: unggah laporan transaksi minggu lalu (di tab Laba
Mingguan, atau di sini) dan Export Barang yang baru diunduh. Tidak ada yang
disimpan ke Sheet. Ringkasannya disimpan di session_state (pd_penjualan,
pd_stok) dan file mentahnya langsung dilepas dari RAM
(hemat_memori.buang_unggahan), jadi daftar tetap tampil sampai tab browser
ditutup.

Tata letak untuk laptop (halaman ini lebar, lihat app.py): unggahan dilipat
begitu datanya siap, pengaturan satu baris, empat kartu angka, lalu satu daftar
sekaligus lewat pilihan Perlu dibeli / Lewat sales / Stok tertahan / Cek fisik.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import hemat_memori
import laba_mingguan as LM
import perlu_dibeli as PD
import stok_opname as SO
from gsheet_client import load_cabang, load_stok_opname_hasil

JAKARTA = ZoneInfo("Asia/Jakarta")
RUPIAH = st.column_config.NumberColumn(format="localized")


def rp(v: float) -> str:
    return "Rp" + f"{v:,.0f}".replace(",", ".")


def rp_singkat(v: float) -> str:
    """Rp14,4 jt / Rp860 rb -- untuk kartu angka, supaya tidak terpotong."""
    if abs(v) >= 1_000_000:
        return f"Rp{v / 1e6:,.1f} jt".replace(",", "#").replace(".", ",").replace("#", ".")
    return f"Rp{v / 1e3:,.0f} rb".replace(",", ".")


def tg(d) -> str:
    return f"{d:%d/%m}"


@st.cache_data(max_entries=8, ttl=900, show_spinner=False)
def olah_laporan(isi: bytes) -> dict:
    return LM.olah_laporan(LM.baca_laporan_kp(isi))


@st.cache_data(max_entries=4, ttl=900, show_spinner=False)
def olah_barang(isi: bytes) -> list:
    return SO.baca_export_barang(isi)


if not st.session_state.get("ops_authenticated"):
    st.stop()

try:
    cabang_list = sorted({r["Nama Cabang"] for r in load_cabang() if r.get("Nama Cabang")})
except RuntimeError as e:
    st.error(str(e))
    st.stop()
hari_ini = datetime.now(JAKARTA).date()
versi = st.session_state.setdefault("pd_unggah_v", 0)


def file_cabang(f, jenis_diminta: str):
    """Cabang dari file yang benar jenisnya, atau None (pesan sudah tampil)."""
    isi = f.getvalue()
    jenis = SO.jenis_file(isi)
    if jenis != jenis_diminta:
        st.error(f"**{f.name}**: " + SO.pesan_salah_file(jenis, jenis_diminta))
        return None, isi
    cab = SO.cabang_dari_nama_file(f.name)
    if cab not in cabang_list:
        st.error(f"**{f.name}**: cabangnya tidak terbaca dari nama file. Unggah dengan nama asli dari Kasir Pintar.")
        return None, isi
    return cab, isi


# ====================================================================== data
penjualan = st.session_state.get("pd_penjualan") or st.session_state.get("lm_rincian")
stok = st.session_state.setdefault("pd_stok", {})
rentang_jual = {}
for c in cabang_list:
    if penjualan:
        _, n, a, b = PD.penjualan_cabang(penjualan, c)
        if n:
            rentang_jual[c] = (n, a, b)
siap = [c for c in cabang_list if c in stok and c in rentang_jual]
status_data = " · ".join(
    f"{c}: " + (f"terjual {tg(rentang_jual[c][1])}–{tg(rentang_jual[c][2])}" if c in rentang_jual else "laporan belum")
    + (f", stok {stok[c]['Waktu']:%d/%m %H.%M}" if c in stok and stok[c]["Waktu"] else (", stok ada" if c in stok else ", stok belum"))
    for c in cabang_list
)
with st.expander(f"📤 Data · {status_data}", expanded=not siap):
    d1, d2 = st.columns(2, gap="medium")
    with d1:
        st.markdown("**1 · Yang terjual**")
        if penjualan:
            asal = "diunggah di sini" if st.session_state.get("pd_penjualan") else "dari tab Laba Mingguan"
            st.caption(f"Laporan transaksi {asal}. Unggah lagi untuk mengganti.")
        laporan = st.file_uploader(
            "Laporan transaksi (Laporan_….xls), 1–4 minggu terakhir, boleh dua cabang sekaligus",
            type=["xls"], accept_multiple_files=True, key=f"pd_laporan_{versi}",
            help="Makin panjang (mis. 4 minggu), makin stabil laju jual barang yang lambat laku.",
        )
    with d2:
        st.markdown("**2 · Stok sekarang**")
        st.caption("Kasir Pintar › Database › Barang atau Jasa › Export/Import Edit Produk › Export Barang.")
        export = st.file_uploader(
            "Export Barang (DATA_BARANG_….xls), satu per cabang, unduh tepat sebelum belanja",
            type=["xls"], accept_multiple_files=True, key=f"pd_export_{versi}",
        )
    if laporan:
        per_file = []
        for f in laporan:
            cab, isi = file_cabang(f, SO.FILE_LAPORAN)
            if cab:
                try:
                    per_file.append((cab, f.name, olah_laporan(isi)))
                except ValueError as e:
                    st.error(f"**{f.name}**: {e}")
        if per_file:
            st.session_state.pd_penjualan = LM.gabung_file(per_file)
            hemat_memori.buang_unggahan(laporan)
            olah_laporan.clear()
            st.session_state.pd_unggah_v += 1
            st.rerun()
    if export:
        ada = False
        for f in export:
            cab, isi = file_cabang(f, SO.FILE_EXPORT_BARANG)
            if cab:
                try:
                    stok[cab] = {"Barang": olah_barang(isi), "Waktu": SO.waktu_export(f.name), "File": f.name}
                    ada = True
                except ValueError as e:
                    st.error(f"**{f.name}**: {e}")
        if ada:
            hemat_memori.buang_unggahan(export)
            olah_barang.clear()
            st.session_state.pd_unggah_v += 1
            st.rerun()

if not siap:
    st.info(
        "Unggah laporan transaksi minggu lalu dan Export Barang dari cabang yang sama (di bagian **Data** di atas). "
        "Laporan yang sudah diunggah di tab Laba Mingguan langsung terpakai di sini."
    )
    st.stop()

# ====================================================================== pengaturan
k1, k2, k3, k4 = st.columns([2, 1.2, 1.2, 3], vertical_alignment="bottom")
with k1:
    cab = (st.segmented_control("Cabang", siap, default=siap[0], key="pd_cabang") or siap[0]) if len(siap) > 1 else siap[0]
    if len(siap) == 1:
        st.markdown(f"**Cabang {cab}**")
with k2:
    hari_belanja = st.number_input("Belanja lagi dalam (hari)", 1, 30, PD.HARI_BELANJA, key="pd_hari",
                                   help="Stok harus cukup sampai belanja berikutnya.")
with k3:
    cadangan = st.number_input("Cadangan (%)", 0, 100, PD.CADANGAN_PERSEN, step=5, key="pd_cadangan",
                               help="Lebihan untuk minggu yang lebih ramai. 20% sama dengan barang satuan di "
                                    "Jadwal Sayur dan Proyeksi Stok Habis.")
jual, hari_data, dari, sampai = PD.penjualan_cabang(penjualan, cab)
barang = stok[cab]["Barang"]
baris = PD.rencana(barang, jual, hari_data, hari_belanja, cadangan)
s = PD.ringkas(baris)
with k4:
    st.caption(
        f"Laju jual dari {hari_data} hari laporan ({tg(dari)}–{tg(sampai)}). Perlu dibeli = laju per hari × "
        f"{hari_belanja} hari × (1 + {cadangan}%) − stok, dibulatkan ke atas. Sayur, buah, titipan, frozen, dan "
        "barang kiloan tidak ikut (stoknya tidak dijaga di Kasir Pintar)."
    )

peringatan = []
so = [r for r in load_stok_opname_hasil() if r.get("Cabang") == cab]
if not so:
    peringatan.append(
        f"Belum ada stok opname yang diproses untuk {cab}: stok di Kasir Pintar belum direset, jadi **Perlu "
        "dibeli** masih perkiraan. Cek raknya sebelum memesan; angka stok yang janggal dipisah di **Cek fisik**."
    )
waktu = stok[cab]["Waktu"]
if waktu and (hari_ini - waktu.date()).days > 1:
    peringatan.append(f"Export Barang {cab} diunduh {waktu:%d/%m}; stoknya sudah berubah sejak itu. Unduh yang baru.")
if waktu and sampai and waktu.date() < sampai:
    peringatan.append("Export Barang lebih lama dari laporan transaksi, jadi penjualan sesudah export belum "
                      "mengurangi stok.")
if peringatan:
    st.warning("\n".join(f"- {x}" for x in peringatan))
elif so:
    st.caption(f"Stok opname terakhir diproses untuk {cab}: {max(str(r.get('Tanggal Hitung')) for r in so)[:10]}.")

m1, m2, m3, m4 = st.columns(4)
n_sales = sum(1 for b in baris if b["Lewat Sales"] and b["Status"] in (PD.BELI, PD.HABIS))
m1.metric("Perlu dibeli", f"{s['Perlu Dibeli']} barang", border=True, delta_color="off",
          delta=f"{s['Perlu Dibeli'] - n_sales} belanja + {n_sales} lewat sales" if n_sales else None)
m2.metric("Perkiraan uang belanja", rp_singkat(s["Perkiraan Rp"]), border=True,
          help="Jumlah perlu dibeli × harga beli di Kasir Pintar, termasuk barang yang dipesan lewat sales.")
m3.metric("Uang tertahan di stok", rp_singkat(s["Tertahan Rp"]), border=True,
          help="Nilai stok yang berlebih (cukup >8 minggu) atau tidak laku.")
m4.metric("Angka stok janggal", f"{s['Cek']} barang", border=True, help="Perlu dicek fisik di rak.")


def urut(b):
    return b["Kategori"], b["Cukup Hari"] if b["Cukup Hari"] is not None else 0, b["Nama"].lower()


def tabel(daftar, kolom):
    nama = {"Nama": "Barang", "Per Minggu": "Per minggu", "Cukup Hari": "Cukup (hari)", "Perlu": "Perlu dibeli",
            "Perkiraan Rp": "Perkiraan", "Nilai Stok": "Nilai stok", "Harga Beli": "Harga beli"}
    df = pd.DataFrame(daftar)[kolom].rename(columns=nama)
    return df, {"Barang": st.column_config.TextColumn(pinned=True), "Perkiraan": RUPIAH, "Nilai stok": RUPIAH,
                "Harga beli": RUPIAH, "Per minggu": st.column_config.NumberColumn(format="%.1f"),
                "Terjual": st.column_config.NumberColumn(format="%.0f"),
                "Cukup (hari)": st.column_config.NumberColumn(format="%.0f"),
                "Perlu dibeli": st.column_config.NumberColumn(format="%d"),
                "Catatan": st.column_config.TextColumn(width="medium")}


def tampil(daftar, kolom, nama_file):
    df, cfg = tabel(daftar, kolom)
    st.dataframe(df, hide_index=True, width="stretch", height=min(560, 38 + 35 * len(df)), column_config=cfg)
    st.download_button(f"⬇️ Unduh daftar ini (CSV, {len(df)} barang)", df.to_csv(index=False).encode("utf-8"),
                       file_name=f"{nama_file}_{cab}_{hari_ini:%Y-%m-%d}.csv", mime="text/csv", key=f"pd_unduh_{nama_file}")


# urutan untuk belanja: nama, berapa dibeli, stoknya, lakunya; sisanya di kanan
kolom_beli = ["Nama", "Perlu", "Stok", "Per Minggu", "Cukup Hari", "Perkiraan Rp", "Kategori", "Terjual", "Catatan"]
daftar = {
    "beli": sorted((b for b in baris if b["Status"] in (PD.BELI, PD.HABIS) and not b["Lewat Sales"]), key=urut),
    "sales": sorted((b for b in baris if b["Lewat Sales"] and b["Status"] in (PD.BELI, PD.HABIS)),
                    key=lambda b: (PD.MERK_SALES.search(b["Nama"]).group(1).lower(), b["Nama"].lower())),
    "tertahan": sorted((b for b in baris if b["Status"] in (PD.BERLEBIH, PD.TIDAK_LAKU)), key=lambda b: -(b["Nilai Stok"] or 0)),
    "cek": sorted((b for b in baris if b["Status"] == PD.CEK), key=lambda b: b["Nama"].lower()),
}
NAMA_DAFTAR = {"beli": "🛒 Perlu dibeli", "sales": "🤝 Dipesan lewat sales", "tertahan": "⏸️ Stok tertahan",
               "cek": "🔍 Cek fisik"}
pilih = st.segmented_control(
    "Daftar", list(NAMA_DAFTAR), default="beli", key="pd_daftar", label_visibility="collapsed",
    format_func=lambda k: f"{NAMA_DAFTAR[k]} ({len(daftar[k])})",
) or "beli"

with st.container(border=True):
    if pilih == "beli":
        if daftar["beli"]:
            tampil(daftar["beli"], kolom_beli, "perlu_dibeli")
        else:
            st.caption("Tidak ada barang yang perlu dibeli dari daftar ini.")
        if s["Habis"]:
            st.caption(
                f"{s['Habis']} barang stoknya 0 di Kasir Pintar padahal laku: bisa benar-benar habis, atau barang "
                "masuknya belum dicatat. Cek raknya; kalau barangnya ada, catat barang masuk di Kasir Pintar."
            )
        asing = PD.tidak_ada_di_export(barang, jual)
        if asing:
            st.caption(f"{len(asing)} barang terjual tapi tidak ada di Export Barang (barang baru atau kodenya "
                       "berubah): " + ", ".join(asing[:8]) + (" …" if len(asing) > 8 else "") + ".")
    elif pilih == "sales":
        st.caption("Merk yang dipesan saat salesnya datang (Bamboe, Ajinomoto, Sajiku, Kobe, Sasa, Belibis, Koepoe). "
                   "Pesan sebanyak kolom Perlu dibeli, jangan mengikuti tawaran sales.")
        if daftar["sales"]:
            tampil(daftar["sales"], kolom_beli, "lewat_sales")
        else:
            st.caption("Tidak ada barang sales yang perlu dipesan.")
    elif pilih == "tertahan":
        st.caption(
            f"Uang {rp(s['Tertahan Rp'])} tertahan di barang ini. Jangan dibeli lagi sampai stoknya turun; yang tidak "
            "laku bisa dipromokan, dipajang lebih depan, atau diretur ke pemasok. "
            + ("" if hari_data >= PD.HARI_MIN_STOK_MATI else
               f"Barang yang tidak laku sama sekali baru ditandai kalau laporannya minimal {PD.HARI_MIN_STOK_MATI} "
               "hari; unggah 4 minggu laporan untuk melihatnya.")
        )
        if daftar["tertahan"]:
            tampil(daftar["tertahan"], ["Nama", "Kategori", "Stok", "Per Minggu", "Harga Beli", "Nilai Stok", "Status",
                                        "Catatan"], "stok_tertahan")
        else:
            st.caption("Tidak ada stok yang berlebih.")
    else:
        st.caption("Angka stoknya tidak mungkin benar, jadi kebutuhannya tidak dihitung. Hitung raknya; stok opname "
                   "akhir bulan akan memperbaiki angkanya di Kasir Pintar.")
        if daftar["cek"]:
            tampil(daftar["cek"], ["Nama", "Kategori", "Stok", "Per Minggu", "Catatan"], "cek_fisik")
        else:
            st.caption("Semua angka stok terlihat wajar.")
