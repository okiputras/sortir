"""
Permintaan Sayur Siang -- jam 10 pagi karyawan cabang peminta (biasanya
PIRANHA) menghitung sisa bayam, kangkung, sawi dan selada air di rak. Halaman
ini menghitung berapa ikat yang masih akan laku sampai tutup, lalu berapa yang
perlu diminta dari cabang lain (SULFAT): kebutuhan − sisa, tidak pernah minus.

Rumusnya ada di permintaan_sayur.py. Rata-rata Pagi/Siang memakai
trend_avg_qty yang sama dengan Jadwal Sayur, jadi angkanya sejalan.

Permintaan disimpan ke tab "Permintaan Sayur" (satu baris per produk), supaya
cabang yang dimintai bisa membukanya di bagian "Permintaan hari ini". Simpan
lagi di hari yang sama = permintaan terbaru yang berlaku; tidak ada hapus.

Halaman ini menulis Cabang, Nama dan Tanggal, jadi ikut aturan di CLAUDE.md:
ingat_pilihan, Cabang & Nama mulai kosong, Simpan mati sampai keduanya dipilih.
"""

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import ingat_pilihan
import olshopin_sync as S
import permintaan_sayur as PS
import sales_history as SH
from gsheet_client import (
    append_permintaan_sayur,
    load_cabang,
    load_karyawan,
    load_permintaan_sayur,
)

JAKARTA = ZoneInfo("Asia/Jakarta")

st.title("🧺 Permintaan Sayur Siang")
st.caption(
    "Isi **jam 10 pagi**: hitung sisa bayam, kangkung, sawi dan selada air di rak. "
    "Aplikasi menghitung berapa yang masih laku sampai tutup (±20.00) dan berapa "
    "yang perlu **diminta ke cabang lain**."
)

cabang_list = sorted({r["Nama Cabang"] for r in load_cabang() if r.get("Nama Cabang")})
karyawan_list = sorted({r["Nama Karyawan"] for r in load_karyawan() if r.get("Nama Karyawan")})
if not cabang_list:
    st.warning("Data master **Cabang** masih kosong. Isi dulu tab Cabang di Google Sheet.")
    st.stop()

c1, c2, c3 = st.columns(3)
with c1:
    cabang = ingat_pilihan.selectbox(
        "Cabang yang meminta", cabang_list, key="minta_cabang", index=None, placeholder="Pilih cabang"
    )
with c2:
    nama = ingat_pilihan.selectbox(
        "Nama", karyawan_list, key="minta_nama", index=None, placeholder="Pilih nama"
    )
with c3:
    tanggal = ingat_pilihan.date_input("Tanggal", key="minta_tanggal", nilai_awal=datetime.now(JAKARTA).date())

lain = [c for c in cabang_list if c != cabang]
if cabang and len(lain) > 1:
    minta_ke = st.selectbox("Minta ke cabang", lain, key="minta_ke")
else:
    minta_ke = lain[0] if lain else None

with st.expander("⚙️ Cara hitung & pengaturan"):
    st.markdown(
        "**Laku jam 10–tutup** = porsi penjualan pagi yang terjadi jam 10–12 × rata-rata pagi "
        "+ rata-rata siang, ditambah buffer, dibulatkan ke atas. Rata-rata memakai tren "
        "yang sama dengan **Jadwal Sayur**.  \n"
        "**Minta** = laku jam 10–tutup − sisa di rak (kalau sisa sudah cukup: 0)."
    )
    p1, p2 = st.columns(2)
    buffer_pct = p1.number_input(
        "Buffer (%)", min_value=0, max_value=100, value=PS.BUFFER_DEFAULT, step=5, key="minta_buffer",
        help="Sama dengan buffer barang satuan di Jadwal Sayur.",
    )
    # Default 2 bulan (permintaan owner 2026-11-30): paling dekat dengan kondisi
    # sekarang. Dengan < 3 bulan, trend_avg_qty memakai rata-rata biasa, bukan garis tren.
    bulan = p2.number_input(
        "Pakai berapa bulan data terakhir?", min_value=1, max_value=12, value=2, step=1, key="minta_bulan",
    )

if not cabang:
    st.info("Pilih **cabang yang meminta** dulu.")
else:
    pagi_map = SH.trend_avg_qty(cabang, months=int(bulan), periode="Pagi")
    siang_map = SH.trend_avg_qty(cabang, months=int(bulan), periode="Siang")

    st.markdown(f"**Sisa di rak sekarang ({PS.SATUAN})**")
    kolom = st.columns(len(PS.PRODUK))
    sisa = {}
    for kol, produk in zip(kolom, PS.PRODUK):
        sisa[produk] = kol.number_input(
            produk.capitalize(), min_value=0, step=1, value=None, key=f"minta_sisa_{cabang}_{produk}",
            placeholder="0",
        )

    baris = []
    for produk in PS.PRODUK:
        n = S.norm(produk)
        vp, vs = pagi_map.get(n), siang_map.get(n)
        kebutuhan = PS.kebutuhan_sampai_tutup(
            vp[2] if vp else 0.0, vs[2] if vs else 0.0, PS.porsi_setelah_jam_10(cabang, produk), buffer_pct
        )
        s = sisa[produk]
        baris.append({
            "Produk": produk,
            "Laku jam 10–tutup": kebutuhan,
            "Sisa di rak": s,
            "Minta": PS.jumlah_minta(kebutuhan, s) if s is not None else None,
        })

    df = pd.DataFrame(baris)
    df["Produk"] = df["Produk"].str.capitalize()
    tampil = df.rename(columns={"Minta": f"Minta ke {minta_ke}" if minta_ke else "Minta"})
    st.dataframe(tampil, hide_index=True, width="stretch")

    kurang = [b["Produk"] for b in baris if b["Sisa di rak"] is None]
    if kurang:
        st.caption("Isi sisa di rak untuk: " + ", ".join(k.capitalize() for k in kurang) + ". Kalau habis, isi 0.")
    elif minta_ke:
        total = sum(b["Minta"] for b in baris)
        st.success(f"Minta **{total} {PS.SATUAN}** ke **{minta_ke}**." if total else "Sisa di rak sudah cukup sampai tutup.")

    siap = bool(cabang and nama and minta_ke and not kurang)
    if nama:
        st.caption(f"Disimpan sebagai **{nama} · {cabang}**, tanggal {tanggal:%d/%m/%Y}.")
    if st.button("Simpan permintaan", type="primary", disabled=not siap, width="stretch"):
        sid = str(uuid.uuid4())
        waktu = datetime.now(JAKARTA).strftime("%Y-%m-%d %H:%M:%S")
        rows = [{
            "Session ID": sid, "Tanggal": tanggal.isoformat(), "Cabang": cabang, "Minta ke": minta_ke,
            "Nama": nama, "Produk": b["Produk"], "Sisa": int(b["Sisa di rak"]),
            "Kebutuhan": int(b["Laku jam 10–tutup"]), "Minta": int(b["Minta"]), "Timestamp": waktu,
        } for b in baris]
        with st.spinner("Menyimpan..."):
            append_permintaan_sayur(rows)
        st.session_state.minta_pesan = PS.teks_pesan(cabang, minta_ke, tanggal, nama, baris)
        st.rerun()

    if st.session_state.get("minta_pesan"):
        st.success("Permintaan tersimpan. Salin teks ini kalau perlu dikirim lewat WhatsApp:")
        st.code(st.session_state.minta_pesan, language=None)

# --- Permintaan hari ini: untuk cabang yang dimintai ---
st.divider()
st.subheader(f"Permintaan {tanggal:%d/%m/%Y}")
semua = [r for r in load_permintaan_sayur() if str(r.get("Tanggal")) == tanggal.isoformat()]
if not semua:
    st.caption("Belum ada permintaan di tanggal ini.")
else:
    # Permintaan terbaru per cabang yang berlaku (simpan ulang = koreksi).
    terbaru = {}
    for r in semua:
        c = r.get("Cabang")
        if c not in terbaru or str(r.get("Timestamp")) > str(terbaru[c]["Timestamp"]):
            terbaru[c] = r
    for c, akhir in sorted(terbaru.items()):
        isi = [r for r in semua if r.get("Session ID") == akhir["Session ID"]]
        jam = str(akhir.get("Timestamp", ""))[11:16]
        st.markdown(f"**{c} → {akhir.get('Minta ke')}** · dicatat {akhir.get('Nama')} jam {jam}")
        st.dataframe(
            pd.DataFrame([{
                "Produk": str(r.get("Produk", "")).capitalize(), "Sisa": r.get("Sisa"),
                "Laku jam 10–tutup": r.get("Kebutuhan"), "Minta": r.get("Minta"),
            } for r in isi]),
            hide_index=True, width="stretch",
        )
