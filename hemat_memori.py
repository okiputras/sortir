"""
Kembalikan memori bekas pakai ke sistem operasi, paling sering sekali per menit,
dan restart aplikasi tiap malam jam 21.00 WIB.

Railway menagih RAM per menit. Python membebaskan memori ke allocator glibc,
tapi glibc sering tidak mengembalikannya ke sistem, jadi angka RAM di Railway
tetap tinggi walaupun aplikasinya sudah selesai memakai memori itu. Diukur
Des 2026: aplikasi ini hanya butuh ±240 MB saat tiga pengunjung membuka semua
halaman di Mac, sedangkan Railway (Linux) menunjukkan ±670 MB.

malloc_trim hanya ada di glibc (Linux). Di Mac/Windows fungsi ini tidak
melakukan apa-apa.

Restart malam: malloc_trim menahan lonjakan, tapi RAM tetap naik pelan
±100 MB/hari sampai deploy berikutnya (grafik Railway 7–10 Des 2026: ±490 ->
±786 MB) dan tertahan semalaman saat toko tutup. Owner memilih restart jam
21.00 WIB (2026-12-10). Proses keluar sendiri, lalu Railway menyalakannya lagi
dengan memori kecil -- syaratnya Restart Policy service di Railway = Always.
Karena itu restart hanya aktif kalau env RESTART_MALAM=1.
Kalau jam 21.00 masih ada yang memakai aplikasi (laporan shift siang dikirim
19–21, owner memproses Stok Opname malam hari), restart menunggu sampai 20
menit sepi supaya isian yang belum disimpan tidak hilang. Tidak sepi sampai
jam 03.00 = tidak restart malam itu.
"""
import ctypes
import ctypes.util
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

_JEDA_DETIK = 60
_terakhir = None  # belum pernah; jam monotonic bisa mulai dari 0 saat proses start
_trim = None

if sys.platform.startswith("linux"):
    try:
        _trim = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6").malloc_trim
        _trim.argtypes = [ctypes.c_size_t]
        _trim.restype = ctypes.c_int
    except (OSError, AttributeError):
        _trim = None  # bukan glibc (mis. musl/Alpine)

JAKARTA = ZoneInfo("Asia/Jakarta")
JAM_RESTART = 21           # 21.00 WIB
JENDELA_SAMPAI_JAM = 2     # restart yang tertunda masih boleh sampai 02.59; toko mulai ±04.00
SEPI_DETIK = 20 * 60       # tidak ada rerun dari sesi mana pun selama 20 menit
_CEK_DETIK = 5 * 60
_LOG_DETIK = 30 * 60

_mulai = datetime.now(JAKARTA)   # modul ini diimpor app.py saat halaman pertama dibuka
_dipakai = time.monotonic()      # rerun terakhir dari sesi mana pun
_restart_aktif = os.environ.get("RESTART_MALAM") == "1"


def lepas_memori() -> None:
    """Dipanggil di awal tiap rerun (app.py). Modul ini tetap di sys.modules
    antar-rerun, jadi _terakhir tidak ikut ter-reset."""
    global _terakhir, _dipakai
    sekarang = time.monotonic()
    _dipakai = sekarang
    if _trim is None:
        return
    if _terakhir is not None and sekarang - _terakhir < _JEDA_DETIK:
        return
    _terakhir = sekarang
    try:
        _trim(0)
    except Exception:
        pass


def buang_unggahan(files) -> None:
    """Hapus file unggahan dari RAM server sekarang juga. Tanpa ini Streamlit
    menyimpan file mentah (laporan transaksi ±3 MB per cabang per minggu) di
    memori sampai pengguna menekan × atau menutup tab browser. Dipakai sesudah
    isinya diringkas (tab Laba Mingguan dan Perlu Dibeli); kotak unggahnya
    diberi key baru supaya kosong lagi. Memakai API internal Streamlit (dicek
    di 1.50 dan 1.59.2): kalau berubah di versi baru, diam saja, dan file
    tetap terhapus saat sesi berakhir."""
    try:
        from streamlit.runtime import Runtime
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        sesi = get_script_run_ctx().session_id
        for f in files or []:
            Runtime.instance().uploaded_file_mgr.remove_file(sesi, f.file_id)
    except Exception:
        pass


def perlu_restart(sekarang: datetime, mulai: datetime, sepi_detik: float) -> bool:
    """Restart kalau sudah lewat jam 21.00 (sampai 02.59 dini hari), proses ini
    hidup sejak sebelum jam 21.00 itu (yang baru menyala sesudahnya tidak
    restart lagi), dan aplikasi sudah sepi cukup lama."""
    if sekarang.hour >= JAM_RESTART:
        batas = sekarang
    elif sekarang.hour <= JENDELA_SAMPAI_JAM:
        batas = sekarang - timedelta(days=1)
    else:
        return False
    batas = batas.replace(hour=JAM_RESTART, minute=0, second=0, microsecond=0)
    return mulai < batas and sepi_detik >= SEPI_DETIK


def _rss_mb():
    """RAM proses ini (Linux). None di luar Linux."""
    try:
        with open("/proc/self/status") as f:
            for baris in f:
                if baris.startswith("VmRSS:"):
                    return int(baris.split()[1]) / 1024
    except OSError:
        pass
    return None


def _jaga() -> None:
    """Thread latar: catat RAM ke log Railway tiap 30 menit dan restart malam."""
    terakhir_log = None
    while True:
        time.sleep(_CEK_DETIK)
        sepi = time.monotonic() - _dipakai
        rss = _rss_mb()
        if rss is not None and (terakhir_log is None or time.monotonic() - terakhir_log >= _LOG_DETIK):
            terakhir_log = time.monotonic()
            print(f"[memori] RAM {rss:.0f} MB, terakhir dipakai {sepi / 60:.0f} menit lalu, "
                  f"menyala sejak {_mulai:%d/%m %H:%M}", flush=True)
        if _restart_aktif and perlu_restart(datetime.now(JAKARTA), _mulai, sepi):
            print(f"[memori] restart malam: RAM {rss or 0:.0f} MB, sepi {sepi / 60:.0f} menit", flush=True)
            # bukan 0: kalau Restart Policy masih "On Failure", Railway tetap
            # menyalakannya lagi (dengan "Always" kode keluar tidak berpengaruh)
            os._exit(1)


if sys.platform.startswith("linux") or _restart_aktif:
    threading.Thread(target=_jaga, name="hemat_memori", daemon=True).start()
