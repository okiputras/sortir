"""
Kembalikan memori bekas pakai ke sistem operasi, paling sering sekali per menit.

Railway menagih RAM per menit. Python membebaskan memori ke allocator glibc,
tapi glibc sering tidak mengembalikannya ke sistem, jadi angka RAM di Railway
tetap tinggi walaupun aplikasinya sudah selesai memakai memori itu. Diukur
Des 2026: aplikasi ini hanya butuh ±240 MB saat tiga pengunjung membuka semua
halaman di Mac, sedangkan Railway (Linux) menunjukkan ±670 MB.

malloc_trim hanya ada di glibc (Linux). Di Mac/Windows fungsi ini tidak
melakukan apa-apa.
"""
import ctypes
import ctypes.util
import sys
import time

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


def lepas_memori() -> None:
    """Dipanggil di awal tiap rerun (app.py). Modul ini tetap di sys.modules
    antar-rerun, jadi _terakhir tidak ikut ter-reset."""
    global _terakhir
    if _trim is None:
        return
    sekarang = time.monotonic()
    if _terakhir is not None and sekarang - _terakhir < _JEDA_DETIK:
        return
    _terakhir = sekarang
    try:
        _trim(0)
    except Exception:
        pass
