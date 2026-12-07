"""
Notifikasi Telegram ke owner. Dipakai Input Sortir: sortir yang sekali simpan
totalnya di atas batas (default Rp50.000) langsung dikirim ke Telegram owner,
lengkap dengan cabang, nama yang mencatat, dan rinciannya.

Butuh dua environment variable (di Railway: Variables):
    TELEGRAM_BOT_TOKEN  token dari @BotFather
    TELEGRAM_CHAT_ID    chat id owner (kirim pesan apa saja ke bot dulu, lalu
                        lihat https://api.telegram.org/bot<TOKEN>/getUpdates)
Opsional: SORTIR_NOTIF_MIN untuk mengganti batas (angka rupiah, mis. 75000).

Kalau token/chat id belum diisi, kirim() diam saja. Pengiriman jalan di thread
terpisah dengan timeout, jadi Telegram yang lambat/mati tidak pernah menahan
atau menggagalkan penyimpanan sortir. Pesan teks biasa (tanpa parse_mode),
supaya nama produk/karyawan tidak perlu di-escape.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request
from datetime import datetime

BATAS_SORTIR_DEFAULT = 50_000
_HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]


def batas_sortir() -> float:
    try:
        return float(os.environ.get("SORTIR_NOTIF_MIN") or BATAS_SORTIR_DEFAULT)
    except ValueError:
        return float(BATAS_SORTIR_DEFAULT)


def aktif() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def _rp(x) -> str:
    return "Rp" + f"{float(x or 0):,.0f}".replace(",", ".")


def _qty(x) -> str:
    q = float(x or 0)
    return f"{q:g}".replace(".", ",")


def pesan_sortir(rows: list, total: float, waktu: datetime, diubah: bool = False,
                 total_hari_ini: float | None = None, maks_baris: int = 15) -> str:
    """Teks notifikasi untuk satu sesi sortir. `rows` = baris yang disimpan
    (Tanggal, Nama Karyawan, Cabang, Produk, Qty, Harga Satuan, Subtotal)."""
    r0 = rows[0]
    tgl = datetime.strptime(str(r0["Tanggal"])[:10], "%Y-%m-%d")
    judul = "Sortir DIUBAH" if diubah else "Sortir baru"
    baris = sorted(rows, key=lambda r: -float(r.get("Subtotal") or 0))
    isi = [
        f"⚠️ {judul} di atas {_rp(batas_sortir())}",
        "",
        f"Cabang: {r0['Cabang']}",
        f"Dicatat oleh: {r0['Nama Karyawan']}",
        f"Tanggal: {_HARI[tgl.weekday()]} {tgl:%d/%m/%Y}, disimpan jam {waktu:%H.%M}",
        f"Total: {_rp(total)} ({len(rows)} item)",
        "",
        "Rincian (terbesar dulu):",
    ]
    for r in baris[:maks_baris]:
        isi.append(f"• {r['Produk']}: {_qty(r['Qty'])} × {_rp(r['Harga Satuan'])} = {_rp(r['Subtotal'])}")
    if len(baris) > maks_baris:
        sisa = sum(float(r.get("Subtotal") or 0) for r in baris[maks_baris:])
        isi.append(f"• … dan {len(baris) - maks_baris} item lain, total {_rp(sisa)}")
    if total_hari_ini is not None:
        isi += ["", f"Total sortir {r0['Cabang']} tanggal ini: {_rp(total_hari_ini)}"]
    return "\n".join(isi)


def _post(token: str, chat_id: str, teks: str) -> None:
    try:
        data = json.dumps({"chat_id": chat_id, "text": teks[:4000]}).encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage", data=data,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:  # jangan pernah menjatuhkan aplikasi
        print(f"[notif_telegram] gagal kirim: {e}", file=sys.stderr)


def kirim(teks: str) -> bool:
    """Kirim di thread terpisah. True kalau dikirim (belum tentu sampai)."""
    token, chat_id = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return False
    threading.Thread(target=_post, args=(token, chat_id, teks), daemon=True).start()
    return True
