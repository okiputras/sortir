"""
Hitungan halaman Permintaan Sayur Siang (views/permintaan_sayur.py). Fungsi
murni, tanpa Streamlit/Sheets, supaya bisa diuji sendiri.

Jam 10 pagi karyawan cabang peminta (biasanya PIRANHA) menghitung sisa bayam,
kangkung, sawi dan selada air di rak. Yang dihitung di sini: berapa ikat yang
masih akan laku dari jam 10 sampai tutup (±20.00), lalu berapa yang perlu
diminta dari cabang lain (SULFAT).

PenjualanBulanan hanya memecah penjualan jadi Pagi (sebelum 12.00) dan Siang
(12.00 ke atas), jadi kebutuhan jam 10–tutup =
    porsi Pagi yang jatuh di jam 10.00–11.59 × rata-rata Pagi per hari
    + rata-rata Siang per hari,
lalu ditambah buffer dan dibulatkan ke atas (sayur ikat tidak bisa pecahan),
sama seperti Jadwal Sayur.
"""

import math

PRODUK = ["bayam", "kangkung", "sawi", "selada air"]
SATUAN = "ikat"

# Porsi penjualan Pagi (sebelum 12.00) yang terjadi jam 10.00–11.59. Dihitung
# dari transaksi Kasir Pintar 1 Sep–23 Nov 2026 (84 hari). Di PIRANHA sebagian
# besar sayur daun laku sebelum jam 10, jadi porsinya kecil. Hitung ulang dari
# data transaksi kalau pola jam belanja berubah.
PORSI_PAGI_SETELAH_JAM_10 = {
    "PIRANHA": {"bayam": 0.13, "kangkung": 0.14, "sawi": 0.16, "selada air": 0.10},
    "SULFAT": {"bayam": 0.18, "kangkung": 0.20, "sawi": 0.25, "selada air": 0.17},
}
PORSI_DEFAULT = 0.15

# Sama dengan buffer barang satuan di Jadwal Sayur (DEFAULT_BUFFER di
# views/jadwal_sayur.py): 20% untuk kedua cabang.
BUFFER_DEFAULT = 20


def porsi_setelah_jam_10(cabang: str, produk: str) -> float:
    return PORSI_PAGI_SETELAH_JAM_10.get(cabang, {}).get(produk, PORSI_DEFAULT)


def kebutuhan_sampai_tutup(pagi_per_hari, siang_per_hari, porsi_pagi_setelah_10, buffer_pct) -> int:
    """Ikat yang diperkirakan laku dari jam 10 sampai tutup, sudah + buffer,
    dibulatkan ke atas. Rata-rata yang kosong (produk belum punya histori di
    periode itu) dianggap 0."""
    dasar = porsi_pagi_setelah_10 * (pagi_per_hari or 0.0) + (siang_per_hari or 0.0)
    return math.ceil(round(dasar * (1 + buffer_pct / 100), 6))


def jumlah_minta(kebutuhan: int, sisa) -> int:
    """Selisih yang diminta ke cabang lain. Sisa yang sudah cukup = 0, bukan minus."""
    return max(0, int(kebutuhan) - int(sisa or 0))


def teks_pesan(cabang: str, minta_ke: str, tanggal, nama: str, baris: list) -> str:
    """Teks siap kirim (WhatsApp) untuk cabang yang dimintai. `baris` = list
    dict berisi Produk dan Minta."""
    isi = [f"- {b['Produk'].capitalize()}: {b['Minta']} {SATUAN}" for b in baris]
    total = sum(int(b["Minta"]) for b in baris)
    kepala = f"Permintaan sayur {cabang} ke {minta_ke}, {tanggal:%d/%m/%Y} (dicatat {nama}):"
    if total == 0:
        return kepala + "\nSisa di rak sudah cukup sampai tutup, tidak perlu kirim."
    return "\n".join([kepala] + isi + [f"Total {total} {SATUAN}."])
