# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Streamlit app for Airin Fresh Mart, a 2-branch grocery/vegetable store (**SULFAT** and **PIRANHA** — treat these as independent businesses with separate Olshopin storefronts, separate stock, separate everything unless a feature explicitly says otherwise). Core purpose: track daily "sortir" (spoiled/discarded produce — the store's main waste metric), reconcile cash per shift, track operational expenses, and forecast restock/prep quantities from sales history.

## Commands

- Install deps: `pip install -r requirements.txt`
- Run the app: `streamlit run app.py` (needs Google Sheets credentials — see below)
- One-time new-spreadsheet bootstrap: `python3 setup_gsheet.py` (creates the base tabs; see caveat under Data model)
- Re-sync `PenjualanBulanan` from raw Kasir Pintar exports: `python3 backfill_penjualan.py`. It always rewrites both branches; add `--dry-run` to preview. There is no per-branch option.
- Move new Kasir Pintar exports from `~/Downloads` into `data-sulfat/` / `data-piranha/`: `python3 ambil_unduhan.py --pindah`. It then runs the backfill once. `--tanpa-backfill` skips that step, and `--salin` (copy instead of move) never runs it.
- Deploy target is Railway (see `Procfile`); no separate build step. Railway bills RAM per minute (±$10 per GB per month), so memory is the cost. The `Procfile` sets `MALLOC_ARENA_MAX=2` and turns off Streamlit's file watcher, which production doesn't need. On Linux, `hemat_memori.lepas_memori()` (called at the top of `app.py`) runs glibc `malloc_trim` at most once a minute. In December 2026 the app used ±240 MB locally with three sessions on every page, but Railway showed ±670 MB because glibc kept freed memory.
  - RAM still crept up ±100 MB/day between deploys (Railway, 7–10 Dec 2026: ±490 → ±786 MB) and stayed high overnight. So `hemat_memori` also restarts the app nightly at **21:00 WIB**, the owner's choice.
    - If anyone used the app in the last 20 minutes, the restart waits for 20 quiet minutes, up to 02:59. Shift reports come in 19–21, and the owner processes Stok Opname at night.
    - The restart is the process exiting with code 1 (`os._exit(1)`) for Railway to start it again.
    - It runs only when env `RESTART_MALAM=1` is set. The Railway Restart Policy must be **Always**: the default "On Failure" caps restarts at 10.
    - On Linux, a background thread also logs `[memori] RAM … MB` to the Railway log every 30 minutes.
    - The schedule logic is `perlu_restart`, tested in `tests/test_hemat_memori.py`.
- Tests cover only the consignment math, the month labels of the sales history (plus the Proyeksi Stok Habis cushion and carton rounding), the vegetable-request math, the Telegram sortir message, the stock-opname math, the Laba Mingguan math, the Perlu Dibeli math and the nightly restart schedule. Run `python3 tests/test_konsinyasi.py`, `python3 tests/test_sales_history.py`, `python3 tests/test_permintaan_sayur.py`, `python3 tests/test_notif_telegram.py`, `python3 tests/test_stok_opname.py`, `python3 tests/test_laba_mingguan.py`, `python3 tests/test_perlu_dibeli.py` and `python3 tests/test_hemat_memori.py`, or `pytest tests/` if pytest is installed. None of them needs Google Sheets. No linter or type checker is configured.

## Credentials

`gsheet_client.py` resolves Google Sheets access in this priority order:
1. Streamlit secrets (`.streamlit/secrets.toml`, keys `gcp_service_account` + `spreadsheet_id`) — Streamlit Cloud.
2. Env vars `GCP_SERVICE_ACCOUNT_JSON` (the full service-account JSON as a string) + `SPREADSHEET_ID` — Railway.
3. Local files `service_account.json` + `spreadsheet_id.txt` — local dev.

All three are gitignored. For local dev, drop the two files in the repo root.

Telegram notifications (`notif_telegram.py`) read the env vars `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`, set in Railway Variables. Without them the app sends nothing and works as usual. An Input Sortir session whose total exceeds Rp50.000 (override with `SORTIR_NOTIF_MIN`) is sent to the owner, edits included. Sending runs in a background thread with a timeout, so Telegram can never block or fail a save.

## Architecture

### Entry point & pages

`app.py` registers every page via `st.navigation()` pointing at `views/*.py`. Each view is a self-contained script (Streamlit's multipage model — Streamlit re-executes only the selected page top to bottom on each interaction, there's no shared router/class hierarchy). Read the docstring at the top of a view before changing it; most encode a non-obvious business rule (e.g. the cash-reconciliation formula in `laporan_transaksi_harian.py`, the login gate in `pengeluaran_operasional.py`).

**Page layout is set only in `app.py`, once per run, after `st.navigation()`.**
- Pages listed in `HALAMAN_LEBAR` are wide; every other page is `centered`. Only Laporan Operasional is wide (2026-12-11): the owner opens it on a laptop, and its tables have 8–10 columns. Staff pages stay centered because staff use phones.
- Never call `st.set_page_config(layout=...)` inside a page. With two layout calls in one run, Streamlit's frontend sometimes drops one, and the page flips between wide and centered on clicks (Kartu Konsinyasi, 2026-11-13).
- After the change, a Playwright check at 1440 px showed widths stayed fixed (Laporan Operasional 1184 px, others 736 px) across sidebar switches and clicks.

**Tables inside `st.tabs` can render as a 52 px sliver** on Streamlit 1.59.2, in either layout. This happens when a table is first created while its tab is hidden, as seen on the Kartu and Rekap tabs of Kartu Konsinyasi on 2026-11-13. A table first created while visible stays fine, even after its tab is hidden and shown again. The likely fix, not applied yet: `st.tabs(..., key=..., on_change="rerun")`, and render tables only `if tab.open`.

**Widget state does not survive a page switch.**
- Streamlit drops the state of every widget that isn't rendered in a run. So when someone leaves a page and comes back, its selectboxes fall back to the first option: alphabetically, that is cabang `PIRANHA` and nama `Adi`.
- Values kept in plain `session_state` keys survive, such as the amounts in Laporan Transaksi Harian.
- Together, this saved two SULFAT reports as "Adi · PIRANHA" on 2026-11-09 without anyone noticing.

Every page that writes a Cabang, Nama or Tanggal therefore follows two rules:
- It uses `ingat_pilihan.selectbox` and `ingat_pilihan.date_input`, which put the last value back.
- Cabang and Nama start with no selection (`index=None`), and Simpan stays disabled until both are chosen. Nothing gets saved under a default the user never picked.

### Data layer: one Google Sheet, several access patterns

`gsheet_client.py` owns the spreadsheet connection (`get_spreadsheet()`, cached via `st.cache_resource`) and generic CRUD for the four high-volume "transactional" tabs: `Sortir`, `Laporan Harian`, `Pengeluaran Operasional`, `Konsinyasi`.

- Each of those four **auto-splits by month**: writes always target `<Base>_MM_YYYY` (created on first write of a new month), while reads merge the legacy un-suffixed sheet (if one still exists from before this split existed) with every monthly sheet, chronologically (`_data_sheets`). This keeps any single sheet from growing unbounded.
- Deletes are physical (`deleteDimension`), not soft — protected by a single-cell lock in the `_Lock` tab (`_acquire_lock`/`_release_lock`) because deleting shifts row indices, and two concurrent deletes racing would otherwise corrupt each other. Rows are matched and removed by `Session ID`.
- Bulk reads batch across every monthly sheet in one `values.batchGet` call (`_batch_get_records`) rather than one request per sheet, so the request count stays flat as monthly sheets accumulate.
- `Produk`, `Cabang`, `Karyawan`, `ProdukMapping`, `PenjualanBulanan`, `Konsinyasi Supplier`, `Konsinyasi Produk`, `Permintaan Sayur`, `KP Harian`, `Saldo Uang`, `Riwayat Harga`, `Isi Kemasan`, `_Lock` are **not** month-split and are read/written directly by whichever module owns them.
- **Read quota.** Every app session *and* every local script share one service account, and Google caps it at ~60 read requests per minute. Going over that crashed pages with a 429 in production on 2026-11-08.
  - `_RetryHTTPClient` waits and retries 429s (and 5xx on GETs) for about a minute instead of crashing. `LOCK_TIMEOUT_SECONDS` must stay above that retry budget.
  - The worksheet list is cached (`_worksheets`, cleared when the app creates a tab).
  - Produk/Cabang/Karyawan come from one batched read (`_load_master`, 60 s TTL; call `clear_master_cache()` after writing to them).
  - `sales_history.load_all` is cached for 10 minutes as one shared `st.cache_resource` object, so never mutate its rows. As `st.cache_data` it handed every caller a fresh ±40 MB copy, six per Jadwal Sayur click. That kept Railway RAM near 1 GB, ±$7 a month in November 2026.
  - Keep new read paths batched and cached: an uncached read in a page body runs on every click.

### Master data tabs

- **Produk** — a *curated* subset of products the store actively manages for sortir/pricing, **not** the full Olshopin catalog (see `olshopin_sync.py`). Live columns: `nama_barang_edit`, `harga_jual_edit`, `harga_beli_edit`, `tipe` (`kg`/`satuan`, blank = auto-detect from name), `nama_olshopin` (manual override for catalog matching). `setup_gsheet.py`'s `HEADERS["Produk"]` reflects an older 3-column schema and is stale — don't use it as a reference for the current shape.
- **Cabang** — the branch list (`SULFAT`, `PIRANHA`); every branch selector in the app reads from here.
- **ProdukMapping** — manual `nama_barang_edit` → `nama_olshopin` overrides for products whose names don't fuzzy-match the live catalog automatically.
- **PenjualanBulanan** — aggregated monthly sales history; owned entirely by `sales_history.py` (below).
- **Konsinyasi Supplier** / **Konsinyasi Produk** — consignment suppliers and their products, per branch, with `Harga Titip`. These are created by the app on first save and maintained from the Kartu Konsinyasi page (below), not by hand.

### Olshopin integration (`olshopin_sync.py`)

Each branch has its own independent Olshopin storefront (`CABANG_TID`) — never merge their catalogs or assume a product/price is shared. `fetch_catalog(tid)` scrapes the `window.__SHOP_HOME__` JSON embedded in the storefront's HTML (there is no official API). **`harga_beli` is never read from anywhere** — it is always derived as `harga_jual` minus a fixed markdown (`POTONG_KG` = 4000, `POTONG_SATUAN` = 500), floored at 0. This is an *estimate*, not a real cost; see the note on `sales_upload.py` below for where the real cost actually lives. Name matching to the live catalog falls back in this order: manual `ProdukMapping` entry → normalized exact match → normalized match with the `kg` suffix stripped (`_strip_kg`).

### kg vs. satuan detection

A product counts as "kg" if the `tipe` column says so explicitly, otherwise if its name matches `\bkg\b` (`olshopin_sync.is_kg` / `resolve_kg`). This one rule is reused for price-sync, sortir classification, and both forecasting features below — if a new feature needs the same distinction, reuse it rather than reimplementing name-sniffing.

The one deliberate exception is Stok Opname (`stok_opname.ditimbang`). `is_kg` treats "BERAS LAHAP 5KG" and "TEPUNG PAYUNG 1KG" as kg, but stock opname must count those packs one by one. There, only names with "kg an", "kiloan" or "per kg" count as weighed.

### Sales history & forecasting (`sales_history.py`)

`PenjualanBulanan` stores one row per `(Cabang, Bulan, Produk, Periode)` with total `Qty` and the day-count that month's source data covers. `Periode` is `Total` / `Pagi` (before noon) / `Siang` (noon+); it was added after the original schema and is deliberately the **last** column so pre-existing rows (which predate it) still parse correctly as `Total` (see the comment above `HEADER`). Uploading a `(cabang, bulan, periode)` combination again **replaces** it (`replace_month`), it never appends — re-uploading a corrected export is always safe.

The sheet is auto-seeded from `sales_history_seed.json` (pre-aggregated from `data-sulfat/`/`data-piranha/`) the *first time it's ever created* — this seeding does not re-run once the sheet exists, so an updated seed file never propagates to an already-existing sheet automatically. This has caused real drift in production (a branch silently missing months of history) — `backfill_penjualan.py` exists specifically to force a re-sync from the raw exports when that happens; reach for it (or extend it) rather than re-seeding by hand.

A product out of stock sells nothing, so its trend drops to 0 and Proyeksi Stok Habis used to drop it from the order list for good. Example: MIE INDOMIE RENDANG at SULFAT ran out on 11 Sep 2026. Products with Olshopin stock ≤ 0 and no trend now go to a separate "Stok 0 tapi pernah laku" table. Their rate is `laju_saat_ada_barang`: the median qty/day over the last 6 months that had sales.

`trend_avg_qty()` is the forecasting primitive both Jadwal Sayur and Proyeksi Stok Habis build on: it returns a flat average (qty/day) alongside a trend-adjusted value (simple linear regression over monthly qty/day, evaluated at the *last observed* month — not extrapolated forward, deliberately conservative) so a branch with real momentum isn't dragged toward a stale flat average. Falls back to the flat average below `min_bulan_tren` (default 3) months of history for a product.

**Month labels go through `_bulan_rapi`.**
- `Bulan` is written USER_ENTERED, so Sheets stores it as a date, and the text read back follows the cell's number format. `clear()` keeps formats.
- On 2026-11-01 a leftover `yyyy-m` format made part of PIRANHA's September read as `2026-9`. Months sort as text, so `2026-9` counted as the newest month, and most products had 0 in it. PIRANHA's noon numbers in Jadwal Sayur stayed about a third too low until 2026-11-20.
- `load_all` and `replace_month` now normalize every `Bulan` to `YYYY-MM`. Any new reader of this sheet must go through `load_all` or `_rapikan`.

**One item = one Kasir Pintar code (since 2027-01-01).**
- In December 2026 SULFAT renamed 429 items in Kasir Pintar (e.g. "lombok rawit kg an" → "CABAI RAWIT KG AN"). The Olshopin catalog follows the new names. The Produk tab (Jadwal Sayur) and PIRANHA still use the old ones.
- Grouped per name, an item's history split in two. SULFAT's morning rawit forecast read 1,67 kg/day instead of ±3,6.
- `backfill_penjualan.py` and the upload in `views/update_harga.py` now sum per code (`SH.tambah_transaksi`). `Produk` is the item's latest name, and its older names go in the last column, `Nama Lain`, separated by `" | "` (`SH.per_nama`).
- `avg_daily_qty`, `monthly_series`, `trend_avg_qty` and `bulan_histori` merge Produk and Nama Lain into one item (`_kelompok_nama`). They return a `_PetaNama`: `.get` / `[]` / `in` by an old name give the same value, while iteration yields one key per item. Look items up with `.get`; never rebuild these maps into a plain dict keyed by name.

### Buffer & rounding conventions (shared by Jadwal Sayur and Proyeksi Stok Habis)

Both features take `trend_avg_qty`'s trend value, add a safety buffer %, then round: kg-based quantities stay decimal (a fractional kg is real), satuan quantities round **up** (`math.ceil`) since "3.6 pcs" isn't actionable and over-preparing beats running out. Buffer % is hardcoded per `(cabang, tipe)` in each view's `DEFAULT_BUFFER` dict (`views/jadwal_sayur.py`, `views/update_harga.py`) — currently SULFAT 40%/20% and PIRANHA 55%/20% (kg/satuan). These came from a walk-forward backtest against real transaction data (hold out recent months, compare predicted vs. actual, find the buffer where accuracy stops improving cheaply), not from guessing — re-derive them the same way if they ever need revisiting rather than eyeballing new values.

**Proyeksi Stok Habis, satuan goods (since 2026-12-22):** the flat satuan % is gone there. Stock target = `laju × hari + z × √(laju × hari)` (`SH.laju_aman`, default z = `KEKUATAN_CADANGAN` 1.28, adjustable on the page). Slow sellers get a relatively bigger cushion, fast sellers a smaller one.
- Backtest (forecast 1–20 Dec 2026 from data to 30 Nov, 10-day stock, same total stock as the flat 20%): products running out fell SULFAT 27.8% → 19.6%, PIRANHA 37.3% → 28.6%. A cushion from each product's daily variability did worse (21.4% / 31.7%) and needs per-product daily data the app doesn't store.
- The forecast rate itself was not changed: the 3-month trend beat a 4-week average and a 4-week average without empty-shelf days (error 32.1% vs 32.7% / 33.9% SULFAT, 24.8% vs 25.2% / 26.5% PIRANHA).
- Kg-an goods keep the % buffer, because √ of a rate depends on the unit (kg vs gram). Jadwal Sayur keeps its % buffers.
- Orders round **up** to whole cartons/renceng (`SH.order_kemasan`) when the tab `Isi Kemasan` (Cabang, Barang, Isi, Satuan Beli, Sumber, Dicatat) has the product. It was seeded 2026-12-22 with 247 products from Indogrosir orders already matched to Kasir Pintar names (skipping uncertain pairs, gula, Payung, SHAMPO 500). Rows are appended; the latest `Dicatat` per (Cabang, Barang) wins (`SH.isi_kemasan_terbaru`), so a correction is a new row. Isi 1 = bought per piece, no rounding.

### Kasir Pintar transaction data (`sales_upload.py`)

`parse_transaksi()` reads the `TransaksiBarang` sheet from a Kasir Pintar `.xls` export — an old BIFF/OLE2 format that must be opened with `xlrd(ignore_workbook_corruption=True)`; `pandas.read_excel` fails on these files. The returned `HargaBeli`/`HargaJual` are the **real** prices recorded at sale time — this is the only source of true cost/margin in the whole app (as opposed to `olshopin_sync`'s fixed-markdown estimate above). `views/laporan_sortir.py` compares this against sortir records for real waste-vs-margin analysis; `views/update_harga.py`'s upload flow aggregates it into `PenjualanBulanan`.

### Kartu Konsinyasi (`views/kartu_konsinyasi.py`, `konsinyasi.py`)

The page replaces the paper consignment cards for goods suppliers leave on consignment (titipan). The math lives in `konsinyasi.py` (pure functions, no Streamlit/Sheets). The page file is deliberately *not* named `konsinyasi.py`, so that `import konsinyasi` can never resolve to the page.

**How a visit is recorded.** Staff count what is left on the shelf **before** the new goods go up (`Sisa`), then record the new goods (`Masuk`). The page computes:
- `Terjual = Stok lama − Sisa`
- `Bayar = Terjual × Harga titip`
- `Stok akhir = Sisa + Masuk`

`Stok lama` is the previous visit's `Stok akhir` (`stok_terakhir`). This matches the paper formula `Terjual = (Stok lama + Masuk) − Sisa` when the paper's `Sisa` was counted *after* restocking, i.e. it equals `Stok akhir` here. A product's first visit has no `Stok lama`: it sells 0 and its count becomes the opening stock.

**Unpaid bills pile up.** Some suppliers prefer to collect only after several visits. "Sisa Tagihan" is the running total owed to a supplier: it is a payable for Airin (a receivable, *piutang*, for the supplier). It is always computed from the visit rows, never stored. The functions are `sisa_tagihan_berjalan`, `belum_dibayar` and `tagihan_per_supplier`. Zero-amount visits, such as a product's first visit, never count as a bill.

**Rules that are easy to break:**
- **Delete only the latest visit.** Each row stores its own `Stok Lama` snapshot, so deleting a middle visit breaks every later one. Staff can delete only today's visit; older ones need owner login.
- **Paying edits cells in place.** `bayar_konsinyasi` sets `Status Bayar`, `Tanggal Bayar` and `Dibayar Oleh` on the rows of the chosen visits; it does not delete and re-append them. Several accumulated visits can therefore be settled at once, with row order and `Timestamp` unchanged. It still holds the `_Lock`, because a concurrent delete shifts row numbers.
- **New log columns go at the end only.** Columns added after launch sit at the end: `Tanggal Bayar` and `Dibayar Oleh` in Konsinyasi, and `Ref Konsinyasi` in Laporan Harian. `_pastikan_header` extends an older monthly tab's header in place the first time the app saves or pays into it. Add any future column the same way: at the end, never in the middle.

**Cash payments flow into Laporan Harian.** A visit paid "Dibayar tunai" is money out of the cash drawer. That covers a visit paid on the spot (`Dibayar Oleh` = the petugas) and one settled later via Bayar tagihan, where "Dibayar oleh" must be picked.
- Laporan Transaksi Harian adds each such payment as a read-only pengeluaran line, "Konsinyasi <supplier> (dibayar <name>)". The line's `Ref Konsinyasi` holds the visit's Session ID.
- `konsinyasi.untuk_laporan` picks the report: same branch, `Tanggal Bayar` not after the report's date, and not referenced by another report. So each payment lands in exactly one report, the first one saved for that branch after the payment. Editing that report keeps the line.
- Transfers never go in. Payments without `Dibayar Oleh` (recorded before 2026-11-17) are skipped, because cashiers typed those by hand.
- Cashiers should no longer type these payments themselves. The page warns when a manual line looks like one (`diketik_ulang`).
- A saved report never changes by itself. Until the next save, pending payments show as a notice at the top of Laporan Harian, and the Kartu Konsinyasi captions say so. On 2026-11-17 the owner expected an already-saved report to update.
- Deleting a report frees its payments for the next report. Deleting a visit that is already in a report leaves a stale line until that report is edited and saved; both pages warn about it.
- **Master edits overwrite from A1** (`simpan_konsinyasi_master`), with no `clear()`. Master rows are never deleted; switch `Aktif` to `Tidak` instead. The page writes back *every* row in its original order, including rows without an ID, because skipping a row would shift the rest and leave duplicates.
- **IDs carry a letter prefix.** Supplier IDs start with `S`, product IDs with `P`, because `numericise_all` turns IDs like `1e5…` into floats.
- **Supplier rows stay text.** They are written with `RAW` and read back without numericise, so a phone number like `0812…` keeps its leading zero.

### Permintaan Sayur Siang (`views/permintaan_sayur.py`, `permintaan_sayur.py`)

At 10:00 the requesting branch (usually PIRANHA) counts what is left of bayam, kangkung, sawi and selada air. The page shows how much will still sell until closing, and how much to ask the other branch for. The math lives in `permintaan_sayur.py` (pure functions, tested).
- **Formula:** `ceil((share of Pagi sold 10:00–11:59 × Pagi trend + Siang trend) × (1 + buffer))`, then `request = max(0, need − left on shelf)`.
  - The averages come from `trend_avg_qty`, the same as Jadwal Sayur, but over the last 2 months by default (owner's request). With fewer than 3 months it returns the plain average, not the trend line.
  - The buffer default is 20%, the satuan buffer of both branches.
- **Why a share constant:** `PenjualanBulanan` only splits sales into Pagi and Siang. The 10:00–11:59 share of Pagi is therefore a constant per branch and product (`PORSI_PAGI_SETELAH_JAM_10`), measured from Kasir Pintar exports of 1 Sep–23 Nov 2026. Recompute it from the exports if shopping hours shift.
- **Storage:** each save appends one row per product to the `Permintaan Sayur` tab.
  - The tab is created on first save and written RAW, so `Tanggal` stays `YYYY-MM-DD`.
  - There is no delete. Saving again on the same date is a correction: the latest request per branch is what the "Permintaan hari ini" section shows to the supplying branch.
- **Form rules:** the page writes Cabang, Nama and Tanggal, so it follows the `ingat_pilihan` / `index=None` rules above.

### Stok Opname (`views/stok_opname.py`, `stok_opname.py`)

Monthly stock count of packaged goods, done **during working hours with the store open**. The owner ruled out overtime and counting after closing (2026-12-10), because staff start again at 05:00. Lantai 2 is the carton store (gudang) and lantai 1 the shelves (rak). The old method counted gudang, edited each product's stock, then counted rak and edited again, one by one, so sales could not move the number in between. This page replaces that. The math lives in `stok_opname.py` (pure functions, tested).
- **Hitung barang** (staff, no login):
  - Per category, staff count gudang first, then the rak right away. Each Simpan stores the count with its time.
  - The screen never shows system stock (blind count). A gudang field left empty counts as 0; a rak field left empty means not counted yet.
  - `2x24+6` means 2 cartons of 24 plus 6 (`angka_hitung`). Counting again replaces the earlier number, because the latest entry per product and location wins.
  - The date is always today, not a picker: the time of the count drives the sales correction.
  - The category picker defaults to "Semua kategori" (all products, owner's request 2026-12-10). Progress (`rak n/N`) counts rak entries only; gudang has no target.
  - Most staff count on a phone (2026-12-10). So:
    - Lists are paged 25 at a time (`PER_HALAMAN`).
    - Rak fields are `st.number_input`, which opens the number keyboard. Gudang stays `st.text_input`, because `2x24+6` needs `x` and `+`.
    - Lokasi is a segmented control with icons. A colored banner shows the current location (gudang yellow, rak blue), because counting into the wrong location is the costliest mistake.
    - Touch targets are at least 48 px (Material) / 44 pt (Apple HIG), measured at 390 px. Field text is 18 px and labels are 16 px bold, because iPhone zooms on inputs under 16 px. The English "Press Enter to submit form" hint is hidden.
    - A save shows a toast.
    - Long rules sit in a "Cara menghitung" expander.
    - `CSS_HP` (st.markdown style) keeps Simpan sticky at the bottom of the screen and hides the number +/− steppers. It relies on `:has()` and Streamlit's `stElementContainer`/`stFormSubmitButton` test ids, so re-check it after a Streamlit upgrade.
- **Proses malam** (owner login): the owner uploads two files downloaded after closing, the KP Export Barang and that day's Laporan (TransaksiBarang).
  - The owner picks Tanggal hitung from the dates that have counts (`tanggal_hitung`), each labeled with its product count and whether it was processed. Other unprocessed dates get a warning. A box above the uploaders names the Laporan dates to download (`rentang_laporan`): from the count date to the day of the Export Barang, which counts as today until one is uploaded. The uploader labels stay fixed, because a changed label could drop a file already chosen.
  - The formula: `seharusnya = gudang + rak − sold between the rak count time and the Export Barang time`. The export time is read from its filename. Selisih = seharusnya − KP stock.
  - Status rules:
    - On a first count, any selisih becomes **Hitung ulang**. Those products show up in staff's list the next day.
    - A selisih on a recount becomes **Unggah ke Kasir Pintar**, and so does a selisih worth less than the owner's Rp threshold.
    - A recount whose seharusnya is negative becomes **Periksa manual** and stays out of the file.
  - Only Unggah rows go into the `.xls` for KP's Database › Stok Opname › Import Excel (`file_kasir_pintar`).
    - The required columns are `kode_barang` and `tersedia_fisik`.
    - KP accepts at most 1000 rows per file.
    - The characters `, : ; '` are not allowed.
    - The file copies KP's own "Unduh format" template, checked against both branches' templates on 2026-12-10: sheet `stok_opname`, `tipe_barang` = `default`.
    - Kode cell types match too: codes of only digits with no leading 0 are written as numbers, everything else as text, so `0000000000012` keeps its zeros.
    - KP's own template contains names with `,` and `'`; the file strips those characters from `nama_barang` anyway, as KP's instructions ask.
  - The owner must import that file and press Sesuaikan Stok the same night. Its numbers are the stock at export time.
  - Processing days later works: sales from the count time to the Export Barang time are subtracted from all uploaded reports.
    - The page flags any day in that span without transactions (`tanggal_tanpa_transaksi`).
    - The page also warns that goods received in between are not read: purchases are not in TransaksiBarang. Those goods show up as a false shortage, so same-night processing stays the advice.
- **Storage:**
  - `Stok Opname_MM_YYYY` holds the counts and `Stok Opname Hasil_MM_YYYY` holds the night results. Both are month-split, but only the last two months are read.
  - `Stok Opname Barang` holds the staff product list per branch. It is rewritten from A1 without `clear()` when the owner saves an Export Barang.
  - All three are written RAW and read without numericise, so kode `0000000000012` stays text.
  - Processing the same date again supersedes the earlier run: the latest Timestamp per (cabang, tanggal) wins.
- **Out of scope** (`KATEGORI_DILEWATI` / `alasan_dilewati`): sayuran, buah, titipan, pembungkus, lauk, roti, ikan laut, weighed goods, and KP types other than Default.
  - Since 2026-12-10, at the owner's request, also aice, biji bijian, bumbu pecel, frozen, ikan asin, kerupuk and media tanam. Any stock control for them happens outside this page.
  - **Beras is counted again since 2026-12-11** (owner's request). In Sep–Nov 2026 Kasir Pintar sales, beras was 16% (SULFAT) and 21% (PIRANHA) of cost of goods sold. Packs and sacks (11% and 17%) are counted one by one. Beras kiloan (3–4%) stays out, as a weighed good: counts are whole numbers (`angka_hitung`), so weighing it would need decimal kg in the count, the rak input and the KP import.
  - With beras counted, stock opname covers about 40–45% of cost of goods sold.
  - The staff list is filtered again on display, so a list saved under the old rules follows a **stricter** rule without re-uploading. A looser rule (like beras on 2026-12-11) needs the owner to save the Export Barang again, because the saved list only holds goods that counted when it was saved. Proses malam shows a notice while the saved list has no beras.
- **Filenames:** both files carry the KP account ID, 1647357 for SULFAT and 2577435 for PIRANHA (`KP_ID`). A file from the other branch is refused.
- **Not built yet:** the A/B/C rotation (A+B every month, C/D a third each month) suggested for January onward.

### Pengeluaran Operasional categories (`laba_mingguan.KATEGORI_*`)

The owner set the category list on 2026-12-11, and the Sheet's August–December rows were recategorized the same day.
- **Three categories are recorded but are not a cost of that month** (`KATEGORI_DI_LUAR_LABA`; `masuk_laba` returns False):
  - `Peralatan (Aset)`: freezer, printer, rak, timbangan from Rp1 juta. Depreciated over 48 months (1/48 a month), the same as Laporan Keuangan 2026.
  - `Pribadi`: owner and household money.
  - `Belanja Barang (Transfer)`: paying suppliers by bank transfer.
  - Laporan Operasional and `laporan_bulanan.beban_bulanan` leave them out of totals. Any new reader of Pengeluaran Operasional must filter with `masuk_laba` too.
- **`Rumah Tangga` is a cost** (added 2026-12-16, owner's choice). It is the owner's fixed household money, ±Rp8 jt a month, recorded as Pribadi before ("istri" Oct, "mama" Nov). Counting it as an operating cost puts its weekly share in the kantong operasional every Monday, and laba bersih becomes profit after household money.
  - The running month uses last complete month's amount, not the 3-month average (`jatah_biaya_harian`; September was never recorded).
  - Laba Mingguan warns when that month has no Rumah Tangga row (`rumah_tangga_belum_dicatat`, from October 2026).
- **"Semua cabang (dibagi rata)"** splits each line evenly (`bagi_rata`; the rounding remainder goes to the first branch). It saves one session per branch, so editing or deleting one branch's share never touches the other.
- **Gaji Karyawan goes in the branch where the person works.** August–November 2026 salaries were recorded in one branch at once (a row ≥ Rp10 juta, `GAJI_SEKALIGUS`). Per-branch profit for those months can't be read, and Laba Mingguan warns about it; the all-branch total is right.

### Laba Mingguan (`views/laba_mingguan_tab.py`, `laba_mingguan.py`)

Owner-only tab inside the **Laporan Operasional** menu; the owner wanted one menu with tabs (2026-12-11).
- `views/laporan_operasional.py` checks the login, then shows a segmented control: "Biaya operasional" (its own content), "Laba Mingguan" or "Perlu Dibeli". For the last two it runs `laba_mingguan_tab.py` or `perlu_dibeli_tab.py` with `runpy.run_path` (`SKRIP_TAB`) and stops.
- It is a segmented control, not `st.tabs`, so only the chosen tab runs: no Sheet reads or RAM for the others, and no 52 px tables in a hidden tab. The chosen tab is copied to a plain `session_state` key so it survives a page switch.
- The tab scripts are not registered in `app.py`; they are not pages on their own.
- **Layout, laptop first** (owner's request, 2026-12-11; checked with Playwright screenshots at 1440×900):
  - The upload sits in an expander whose label shows how far data is saved. It is open only while there is no data or a file is in it.
  - Period controls sit in one row. The default period is the last complete one (on Monday that is last week), not the running week.
  - Four metric cards follow, all `height="stretch"`: Omzet and Laba bersih carry an 8-period bar sparkline (`chart_data`).
  - A waterfall card follows the cards (`air_terjun`, Altair, added 2026-12-15 because the owner confused laba bersih with the operasional pocket).
    - Steps: laba kotor → − kantong operasional → − sortir/laci/penyusutan → laba bersih → − kantong tabungan → what stays in the buying money. The last two appear in the week view only.
    - It starts at laba kotor, not omzet; the Rp169 jt omzet would flatten the Rp1–8 jt bars. Omzet − modal is a sentence above the chart instead.
    - Colors follow role: blue = laba, orange = moved to a pocket, gray = other costs.
    - Labels and colors switch with `st.context.theme.type`: without it, labels drew black on the dark theme.
    - The text mark carries the same tooltip as the bars; otherwise hovering a label showed raw columns.
    - Width comes from `width="container"`, not `st.altair_chart(use_container_width=…)`, which differs between Streamlit 1.50 and 1.59.
  - Then Laba per cabang | Dipindahkan Senin (or the stock-opname value in the month view), Bisa ditabung in full width, Perubahan harga in full width, Penjualan sesudah laporan kasir | Ke mana uangnya, and Barang.
  - Sections are named, not numbered, so captions say "bagian Perubahan harga", not "bagian 3".
  - The Biaya operasional tab: filters in one row, four cards, category chart sorted by size beside the branch chart and daily trend. The old "Dari Omset ke Laba Bersih" estimate (assumed margin, default 11% since 2026-12-22; it was 12,8%) is folded into an expander, because its numbers can differ a lot from the real laba in Laba Mingguan.

The owner asked on 2026-12-11 why net profit is ±Rp31 juta a month while cash + bank at month-end is under Rp10 juta. The page answers per week (Monday–Sunday) or per month, per branch. The math lives in `laba_mingguan.py` (pure functions, tested).
- **Weekly routine:** on Monday the owner downloads last week's Kasir Pintar transaction report, one file per branch, and uploads it here. After closing on Sunday and at month-end (the stock-opname night), the owner enters cash held + bank balance.
- **Laba** comes from the Kasir Pintar report, not an assumed margin: `omzet − modal barang terjual (Harga Beli at sale time) = laba kotor`, minus sortir, biaya operasional, penyusutan and small costs paid from the cash drawer `= laba bersih`.
  - Sortir is revalued at Kasir Pintar's harga beli (`nilai_sortir`), because form prices run under cost (September 2026: 12.7% at SULFAT, 5.8% at PIRANHA). Products not found in the transactions keep the form value. Sortir added after an upload is scaled by that day's modal/form ratio.
  - Biaya operasional is a daily share of the month (`jatah_biaya_harian`), because salary is paid at month-end and rent on the 20th. A finished month uses its real total. The running month uses the average of the last 3 complete months until it ends.
  - Small drawer costs come from Laporan Harian lines whose Keterangan matches `BIAYA_LACI_RE` (plastik, bensin, sampah, xtra…). Every other drawer line is buying goods. The regex needs word boundaries: "kuli" would match "kulit lumpia", "bon" would match "abon".
  - Only days whose report is uploaded count, for revenue and costs alike, so a missing day never reads as a loss. The page lists the missing days.
- **Upload rules** (`baca_laporan_kp`, `gabung_file`):
  - The branch comes from the Kasir Pintar account ID in the filename (`stok_opname.cabang_dari_nama_file`). A file renamed by hand is refused.
  - The "Total Semua" footer row has no Timestamp and is dropped. Otherwise revenue doubles.
  - The same item twice in one receipt is a real sale and is kept. When two files cover the same day, the file with more rows for that day wins.
  - Today is never saved, because the day isn't finished.
  - Only a per-branch, per-day summary (`KP Harian`) and price changes (`Riwayat Harga`) are stored in the Sheet. Per-product sales detail (the Barang section) is never stored.
  - Many files can be uploaded at once to fill in history. October–November 2026 for both branches is 18 files, ±0.2 s each to parse, and 3,238 `Riwayat Harga` rows. Doing it from a laptop keeps the RAM off Railway, since the local app writes to the same Sheet.
  - **RAM:** a week's report is ±3 MB per branch, and parsing it peaks at ±15 MB of Python heap.
    - Streamlit keeps an uploaded file in RAM until the user presses × or the browser session ends. So after Simpan, `hemat_memori.buang_unggahan` removes the files from Streamlit's upload manager at once, and the uploader gets a new key. It uses an internal Streamlit API (checked on 1.50 and 1.59.2) and silently does nothing if that API changes; re-check it after a Streamlit upgrade.
    - `olah_file` caches the parsed summaries (±0.4 MB per file, up to 30 files, so a bulk upload isn't re-parsed on every click). Simpan clears that cache.
    - The Barang section keeps the per-product summary in `session_state.lm_rincian`, so it stays visible after saving until the browser tab closes. The Perlu Dibeli tab reuses it.
- **Perubahan harga** (`riwayat_harga`, `harga_untuk_disimpan`, `perubahan_harga`, `harga_beli_beku`): the owner asked on 2026-12-11 whether a rice price rise from 79.000 to 80.000 on a Monday shows up as a price rise and extra capital.
  - Laba already followed such a rise, because modal is Kasir Pintar's harga beli at sale time. But `KP Harian` holds daily totals only, so the rise itself was invisible.
  - `Riwayat Harga` stores each product's harga beli and harga jual only when they change: one opening row per product, then a row whenever the day's price differs from its previous selling day.
    - The day's price is the one with the most quantity sold that day; on a tie, the one sold last. So a one-off price typed by a cashier is not a change.
    - Prices are rounded to whole rupiah, so 333,33 doesn't read as a change on every upload.
    - About 25 harga-beli and 25–35 harga-jual changes per branch per week (Oct–Nov 2026).
    - Re-uploading the same file adds nothing. A day saved earlier with a different price (a file downloaded before closing) gets a correcting row; the latest `Dicatat` per (product, date) wins, and repeats of the same price are dropped on read. Uploads may come in any order.
    - Each row also stores `Qty per Minggu`: that product's quantity in the upload ÷ its days × 7.
    - Each row also stores `Kategori`, the Kasir Pintar category (added 2027-01-01 as the last column). Rows saved before that were filled in from the local exports the same day; 201 of 6,163 have none because Kasir Pintar has none.
  - For a period, a product's price at the start (the one in force before it, or its first day if history starts inside the period) is compared with its price at the end.
    - `Tambah Modal = qty/minggu ÷ 7 × hari stok × Δ harga beli`: the extra money needed, once, to buy back one purchase's worth of stock at the new price (`HARI_STOK`, owner 2027-01-01).
      - Hari stok: sayuran and buah 2 days. Zahroni goes to the market daily, but timun, sawi putih, kentang etc. are bought every 2 days, so 2 is the safe choice. Beras 3,5 days, since it is bought twice a week (Mon/Tue and Fri/Sat). Every other category, and an empty one, 7 days.
      - A price rise costs extra only once, not every day. A price drop frees that money again, so a negative Tambah Modal adds to what can be saved.
      - Until 2027-01-01 it was `qty/minggu × Δ` for everything, and only rises counted. December 2026 read Rp10,7 jt that way (tomat 5.000 → 18.000, cabai, bawang, beras at year-end). Under the new rule it is Rp4,6 jt, so bisa ditabung for December went from Rp7,9 to Rp14,1 jt.
    - `Dampak Laba = qty/minggu × Δ untung per unit` is zero when harga jual rises by the same amount.
    - ⚠️ marks a product whose untung per unit shrank; 🔴 marks harga jual below harga beli.
    - Harga-jual-only changes are listed in a separate expander.
  - Everything depends on harga beli being updated in Kasir Pintar. If a supplier raises a price and Kasir Pintar isn't updated, modal stays at the old price and laba reads too high.
    - `harga_beli_beku` lists best sellers whose harga beli hasn't changed for 8 weeks; it returns None while history is shorter than that.
    - In Oct–Nov 2026, beras kiloan, beras lombok 5kg, beras lahap 25kg, bawang putih and kentang never changed, while beras lahap 5kg/10kg changed 2–3 times.
- **Ke mana uangnya** (`jembatan_uang`): between two saved balances, `laba bersih − pribadi − peralatan ± timing of cost payments` is how much money should have grown. The gap with the real change is money absorbed into stock, or money that left unrecorded. Stock can be separated out only when Belanja Barang (Transfer) is recorded. Sales after the evening report are not part of the gap: the owner receives that money directly, so it is already in the balance.
- **Penjualan sesudah laporan kasir** (`selisih_laporan_harian`): Kasir Pintar revenue against the `Cash` in Laporan Harian, per day. `Cash` repeats on every row of a session, so it counts once per Session ID.
  - Laporan Harian exists to record money leaving the drawer (consignors, bills paid by staff). Cashiers count from 19.30 and the store closes at 20.00, so the usual gap is the sales in between (Rp0–700 rb a day, ±Rp10 jt a month). The owner confirmed on 2026-12-15 that this money reaches them directly; it is not lost.
  - A day short by Rp2 juta or more is flagged as a missing report or one saved under the wrong date or branch. The card "Penjualan 19.30–20.00" leaves flagged days out (November 2026: Rp19,4 jt in total, Rp9,3 jt without the 3 flagged days).
- **Bisa ditabung** (`bisa_ditabung`, `tabungan`, `perkiraan_laba`, `banding_cadangan`): the owner asked on 2026-12-15 for what they can save each week or month, with minus written as minus, and a projection against what actually happened.
  - Bisa ditabung = `PERSEN_CADANGAN` × laba bersih − Tambah Modal (negative when harga beli fell): the tabungan pocket before the floor at 0 that `boleh_diambil` applies. Pribadi and Peralatan paid in the period (Pengeluaran Operasional, by payment date) are subtracted as money that left the shop, even though they are not costs. What's left is summed from the first Kasir Pintar day (1 Oct 2026).
  - Oct 2026 – 13 Dec 2026: bisa ditabung ±Rp52 jt, pribadi Rp33,2 jt (emas, istri, mama) and peralatan Rp11,4 jt, so ±Rp7,3 jt is left. The week of 26 Oct is −Rp18,6 jt.
  - Below the cards, a table shows bisa ditabung for Minggu 1, 2, 3… of each month with the month total, pribadi/peralatan and what's left (`tabungan_per_bulan`; owner's request 2026-12-17). A week that spans two months belongs to the month of its Thursday, the month with 4+ of its days (`minggu_ke`): Minggu 1 Desember 2026 = 30 Nov – 6 Dec. Weeks not finished read "belum", finished but not uploaded "belum diunggah".
  - Week and month totals differ a little (Rp7,3 vs Rp8,5 jt), because Tambah Modal compares the start and end of each period; the help text says so.
  - The month still running (month of the last uploaded day) shows what happened so far, a projection to month-end (each branch's laba bersih per uploaded day × days in the month; pribadi/peralatan only as spent), and last month. A running period also gets a pale dashed bar for the projection in the chart.
  - Actual: the owner enters the tabungan pocket balance on Sunday nights in the saldo form (`Saldo Uang` column `Cadangan`, added 2026-12-15 at the end). The comparison starts at the first entry, because before December savings were not kept apart. Should-be = first balance + bisa ditabung of each week moved after it (the Monday after the week ends) − pribadi/peralatan after it, up to the last entry. Fields left empty are saved blank, not 0, so a cadangan-only entry doesn't overwrite that date's cash + bank (`_isian_terbaru`).
- **Stok opname:** the per-month view shows stock value from `Stok Opname Hasil` (seharusnya × harga beli), this month against last month. It covers only goods in stock-opname scope, about 40–45% of cost of goods sold. The first comparison is possible at the end of January 2027.
- **Storage:**
  - `KP Harian` (one row per branch per day), `Saldo Uang` and `Riwayat Harga` (±5,000 rows per branch per year) are not month-split. They are created on first save, written RAW and read as text, so `Tanggal` stays `YYYY-MM-DD` and barcodes stay text.
  - Simpan writes `Riwayat Harga` before `KP Harian`, so a retry after a failed save doesn't record prices twice.
  - Re-uploading a day or re-entering a balance appends a row, and the latest `Diunggah`/`Dicatat` wins (`kp_terbaru`, `saldo_per_tanggal`). Nothing is deleted or overwritten.
- **Dipindahkan Senin** (week view only; `boleh_diambil`): the owner moves money out of the buying pool once a week, on Monday, not daily (2026-12-11).
  - The pool is the money coming in: the Laporan Harian setoran (cash and QRIS/debit after drawer spending) plus the 19.30–20.00 sales the owner receives directly. Together that is Kasir Pintar revenue minus drawer spending. The owner keeps two pockets, usually in the bank because QRIS/debit (±Rp6,9 jt a day in November) already lands there.
  - Operasional pocket: the week's `Biaya Operasional` share. Salary, rent, electricity, wifi and bonuses are paid from it at month-end. The owner once thought salary came out of the saved laba bersih (2026-12-15), so the waterfall caption and the Dipindahkan Senin box both say "Gaji, sewa, listrik akhir bulan dibayar dari kantong operasional, bukan dari laba bersih." (`GAJI_DARI_OPERASIONAL`).
  - Tabungan pocket ("kantong tabungan" on the page; "kantong cadangan" until 2026-12-15, renamed because the owner uses "cadangan" for the cushion that stays in the buying money; the code still says `Cadangan` / `PERSEN_CADANGAN`): `PERSEN_CADANGAN` (70%) of laba bersih, minus the week's Tambah Modal from Perubahan harga (plus, when harga beli fell), and never below 0.
  - Why 70%: it was 50% until 2026-12-15, because the 19.30–20.00 sales were thought not to reach the owner. The owner confirmed they do, so the share rose by 20 points, about the size of that money (±Rp1,5–1,9 jt a week). The other 30% stays in the buying money as a cushion, because stock growth doesn't show in laba.
  - November 2026: laba bersih was ±40% of laba kotor (operasional 48%, sortir 7%, drawer costs 4%). Taking the whole margin leaves buying money short.
  - Week of 7–13 Dec 2026: Rp8,3 jt to operasional + Rp2,8 jt tabungan (70% × Rp8,7 jt − Rp3,3 jt for price rises); Rp99,8 jt of Rp110,9 jt coming in stays for buying.

### Perlu Dibeli (`views/perlu_dibeli_tab.py`, `perlu_dibeli.py`)

Owner-only tab in Laporan Operasional (2026-12-11). It answers "what to buy this week" from what sold and the stock now, and lists stock that should not be bought again. The math lives in `perlu_dibeli.py` (pure functions, tested). Nothing is saved to the Sheet.
- **Inputs:**
  - Kasir Pintar transaction reports, 1–4 weeks. The tab reuses `lm_rincian` from the Laba Mingguan tab, or the owner uploads here.
  - A fresh Export Barang for stock, one per branch.
  - Both are summarized into `session_state` (`pd_penjualan`, `pd_stok`), and the raw files are released at once (`hemat_memori.buang_unggahan`).
- **Formula** (`rencana`): `perlu = ceil(laju per hari × hari sampai belanja berikutnya × (1 + cadangan) − stok)`.
  - Defaults: 7 days and 20%, the same cadangan as satuan goods in Jadwal Sayur / Proyeksi Stok Habis.
  - Laju = quantity sold ÷ the calendar span of the reports.
  - Buying "as much as sold" alone would keep excess stock forever; the owner asked to look at stock first.
- **Scope:**
  - Same as Stok Opname (`stok_opname.alasan_dilewati`), plus `dijual_kiloan`: "kg" with no number in front ("salak kg", "KENTANG KOTOR KG") counts as weighed. The 10 Dec 2026 Export Barang has many products with an empty category.
  - When Export Barang's category is empty, the transaction report's category is used.
  - Brands ordered through visiting salesmen (`MERK_SALES`, the same list Proyeksi Stok Habis excludes) get their own table.
- **Statuses:**
  - **Habis:** stock ≤ 0 but it sold. It is either sold out, or the delivery wasn't recorded in Kasir Pintar.
  - **Berlebih:** cover > 8 weeks.
  - **Tidak laku:** no sales in ≥ 28 days of reports. Shorter reports never mark it, since slow goods often skip a week.
  - **Cek fisik** (`stok_tidak_wajar`), with no quantity computed: stock < 0, ≥ 10.000, cover > 52 weeks, or ≥ 500 with cover > 26 weeks.
  - Export Barang of 10 Dec 2026: most stock looked plausible (SULFAT 561 of 844 products at 1–50). A few dozen were absurd (up to 728.191), which made the paper stock value run into billions.
- **Trust:**
  - Kasir Pintar stock is only reliable after a processed stock opname, and only if deliveries are recorded at both branches. SULFAT records about 300 a month; PIRANHA is unconfirmed.
  - The tab warns while no `Stok Opname Hasil` exists for the branch, and when the Export Barang is more than a day old.
- **Layout:**
  - The two uploaders sit side by side in a "Data" expander whose label shows each branch's sales range and export time. Settings sit in one row, followed by four cards.
  - Only one list shows at a time, through a segmented control with counts: Perlu dibeli / Dipesan lewat sales / Stok tertahan / Cek fisik. Each list has its own CSV download.
  - The shopping list's columns start with Barang, Perlu dibeli, Stok, Per minggu.
- **Smoke test** (Nov 2026 sales + 10 Dec exports): SULFAT 98 products to buy (±Rp11,1 jt), PIRANHA 174 (±Rp8,7 jt). Beras tops both lists.

### Auth

Two independent session-based gates (`st.session_state`, no real user accounts):
- `ops_authenticated` (env vars `OPS_USERNAME`/`OPS_PASSWORD`, default `oki`/`oki`) gates **Update Harga**, **Pengeluaran Operasional**, **Laporan Sortir**, **Laporan Operasional** (including its Laba Mingguan and Perlu Dibeli tabs) — owner-only, financial data.
- **Input Sortir**, **Laporan Transaksi Harian**, **Jadwal Sayur Pagi/Siang**, **Permintaan Sayur Siang** are open to all staff, no login.
- **Stok Opname** is open to all staff for counting. Its "Proses malam" part needs owner login.
- **Kartu Konsinyasi** is open to all staff for recording visits. Owner login is needed for its "Kelola supplier & produk" tab, because `Harga Titip` decides what suppliers get paid, and for deleting a visit older than today.

### One-off scripts (not part of the running app)

- `setup_gsheet.py` — bootstraps a brand-new spreadsheet. Its `Produk` schema is stale (see Data model above); don't treat it as current documentation.
- `backfill_penjualan.py` — re-derives `PenjualanBulanan` from the raw `data-sulfat/`/`data-piranha/` `.xls` folders. Writes via **one** `clear()` + batched `append_rows()` calls, not a loop of `sales_history.replace_month()` — an earlier version looped `replace_month()` per `(cabang, bulan, periode)`, and each call's internal `clear()`+rewrite of the *entire* sheet meant a dropped connection mid-call actually wiped `PenjualanBulanan` in production once. If `PenjualanBulanan` ever needs a full re-sync again, extend this script's batched pattern rather than reintroducing a `replace_month()` loop.
