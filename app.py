"""
Entry point. Navigasi antar halaman ada di sini; isi tiap halaman ada di
folder views/.

Jalankan:
    source venv/bin/activate
    streamlit run app.py
"""

import streamlit as st

import hemat_memori

# Layout hanya diatur di sini, untuk semua halaman (lihat CLAUDE.md).
st.set_page_config(page_title="Toko Sayur", page_icon="🥬", layout="centered")

# Railway menagih RAM per menit; lihat hemat_memori.py.
hemat_memori.lepas_memori()

pg = st.navigation(
    [
        st.Page(
            "views/laporan_transaksi_harian.py",
            title="Laporan Transaksi Harian",
            icon="🧾",
            default=True,
        ),
        st.Page("views/input_sortir.py", title="Input Sortir", icon="🥬"),
        st.Page("views/kartu_konsinyasi.py", title="Kartu Konsinyasi", icon="🤝"),
        st.Page("views/jadwal_sayur.py", title="Jadwal Sayur Pagi/Siang", icon="⏰"),
        st.Page("views/permintaan_sayur.py", title="Permintaan Sayur Siang", icon="🧺"),
        st.Page("views/stok_opname.py", title="Stok Opname", icon="📦"),
        st.Page(
            "views/pengeluaran_operasional.py",
            title="Pengeluaran Operasional",
            icon="🔒",
        ),
        st.Page("views/laporan_sortir.py", title="Laporan Sortir", icon="📉"),
        st.Page("views/laporan_operasional.py", title="Laporan Operasional", icon="📊"),
        st.Page("views/update_harga.py", title="Update Harga (Olshopin)", icon="💰"),
    ]
)
pg.run()
