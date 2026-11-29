"""
Jadwal Sayur Pagi/Siang -- rata-rata sayur terjual per hari, dipecah sebelum
jam 12 (siapkan jam 4 pagi) vs jam 12 ke atas (tambah jam 12 siang), supaya
sayur tidak keluar sekaligus semua pagi lalu layu di showcase. Tujuannya
mengurangi sortiran.

Sumber datanya diupload di menu Update Harga (Olshopin) -> Upload Data
Penjualan (owner). Halaman INI sendiri terbuka utk semua karyawan tanpa
login, sama seperti Input Sortir -- isinya cuma rekomendasi jumlah
siap-siap, bukan data finansial.
"""
import math

import pandas as pd
import streamlit as st

from gsheet_client import load_cabang, load_produk_values
import olshopin_sync as S
import sales_history as SH

# Default buffer per cabang & tipe -- hasil backtest walk-forward (bandingkan
# proyeksi vs actual bulan berjalan; terakhir di-derive ulang Sep 2026 dgn fold
# Jun/Jul/Agu 2026 dari data-sulfat/data-piranha) nyari titik "siku": buffer
# terkecil yang masih naikkan service level banyak sebelum kelebihan stok mulai
# melonjak gak sepadan. Kg butuh buffer lebih besar drpd satuan krn satuan sudah
# dapat "napas" gratis dari pembulatan ke atas (lihat bulat() di bawah) -- kg
# tetap desimal presisi, jadi lebih rawan kurang kalau buffernya kekecilan.
# PIRANHA butuh lebih besar drpd SULFAT krn penjualannya lagi tren naik (lebih
# volatil, lebih sering "ketinggalan" dari tren regresi konservatif). Cabang di
# luar 2 ini fallback ke 10% (aman, blm ada data buat backtest).
#
# PIRANHA/kg naik 50->55 (Sep 2026): di data terbaru sikunya geser: 50->55%
# nambah service level 72.2->78.1% cuma dgn kelebihan stok +3.9pp, sesudah itu
# datar total (55->60% nambah 0.0pp service tapi +4pp kelebihan). 3 angka lain
# dicek ulang dgn fold yang sama dan masih di sikunya masing-masing.
DEFAULT_BUFFER = {
    ("SULFAT", "kg"): 40, ("SULFAT", "satuan"): 20,
    ("PIRANHA", "kg"): 55, ("PIRANHA", "satuan"): 20,
}
FALLBACK_BUFFER = 10

st.title("🥬 Jadwal Sayur Pagi/Siang")
st.caption(
    "Rata-rata terjual per hari, dipecah **sebelum jam 12 (siapkan jam 4 pagi)** "
    "vs **jam 12 ke atas (tambah jam 12 siang)** -- khusus produk yang ada di tab "
    "**Produk** (sayur sortir), biar sayur tidak keluar sekaligus semua pagi lalu "
    "layu di showcase."
)

cabang_records = load_cabang()
cabang_list = sorted({r["Nama Cabang"] for r in cabang_records if r.get("Nama Cabang")})

if not cabang_list:
    st.warning("Data master **Cabang** masih kosong. Isi dulu tab Cabang di Google Sheet.")
    st.stop()

c1, c2 = st.columns([1, 1])
jadwal_cabang = c1.selectbox("Cabang", cabang_list, key="jadwal_cabang")
jadwal_bulan = c2.number_input(
    "Pakai berapa bulan data terakhir?",
    min_value=1, max_value=12, value=3, step=1, key="jadwal_bulan",
    help="Rasio pagi/siang bisa bergeser antar bulan (mis. bulan puasa) -- "
         "coba beberapa angka & bandingkan kalau hasilnya jauh beda.",
)

SH.ensure_periode_seeded(jadwal_cabang)
bulan_ada_pagi = sorted(SH.bulan_terupload(jadwal_cabang, periode="Pagi"), reverse=True)
if not bulan_ada_pagi:
    st.info(
        f"Belum ada data penjualan untuk **{jadwal_cabang}**. Minta owner upload dulu "
        "di menu **Update Harga (Olshopin)** → Upload Data Penjualan."
    )
    st.stop()

with st.expander("⚙️ Pengaturan lanjutan (buffer, kecualikan bulan)"):
    bc1, bc2 = st.columns(2)
    buffer_pct_kg = bc1.number_input(
        "Buffer keamanan -- Kg-an (%)", min_value=0, max_value=200,
        value=DEFAULT_BUFFER.get((jadwal_cabang, "kg"), FALLBACK_BUFFER), step=5,
        key=f"jadwal_buffer_kg_{jadwal_cabang}",
        help="Default sudah disetel per cabang dari hasil backtest (buffer terkecil yang "
             "masih menaikkan akurasi banyak sebelum kelebihan stok melonjak gak sepadan).",
    )
    buffer_pct_satuan = bc2.number_input(
        "Buffer keamanan -- Satuan (%)", min_value=0, max_value=200,
        value=DEFAULT_BUFFER.get((jadwal_cabang, "satuan"), FALLBACK_BUFFER), step=5,
        key=f"jadwal_buffer_satuan_{jadwal_cabang}",
        help="Satuan (pcs/ikat) sudah dibulatkan ke atas, jadi biasanya butuh buffer "
             "lebih kecil drpd kg-an.",
    )
    bulan_dikecualikan = st.multiselect(
        "Kecualikan bulan tertentu dari perhitungan (mis. bulan puasa)",
        options=bulan_ada_pagi, default=[], key="jadwal_exclude",
    )

produk_rows = load_produk_values()[1:]
# trend_avg_qty -> {nama_norm: (nama_asli, rata2_flat, rata2_tren, slope)}; pakai
# rata2_tren (bukan flat) supaya cabang yg lagi tren naik/turun (bukan stagnan)
# tidak ketarik ke rata-rata lama yg sudah tidak mewakili kondisi sekarang.
pagi_map = SH.trend_avg_qty(jadwal_cabang, months=jadwal_bulan, periode="Pagi",
                             exclude_bulan=bulan_dikecualikan)
siang_map = SH.trend_avg_qty(jadwal_cabang, months=jadwal_bulan, periode="Siang",
                              exclude_bulan=bulan_dikecualikan)

baris_jadwal = []
for row in produk_rows:
    nama = row[0] if row else ""
    if not str(nama).strip():
        continue
    tipe_cell = row[3] if len(row) > 3 else ""
    satuan = tipe_cell.strip() if tipe_cell else "-"
    is_kg = S.resolve_kg(nama, tipe_cell)  # sama persis dgn logika sinkronisasi harga
    n = S.norm(nama)
    vp = pagi_map.get(n) or pagi_map.get(S._strip_kg(n))
    vs = siang_map.get(n) or siang_map.get(S._strip_kg(n))
    if not vp and not vs:
        continue  # tidak ada histori sama sekali -- tidak usah ditampilkan
    tren_pagi = vp[2] if vp else 0.0
    tren_siang = vs[2] if vs else 0.0
    buffer_pct = buffer_pct_kg if is_kg else buffer_pct_satuan
    pagi_dipakai = tren_pagi * (1 + buffer_pct / 100)
    siang_dipakai = tren_siang * (1 + buffer_pct / 100)
    # Kg-an tetap desimal (rata-rata kg per hari wajar berupa pecahan). Satuan
    # (dihitung per pcs/ikat, tidak bisa "3.6 ikat") dibulatkan ke ATAS -- lebih
    # baik siap kelebihan dikit drpd kurang siap.
    bulat = (lambda x: round(x, 1)) if is_kg else (lambda x: math.ceil(x))
    baris_jadwal.append({
        "Produk": nama,
        "Satuan": satuan,
        "Siapkan jam 4 pagi": bulat(pagi_dipakai),
        "Tambah jam 12 siang": bulat(siang_dipakai),
        "Total/hari": bulat(pagi_dipakai + siang_dipakai),
        "_is_kg": is_kg,  # internal -- cuma dipakai buat urutan, dibuang sblm tampil
        "_norm": n,       # internal -- cocokkan ke URUTAN_ATAS
    })

if not baris_jadwal:
    st.info("Belum ada produk di tab Produk yang cocok dengan histori penjualan.")
else:
    # Sayur daun yg paling sering disiapkan selalu di baris teratas, dalam urutan
    # ini (permintaan owner 2026-11-29), supaya staff tidak perlu mencarinya.
    # Dicocokkan persis per nama: "sawi" tidak ikut menarik "sawi putih kg an".
    # Sisanya: satuan dulu, baru kg an -- dlm tiap kelompok dari yg paling laris.
    URUTAN_ATAS = ["bayam", "kangkung", "sawi", "selada air"]

    def _urutan(b):
        if b["_norm"] in URUTAN_ATAS:
            return (0, URUTAN_ATAS.index(b["_norm"]), 0)
        return (1, b["_is_kg"], -b["Total/hari"])

    baris_jadwal.sort(key=_urutan)
    dipakai = [b for b in bulan_ada_pagi if b not in bulan_dikecualikan][:jadwal_bulan]
    st.caption(
        f"Data **{jadwal_cabang}** dipakai dari {len(dipakai)} bulan terakhir yang ada: "
        f"{', '.join(dipakai)}"
        + (f" ({len(bulan_dikecualikan)} bulan dikecualikan)" if bulan_dikecualikan else "")
        + f". Sudah + buffer {buffer_pct_kg}% (kg-an) / {buffer_pct_satuan}% (satuan)."
    )

    # Prioritas = 5 produk paling laris (Total/hari) di tiap kelompok satuan/kg-an --
    # ini yg paling "mahal" kalau salah siap (dampak stockout/sortir paling besar),
    # jadi disorot biar staff cek ini dulu sblm sisanya.
    N_PRIORITAS = 5
    df_jadwal = pd.DataFrame(baris_jadwal)
    df_jadwal["Prioritas"] = ""
    for _, grp in df_jadwal.groupby("_is_kg"):
        top_idx = grp.nlargest(N_PRIORITAS, "Total/hari").index
        df_jadwal.loc[top_idx, "Prioritas"] = "🔥 Prioritas"
    df_jadwal = df_jadwal.drop(columns=["_is_kg", "_norm"])
    df_jadwal = df_jadwal[["Produk", "Prioritas", "Satuan", "Siapkan jam 4 pagi",
                            "Tambah jam 12 siang", "Total/hari"]]
    st.caption(f"🔥 **Prioritas** = {N_PRIORITAS} produk paling laris per kelompok (satuan/kg-an) -- cek & siapkan ini dulu.")

    def _highlight_prioritas(row):
        if row["Prioritas"]:
            return ["background-color: #FDE7B0; color: #6B3F00; font-weight: 700;"] * len(row)
        return [""] * len(row)

    def _fmt_qty(x):
        return f"{int(x)}" if float(x).is_integer() else f"{x:.1f}"

    kolom_qty = ["Siapkan jam 4 pagi", "Tambah jam 12 siang", "Total/hari"]
    styled = df_jadwal.style.apply(_highlight_prioritas, axis=1).format(_fmt_qty, subset=kolom_qty)
    st.dataframe(styled, use_container_width=True, hide_index=True, height=420)
