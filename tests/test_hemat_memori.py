"""
Uji jadwal restart malam (hemat_memori.perlu_restart). Tanpa Streamlit.

Jalankan:
    python3 tests/test_hemat_memori.py   (tanpa pytest)
    pytest tests/                         (kalau pytest terpasang)
"""

import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import hemat_memori as H  # noqa: E402

WIB = ZoneInfo("Asia/Jakarta")
SEPI = H.SEPI_DETIK
RAMAI = 60


def t(tanggal_jam: str) -> datetime:
    return datetime.strptime(tanggal_jam, "%d/%m %H:%M").replace(year=2026, tzinfo=WIB)


def test_jam_21_sepi_restart():
    assert H.perlu_restart(t("10/12 21:05"), t("10/12 05:00"), SEPI)


def test_sebelum_jam_21_tidak_restart():
    assert not H.perlu_restart(t("10/12 20:59"), t("10/12 05:00"), SEPI)
    assert not H.perlu_restart(t("10/12 14:00"), t("09/12 05:00"), SEPI)


def test_masih_dipakai_ditunda_sampai_sepi():
    # laporan shift siang masih diisi jam 21.00: tunggu
    assert not H.perlu_restart(t("10/12 21:00"), t("10/12 05:00"), RAMAI)
    # sepi 20 menit jam 21.40: restart
    assert H.perlu_restart(t("10/12 21:40"), t("10/12 05:00"), SEPI)


def test_proses_yang_baru_menyala_sesudah_21_tidak_restart_lagi():
    assert not H.perlu_restart(t("10/12 23:00"), t("10/12 21:06"), SEPI)
    assert not H.perlu_restart(t("11/12 01:00"), t("10/12 21:06"), SEPI)
    # besok malamnya restart lagi
    assert H.perlu_restart(t("11/12 21:05"), t("10/12 21:06"), SEPI)


def test_tertunda_masih_boleh_lewat_tengah_malam_sampai_jam_3():
    assert H.perlu_restart(t("11/12 00:30"), t("10/12 05:00"), SEPI)
    assert H.perlu_restart(t("11/12 02:59"), t("10/12 05:00"), SEPI)
    assert not H.perlu_restart(t("11/12 03:00"), t("10/12 05:00"), SEPI)   # toko mau buka


def test_proses_menyala_dini_hari_tidak_restart_di_jendela_yang_sama():
    # menyala 01.00 (deploy tengah malam): batasnya 21.00 kemarin, jadi tidak restart
    assert not H.perlu_restart(t("11/12 02:00"), t("11/12 01:00"), SEPI)


if __name__ == "__main__":
    lulus = 0
    for nama, fn in list(globals().items()):
        if nama.startswith("test_") and callable(fn):
            fn()
            lulus += 1
            print(f"ok  {nama}")
    print(f"\n{lulus} tes lulus")
