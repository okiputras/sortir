"""
Update Harga (Olshopin) -- tarik harga jual terbaru dari katalog Olshopin,
hitung harga beli (kg -4.000 / satuan -500), tampilkan preview, lalu tulis ke
tab Produk (kolom harga_jual_edit & harga_beli_edit).

Juga berisi Proyeksi Stok Habis (stok real-time Olshopin vs rata-rata
penjualan harian) & Upload Data Penjualan (sumber data histori penjualan --
dipakai di sini DAN di halaman terpisah "Jadwal Sayur Pagi/Siang").
Proyeksi Stok jalan dari SELURUH katalog Olshopin, tidak terikat ke tab
Produk -- tab Produk cuma dipakai sinkronisasi harga (section paling atas).
Kecuali beberapa kategori yang sengaja tidak diproyeksikan, lihat
KATEGORI_TANPA_PROYEKSI.

Produk yang belum cocok (sinkronisasi harga) otomatis dibiarkan; pemetaan
manual dibaca dari tab ProdukMapping (nama_barang_edit | nama_olshopin).

Dikunci login owner (session "ops_authenticated"), sama seperti Laporan Sortir.
"""
import math
import os
import re

import pandas as pd
import streamlit as st

from gsheet_client import clear_master_cache, get_spreadsheet, load_cabang, load_isi_kemasan, load_produk_values
import olshopin_sync as S
import sales_history as SH
from sales_upload import parse_transaksi

# Default buffer per cabang & tipe -- hasil backtest walk-forward (bandingkan
# proyeksi vs actual bulan berjalan; terakhir di-derive ulang Sep 2026 dgn fold
# Jun/Jul/Agu 2026), cari titik "siku": buffer terkecil yang masih naikkan
# akurasi banyak sebelum kelebihan stok melonjak gak sepadan. Kg butuh buffer
# lebih besar drpd satuan krn satuan sudah dapat "napas" gratis dari pembulatan
# ke atas. PIRANHA butuh lebih besar drpd SULFAT krn penjualannya lagi tren naik
# (lebih volatil). Sama persis dgn yg dipakai di Jadwal Sayur -- rumusnya
# (trend_avg_qty) sama, jadi kalau salah satu diubah yang lain ikut diubah.
#
# PIRANHA/kg naik 50->55 (Sep 2026): siku-nya geser di data terbaru -- 50->55%
# nambah service level 72.2->78.1% cuma dgn kelebihan stok +3.9pp, sesudah itu
# datar (55->60% nambah 0.0pp service tapi +4pp kelebihan).
#
# Sejak 2026-12-22 Proyeksi Stok Habis hanya memakai buffer kg-an di sini. Barang
# satuan memakai cadangan sebanding akar laju (SH.laju_aman, uji mundurnya di
# sales_history.KEKUATAN_CADANGAN); Jadwal Sayur tetap memakai buffer persennya.
DEFAULT_BUFFER = {
    ("SULFAT", "kg"): 40, ("SULFAT", "satuan"): 20,
    ("PIRANHA", "kg"): 55, ("PIRANHA", "satuan"): 20,
}
FALLBACK_BUFFER = 10
BULAN_SINGKAT = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

# Tidak ikut Proyeksi Stok Habis (permintaan owner, 1 Nov 2026). Kategori dibaca
# dari Olshopin (sama dgn kategori di Kasir Pintar). Kresek & plastik BUKAN
# kategori -- di sana masuk "pembungkus" bareng foam, kertas minyak, dll. yang
# tetap ikut -- jadi dikenali dari nama barangnya. "tanpa plastik" (mis. lemon
# California) bukan barang plastik, jadi dikecualikan dari aturan nama itu.
#
# Permintaan owner 1 Des 2026: beras dan merk Bamboe, Ajinomoto, Sajiku, Kobe,
# Sasa, Belibis, Koepoe juga tidak ikut. Merk dikenali dari kata di nama barang.
# Beras dari kategori "beras" DAN dari nama yang diawali "beras", karena
# beberapa beras karungan belum berkategori (mis. "Beras mentari 10kg"). Hanya
# awal nama: "tepung beras" dan "wortel berastagi" tetap ikut.
KATEGORI_TANPA_PROYEKSI = {"titipan", "sayuran", "aice", "media tanam", "frozen", "beras"}
NAMA_TANPA_PROYEKSI = re.compile(
    r"\bkresek\b|(?<!tanpa )\bplastik\b"
    r"|\b(bamboe|ajinomoto|sajiku|kobe|sasa|belibis|koepoe)\b"
    r"|^\s*beras\b",
    re.I,
)

st.title("💰 Update Harga (Olshopin)")

# --- LOGIN GATE (session sama dgn Pengeluaran/Laporan Sortir) ---
if "ops_authenticated" not in st.session_state:
    st.session_state.ops_authenticated = False
if not st.session_state.ops_authenticated:
    st.info("Halaman ini khusus owner. Silakan login dulu.")
    auth_username = os.environ.get("OPS_USERNAME", "oki")
    auth_password = os.environ.get("OPS_PASSWORD", "oki")
    with st.form("update_harga_login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Login", type="primary"):
            if username == auth_username and password == auth_password:
                st.session_state.ops_authenticated = True
                st.rerun()
            else:
                st.error("Username / password salah.")
    st.stop()

st.header("🔧 Perbarui Tipe dari Nama Produk")
st.caption(
    "Deteksi ulang kolom **tipe** dari nama produk di tab Produk -- berguna "
    "kalau baru selesai rapikan nama (mis. tambah \"kgan\" di nama produk "
    "kg-an, atau lepas kata kg dari nama yg sekarang dijual satuan). "
    "Menyentuh baris yang namanya menunjukkan kg tapi kolom tipe-nya belum "
    "\"kg\" (diubah ke \"kg\"), dan baris yang namanya TIDAK menunjukkan kg "
    "tapi kolom tipe-nya bukan \"satuan\" (mis. \"kg\", \"pack\", \"sisir\", "
    "\"ikat\" -- semua diseragamkan jadi \"satuan\"). Baris yang kolom "
    "tipe-nya masih kosong tidak disentuh (sudah otomatis kebaca satuan)."
)

# Dari cache (diambil ulang tiap menit), bukan langsung ke sheet tiap klik --
# aman, karena tombol Terapkan di bawah membaca ulang & memverifikasi tiap baris.
rows_tipe = load_produk_values()[1:]

rencana_tipe = []
for i, row in enumerate(rows_tipe):
    nama_tipe = row[0] if row else ""
    if not str(nama_tipe).strip():
        continue
    tipe_lama = row[3].strip() if len(row) > 3 and row[3] else ""
    tipe_lama_norm = S.norm(tipe_lama) if tipe_lama else ""
    nama_kg = S.is_kg(nama_tipe)
    if nama_kg and "kg" not in tipe_lama_norm:
        rencana_tipe.append({
            "row_no": i + 2, "Nama": nama_tipe, "Tipe Lama": tipe_lama or "(kosong)", "Tipe Baru": "kg",
        })
    elif not nama_kg and tipe_lama and tipe_lama_norm != "satuan":
        rencana_tipe.append({
            "row_no": i + 2, "Nama": nama_tipe, "Tipe Lama": tipe_lama or "(kosong)", "Tipe Baru": "satuan",
        })

st.caption(f"{len(rows_tipe)} produk dicek, **{len(rencana_tipe)} perlu diperbarui**.")

if rencana_tipe:
    with st.expander(f"Preview perubahan ({len(rencana_tipe)} produk)"):
        st.dataframe(
            pd.DataFrame([{"Nama": r["Nama"], "Tipe Lama": r["Tipe Lama"], "Tipe Baru": r["Tipe Baru"]}
                          for r in rencana_tipe]),
            use_container_width=True, hide_index=True, height=320,
        )
    if st.button(f"💾 Terapkan tipe ({len(rencana_tipe)} produk)", key="terapkan_tipe"):
        with st.spinner("Menulis kolom tipe…"):
            # Baca ulang & VERIFIKASI nama tiap baris tepat sebelum menulis --
            # kalau urutan baris sempat berubah (disortir manual/otomatis)
            # sejak preview di atas dihitung, nomor baris lama bisa nyasar ke
            # produk yang berbeda. Baris yang tidak lagi cocok dilewati (tidak
            # ditulis) daripada salah menimpa produk lain. Ditulis sekaligus
            # via batch_update (1 request), bukan satu-satu, supaya tidak ada
            # jeda antar tulisan yang bisa kena resort di tengah jalan.
            ws_tipe = get_spreadsheet().worksheet("Produk")
            rows_terkini = ws_tipe.get_all_values()[1:]
            updates, dilewati = [], []
            for r in rencana_tipe:
                idx = r["row_no"] - 2
                nama_terkini = rows_terkini[idx][0] if idx < len(rows_terkini) and rows_terkini[idx] else ""
                if S.norm(nama_terkini) != S.norm(r["Nama"]):
                    dilewati.append(r["Nama"])
                    continue
                updates.append({"range": f"D{r['row_no']}", "values": [[r["Tipe Baru"]]]})
            if updates:
                ws_tipe.batch_update(updates, value_input_option="USER_ENTERED")
                clear_master_cache()
        if updates:
            st.success(f"✅ Kolom tipe diperbarui untuk {len(updates)} produk.")
        if dilewati:
            st.warning(
                f"{len(dilewati)} baris dilewati krn urutan baris berubah sejak preview "
                f"dihitung (biar tidak salah tulis ke produk lain): {', '.join(dilewati)}. "
                "Muat ulang halaman & coba lagi."
            )
        st.rerun()
else:
    st.success("Semua kolom tipe sudah sesuai dengan nama produk saat ini.")

st.divider()
st.caption(
    "Ambil harga jual terbaru dari katalog Olshopin **toko SULFAT** berdasarkan "
    "nama produk, hitung harga beli otomatis (**kg −4.000**, **satuan −500**), "
    "lalu tulis ke tab **Produk**. (Proyeksi Stok di bawah bisa pilih cabang lain.)"
)


@st.cache_data(ttl=21600, show_spinner=False)
def _catalog():
    return S.fetch_catalog()


@st.cache_data(ttl=21600, show_spinner=False)
def _catalog_for(tid):
    return S.fetch_catalog(tid)


@st.cache_data(ttl=21600, show_spinner=False)
def _kategori_for(tid):
    return S.fetch_kategori(tid)


c1, c2 = st.columns([1, 1])
if c1.button("🔄 Tarik katalog Olshopin", type="primary"):
    with st.spinner("Menarik katalog Olshopin (1 request, ~1–2 dtk)…"):
        st.session_state.olshop_catalog = _catalog()
if c2.button("🧹 Bersihkan cache"):
    _catalog.clear()
    # _catalog_for (dipakai Proyeksi Stok Habis per-cabang, di bawah) py cache
    # TERPISAH dgn TTL 6 jam sendiri -- kalau gak ikut dibersihkan di sini,
    # tombol ini kesannya "beres" padahal Proyeksi Stok masih nunjukin stok
    # BASI sampai 6 jam kemudian (pernah kejadian: produk yg baru abis stoknya
    # gak nongol di "Segera order" krn masih baca stok lama dari cache).
    _catalog_for.clear()
    _kategori_for.clear()
    st.session_state.pop("olshop_catalog", None)
    st.info("Cache katalog dibersihkan (termasuk Proyeksi Stok Habis). Klik 'Tarik katalog' untuk ambil ulang.")

catalog = st.session_state.get("olshop_catalog")

if not catalog:
    st.info("Klik **Tarik katalog Olshopin** untuk mulai perbandingan harga & lihat stok real-time.")
else:
    st.success(f"Katalog termuat: {len(catalog):,} produk.".replace(",", "."))

    sh = get_spreadsheet()
    ws = sh.worksheet("Produk")
    rows = ws.get_all_values()[1:]
    plan = S.plan_updates(rows, catalog)
    matched = [p for p in plan if p["matched"]]
    unmatched = [p for p in plan if not p["matched"]]
    overridden = sum(1 for p in plan if p.get("override"))

    m1, m2, m3 = st.columns(3)
    m1.metric("Total produk", len(plan))
    m2.metric("Cocok (akan diupdate)", len(matched))
    m3.metric("Belum cocok", len(unmatched))
    st.caption(
        "Atur langsung di tab **Produk**: kolom **tipe** (kg/satuan) & **nama_olshopin** "
        f"(nama katalog untuk ambil harga). {overridden} produk memakai override nama_olshopin."
    )

    st.subheader("Preview perubahan (produk cocok)")
    df = pd.DataFrame([{
        "Nama": p["nama"], "Tipe": p["tipe"],
        "Jual lama": p["jual_lama"], "Jual baru": p["jual_baru"], "Δ jual": p["jual_baru"] - p["jual_lama"],
        "Beli lama": p["beli_lama"], "Beli baru": p["beli_baru"], "Δ beli": p["beli_baru"] - p["beli_lama"],
        "Olshopin": p["olshopin"],
    } for p in matched])
    st.dataframe(df, use_container_width=True, hide_index=True, height=420)

    with st.expander(f"Belum cocok ({len(unmatched)}) — dibiarkan apa adanya"):
        st.dataframe(
            pd.DataFrame([{"Nama": p["nama"], "Tipe": p["tipe"],
                           "nama_olshopin (diisi tapi tak ada di katalog?)": p["olshopin"] or ""}
                          for p in unmatched]),
            use_container_width=True, hide_index=True,
        )
        st.caption("Untuk mencocokkan: buka tab **Produk**, isi kolom **nama_olshopin** "
                   "dengan nama persis di katalog Olshopin (lalu Tarik katalog & cek lagi).")

    st.divider()
    st.warning("Menerapkan akan **menimpa** harga_jual_edit & harga_beli_edit untuk "
               f"{len(matched)} produk yang cocok. Yang belum cocok tidak diubah.")
    if st.button(f"💾 Terapkan ke Sheet ({len(matched)} produk)", type="primary"):
        with st.spinner("Menulis ke sheet…"):
            n = S.apply_updates(ws, plan)
            clear_master_cache()
        st.success(f"✅ Selesai — {n} produk diperbarui di tab Produk.")
        st.balloons()

st.divider()
st.header("📦 Proyeksi Stok Habis")
st.caption(
    "Semua produk di **katalog Olshopin cabang terpilih** (bukan cuma yang ada "
    "di tab Produk -- termasuk indomie, saori, dan barang sembako/kemasan lain; "
    "kecuali titipan, sayuran, aice, media tanam, frozen, beras, kresek & plastik, "
    "serta merk Bamboe, Ajinomoto, Sajiku, Kobe, Sasa, Belibis, Koepoe) "
    "dibandingkan stok real-time-nya dengan rata-rata penjualan **bertren** "
    "(bukan rata-rata datar -- cabang yang penjualannya lagi naik/turun tidak "
    "ketarik ke rata-rata lama), supaya kelihatan produk apa saja yang harus "
    "segera di-restock. **Tiap cabang punya toko Olshopin & stok sendiri-sendiri**."
)

cabang_records = load_cabang()
cabang_list = sorted({r["Nama Cabang"] for r in cabang_records if r.get("Nama Cabang")})

if not cabang_list:
    st.warning("Data master **Cabang** masih kosong. Isi dulu tab Cabang di Google Sheet.")
else:
    c3, c4 = st.columns([1, 1])
    cabang_pilih = c3.selectbox("Cabang", cabang_list, key="proyeksi_cabang")
    hari_target = c4.number_input(
        "Order kalau stok bakal habis dalam berapa hari?",
        min_value=1, max_value=90, value=10, step=1, key="proyeksi_hari",
    )

    tid = S.CABANG_TID.get(cabang_pilih)
    if not tid:
        st.warning(
            f"Belum ada toko Olshopin terdaftar untuk cabang **{cabang_pilih}** "
            "(tambahkan di `olshopin_sync.CABANG_TID`)."
        )
    else:
        bulan_ada = sorted(SH.bulan_terupload(cabang_pilih), reverse=True)
        if not bulan_ada:
            st.info(
                f"Belum ada data penjualan untuk **{cabang_pilih}**. Upload dulu di bagian "
                "**Upload Data Penjualan** di bawah supaya proyeksi bisa dihitung."
            )
        else:
            with st.expander("⚙️ Pengaturan perhitungan (rentang data, kecualikan bulan, buffer)"):
                c5, c6, c7 = st.columns([1, 1, 1])
                # Default 3 bulan terakhir (permintaan owner, 1 Nov 2026; sebelumnya 6).
                n_bulan = c5.number_input(
                    "Pakai berapa bulan data terakhir?",
                    min_value=1, max_value=len(bulan_ada), value=min(3, len(bulan_ada)),
                    step=1, key="proyeksi_bulan",
                )
                buffer_pct_kg = c6.number_input(
                    "Buffer keamanan -- Kg-an (%)", min_value=0, max_value=200,
                    value=DEFAULT_BUFFER.get((cabang_pilih, "kg"), FALLBACK_BUFFER), step=5,
                    key=f"proyeksi_buffer_kg_{cabang_pilih}",
                    help="Default sudah disetel per cabang dari hasil backtest (buffer terkecil "
                         "yang masih menaikkan akurasi banyak sebelum kelebihan stok melonjak "
                         "gak sepadan).",
                )
                kekuatan = c7.number_input(
                    "Kekuatan cadangan -- Satuan", min_value=0.0, max_value=3.0,
                    value=SH.KEKUATAN_CADANGAN, step=0.1, key="proyeksi_kekuatan",
                    help="Cadangan barang satuan ikut besar-kecilnya penjualan: barang lambat dapat "
                         "cadangan relatif lebih besar, barang laris lebih kecil. 1,28 = dari uji Des 2026, "
                         "sekitar 1 dari 5 barang masih bisa kehabisan. Naikkan (mis. 1,5 atau 2) kalau "
                         "terlalu sering kehabisan; stoknya ikut bertambah.",
                )
                bulan_dikecualikan = st.multiselect(
                    "Kecualikan bulan tertentu dari perhitungan (mis. bulan puasa)",
                    options=bulan_ada, default=[], key="proyeksi_exclude",
                )

            with st.spinner(f"Menarik katalog Olshopin {cabang_pilih}…"):
                catalog_cabang = _catalog_for(tid)
                kategori_cabang = _kategori_for(tid)
            disaring = {
                nama for nama in catalog_cabang
                if kategori_cabang.get(nama, "") in KATEGORI_TANPA_PROYEKSI
                or NAMA_TANPA_PROYEKSI.search(nama)
            }
            catalog_cabang = {k: v for k, v in catalog_cabang.items() if k not in disaring}
            st.caption(
                f"{len(disaring):,}".replace(",", ".") + " produk tidak ikut dihitung: kategori "
                "titipan, sayuran, aice, media tanam, frozen, beras, barang kresek & plastik, "
                "serta merk Bamboe, Ajinomoto, Sajiku, Kobe, Sasa, Belibis, Koepoe."
            )
            st.caption(
                f"Katalog Olshopin {cabang_pilih}: {len(catalog_cabang):,} produk. "
                "Di-cache 6 jam -- kalau ada produk yg stoknya baru saja berubah di Olshopin "
                "tapi belum kelihatan di sini, klik **🧹 Bersihkan cache** di bagian atas halaman."
                .replace(",", ".")
            )
            # Stok di sini dari etalase Olshopin, bukan dari Kasir Pintar. Diukur
            # 2 Okt 2026: 27% produk SULFAT dan 24% PIRANHA angkanya beda antara
            # dua sistem -- sebagian cuma selisih pembulatan (Olshopin bulat,
            # Kasir Pintar desimal utk kg-an), sebagian beda jauh. Dikatakan di
            # muka supaya rekomendasi order tidak ditelan mentah-mentah.
            st.caption(
                "⚠️ Stok dibaca dari etalase **Olshopin**, bukan dari Kasir Pintar. "
                "Pengukuran 2 Oktober 2026: sekitar **1 dari 4 produk** angka stoknya "
                "berbeda antara kedua sistem. Untuk produk kg-an selisihnya biasanya kecil "
                "(pembulatan), tapi ada juga yang jauh. Pakai angka di sini sebagai "
                "penunjuk arah; sebelum benar-benar order, cek stok fisiknya."
            )

            trend_map = SH.trend_avg_qty(  # {nama_norm: (nama_asli, flat, tren, slope)}
                cabang_pilih, months=n_bulan, exclude_bulan=bulan_dikecualikan,
            )
            # berapa bulan histori tiap produk -- di bawah 3 bulan regresi tren
            # tidak jalan dan yang dipakai cuma rata-rata, jadi taksirannya goyah
            histori_map = SH.bulan_histori(
                cabang_pilih, months=n_bulan, exclude_bulan=bulan_dikecualikan,
            )
            # Stok 0 tapi pernah laku (permintaan owner 7 Des 2026). Barang yang
            # habis di rak tidak terjual, jadi tren bulan terakhir ikut nol dan
            # proyeksi di atas menganggapnya tidak laku -- tidak pernah disarankan
            # order lagi. Contoh: MIE INDOMIE RENDANG SULFAT, 26 pcs Agustus, habis
            # 11 September, sejak itu "tidak laku". Lajunya diambil dari bulan-bulan
            # yang ada penjualannya dalam 6 bulan terakhir (SH.laju_saat_ada_barang).
            BULAN_LIHAT_HABIS = 6
            seri_6bln = SH.monthly_series(
                cabang_pilih, months=BULAN_LIHAT_HABIS, exclude_bulan=bulan_dikecualikan,
            )
            bulan_6 = sorted([b for b in bulan_ada if b not in bulan_dikecualikan][:BULAN_LIHAT_HABIS])
            # isi karton/renceng per barang, untuk membulatkan order ke kemasan beli
            isi_map = SH.isi_kemasan_terbaru(load_isi_kemasan())

            def _kemasan(n, perlu):
                """(order satuan dibulatkan ke kemasan, teks kemasan) -- teks kosong
                kalau isi kemasannya belum tercatat di tab Isi Kemasan."""
                isi, sat = isi_map.get((cabang_pilih, n)) or isi_map.get((cabang_pilih, S._strip_kg(n))) or (None, "")
                k, unit = SH.order_kemasan(perlu, isi)
                if k is None:
                    return perlu, ""
                return unit, (f"{k} {sat or 'kemasan'} (isi {isi:g})" if k else "")
            baris, tanpa_histori, habis_laku = [], [], []
            for nama_ol, (harga_jual, stok) in catalog_cabang.items():
                n = S.norm(nama_ol)
                v = trend_map.get(n) or trend_map.get(S._strip_kg(n))  # sama spt pencocokan harga di atas
                _, flat, tren, slope = v if v else (None, 0.0, 0.0, 0.0)
                n_hist = histori_map.get(n) or histori_map.get(S._strip_kg(n)) or 0
                is_kg_item = S.is_kg(nama_ol)
                avg_dipakai = (tren * (1 + buffer_pct_kg / 100) if is_kg_item
                               else SH.laju_aman(tren, hari_target, kekuatan))
                hh = SH.hari_habis(stok, avg_dipakai)
                arah = "↑" if slope > 0.01 else ("↓" if slope < -0.01 else "→")
                # Kg-an tetap desimal (rata-rata kg per hari wajar berupa pecahan).
                # Satuan (per pcs, tidak bisa "3.6 pcs") dibulatkan ke ATAS -- lebih
                # baik siap kelebihan dikit drpd kurang siap, sama spt Jadwal Sayur.
                bulat = (lambda x: round(x, 2)) if is_kg_item else (lambda x: math.ceil(x))
                # Rekomendasi order = biar stok cukup sampai `hari_target` hari ke depan
                # (target reorder yg sama persis dgn ambang "segera order" di bawah),
                # bukan cuma "berapa yg kurang sekarang" -- jadi begitu di-order, stoknya
                # gak langsung nyentuh ambang urgent lagi besok-besoknya.
                target_stok = avg_dipakai * hari_target
                rekomendasi_order, kemasan = _kemasan(n, bulat(max(0.0, target_stok - stok)))
                item = {
                    "Nama": nama_ol,
                    "Histori (bln)": n_hist,
                    "Stok Olshopin": stok,
                    "Rekomendasi Order": rekomendasi_order,
                    "Kemasan": kemasan,
                    "Harga": harga_jual,
                    "Tren": arah,
                    "Rata² Dipakai (+cadangan)": bulat(avg_dipakai),
                    "Rata² Historis (flat)": bulat(flat),
                    "Proyeksi Habis (hari)": round(hh, 1) if hh is not None else None,
                }
                if hh is not None:
                    baris.append(item)
                    continue
                seri = (seri_6bln.get(n) or seri_6bln.get(S._strip_kg(n)) or (None, []))[1]
                laju = SH.laju_saat_ada_barang(seri)
                idx_akhir = SH.bulan_terakhir_laku(seri)
                if stok <= 0 and laju > 0 and idx_akhir is not None:
                    laju_buffer = (laju * (1 + buffer_pct_kg / 100) if is_kg_item
                                   else SH.laju_aman(laju, hari_target, kekuatan))
                    order_habis, kemasan_habis = _kemasan(n, bulat(laju_buffer * hari_target))
                    b_akhir = bulan_6[idx_akhir] if idx_akhir < len(bulan_6) else ""
                    habis_laku.append({
                        "Nama": nama_ol,
                        "Stok Olshopin": stok,
                        "Terakhir laku": f"{BULAN_SINGKAT[int(b_akhir[5:7])]} {b_akhir[:4]}" if b_akhir else "-",
                        "Laku per hari (saat ada barang)": round(laju, 2),
                        "Rekomendasi Order": order_habis,
                        "Kemasan": kemasan_habis,
                        "Harga": harga_jual,
                        "Omzet hilang per hari": round(laju * (harga_jual or 0)),
                    })
                else:
                    tanpa_histori.append(item)

            bulan_dipakai_teks = [b for b in bulan_ada if b not in bulan_dikecualikan][:n_bulan]
            st.caption(
                f"Data penjualan **{cabang_pilih}** dipakai dari: {', '.join(bulan_dipakai_teks)} "
                f"({len(bulan_dipakai_teks)} bulan"
                + (f", {len(bulan_dikecualikan)} bulan dikecualikan" if bulan_dikecualikan else "")
                + f"). Rata-rata dipakai sudah + cadangan: kg-an {buffer_pct_kg}%, barang satuan "
                f"menurut lajunya (kekuatan {kekuatan:g}). Order dibulatkan ke karton/renceng kalau "
                f"isinya tercatat di tab **Isi Kemasan** ({sum(1 for c, _ in isi_map if c == cabang_pilih)} barang {cabang_pilih})."
            )

            def _fmt_angka(x):
                if x is None or (isinstance(x, float) and pd.isna(x)):
                    return "-"
                return f"{int(x)}" if float(x).is_integer() else f"{x:.2f}"

            kolom_angka = ["Stok Olshopin", "Rekomendasi Order", "Rata² Dipakai (+cadangan)", "Rata² Historis (flat)"]

            # 3 zona warna by seberapa dekat ke hari_target -- proporsional ke
            # hari_target-nya sendiri (bukan angka hari tetap), krn ambangnya
            # bisa diubah user 1-90 hari lewat input di atas.
            def _highlight_urgensi(row):
                hh = row["Proyeksi Habis (hari)"]
                if hh is None or pd.isna(hh):
                    return [""] * len(row)
                if hh <= hari_target * 0.3:
                    return ["background-color: #FFCDD2; color: #B71C1C; font-weight: 700;"] * len(row)
                if hh <= hari_target * 0.7:
                    return ["background-color: #FFE0B2; color: #8B4A00; font-weight: 600;"] * len(row)
                return ["background-color: #FFF9C4; color: #5C4A00;"] * len(row)

            urgent = sorted((b for b in baris if b["Proyeksi Habis (hari)"] <= hari_target),
                             key=lambda b: b["Proyeksi Habis (hari)"])
            st.subheader(f"\U0001F534 Segera order — proyeksi habis ≤ {hari_target} hari ({len(urgent)} produk)")
            if urgent:
                st.caption(
                    "🔴 sangat mendesak · 🟠 mendesak · 🟡 mulai dekat ambang -- "
                    "kolom **Rekomendasi Order** = jumlah yg bikin stok cukup sampai "
                    f"{hari_target} hari ke depan (bukan cuma nutup kekurangan hari ini), "
                    "sudah dibulatkan ke **Kemasan** kalau isi karton/renceng-nya tercatat."
                )
                df_urgent = pd.DataFrame(urgent)
                styled_urgent = (
                    df_urgent.style
                    .apply(_highlight_urgensi, axis=1)
                    .set_properties(subset=["Rekomendasi Order"], **{"font-weight": "800", "font-size": "1.05em"})
                    .format(_fmt_angka, subset=kolom_angka)
                )
                st.dataframe(styled_urgent, use_container_width=True, hide_index=True)
                tipis = [b for b in urgent if b["Histori (bln)"] < 3]
                if tipis:
                    st.caption(
                        f"ℹ️ {len(tipis)} di antaranya histori penjualannya belum 3 bulan "
                        f"({', '.join(b['Nama'] for b in tipis[:5])}"
                        + (f", dan {len(tipis)-5} lagi" if len(tipis) > 5 else "")
                        + "). Untuk produk sebaru itu tren belum bisa dihitung, jadi "
                        "angkanya rata-rata sejak produk mulai dijual -- benar, tapi "
                        "lebih goyah daripada produk yang sudah lama."
                    )
            else:
                st.success("Tidak ada produk yang diproyeksikan habis dalam rentang ini.")

            habis_laku.sort(key=lambda b: -b["Omzet hilang per hari"])
            st.subheader(f"⚪ Stok 0 tapi pernah laku ({len(habis_laku)} produk)")
            if habis_laku:
                hilang = sum(b["Omzet hilang per hari"] for b in habis_laku)
                hilang_rp = f"Rp{hilang:,.0f}".replace(",", ".")
                st.caption(
                    "Stoknya 0 di Olshopin, jadi penjualan bulan-bulan terakhirnya ikut nol dan "
                    "daftar **Segera order** di atas menganggapnya tidak laku. Angka laku per hari "
                    f"diambil dari bulan-bulan saat barangnya masih terjual ({BULAN_LIHAT_HABIS} bulan "
                    f"terakhir); **Rekomendasi Order** = cukup untuk {hari_target} hari + cadangan. "
                    "Cek dulu satu per satu: **habis**, atau memang **sengaja tidak dijual lagi**? "
                    f"Kalau semuanya habis, omzet yang lewat ±{hilang_rp} per hari."
                )
                st.dataframe(
                    pd.DataFrame(habis_laku).style.format(
                        {"Harga": lambda x: f"Rp{x:,.0f}".replace(",", "."),
                         "Omzet hilang per hari": lambda x: f"Rp{x:,.0f}".replace(",", "."),
                         "Laku per hari (saat ada barang)": lambda x: f"{x:.2f}".replace(".", ",")}
                    ).format(_fmt_angka, subset=["Stok Olshopin", "Rekomendasi Order"]),
                    use_container_width=True, hide_index=True,
                )
            else:
                st.caption("Tidak ada produk berstok 0 yang masih laku dalam 6 bulan terakhir.")

            aman = sorted((b for b in baris if b["Proyeksi Habis (hari)"] > hari_target),
                          key=lambda b: b["Proyeksi Habis (hari)"])
            with st.expander(f"🟢 Aman — proyeksi habis > {hari_target} hari ({len(aman)} produk)"):
                if aman:
                    df_aman = pd.DataFrame(aman)
                    styled_aman = (
                        df_aman.style
                        .apply(lambda row: ["background-color: #E8F5E9; color: #1B5E20;"] * len(row), axis=1)
                        .format(_fmt_angka, subset=kolom_angka)
                    )
                    st.dataframe(styled_aman, use_container_width=True, hide_index=True)

            if tanpa_histori:
                with st.expander(
                    f"Belum ada histori penjualan ({len(tanpa_histori)} produk, belum bisa diproyeksikan)"
                ):
                    st.dataframe(
                        pd.DataFrame(tanpa_histori).drop(columns=["Proyeksi Habis (hari)"]),
                        use_container_width=True, hide_index=True,
                    )

st.divider()
st.subheader("⬆️ Upload Data Penjualan")
st.caption(
    "Upload export **TransaksiBarang** dari Kasir Pintar (.xls) — sumber rata-rata "
    "penjualan harian di atas, dan juga di menu **Jadwal Sayur Pagi/Siang**. Tidak "
    "perlu tarik katalog Olshopin dulu. Bisa pilih banyak file sekaligus (mis. semua "
    "file mingguan 6 bulan terakhir). Upload ulang untuk bulan yang sama akan "
    "**menimpa** data bulan itu (aman dipakai untuk koreksi), jadi file dari bulan "
    "yang sama sebaiknya diupload sekaligus dalam satu proses."
)

if not cabang_list:
    st.warning("Data master **Cabang** masih kosong. Isi dulu tab Cabang di Google Sheet.")
else:
    up_cabang = st.selectbox("Cabang untuk file yang diupload", cabang_list, key="upload_cabang")
    ups = st.file_uploader(
        "File .xls Kasir Pintar (sheet TransaksiBarang)", type=["xls"],
        accept_multiple_files=True, key="upload_penjualan_files",
    )

    if ups:
        total_mb = sum(u.size for u in ups) / (1024 * 1024)
        st.caption(f"{len(ups)} file dipilih, total {total_mb:.1f} MB.")
        # Server Railway cuma 512 MB RAM. Batas per-file (20 MB) sudah ada di
        # parse_transaksi's caller sejak fitur Laporan Sortir, tapi upload
        # multi-file baru ini juga perlu batas TOTAL -- Streamlit menampung
        # semua file yang dipilih di memori sekaligus sebelum kita sempat
        # memprosesnya, jadi biarpun diproses satu-satu, "modal awal"-nya
        # tetap sebesar total yang dipilih.
        if total_mb > 60:
            st.error(
                f"Total {total_mb:.0f} MB terlalu besar untuk sekali proses di server ini "
                "(server cuma 512 MB RAM). Upload bertahap, mis. per bulan (~5 file "
                "mingguan) sekali proses."
            )
        elif st.button(f"📥 Proses & simpan {len(ups)} file → {up_cabang}", type="primary"):
            # Agregat per bulan sambil jalan, lalu LEPAS DataFrame tiap file
            # begitu kontribusinya sudah diambil -- supaya yang menumpuk di
            # memori cuma satu file mentah + agregat (kecil), bukan seluruh
            # file yang diupload sekaligus.
            # bulan -> {"tanggal": {date,...}, "Total"/"Pagi"/"Siang": {nama: qty}}
            # Pagi = sblm jam 12 (batch keluar jam 4 pagi), Siang = jam 12+
            # (batch tambahan keluar jam 12) -- dipakai halaman Jadwal Sayur.
            agg = {}
            gagal = []
            catatan = []
            seen_baris = set()  # (Timestamp, Nama, Jumlah, Total) yg sudah kehitung
            total_baris = 0
            with st.spinner(f"Memproses {len(ups)} file…"):
                for u in ups:
                    size_mb = u.size / (1024 * 1024)
                    if size_mb > 20:
                        gagal.append(f"{u.name}: {size_mb:.0f} MB > batas 20 MB, dilewati.")
                        continue
                    try:
                        df = parse_transaksi(u.getvalue())
                    except ValueError as e:
                        gagal.append(f"{u.name}: {e}")
                        continue

                    # Export Kasir Pintar kadang tumpang tindih persis satu sama
                    # lain (sudah kejadian: 2 file identik, & 1 file yg isinya
                    # subset penuh dari file lain) -- buang baris yg PERSIS sama
                    # (Timestamp+Nama+Jumlah+Total) dgn yg sudah kehitung dari
                    # file lain di batch upload yang sama, biar tidak dobel.
                    kunci = list(zip(df["Timestamp"], df["Nama"], df["Jumlah"], df["Total"]))
                    baru_mask = [k not in seen_baris for k in kunci]
                    n_dup = len(df) - sum(baru_mask)
                    if n_dup:
                        catatan.append(f"{u.name}: {n_dup} baris dilewati (duplikat dari file lain di batch ini).")
                    df = df[baru_mask]
                    seen_baris.update(k for k, is_baru in zip(kunci, baru_mask) if is_baru)

                    total_baris += len(df)
                    for bulan, grp in df.groupby(df["Timestamp"].dt.strftime("%Y-%m")):
                        slot = agg.setdefault(bulan, {"tanggal": set(), "Total": {}, "Pagi": {}, "Siang": {}})
                        slot["tanggal"].update(grp["Timestamp"].dt.date)
                        potongan = {
                            "Total": grp,
                            "Pagi": grp[grp["Timestamp"].dt.hour < 12],
                            "Siang": grp[grp["Timestamp"].dt.hour >= 12],
                        }
                        for periode, bagian in potongan.items():
                            for nama, qty in bagian.groupby("Nama")["Jumlah"].sum().items():
                                slot[periode][nama] = slot[periode].get(nama, 0) + qty
                    del df, grp, potongan  # lepas memori file ini sebelum lanjut ke file berikutnya

            for g in gagal:
                st.warning(g)
            for c in catatan:
                st.info(c)

            if agg:
                with st.spinner("Menyimpan ke histori penjualan…"):
                    ringkasan = []
                    for bulan, slot in agg.items():
                        hari = len(slot["tanggal"])
                        for periode in ("Total", "Pagi", "Siang"):
                            SH.replace_month(up_cabang, bulan, slot[periode], hari, periode=periode)
                        ringkasan.append((bulan, hari, len(slot["Total"])))
                st.success(
                    f"✅ Tersimpan {total_baris:,} baris transaksi untuk {up_cabang}:".replace(",", ".")
                )
                for bulan, hari, n_produk in sorted(ringkasan):
                    st.caption(f"- **{bulan}**: {hari} hari tercakup, {n_produk} produk.")
                st.rerun()
