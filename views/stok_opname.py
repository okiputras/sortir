"""
Stok Opname -- petugas menghitung stok di jam kerja (toko tetap buka), owner
memproses hasilnya malam hari. Tidak ada lembur: keputusan owner 2026-12-10.

Alur:
1. Owner mengunggah Export Barang Kasir Pintar (bagian Proses malam) dan
   menyimpannya sebagai daftar barang petugas. Kategori di
   stok_opname.KATEGORI_DILEWATI (barang segar, titipan, kemasan toko, dan
   sejak 2026-12-10 juga frozen, kerupuk, aice dll. atas permintaan owner)
   serta barang kiloan tidak ikut (stok_opname.alasan_dilewati). Beras
   kemasan/karung dihitung lagi sejak 2026-12-11; beras kiloan tidak.
   Daftar petugas hanya berisi barang yang dihitung saat disimpan, jadi
   aturan yang melonggar baru berlaku setelah Export Barang disimpan ulang.
2. Hitung barang (petugas, tanpa login): per kategori, gudang lantai 2 dulu,
   lalu langsung rak lantai 1. Tiap Simpan mencatat jamnya. Stok sistem tidak
   ditampilkan (hitung buta).
3. Proses malam (owner): pilih tanggal hitung dari daftar hari yang ada
   hitungannya (stok_opname.tanggal_hitung), lalu unggah Export Barang yang
   diunduh setelah tutup dan laporan transaksi dari tanggal hitung sampai hari
   Export Barang diunduh (petunjuknya tampil di atas kolom unggah). Penjualan sesudah jam hitung dikoreksi, lalu
   dibandingkan dengan stok Kasir Pintar. Yang selisih -> dihitung ulang
   besok (muncul di Hitung barang). Yang tetap selisih -> file .xls untuk
   Database > Stok Opname > Import Excel di Kasir Pintar, diunggah malam itu
   juga lalu Sesuaikan Stok.

Tanggal hitung selalu hari ini, tidak bisa dipilih: jamnya dipakai untuk
mengoreksi penjualan, jadi hitungan harus disimpan saat itu juga. Cabang dan
Nama ikut aturan di CLAUDE.md (ingat_pilihan, mulai kosong). Bagian dipilih
lewat radio, bukan st.tabs: tabel di tab tersembunyi bisa tergambar 52 px.
"""

import os
import uuid
from collections import Counter
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

import ingat_pilihan
import sales_upload
import stok_opname as SO
from gsheet_client import (
    append_stok_opname,
    append_stok_opname_hasil,
    load_all_stok_opname,
    simpan_stok_opname_barang,
)

JAKARTA = ZoneInfo("Asia/Jakarta")
AUTH_USERNAME = os.environ.get("OPS_USERNAME", "oki")
AUTH_PASSWORD = os.environ.get("OPS_PASSWORD", "oki")
# "localized": pemisah ribuan ikut browser (285.000). Format printf "Rp %,d"
# ditandai error oleh Streamlit lokal (1.50); judul kolomnya sudah "Rp".
RUPIAH = st.column_config.NumberColumn(format="localized")
ULANG = "⟳ Hitung ulang"
SEMUA = "Semua kategori"
# Daftar panjang dipecah per halaman: ±800–1.100 kotak isian sekaligus terlalu
# berat di HP. 25 per halaman supaya tombol Simpan dekat dan isian yang belum
# disimpan sedikit kalau HP terkunci atau halaman tertutup.
PER_HALAMAN = 25
IKON_LOKASI = {SO.LOKASI_GUDANG: ":material/inventory_2:", SO.LOKASI_RAK: ":material/shelves:"}
# Tampilan HP (dipakai mayoritas karyawan): tombol Simpan menempel di bawah layar
# selama daftar digulir, dan tombol +/− angka disembunyikan supaya kotaknya lebar.
CSS_HP = """<style>
[data-testid="stForm"] [data-testid="stElementContainer"]:has([data-testid="stFormSubmitButton"]),
[data-testid="stForm"] .element-container:has([data-testid="stFormSubmitButton"]) {
  position: sticky; bottom: 12px; z-index: 10; }
[data-testid="stForm"] [data-testid="stFormSubmitButton"] button {
  min-height: 52px; font-size: 18px; box-shadow: 0 6px 18px rgba(0,0,0,.28); }
[data-testid="stForm"] [data-testid="stNumberInputStepUp"],
[data-testid="stForm"] [data-testid="stNumberInputStepDown"] { display: none; }
/* area sentuh minimal 48 px (Material) / 44 pt (Apple HIG), diukur 2026-12-10 */
[data-testid="stButtonGroup"] button { min-height: 48px; font-size: 16px; }
[data-testid="stSelectbox"] [data-baseweb="select"] > div { min-height: 48px; align-items: center; }
[data-testid="stCheckbox"] label { min-height: 48px; align-items: center; }
[data-testid="stForm"] [data-baseweb="input"] { min-height: 48px; }
[data-testid="stForm"] input { font-size: 18px; }
/* nama barang terbaca jelas di toko; huruf isian >= 16 px supaya iPhone tidak zoom */
[data-testid="stForm"] [data-testid="stWidgetLabel"] p { font-size: 16px; font-weight: 600; }
/* "Press Enter to submit form" (bahasa Inggris) tidak membantu karyawan */
[data-testid="InputInstructions"] { display: none; }
</style>"""
LABEL_LOKASI = {SO.LOKASI_GUDANG: "Lantai 2 · gudang", SO.LOKASI_RAK: "Lantai 1 · rak"}


def rupiah(value) -> str:
    return f"Rp {float(value or 0):,.0f}".replace(",", ".")


HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]


def label_tanggal(d: dict) -> str:
    """'Kam 11/12 · 120 barang · belum diproses' dari SO.tanggal_hitung."""
    t = date.fromisoformat(d["Tanggal"])
    proses = str(d["Diproses"] or "")
    if d["Hitungan baru"]:
        status = "ada hitungan baru sesudah diproses"
    elif proses:
        jam = proses[11:16].replace(":", ".")
        status = f"diproses {jam}" if proses[:10] == d["Tanggal"] else f"diproses {proses[8:10]}/{proses[5:7]} {jam}"
    else:
        status = "belum diproses"
    return f"{HARI[t.weekday()]} {t:%d/%m} · {d['Barang']} barang · {status}"


# Hasil baca file disimpan sebentar saja: owner memproses sekali semalam, dan
# Railway menagih RAM per menit (lihat hemat_memori.py). Laporan 7 hari ±0,6 MB
# tersimpan, ±15 MB sesaat waktu dibaca (diukur 2026-12-10).
@st.cache_data(max_entries=2, ttl=900, show_spinner=False)
def baca_barang(isi: bytes) -> list:
    return SO.baca_export_barang(isi)


@st.cache_data(max_entries=4, ttl=900, show_spinner=False)
def baca_transaksi(isi: bytes) -> list:
    df = sales_upload.parse_transaksi(isi)
    return [
        {"Timestamp": r.Timestamp.to_pydatetime(), "Kode": r.Kode, "Nama": r.Nama, "Jumlah": r.Jumlah}
        for r in df.itertuples()
    ]


st.title("📦 Stok Opname")

if "so_versi" not in st.session_state:
    st.session_state.so_versi = 0
if "ops_authenticated" not in st.session_state:
    st.session_state.ops_authenticated = False
versi = st.session_state.so_versi

try:
    with st.spinner("Memuat data..."):
        data = load_all_stok_opname()
except RuntimeError as e:
    st.error(str(e))
    st.stop()

cabang_list = sorted({r["Nama Cabang"] for r in data["cabang"] if r.get("Nama Cabang")})
karyawan_list = sorted({r["Nama Karyawan"] for r in data["karyawan"] if r.get("Nama Karyawan")})
sekarang = datetime.now(JAKARTA).replace(tzinfo=None)
hari_ini = sekarang.date().isoformat()

bagian = st.radio(
    "Bagian", ["Hitung barang", "Proses malam (owner)"], horizontal=True, key="so_bagian",
    label_visibility="collapsed",
)

# ================================================================ Hitung barang
if bagian == "Hitung barang":
    st.markdown(CSS_HP, unsafe_allow_html=True)
    if st.session_state.get("so_pesan"):
        # toast: terlihat di mana pun posisi layar (sesudah Simpan karyawan ada di bawah daftar)
        st.toast(st.session_state.pop("so_pesan"), icon=":material/check_circle:")
    with st.expander("Cara menghitung", icon=":material/help:"):
        st.markdown(
            "- Hitung di **jam kerja**, toko tetap buka. Tidak perlu mengedit stok di Kasir Pintar.\n"
            "- Per kategori: **gudang lantai 2 dulu, lalu langsung rak lantai 1**. Selama itu jangan "
            "turunkan barang kategori itu dari gudang, supaya tidak terhitung dua kali.\n"
            "- **Gudang:** isi hanya barang yang ada. Dus ditulis **2x24+6** (2 dus isi 24, tambah 6 biji).\n"
            "- **Rak:** isi semua barang. Rak kosong tulis **0**; yang dikosongkan berarti belum dihitung.\n"
            "- **Simpan tiap selesai satu halaman.** Salah hitung? Hitung lagi lalu simpan; angka terakhir "
            "yang dipakai."
        )

    c1, c2 = st.columns(2)
    with c1:
        cabang = ingat_pilihan.selectbox(
            "Cabang", cabang_list, key="so_cabang", index=None, placeholder="Pilih cabang"
        )
    with c2:
        nama = ingat_pilihan.selectbox(
            "Nama", karyawan_list, key="so_nama", index=None, placeholder="Pilih nama"
        )
    # Tanpa cabang & nama hitungan tidak bisa disimpan; jangan tampilkan isian
    # apa pun dulu supaya petugas tidak mulai menghitung lalu tertahan di Simpan.
    kurang = [k for k, v in (("cabang", cabang), ("nama", nama)) if not v]
    if kurang:
        st.warning("⚠️ Pilih **" + "** dan **".join(kurang) + "** dulu sebelum mulai menghitung.")
        st.stop()

    # disaring lagi di sini: daftar yang tersimpan sebelum aturan pengecualian
    # berubah langsung ikut aturan baru tanpa unggah ulang Export Barang
    barang = SO.urut_rak([b for b in data["barang"] if b.get("Cabang") == cabang and not SO.alasan_dilewati(b)])
    if not barang:
        st.warning(
            f"Daftar barang {cabang} belum ada. Owner perlu mengunggah Export Barang di bagian "
            "**Proses malam (owner)**."
        )
        st.stop()

    hari = [e for e in data["entri"] if e.get("Cabang") == cabang and str(e.get("Tanggal")) == hari_ini]
    sudah = {lok: {str(e.get("Kode")) for e in hari if e.get("Lokasi") == lok}
             for lok in (SO.LOKASI_GUDANG, SO.LOKASI_RAK)}
    ulang = SO.perlu_hitung_ulang(data["hasil"], data["entri"], cabang, hari_ini)
    if ulang:
        st.warning(
            f"**{len(ulang)} barang perlu dihitung ulang** hari ini, gudang dan rak. "
            f"Pilih kategori **{ULANG}**."
        )

    # tombol besar berikon: salah lokasi (angka rak tercatat sebagai gudang) adalah salah paling mahal
    lokasi = st.segmented_control(
        "Sedang menghitung di", [SO.LOKASI_GUDANG, SO.LOKASI_RAK], selection_mode="single",
        format_func=lambda l: f"{IKON_LOKASI[l]} {LABEL_LOKASI[l]}", key="so_lokasi", width="stretch",
    )

    per_kat = Counter(b.get("Kategori") or "lainnya" for b in barang)
    rak_per_kat = Counter((b.get("Kategori") or "lainnya") for b in barang if b["Kode"] in sudah[SO.LOKASI_RAK])
    gudang_per_kat = Counter((b.get("Kategori") or "lainnya") for b in barang if b["Kode"] in sudah[SO.LOKASI_GUDANG])

    def label_kategori(k):
        """Kemajuan dihitung dari rak: rak wajib diisi semua (kosong = 0),
        gudang hanya barang yang ada di sana, jadi gudang tidak punya "dari N"."""
        if k == ULANG:
            return f"{ULANG} ({len(ulang)} barang)"
        if k == SEMUA:
            g, r, n = sum(gudang_per_kat.values()), sum(rak_per_kat.values()), len(barang)
        else:
            g, r, n = gudang_per_kat[k], rak_per_kat[k], per_kat[k]
        gudang = f" · gudang {g} barang" if g else ""
        return f"{k}{gudang} · rak {r}/{n}"

    opsi = ([ULANG] if ulang else []) + [SEMUA] + sorted(per_kat)
    c1, c2 = st.columns(2)
    with c1:
        kategori = st.selectbox(
            "Kategori", opsi, index=opsi.index(SEMUA), placeholder="Pilih kategori",
            format_func=label_kategori, key="so_kategori",
        )
    with c2:
        cari = st.text_input("Atau cari nama barang", key="so_cari").strip().lower()

    if cari:
        tampil = [b for b in barang if cari in str(b["Nama"]).lower()]
    elif kategori == ULANG:
        tampil = [b for b in barang if b["Kode"] in ulang]
    elif kategori == SEMUA:
        tampil = list(barang)
    elif kategori:
        tampil = [b for b in barang if (b.get("Kategori") or "lainnya") == kategori]
    else:
        tampil = []

    if not lokasi or not (kategori or cari):
        st.info("Pilih **lokasi** dan **kategori** (atau cari nama barang).")
    elif not tampil:
        st.caption("Tidak ada barang yang cocok.")
    else:
        belum = [b for b in tampil if b["Kode"] not in sudah[lokasi]]
        # pita berwarna beda per lokasi: sekali lihat tahu sedang mengisi yang mana
        if lokasi == SO.LOKASI_GUDANG:
            st.warning("**Mengisi GUDANG · lantai 2.** Isi hanya barang yang ada. Dus: **2x24+6**.",
                       icon=":material/inventory_2:")
            st.caption(f"{len(tampil) - len(belum)} barang di sini sudah diisi di gudang hari ini.")
        else:
            st.info("**Mengisi RAK · lantai 1.** Isi semua barang; rak kosong tulis **0**.", icon=":material/shelves:")
            selesai = len(tampil) - len(belum)
            st.progress(selesai / len(tampil), text=f"{selesai} dari {len(tampil)} barang sudah dihitung di rak")
        sembunyi = st.toggle("Sembunyikan yang sudah dihitung", value=True, key="so_sembunyi")
        if sembunyi:
            tampil = belum
        if len(tampil) > PER_HALAMAN:
            awal = st.selectbox(
                "Halaman", range(0, len(tampil), PER_HALAMAN),
                format_func=lambda a: f"{a + 1}–{min(a + PER_HALAMAN, len(tampil))} dari {len(tampil)} barang",
                key=f"so_hal_{lokasi}_{kategori}_{cari}",
            )
            tampil = tampil[awal:awal + PER_HALAMAN]
        if not tampil:
            st.success("Semua barang di sini sudah dihitung hari ini.")
        else:
            def label(b):
                # di daftar campuran, kategori ikut ditulis supaya nama mirip mudah dibedakan
                return f"{b['Nama']} · {b.get('Kategori') or 'lainnya'}" if kategori == SEMUA or cari else b["Nama"]

            with st.form(f"so_form_{versi}"):
                if lokasi == SO.LOKASI_RAK:
                    # angka biasa: number_input membuka keyboard angka di HP
                    isian = {b["Kode"]: st.number_input(
                        label(b), min_value=0, step=1, value=None, format="%d", placeholder="jumlah",
                        key=f"so_isi_{versi}_{lokasi}_{b['Kode']}",
                    ) for b in tampil}
                else:
                    # gudang butuh x dan + (2x24+6), jadi tetap kotak teks
                    isian = {b["Kode"]: st.text_input(
                        label(b), key=f"so_isi_{versi}_{lokasi}_{b['Kode']}", placeholder="jumlah, mis. 2x24+6",
                    ) for b in tampil}
                kirim = st.form_submit_button(
                    f"Simpan isian {LABEL_LOKASI[lokasi].lower()}", type="primary", width="stretch",
                    icon=":material/save:",
                )
            if kirim:
                baris, salah = [], []
                waktu = datetime.now(JAKARTA).strftime("%Y-%m-%d %H:%M:%S")
                sid = str(uuid.uuid4())
                for b in tampil:
                    nilai = isian[b["Kode"]]
                    try:
                        n = int(nilai) if isinstance(nilai, (int, float)) else SO.angka_hitung(nilai)
                    except ValueError:
                        salah.append(b["Nama"])
                        continue
                    if n is not None:
                        baris.append({
                            "Session ID": sid, "Tanggal": hari_ini, "Cabang": cabang, "Petugas": nama,
                            "Lokasi": lokasi, "Kode": b["Kode"], "Nama": b["Nama"], "Jumlah": n,
                            "Ditulis": str(n if isinstance(nilai, (int, float)) else nilai).strip(), "Timestamp": waktu,
                        })
                if salah:
                    st.error("Jumlah tidak terbaca untuk: " + ", ".join(salah) + ". Tulis angka, atau dus seperti 2x24+6.")
                elif not baris:
                    st.warning("Belum ada jumlah yang diisi.")
                else:
                    with st.spinner("Menyimpan..."):
                        append_stok_opname(baris)
                    st.session_state.so_pesan = (
                        f"{len(baris)} barang ({LABEL_LOKASI[lokasi].lower()}) tersimpan jam "
                        f"{waktu[11:16].replace(':', '.')}, atas nama {nama}."
                    )
                    st.session_state.so_versi += 1
                    st.rerun()

    if hari:
        with st.expander(f"Sudah dihitung hari ini di {cabang} ({len({str(e.get('Kode')) for e in hari})} barang)"):
            akhir = {}
            for e in hari:
                k = (str(e.get("Kode")), e.get("Lokasi"))
                if k not in akhir or str(e.get("Timestamp")) >= str(akhir[k].get("Timestamp")):
                    akhir[k] = e
            st.dataframe(
                pd.DataFrame([{
                    "Barang": e.get("Nama"), "Lokasi": LABEL_LOKASI.get(e.get("Lokasi"), e.get("Lokasi")),
                    "Jumlah": int(SO.angka(e.get("Jumlah"))), "Jam": str(e.get("Timestamp"))[11:16],
                    "Petugas": e.get("Petugas"),
                } for e in sorted(akhir.values(), key=lambda e: str(e.get("Timestamp")), reverse=True)]),
                hide_index=True, width="stretch",
            )
            st.caption("Salah hitung? Hitung lagi lalu simpan; angka terakhir yang dipakai.")

# ======================================================== Proses malam (owner)
else:
    if not st.session_state.ops_authenticated:
        st.info("Bagian ini khusus owner: daftar barang, membandingkan dengan Kasir Pintar, dan file Stok Opname.")
        with st.form("so_login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Login", type="primary"):
                if username == AUTH_USERNAME and password == AUTH_PASSWORD:
                    st.session_state.ops_authenticated = True
                    st.rerun()
                else:
                    st.error("Username atau password salah.")
        st.stop()

    if st.session_state.get("so_p_pesan"):
        st.success(st.session_state.pop("so_p_pesan"))

    c1, c2 = st.columns(2)
    with c1:
        cabang_o = ingat_pilihan.selectbox(
            "Cabang", cabang_list, key="so_p_cabang", index=None, placeholder="Pilih cabang"
        )
    if not cabang_o:
        st.info("Pilih **cabang** dulu.")
        st.stop()
    # Tanggal dipilih dari hari yang memang ada hitungannya, supaya owner tidak
    # perlu mengingat kapan petugas menghitung (bisa beberapa hari berbeda).
    # Key per cabang: pilihan cabang lain belum tentu ada di daftar ini.
    tgl_hitung = {d["Tanggal"]: d for d in SO.tanggal_hitung(data["entri"], data["hasil"], cabang_o)}
    with c2:
        if tgl_hitung:
            tgl = ingat_pilihan.selectbox(
                "Tanggal hitung", list(tgl_hitung), key=f"so_p_tgl_{cabang_o}",
                format_func=lambda t: label_tanggal(tgl_hitung[t]),
            )
        else:
            tgl = hari_ini
            st.caption("Tanggal hitung: belum ada hitungan dua bulan terakhir.")
    tanggal = date.fromisoformat(tgl)
    tertunda = [d for d in tgl_hitung.values()
                if d["Tanggal"] != tgl and d["Barang"] and (not d["Diproses"] or d["Hitungan baru"])]
    if tertunda:
        st.warning(
            "Hitungan yang belum diproses: "
            + ", ".join(f"**{label_tanggal(d).split(' · ')[0]}** ({d['Barang']} barang)" for d in tertunda)
            + ". Pilih tanggalnya di **Tanggal hitung**, proses satu per satu."
        )

    petunjuk = st.container()
    f_barang = st.file_uploader(
        "Export Barang, DATA_BARANG_….xls (Database › Barang atau Jasa › Export/Import Edit Produk › Export Barang)",
        type=["xls"], key="so_up_barang",
    )
    f_trx = st.file_uploader(
        "Laporan transaksi, Laporan_….xls (berisi sheet TransaksiBarang); boleh lebih dari satu file",
        type=["xls"], accept_multiple_files=True, key="so_up_trx",
    )
    # Diisi sesudah uploader dibuat: ujung rentang ikut jam Export Barang yang
    # sudah diunggah. Label uploader sendiri sengaja tetap, supaya file yang
    # sudah dipilih tidak hilang waktu teksnya berubah.
    jam_export = SO.waktu_export(f_barang.name) if f_barang else None
    dari, sampai = SO.rentang_laporan(tanggal, jam_export, sekarang.date())
    rentang = f"{dari:%d/%m}" if dari == sampai else f"{dari:%d/%m} sampai {sampai:%d/%m}"
    petunjuk.info(
        "**Unduh dari Kasir Pintar setelah toko tutup:**\n\n"
        + (f"1. Export Barang: sudah diunggah, diunduh {jam_export:%d/%m %H.%M}.\n"
           if jam_export else "1. **Export Barang** malam ini.\n")
        + f"2. **Laporan transaksi tanggal {rentang}**"
        + (". Penjualan dari hari hitung sampai hari Export Barang diunduh harus ada semua: "
           "satu file berisi rentang itu, atau satu file per hari." if dari != sampai else "."),
        icon=":material/download:",
    )
    for f, diharapkan in [(f_barang, SO.FILE_EXPORT_BARANG)] + [(f, SO.FILE_LAPORAN) for f in f_trx or []]:
        if not f:
            continue
        jenis = SO.jenis_file(f.getvalue())
        if jenis != diharapkan:
            st.error(f"**{f.name}**: " + SO.pesan_salah_file(jenis, diharapkan))
            st.stop()
        asal = SO.cabang_dari_nama_file(f.name)
        if asal and asal != cabang_o:
            st.error(f"**{f.name}** adalah file {asal}, bukan {cabang_o}.")
            st.stop()

    barang_kp = None
    if f_barang:
        try:
            barang_kp = baca_barang(f_barang.getvalue())
        except ValueError as e:
            st.error(str(e))
            st.stop()

    # -------------------------------------------------- 1. daftar barang
    st.subheader("1 · Daftar barang untuk petugas")
    daftar = [b for b in data["barang"] if b.get("Cabang") == cabang_o and not SO.alasan_dilewati(b)]
    if daftar:
        st.caption(f"Sekarang {len(daftar)} barang, diperbarui {max(str(b.get('Diperbarui')) for b in daftar)[:16]}.")
        if not any(str(b.get("Kategori", "")).strip().lower() == "beras" for b in daftar):
            st.info(
                "Beras kemasan sekarang ikut dihitung (sejak 11/12), tapi belum ada di daftar petugas. "
                "Unggah Export Barang lalu simpan ulang daftar di bawah. Beras kiloan tetap tidak dihitung "
                "karena ditimbang."
            )
    else:
        st.caption("Belum ada. Unggah Export Barang lalu simpan, supaya petugas bisa mulai menghitung.")
    if barang_kp:
        dihitung = [b for b in barang_kp if not SO.alasan_dilewati(b)]
        lewat = Counter(SO.alasan_dilewati(b) for b in barang_kp if SO.alasan_dilewati(b))
        st.markdown(
            f"Dari file ini: **{len(dihitung)} barang dihitung**, {sum(lewat.values())} dilewati "
            f"({', '.join(f'{k} {v}' for k, v in lewat.most_common())})."
        )
        if st.button(f"Simpan sebagai daftar barang {cabang_o}", key="so_simpan_daftar"):
            waktu = datetime.now(JAKARTA).strftime("%Y-%m-%d %H:%M:%S")
            with st.spinner("Menyimpan daftar barang..."):
                simpan_stok_opname_barang(cabang_o, [{
                    "Cabang": cabang_o, "Kode": b["Kode"], "Nama": b["Nama"],
                    "Kategori": b["Kategori"] or "lainnya", "Letak Rak": b["Letak Rak"], "Diperbarui": waktu,
                } for b in SO.urut_rak(dihitung)])
            st.session_state.so_p_pesan = f"Daftar barang {cabang_o} tersimpan: {len(dihitung)} barang."
            st.rerun()

    # -------------------------------------------------- 2. hasil hitung
    st.subheader(f"2 · Hasil hitung {tanggal:%d/%m/%Y}")
    hitungan = SO.hitungan_per_produk(data["entri"], cabang_o, tgl)
    sebelumnya = [r for r in data["hasil"] if r.get("Cabang") == cabang_o and str(r.get("Tanggal Hitung")) == tgl]
    if sebelumnya:
        st.caption(f"Hasil tanggal ini terakhir disimpan jam {max(str(r.get('Timestamp')) for r in sebelumnya)[11:16]}.")
    if not hitungan:
        st.info("Belum ada barang yang raknya dihitung di tanggal ini.")
    elif not (barang_kp and f_trx):
        st.info(f"{len(hitungan)} barang sudah dihitung. Unggah Export Barang dan laporan transaksi untuk membandingkan.")
    else:
        trx, kembar = [], set()
        for f in f_trx:
            try:
                for t in baca_transaksi(f.getvalue()):
                    sidik = (t["Timestamp"], str(t["Kode"]), t["Nama"], t["Jumlah"])
                    if len(f_trx) > 1 and sidik in kembar:
                        continue   # file yang tanggalnya beririsan
                    kembar.add(sidik)
                    trx.append(t)
            except ValueError as e:
                st.error(f"{f.name}: {e}")
                st.stop()

        jam_stok = SO.waktu_export(f_barang.name)
        if jam_stok is None:
            jam_stok = datetime.combine(tanggal, time(23, 59, 59))
            st.warning("Jam unduh Export Barang tidak terbaca dari nama filenya; dianggap 23.59 tanggal hitung.")
        elif jam_stok.date() != tanggal:
            st.warning(
                f"Export Barang diunduh {jam_stok:%d/%m/%Y %H:%M}, bukan pada tanggal hitung. "
                "Penjualan di antaranya tetap dikoreksi, asal laporan transaksinya mencakup tanggal itu juga."
            )
        if not any(t["Timestamp"].date() == tanggal for t in trx):
            st.error(f"Laporan transaksi tidak berisi tanggal {tanggal:%d/%m/%Y}.")
            st.stop()
        # Diproses beberapa hari sesudah dihitung: laporan harus mencakup setiap
        # hari dari tanggal hitung sampai hari Export Barang diunduh.
        sampai = max(tanggal, jam_stok.date())
        bolong = SO.tanggal_tanpa_transaksi({t["Timestamp"].date() for t in trx}, tanggal, sampai)
        if bolong:
            st.error(
                "Laporan transaksi tidak berisi tanggal " + ", ".join(f"{d:%d/%m}" for d in bolong)
                + f". Penjualan dari jam hitung sampai Export Barang diunduh ({jam_stok:%d/%m %H:%M}) harus "
                "ada semua; unggah laporan untuk tanggal itu juga (kalau toko tutup di hari itu, abaikan)."
            )
        akhir_hari = [t["Timestamp"] for t in trx if t["Timestamp"].date() == sampai and t["Timestamp"] <= jam_stok]
        if akhir_hari and max(akhir_hari).hour < 19 and jam_stok.hour >= 19:
            st.warning(
                f"Transaksi terakhir di laporan tanggal {sampai:%d/%m} jam {max(akhir_hari):%H:%M}. Kalau toko masih "
                "buka sesudahnya, unduh ulang laporannya setelah tutup."
            )
        if sampai > tanggal:
            st.warning(
                f"Diproses {(sampai - tanggal).days} hari sesudah dihitung. **Barang yang datang** (pembelian) di "
                "antara tanggal hitung dan Export Barang tidak ada di laporan transaksi, jadi tidak ikut dihitung: "
                "barang yang kedatangan stok di hari-hari itu akan tampak kurang. Paling aman diproses malam yang sama."
            )

        ambang = st.number_input(
            "Langsung unggah tanpa hitung ulang kalau nilai selisihnya di bawah (Rp)",
            min_value=0, step=1000, value=0, key="so_ambang",
            help="0 = semua yang selisih dihitung ulang dulu besok. Untuk SO pertama yang selisihnya banyak, "
                 "misalnya 5.000.",
        )
        hasil = SO.bandingkan(
            hitungan, SO.penjualan_per_kode(trx), {b["Kode"]: b for b in barang_kp}, jam_stok, ambang,
            set(SO.menunggu_hitung_ulang(data["hasil"], cabang_o, tgl)),
        )
        n = Counter(h["Status"] for h in hasil)
        unggah = [h for h in hasil if h["Status"] == SO.STATUS_UNGGAH]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Dihitung", len(hasil))
        m2.metric("Cocok", n[SO.STATUS_COCOK])
        m3.metric("Hitung ulang besok", n[SO.STATUS_ULANG])
        m4.metric("Unggah ke Kasir Pintar", len(unggah))
        if unggah:
            st.caption(
                f"Nilai selisih yang diunggah: kurang {rupiah(-sum(h['Selisih Rp'] for h in unggah if h['Selisih Rp'] < 0))}, "
                f"lebih {rupiah(sum(h['Selisih Rp'] for h in unggah if h['Selisih Rp'] > 0))} (× harga beli)."
            )
        for status, pesan in ((SO.STATUS_PERIKSA, "seharusnya minus padahal sudah dihitung ulang (barang datang "
                               "sesudah dihitung?)"), (SO.STATUS_TIDAK_ADA, "kodenya tidak ada di Export Barang")):
            if n[status]:
                st.warning(f"{n[status]} barang **{status.lower()}**: {pesan}. Tidak ikut file.")
        dobel = [h["Nama"] for h in hasil if h.get("Gudang sesudah rak")]
        if dobel:
            st.caption("Gudang dihitung sesudah rak (cek tidak ada yang turun di antaranya): " + ", ".join(dobel))

        semua = st.toggle("Tampilkan yang cocok juga", value=False, key="so_semua")
        tabel = [h for h in hasil if semua or h["Status"] != SO.STATUS_COCOK]
        if tabel:
            st.dataframe(
                # kolom penentu di depan: layout centered memotong yang di kanan
                pd.DataFrame([{
                    "Barang": h["Nama"], "Status": h["Status"], "Selisih": h["Selisih"],
                    "Selisih Rp": h["Selisih Rp"], "Seharusnya": h["Seharusnya"], "Stok KP": h["Stok KP"],
                    "Gudang": h["Gudang"], "Rak": h["Rak"], "Jam": h["Jam"][11:16],
                    "Terjual sesudah": h["Terjual Sesudah"],
                } for h in tabel]),
                hide_index=True, width="stretch", column_config={"Selisih Rp": RUPIAH},
            )
        st.caption(
            "**Seharusnya** = gudang + rak − terjual sesudah jam hitung sampai Export Barang diunduh. "
            "**Selisih** = seharusnya − stok Kasir Pintar (minus = barang kurang)."
        )

        if st.button("Simpan hasil & siapkan file Kasir Pintar", type="primary", width="stretch", key="so_simpan_hasil"):
            sid = str(uuid.uuid4())
            waktu = datetime.now(JAKARTA).strftime("%Y-%m-%d %H:%M:%S")
            with st.spinner("Menyimpan hasil..."):
                append_stok_opname_hasil([{
                    "Session ID": sid, "Tanggal Hitung": tgl, "Cabang": cabang_o, "Kode": h["Kode"],
                    "Nama": h["Nama"], "Gudang": h["Gudang"], "Rak": h["Rak"], "Total": h["Total"],
                    "Jam Hitung": h["Jam"], "Terjual Sesudah": h["Terjual Sesudah"],
                    "Seharusnya": h["Seharusnya"], "Stok KP": "" if h["Stok KP"] is None else h["Stok KP"],
                    "Selisih": "" if h["Selisih"] is None else h["Selisih"], "Harga Beli": h["Harga Beli"],
                    "Selisih Rp": h["Selisih Rp"], "Status": h["Status"], "Timestamp": waktu,
                } for h in hasil])
            kp = {b["Kode"]: b for b in barang_kp}
            st.session_state.so_file = {
                "cabang": cabang_o, "tanggal": tgl, "jam_stok": f"{jam_stok:%d/%m %H:%M}",
                "jumlah": len(unggah),
                "isi": SO.file_kasir_pintar([{
                    "Kode": h["Kode"], "Nama": h["Nama"], "Kategori": kp[h["Kode"]]["Kategori"],
                    "Tersedia Fisik": h["Seharusnya"],
                } for h in unggah]) if unggah else [],
            }
            st.session_state.so_p_pesan = (
                f"Hasil {cabang_o} {tanggal:%d/%m} tersimpan. {n[SO.STATUS_ULANG]} barang muncul di daftar "
                "hitung ulang petugas besok."
            )
            st.rerun()

    berkas = st.session_state.get("so_file")
    if berkas and berkas["cabang"] == cabang_o and berkas["tanggal"] == tgl:
        if not berkas["isi"]:
            st.info("Tidak ada yang perlu diunggah ke Kasir Pintar dari hasil ini.")
        else:
            st.markdown(f"**File Stok Opname Kasir Pintar** · {berkas['jumlah']} barang")
            for i, isi in enumerate(berkas["isi"], start=1):
                st.download_button(
                    f"Unduh file {i}" if len(berkas["isi"]) > 1 else "Unduh file (.xls)", isi,
                    file_name=f"SO_{cabang_o}_{tgl}_{i}.xls", mime="application/vnd.ms-excel",
                    key=f"so_unduh_{i}",
                )
            st.markdown(
                "Di Kasir Pintar (website): **Database › Stok Opname › Tambah Stok Opname › Import Excel**. "
                f"Nama pelaku: nama Anda; Sebagai: Owner; Keterangan: `SO {cabang_o} {tgl}`. Pilih file ini › "
                "Tambah Stok Opname. Lalu buka **Detail › Sesuaikan Stok › YA**."
            )
            st.warning(
                f"Lakukan **malam ini sebelum toko buka**. Angka di file adalah stok saat Export Barang diunduh "
                f"({berkas['jam_stok']}); penjualan sesudahnya membuatnya tidak tepat lagi."
            )

    # -------------------------------------------------- 3. rekap bulan
    bulan = tgl[:7]
    st.subheader(f"3 · Rekap {tanggal:%m/%Y}")
    akhir = {k: r for k, r in SO.hasil_terakhir(data["hasil"], cabang_o).items()
             if str(r.get("Tanggal Hitung", "")).startswith(bulan)}
    if not akhir:
        st.caption("Belum ada hasil yang disimpan bulan ini.")
    else:
        n = Counter(r.get("Status") for r in akhir.values())
        final = [r for r in akhir.values() if r.get("Status") == SO.STATUS_UNGGAH]
        kurang = -sum(SO.angka(r.get("Selisih Rp")) for r in final if SO.angka(r.get("Selisih Rp")) < 0)
        lebih = sum(SO.angka(r.get("Selisih Rp")) for r in final if SO.angka(r.get("Selisih Rp")) > 0)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Sudah dihitung", f"{len(akhir)}/{len(daftar) or '?'}")
        m2.metric("Cocok", n[SO.STATUS_COCOK])
        m3.metric("Menunggu hitung ulang", n[SO.STATUS_ULANG])
        m4.metric("Barang kurang (Rp)", rupiah(kurang))
        st.caption(f"Selisih final {len(final)} barang: kurang {rupiah(kurang)}, lebih {rupiah(lebih)}.")
        if final:
            st.dataframe(
                pd.DataFrame([{
                    "Barang": r.get("Nama"), "Tanggal": str(r.get("Tanggal Hitung")),
                    "Selisih": SO.angka(r.get("Selisih")), "Selisih Rp": SO.angka(r.get("Selisih Rp")),
                } for r in sorted(final, key=lambda r: SO.angka(r.get("Selisih Rp")))[:20]]),
                hide_index=True, width="stretch", column_config={"Selisih Rp": RUPIAH},
            )

    st.divider()
    if st.button("Logout owner", key="so_logout"):
        st.session_state.ops_authenticated = False
        st.rerun()
