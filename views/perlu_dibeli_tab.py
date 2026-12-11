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


# ====================================================================== 1. penjualan
st.subheader("1 · Yang terjual")
penjualan = st.session_state.get("pd_penjualan") or st.session_state.get("lm_rincian")
if penjualan:
    asal = "diunggah di sini" if st.session_state.get("pd_penjualan") else "diunggah di tab Laba Mingguan"
    rentang = []
    for c in cabang_list:
        _, n, a, b = PD.penjualan_cabang(penjualan, c)
        rentang.append(f"{c} {tg(a)}–{tg(b)} ({n} hari)" if n else f"{c} belum ada")
    st.caption(f"Dari laporan transaksi yang {asal}: " + ", ".join(rentang) + ".")
laporan = st.file_uploader(
    "Laporan transaksi (Laporan_….xls), 1–4 minggu terakhir, boleh dua cabang sekaligus"
    + (" — untuk mengganti yang di atas" if penjualan else ""),
    type=["xls"], accept_multiple_files=True, key=f"pd_laporan_{versi}",
    help="Makin panjang (mis. 4 minggu), makin stabil laju jual barang yang lambat laku.",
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

# ====================================================================== 2. stok
st.subheader("2 · Stok sekarang")
stok = st.session_state.setdefault("pd_stok", {})
if stok:
    st.caption("Export Barang: " + ", ".join(
        f"{c} diunduh {v['Waktu']:%d/%m %H.%M}" if v["Waktu"] else f"{c} ({v['File']})" for c, v in sorted(stok.items())
    ) + ".")
export = st.file_uploader(
    "Export Barang (DATA_BARANG_….xls), satu per cabang, unduh tepat sebelum belanja",
    type=["xls"], accept_multiple_files=True, key=f"pd_export_{versi}",
    help="Kasir Pintar › Database › Barang atau Jasa › Export/Import Edit Produk › Export Barang.",
)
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

siap = [c for c in cabang_list if c in stok and penjualan and PD.penjualan_cabang(penjualan, c)[1]]
if not siap:
    st.info(
        "Unggah laporan transaksi minggu lalu dan Export Barang dari cabang yang sama. Laporan yang sudah "
        "diunggah di tab Laba Mingguan langsung terpakai di sini."
    )
    st.stop()

# ====================================================================== 3. perlu dibeli
st.subheader("3 · Perlu dibeli")
k1, k2, k3 = st.columns([2, 1, 1])
with k1:
    cab = (st.segmented_control("Cabang", siap, default=siap[0], key="pd_cabang") or siap[0]) if len(siap) > 1 else siap[0]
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

so = [r for r in load_stok_opname_hasil() if r.get("Cabang") == cab]
if so:
    st.caption(f"Stok opname terakhir diproses untuk {cab}: {max(str(r.get('Tanggal Hitung')) for r in so)[:10]}.")
else:
    st.warning(
        f"Belum ada stok opname yang diproses untuk {cab}. Stok di Kasir Pintar belum direset, jadi kolom "
        "**Perlu dibeli** masih perkiraan: cek raknya sebelum memesan. Barang yang angka stoknya janggal dipisah "
        "di bagian 6."
    )
waktu = stok[cab]["Waktu"]
if waktu and (hari_ini - waktu.date()).days > 1:
    st.warning(f"Export Barang {cab} diunduh {waktu:%d/%m}; stoknya sudah berubah sejak itu. Unduh yang baru.")
if waktu and sampai and waktu.date() < sampai:
    st.caption("Export Barang lebih lama dari laporan transaksi, jadi penjualan sesudah export belum mengurangi stok.")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Perlu dibeli", f"{s['Perlu Dibeli']} barang")
m2.metric("Perkiraan uang", rp(s["Perkiraan Rp"]), help="Jumlah perlu dibeli × harga beli di Kasir Pintar.")
m3.metric("Stok tertahan", rp(s["Tertahan Rp"]), help="Nilai stok yang berlebih (>8 minggu) atau tidak laku.")
m4.metric("Cek fisik", f"{s['Cek']} barang")
st.caption(
    f"Laju jual dari {hari_data} hari laporan ({tg(dari)}–{tg(sampai)}). Perlu dibeli = laju per hari × "
    f"{hari_belanja} hari × (1 + {cadangan}%) − stok, dibulatkan ke atas. Sayur, buah, titipan, frozen, barang "
    "kiloan, dll. tidak ikut karena stoknya tidak dijaga di Kasir Pintar (sama dengan Stok Opname)."
)


def tabel(daftar, kolom):
    nama = {"Nama": "Barang", "Per Minggu": "Per minggu", "Cukup Hari": "Cukup (hari)", "Perlu": "Perlu dibeli",
            "Perkiraan Rp": "Perkiraan", "Nilai Stok": "Nilai stok", "Harga Beli": "Harga beli"}
    df = pd.DataFrame(daftar)[kolom].rename(columns=nama)
    return df, {"Barang": st.column_config.TextColumn(pinned=True), "Perkiraan": RUPIAH, "Nilai stok": RUPIAH,
                "Harga beli": RUPIAH, "Per minggu": st.column_config.NumberColumn(format="%.1f"),
                "Terjual": st.column_config.NumberColumn(format="%.0f"),
                "Cukup (hari)": st.column_config.NumberColumn(format="%.0f")}


kolom_beli = ["Nama", "Kategori", "Terjual", "Per Minggu", "Stok", "Cukup Hari", "Perlu", "Perkiraan Rp", "Catatan"]


def urut(b):
    return b["Kategori"], b["Cukup Hari"] if b["Cukup Hari"] is not None else 0, b["Nama"].lower()


beli = sorted((b for b in baris if b["Status"] in (PD.BELI, PD.HABIS) and not b["Lewat Sales"]), key=urut)
if beli:
    df, cfg = tabel(beli, kolom_beli)
    st.dataframe(df, hide_index=True, width="stretch", column_config=cfg)
    st.download_button(
        "Unduh daftar belanja (CSV)", df.to_csv(index=False).encode("utf-8"), width="stretch",
        file_name=f"perlu_dibeli_{cab}_{hari_ini:%Y-%m-%d}.csv", mime="text/csv", key="pd_unduh",
    )
else:
    st.caption("Tidak ada barang yang perlu dibeli dari daftar ini.")
if s["Habis"]:
    st.caption(
        f"{s['Habis']} barang stoknya 0 di Kasir Pintar padahal laku: bisa benar-benar habis, atau barang masuknya "
        "belum dicatat. Cek raknya; kalau barangnya ada, catat barang masuk di Kasir Pintar."
    )
asing = PD.tidak_ada_di_export(barang, jual)
if asing:
    st.caption(f"{len(asing)} barang terjual tapi tidak ada di Export Barang (barang baru atau kodenya berubah): "
               + ", ".join(asing[:8]) + (" …" if len(asing) > 8 else "") + ".")

# ====================================================================== 4. lewat sales
st.subheader("4 · Dipesan lewat sales")
sales = sorted((b for b in baris if b["Lewat Sales"] and b["Status"] in (PD.BELI, PD.HABIS)),
               key=lambda b: (PD.MERK_SALES.search(b["Nama"]).group(1).lower(), b["Nama"].lower()))
if sales:
    df, cfg = tabel(sales, kolom_beli)
    st.dataframe(df, hide_index=True, width="stretch", column_config=cfg)
    st.caption("Merk yang dipesan saat salesnya datang (Bamboe, Ajinomoto, Sajiku, Kobe, Sasa, Belibis, Koepoe). "
               "Pesan sebanyak kolom Perlu dibeli, jangan mengikuti tawaran sales.")
else:
    st.caption("Tidak ada barang sales yang perlu dipesan.")

# ====================================================================== 5. tertahan
st.subheader("5 · Stok tertahan: jangan dibeli dulu")
tertahan = sorted((b for b in baris if b["Status"] in (PD.BERLEBIH, PD.TIDAK_LAKU)), key=lambda b: -(b["Nilai Stok"] or 0))
if tertahan:
    df, cfg = tabel(tertahan, ["Nama", "Kategori", "Stok", "Per Minggu", "Harga Beli", "Nilai Stok", "Status", "Catatan"])
    st.dataframe(df, hide_index=True, width="stretch", column_config=cfg)
    st.caption(
        f"Uang {rp(s['Tertahan Rp'])} tertahan di barang ini. Jangan dibeli lagi sampai stoknya turun; yang tidak "
        "laku bisa dipromokan, dipajang lebih depan, atau diretur ke pemasok. Mengubahnya jadi uang mempercepat kas "
        "cadangan. " + ("" if hari_data >= PD.HARI_MIN_STOK_MATI else
                        f"Barang yang tidak laku sama sekali baru ditandai kalau laporannya minimal "
                        f"{PD.HARI_MIN_STOK_MATI} hari; unggah 4 minggu laporan untuk melihatnya.")
    )
else:
    st.caption("Tidak ada stok yang berlebih.")

# ====================================================================== 6. cek fisik
st.subheader("6 · Angka stok janggal: cek fisik")
cek = sorted((b for b in baris if b["Status"] == PD.CEK), key=lambda b: b["Nama"].lower())
if cek:
    df, cfg = tabel(cek, ["Nama", "Kategori", "Stok", "Per Minggu", "Catatan"])
    st.dataframe(df, hide_index=True, width="stretch", column_config=cfg)
    st.caption("Angka stoknya tidak mungkin benar, jadi kebutuhannya tidak dihitung. Hitung raknya; stok opname "
               "akhir bulan akan memperbaiki angkanya di Kasir Pintar.")
else:
    st.caption("Semua angka stok terlihat wajar.")
