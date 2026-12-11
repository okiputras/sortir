"""
Entry point. Navigasi antar halaman ada di sini; isi tiap halaman ada di
folder views/.

Jalankan:
    source venv/bin/activate
    streamlit run app.py
"""

import streamlit as st

import hemat_memori

# Halaman yang dibuka owner di laptop dan berisi tabel 8–10 kolom: lebar.
# Halaman staf tetap centered karena dipakai di HP.
HALAMAN_LEBAR = {"laporan_operasional"}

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
# Layout hanya diatur di sini, sekali per run, sesudah st.navigation supaya
# halamannya sudah diketahui (lihat CLAUDE.md: dua panggilan layout dalam satu
# run membuat halaman berganti-ganti lebar/sempit).
st.set_page_config(page_title="Toko Sayur", page_icon="🥬",
                   layout="wide" if pg.url_path in HALAMAN_LEBAR else "centered")
pg.run()
