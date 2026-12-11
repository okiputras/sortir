"""
Perlu Dibeli (tab di Laporan Operasional, views/perlu_dibeli_tab.py). Fungsi
murni, tanpa Streamlit/Google Sheets, supaya bisa diuji
(tests/test_perlu_dibeli.py).

Permintaan owner 2026-12-11: belanja secukupnya, sebanyak yang terjual, tapi
lihat stok dulu supaya tidak terjadi stok mati. "Beli sebanyak yang terjual"
saja menjaga stok tetap di jumlah yang sekarang, termasuk yang sudah berlebih.
Rumusnya:

    perlu dibeli = laju jual per hari × hari sampai belanja berikutnya
                   × (1 + cadangan) − stok sekarang        (dibulatkan ke atas)

Laju jual dari laporan transaksi Kasir Pintar yang diunggah: jumlah terjual
dibagi jumlah hari laporannya. Stok dari Export Barang Kasir Pintar.

Barang yang ikut sama dengan Stok Opname (stok_opname.alasan_dilewati). Sayur,
buah, titipan, frozen, barang kiloan, dll. stoknya memang tidak dijaga di
Kasir Pintar, jadi tidak ikut. Barang yang dipesan lewat sales dipisah
(MERK_SALES), supaya terlihat berapa yang perlu dipesan saat salesnya datang.

Stok Kasir Pintar baru bisa dipegang sesudah stok opname, dan hanya kalau
barang masuk dicatat. Export Barang 10 Des 2026: kebanyakan barang wajar
(SULFAT 561 dari 844 barang berstok 1–50), tapi puluhan barang berangka
janggal (≥900: SULFAT 34, PIRANHA 33; ada yang 728.191), sehingga total di
atas kertas jadi miliaran. Barang seperti itu masuk daftar "Cek fisik" dan
tidak dihitung kebutuhannya (stok_tidak_wajar).
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Optional

import stok_opname as SO

# Sama dengan cadangan barang satuan di Jadwal Sayur dan Proyeksi Stok Habis
# (DEFAULT_BUFFER, hasil backtest). Bisa diubah di halaman.
CADANGAN_PERSEN = 20
HARI_BELANJA = 7

# Stoknya cukup lebih dari 8 minggu = berlebih: uang tertahan, jangan dibeli
# dulu. Tidak laku sama sekali baru disebut stok mati kalau laporannya minimal
# 4 minggu; dalam seminggu banyak barang lambat yang memang tidak terjual.
MINGGU_BERLEBIH = 8
HARI_MIN_STOK_MATI = 28

# Angka stok yang tidak mungkin benar: minus, ≥10.000, cukup lebih dari
# setahun (Export Barang 10 Des 2026: terasi 272 biji, laku 0,5 per minggu),
# atau ≥500 padahal cukup lebih dari ½ tahun / tidak laku. Kalau barangnya
# memang ada sebanyak itu, itu stok mati; dua-duanya perlu dilihat di rak.
STOK_TINGGI = 500
STOK_PASTI_SALAH = 10_000
MINGGU_TIDAK_WAJAR = 26
MINGGU_SETAHUN = 52

# Dipesan lewat sales yang datang ke toko. Sama dengan merk yang tidak ikut
# Proyeksi Stok Habis (views/update_harga.py, permintaan owner 1 Des 2026).
MERK_SALES = re.compile(r"\b(bamboe|ajinomoto|sajiku|kobe|sasa|belibis|koepoe)\b", re.I)

BELI = "Beli"
HABIS = "Habis"
CUKUP = "Cukup"
BERLEBIH = "Berlebih"
TIDAK_LAKU = "Tidak laku"
CEK = "Cek fisik"


def penjualan_cabang(rincian: dict, cabang: str) -> tuple:
    """({kode: {Nama, Kategori, Qty}}, jumlah hari, dari, sampai) satu cabang,
    dari hasil laba_mingguan.gabung_file. Jumlah hari = rentang kalender dari
    hari pertama sampai terakhir (toko buka tiap hari)."""
    hari = sorted(d for c, d in rincian["hari"] if c == cabang)
    if not hari:
        return {}, 0, None, None
    jual = {}
    for d in hari:
        for kode, p in rincian["produk"].get((cabang, d), {}).items():
            j = jual.setdefault(kode, {"Nama": p[0], "Kategori": p[1], "Qty": 0.0})
            j["Nama"], j["Kategori"] = p[0], p[1]
            j["Qty"] += p[2]
    dari, sampai = date.fromisoformat(hari[0]), date.fromisoformat(hari[-1])
    return jual, (sampai - dari).days + 1, dari, sampai


def dijual_kiloan(nama: str) -> bool:
    """Barang yang ditimbang: aturan Stok Opname ("kg an", "kiloan", "per kg"),
    ditambah nama yang memakai "kg" tanpa angka di depannya ("salak kg",
    "KENTANG KOTOR KG"). Kemasan seperti "BERAS LAHAP 5KG", "beras lahap 10 kg",
    dan "GULA PASIR 1/2 KG" tetap dihitung per biji. Di Export Barang banyak
    barang kategorinya kosong, jadi buah dan sayur kiloan tidak tersaring
    lewat kategori saja."""
    if SO.ditimbang(nama):
        return True
    return any(not re.search(r"\d", m.group(1)) for m in re.finditer(r"(\S+)\s+kg\b", str(nama).lower()))


def ikut(barang: dict, kategori: str) -> bool:
    return not SO.alasan_dilewati({**barang, "Kategori": kategori}) and not dijual_kiloan(barang["Nama"])


def stok_tidak_wajar(stok: float, per_minggu: float) -> Optional[str]:
    if stok < 0:
        return "stok minus"
    if stok >= STOK_PASTI_SALAH:
        return "angka stok terlalu besar"
    if per_minggu > 0 and stok / per_minggu > MINGGU_SETAHUN:
        return "cukup lebih dari setahun: stok mati, atau angka stok salah"
    if stok >= STOK_TINGGI and (per_minggu <= 0 or stok / per_minggu > MINGGU_TIDAK_WAJAR):
        return f"stok {stok:,.0f}, cukup lebih dari {MINGGU_TIDAK_WAJAR} minggu".replace(",", ".")
    return None


def rencana(barang: list, jual: dict, hari_data: int, hari_belanja: int = HARI_BELANJA,
            cadangan: float = CADANGAN_PERSEN) -> list:
    """Satu baris per barang dari Export Barang yang laku atau stoknya bukan
    0. Barang yang tidak laku dan stoknya 0 dilewati: bukan urusan belanja.
    Stok minus tetap ikut (cek fisik), walaupun tidak laku."""
    hasil = []
    for b in barang:
        j = jual.get(b["Kode"], {})
        # kategori di Export Barang sering kosong; laporan transaksi yang mengisinya
        kategori = b["Kategori"] or ("" if j.get("Kategori") in (None, "(kosong)") else j["Kategori"])
        if not ikut(b, kategori):
            continue
        qty = j.get("Qty", 0.0)
        laju = qty / hari_data if hari_data else 0.0
        stok, hb = b["Stok"], b["Harga Beli"]
        if laju <= 0 and stok == 0:
            continue
        per_minggu = laju * 7
        target = laju * hari_belanja * (1 + cadangan / 100)
        perlu = math.ceil(round(max(0.0, target - max(stok, 0.0)), 6)) if laju > 0 else 0
        catatan = ""
        aneh = stok_tidak_wajar(stok, per_minggu)
        if aneh:
            status, perlu, catatan = CEK, None, aneh
        elif stok <= 0:
            status = HABIS
            catatan = "habis, atau barang masuk belum dicatat di Kasir Pintar"
        elif laju <= 0:
            if hari_data >= HARI_MIN_STOK_MATI:
                status, catatan = TIDAK_LAKU, f"tidak terjual {hari_data} hari"
            else:
                status, catatan = CUKUP, "belum terjual di periode ini"
        elif stok / per_minggu > MINGGU_BERLEBIH:
            status = BERLEBIH
            catatan = f"cukup ±{stok / per_minggu:.0f} minggu"
        else:
            status = BELI if perlu > 0 else CUKUP
        hasil.append({
            "Kode": b["Kode"], "Nama": b["Nama"], "Kategori": kategori or "(kosong)",
            "Terjual": qty, "Per Minggu": per_minggu, "Stok": stok,
            "Cukup Hari": stok / laju if laju > 0 and stok > 0 else (0.0 if laju > 0 else None),
            "Perlu": perlu, "Harga Beli": hb, "Perkiraan Rp": (perlu or 0) * hb,
            "Nilai Stok": max(stok, 0.0) * hb if not aneh else None,
            "Lewat Sales": bool(MERK_SALES.search(b["Nama"])), "Status": status, "Catatan": catatan,
        })
    return hasil


def tidak_ada_di_export(barang: list, jual: dict) -> list:
    """Barang yang terjual tapi kodenya tidak ada di Export Barang (barang
    baru sesudah export diunduh, atau kode berubah). Barang yang memang tidak
    ikut (sayur, aice, kiloan, dll.) tidak disebut."""
    ada = {b["Kode"] for b in barang}
    return sorted((j["Nama"] for k, j in jual.items()
                   if k not in ada and j["Qty"] > 0
                   and ikut({"Nama": j["Nama"], "Kategori": ""}, "" if j["Kategori"] == "(kosong)" else j["Kategori"])),
                  key=str.lower)


def ringkas(baris: list) -> dict:
    beli = [b for b in baris if b["Status"] in (BELI, HABIS)]
    tertahan = [b for b in baris if b["Status"] in (BERLEBIH, TIDAK_LAKU)]
    return {
        "Perlu Dibeli": len(beli), "Perkiraan Rp": sum(b["Perkiraan Rp"] for b in beli),
        "Habis": sum(b["Status"] == HABIS for b in baris),
        "Tertahan": len(tertahan), "Tertahan Rp": sum(b["Nilai Stok"] or 0 for b in tertahan),
        "Cek": sum(b["Status"] == CEK for b in baris),
    }
