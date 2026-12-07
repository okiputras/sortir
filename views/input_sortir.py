"""
Dashboard input Sortir harian untuk karyawan toko.

Jalankan:
    source venv/bin/activate
    streamlit run app.py
"""

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import ingat_pilihan
import notif_telegram
from gsheet_client import (
    append_session,
    delete_session,
    load_all,
    update_session,
)

JAKARTA = ZoneInfo("Asia/Jakarta")

st.title("🥬 Input Sortir Harian")


def empty_line_items() -> pd.DataFrame:
    return pd.DataFrame({"Produk": pd.Series(dtype=str), "Qty": pd.Series(dtype=float)})


def format_rupiah(value) -> str:
    return f"Rp {value:,.0f}".replace(",", ".")


def reset_form() -> None:
    st.session_state.line_items = empty_line_items()
    st.session_state.form_tanggal = datetime.now(JAKARTA).date()
    st.session_state.editing_session_id = None
    st.session_state.form_version += 1


# --- init session state ---
if "form_version" not in st.session_state:
    st.session_state.form_version = 0
if "line_items" not in st.session_state:
    st.session_state.line_items = empty_line_items()
if "form_tanggal" not in st.session_state:
    st.session_state.form_tanggal = datetime.now(JAKARTA).date()
if "editing_session_id" not in st.session_state:
    st.session_state.editing_session_id = None

# --- load semua data sekaligus (paralel, bukan berurutan) ---
try:
    with st.spinner("Memuat data..."):
        data = load_all()
except RuntimeError as e:
    st.error(str(e))
    st.stop()
produk_records = data["produk"]
cabang_records = data["cabang"]
karyawan_records = data["karyawan"]
sortir_records = data["sortir"]

if not produk_records or not cabang_records or not karyawan_records:
    st.warning(
        "Data master (Produk / Cabang / Karyawan) masih ada yang kosong. "
        "Isi dulu langsung di Google Sheet-nya sebelum input sortir."
    )
    st.stop()

# Sheet "Produk" pakai skema katalog toko yang sudah ada:
# nama_barang_edit, harga_jual_edit, harga_beli_edit.
# Harga acuan sortir pakai harga_beli (harga modal -> nilai kerugian sortir).
produk_df = pd.DataFrame(produk_records)
produk_df["nama_barang_edit"] = produk_df["nama_barang_edit"].astype(str).str.strip()
produk_df["harga_beli_edit"] = pd.to_numeric(
    produk_df["harga_beli_edit"], errors="coerce"
).fillna(0)
produk_df = produk_df[produk_df["nama_barang_edit"] != ""]

cabang_list = sorted({r["Nama Cabang"] for r in cabang_records if r.get("Nama Cabang")})
karyawan_list = sorted({r["Nama Karyawan"] for r in karyawan_records if r.get("Nama Karyawan")})
produk_names = sorted(produk_df["nama_barang_edit"].unique().tolist())
produk_lookup = dict(zip(produk_df["nama_barang_edit"], produk_df["harga_beli_edit"]))

# --- form utama: tanggal, cabang, nama ---
# Lewat ingat_pilihan supaya tetap sama setelah pindah halaman lalu kembali.
# Cabang & Nama sengaja tanpa pilihan awal: opsi pertama (PIRANHA, Adi) dulu
# ikut tersimpan kalau tidak diganti.
col1, col2 = st.columns(2)
with col1:
    tanggal = ingat_pilihan.date_input(
        "Tanggal",
        key=f"tanggal_input_{st.session_state.form_version}",
        nilai_awal=st.session_state.form_tanggal,
    )
is_editing = bool(st.session_state.editing_session_id)
with col2:
    cabang = ingat_pilihan.selectbox(
        "Cabang", cabang_list, key="cabang_select", index=None, placeholder="Pilih cabang",
        disabled=is_editing, help="Batal edit dulu untuk ganti cabang." if is_editing else None,
    )

nama = ingat_pilihan.selectbox(
    "Nama Karyawan", karyawan_list, key="nama_select", index=None, placeholder="Pilih nama",
    disabled=is_editing, help="Batal edit dulu untuk ganti nama karyawan." if is_editing else None,
)

st.divider()

# --- history 2 sesi terakhir untuk nama+cabang ini ---
sortir_df = pd.DataFrame(sortir_records) if sortir_records else pd.DataFrame()

if not sortir_df.empty and cabang and nama:
    hist = sortir_df[(sortir_df["Nama Karyawan"] == nama) & (sortir_df["Cabang"] == cabang)]
else:
    hist = pd.DataFrame()

if not hist.empty:
    st.subheader("Riwayat 2 sesi terakhir")
    last_ts = hist.groupby("Session ID")["Timestamp"].max().sort_values(ascending=False)
    recent_session_ids = last_ts.index[:2]

    for sid in recent_session_ids:
        sess_rows = hist[hist["Session ID"] == sid].copy()
        tgl = sess_rows["Tanggal"].iloc[0]
        total = pd.to_numeric(sess_rows["Subtotal"], errors="coerce").fillna(0).sum()

        with st.expander(f"{tgl} — Total {format_rupiah(total)}"):
            st.dataframe(
                sess_rows[["Produk", "Qty", "Harga Satuan", "Subtotal"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "Harga Satuan": st.column_config.NumberColumn(format="%,d"),
                    "Subtotal": st.column_config.NumberColumn(format="%,d"),
                },
            )
            bcol1, bcol2 = st.columns(2)
            if bcol1.button("Edit sesi ini", key=f"edit_{sid}", width="stretch"):
                edit_items = sess_rows[["Produk", "Qty"]].copy()
                edit_items["Qty"] = pd.to_numeric(edit_items["Qty"], errors="coerce")
                st.session_state.line_items = edit_items.reset_index(drop=True)
                st.session_state.form_tanggal = pd.to_datetime(tgl).date()
                st.session_state.editing_session_id = sid
                st.session_state.form_version += 1
                st.rerun()
            if bcol2.button("Hapus sesi ini", key=f"del_{sid}", width="stretch"):
                with st.spinner("Menghapus sesi..."):
                    delete_session(sid)
                st.success("Sesi berhasil dihapus.")
                st.rerun()
elif cabang and nama:
    st.caption("Belum ada riwayat sortir untuk kombinasi nama & cabang ini.")
else:
    st.caption("Pilih cabang & nama untuk melihat riwayat.")

st.divider()

if st.session_state.editing_session_id:
    st.info(f"Mode edit sesi: `{st.session_state.editing_session_id}`")
    if st.button("Batal edit"):
        reset_form()
        st.rerun()

st.subheader("Input Produk Sortiran")
st.caption("Tambah baris pakai ikon + di pojok kanan atas tabel di bawah ini.")

edited = st.data_editor(
    st.session_state.line_items,
    num_rows="dynamic",
    column_config={
        "Produk": st.column_config.SelectboxColumn(
            "Produk", options=produk_names, required=False
        ),
        "Qty": st.column_config.NumberColumn(
            "Qty", min_value=0.0, step=0.01, required=False
        ),
    },
    hide_index=True,
    width="stretch",
    key=f"line_items_editor_{st.session_state.form_version}",
)
# Catatan: sengaja TIDAK menulis balik `edited` ke st.session_state.line_items
# di sini. Variabel session_state itu cuma dipakai sebagai nilai awal saat
# widget baru dibuat (mis. waktu klik "Edit sesi ini" / reset) -- data_editor
# sendiri sudah menyimpan hasil edit terbaru secara internal berdasarkan
# `key`, jadi `edited` (variabel lokal di bawah) yang jadi sumber kebenaran
# untuk sisa kode di run ini.

# --- preview harga & subtotal (harga otomatis dari database produk) ---
preview_rows = []
total = 0
for _, row in edited.iterrows():
    p, q = row.get("Produk"), row.get("Qty")
    if not p or not q:
        continue
    harga = produk_lookup.get(p, 0)
    subtotal = q * harga
    total += subtotal
    preview_rows.append({"Produk": p, "Qty": q, "Harga Satuan": harga, "Subtotal": subtotal})

if preview_rows:
    st.write("Preview:")
    st.dataframe(
        pd.DataFrame(preview_rows),
        hide_index=True,
        width="stretch",
        column_config={
            "Harga Satuan": st.column_config.NumberColumn(format="%,d"),
            "Subtotal": st.column_config.NumberColumn(format="%,d"),
        },
    )
    st.markdown(f"**Total: {format_rupiah(total)}**")
    if cabang and nama:
        st.markdown(f"Disimpan sebagai **{nama} · {cabang}**, tanggal **{tanggal.isoformat()}**")
    else:
        st.warning("Pilih **Cabang** dan **Nama Karyawan** di bagian atas dulu.")

if st.button("Simpan", type="primary", disabled=not (preview_rows and cabang and nama), width="stretch"):
    now = datetime.now(JAKARTA)
    session_id = st.session_state.editing_session_id or str(uuid.uuid4())

    new_rows = [
        {
            "Session ID": session_id,
            "Tanggal": tanggal.isoformat(),
            "Nama Karyawan": nama,
            "Cabang": cabang,
            "Produk": r["Produk"],
            "Qty": r["Qty"],
            "Harga Satuan": r["Harga Satuan"],
            "Subtotal": r["Subtotal"],
            "Timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
        }
        for r in preview_rows
    ]

    with st.spinner("Menyimpan..."):
        if st.session_state.editing_session_id:
            update_session(session_id, new_rows)
        else:
            append_session(new_rows)

    if st.session_state.editing_session_id:
        st.success("Sesi berhasil diupdate.")
    else:
        st.success("Data berhasil disimpan.")

    # Notifikasi Telegram ke owner kalau satu sesi di atas batas (notif_telegram.py).
    # Total sehari dihitung dari data yang dimuat di awal run ini (sebelum simpan),
    # tanpa sesi ini sendiri supaya edit tidak terhitung dua kali.
    if total > notif_telegram.batas_sortir():
        hari_ini = total
        if not sortir_df.empty:
            lain = sortir_df[(sortir_df["Tanggal"].astype(str) == tanggal.isoformat())
                             & (sortir_df["Cabang"] == cabang)
                             & (sortir_df["Session ID"] != session_id)]
            hari_ini += pd.to_numeric(lain["Subtotal"], errors="coerce").fillna(0).sum()
        notif_telegram.kirim(notif_telegram.pesan_sortir(
            new_rows, total, now, diubah=bool(st.session_state.editing_session_id),
            total_hari_ini=hari_ini,
        ))

    reset_form()
    st.rerun()
