# Mulai cepat (quick start)

[Kembali ke README](../README.md) · [Install](install.md) · [Usage](usage.md) · [Cheatsheet](cheatsheet.md)

**Ditulis untuk swan-agent v0.3.1.** Halaman ini adalah panduan langkah pertama berbahasa
Indonesia untuk menjalankan `swan-agent`. Perintah, nama berkas, dan kunci YAML sengaja ditulis
sama persis dengan dokumentasi bahasa Inggris agar dapat disalin langsung. Jika versi Anda lebih
baru dari v0.3.1, periksa [docs/install.md](install.md) dan [docs/usage.md](usage.md) untuk
perubahan.

> ⚠️ **Alat penelitian dan demonstrasi (research and demonstration tool), bukan untuk desain
> teknik (not for engineering design).** `swan-agent` menyiapkan dan memeriksa eksekusi SWAN;
> ia tidak menggantikan penilaian insinyur pantai (coastal engineer). Validasinya hanya pada
> test bench SWAN, buoy Haringvliet, dan altimetri satelit lepas pantai di satu
> lokasi; belum dikalibrasi terhadap buoy, tide gauge, atau survei lapangan di lokasi nyata mana
> pun. Input yang tidak Anda berikan akan diperkirakan (guessed) dan ditandai sebagai asumsi di
> setiap keluaran. Perangkat lunak ini tanpa jaminan; lihat [README](../README.md#licence-) untuk
> peringatan lengkap.

## Apa yang dilakukan swan-agent?

`swan-agent` menjalankan model gelombang spektral SWAN 41.51 dari permintaan (request) YAML
singkat atau dari pertanyaan bahasa biasa melalui asisten AI. Alurnya:

```text
request YAML --> swangen (spec .swn) --> SWAN 41.51 --> swancheck (PASS / WARN / FAIL) --> ringkasan Hs, periode, arah
```

Keluaran utamanya adalah tinggi gelombang signifikan (significant wave height, `Hs`), periode
(period), dan arah gelombang (wave direction) di titik-titik yang Anda tentukan. Semua berjalan
di komputer Anda sendiri (Windows, Linux, atau macOS): SWAN, unduhan data, gambar, serta
menjalankan tugas yang panjang. Selain satu eksekusi, tersedia alur kerja (workflow) pantai dan
metocean: gelombang
rencana (design waves), muka air laut (water levels), energi gelombang (wave energy), angkutan
sedimen (sediment transport), overtopping, jendela cuaca (weather windows), dan laporan lokasi
(site report). Daftar lengkapnya ada di [docs/cheatsheet.md](cheatsheet.md).

## Persiapan (requirements)

- Python 3.10 atau lebih baru dan `git`.
- Koneksi internet saat pemasangan pertama: `python scripts/setup.py` mengunduh SWAN 41.51 resmi
  untuk sistem Anda bila belum ada. Demo pantai miring tidak memerlukan unduhan data.
- Kunci Copernicus CDS (`~/.cdsapirc` atau `CDSAPI_KEY`) hanya diperlukan untuk spektra ERA5 2D
  (`--spectra`) dan surge GTSM; ini opsional untuk mulai cepat.

## Pemasangan (installation)

```bash
git clone https://github.com/EinggrauMFW/swan-agent && cd swan-agent
python -m venv .venv               # opsional, tetapi disarankan
source .venv/bin/activate          # Linux/macOS; Windows: .venv\Scripts\activate
python scripts/setup.py            # pasang paket, pasang SWAN 41.51, jalankan uji singkat
```

Di Linux/macOS, gunakan `python3` jika perintah `python` tidak tersedia; tambahkan `--spectra`
bila perlu paket CDS. `python scripts/setup.py` melakukan tiga hal:

1. memasang paket `swan-agent` beserta dependensinya;
2. mengunduh dan memasang SWAN 41.51 resmi untuk sistem Anda bila belum ditemukan (bertanya
   lebih dulu; `--yes` melewati pertanyaan), lalu menjalankan uji 2 detik dan benchmark kecil;
3. memeriksa kunci CDS bila ada; kunci tidak pernah dicetak atau disalin.

Untuk memasang kunci CDS secara interaktif:

```bash
python -m swanagent setup --cds-key
```

Periksa pemasangan SWAN kapan saja dengan:

```bash
python -m swanagent doctor
```

Pilihan lain (instalasi offline, `--swan-from`, conda-forge, build dari sumber, MPI) ada di
[docs/install.md](install.md).

## Demo: pantai miring (sloping beach)

`examples/sloping_beach.yaml` adalah permintaan contoh tanpa unduhan data: domain 4 km x 2 km
dengan sel 50 m, dasar laut miring dari kedalaman 20 m hingga -2 m,
`waves: {hs: 2.0, tp: 10, dir: 250, spread: 25}`, `wind: {speed: 12, dir: 260}`, tiga titik
keluaran (`points`: `P1`, `P2`, `P3`), satu transect (`transects`: `T1`), dan `map: true`. Arah
ditulis dalam derajat searah jarum jam dari utara sebagai arah datang (coming-from): gelombang
datang dari 250° dan angin dari 260°. Jalankan:

```bash
python -m swanagent request examples/sloping_beach.yaml -o runs/beach
```

Sekitar 10 detik kemudian perintah ini mencetak `PASS`, nilai `Hs`, periode, dan arah di tiga
titik dan sepanjang transect, serta asumsi (assumptions) yang dibuat pembuat spesifikasi (spec
builder). Hasilnya ditulis ke folder `runs/beach/`: `report.txt`, `outcome.json`, tabel hasil
(`results.csv` atau `results.parquet` dengan `results_meta.json`), dan lima gambar (figures) di
`runs/beach/figures/`.

Untuk melihat spesifikasi dan asumsi tanpa menjalankan SWAN:

```bash
python -m swanagent spec examples/sloping_beach.yaml -o tmp/
```

## Membaca PASS, WARN, dan FAIL

Setiap eksekusi diperiksa oleh `swancheck` dan diberi status di `report.txt` serta `outcome.json`
(status `PASS`, `WARN`, atau `FAIL`). Statusnya adalah status terburuk dari semua pemeriksaan
(checks); `report.txt` menyebut setiap pemeriksaan beserta alasannya. Status ini menilai apakah
SWAN selesai dan konvergen serta apakah keluarannya konsisten, bukan apakah fisika dan input
sudah cocok untuk lokasi Anda.

| Status | Arti | Tindakan |
|---|---|---|
| `PASS` | Semua pemeriksaan lulus: eksekusi selesai normal, konvergen, keluaran lengkap dan konsisten. | Hasil dapat dipakai dan dilaporkan. |
| `WARN` | Eksekusi selesai dan hasilnya dapat dipakai, tetapi ada hal yang perlu diperhatikan; laporan menyebut pemeriksaan dan alasannya. | Baca detailnya; jangan mengutip nilai dari sel atau titik yang ditandai. |
| `FAIL` | Eksekusi tidak dapat dipakai. | Perbaiki input atau lingkungan sesuai pesan, lalu jalankan ulang. Perintah `request` keluar dengan kode 1 bila ada yang gagal; `batch` keluar dengan kode 1 kecuali semua kasus berakhir `PASS` atau `WARN`. |

Penyebab `WARN` yang umum:

- `near_dry:<map>`: sel basah yang sangat dangkal di tepi garis pantai (wet/dry edge) memiliki
  `Hs/d` di atas 1.5. Ini adalah lonjakan numerik; jangan mengutip `Hs` dari sel tersebut.
- `points:<table>`: titik keluaran kering pada sebagian langkah waktu, atau berada di zona pecah
  gelombang (surf zone, `QB` >= 0.05) sehingga `Hs` mengikuti kedalaman lokal.
- `resolution:<spc>`: lebih dari 25% energi (`m0`) suatu titik berada di ekor frekuensi tinggi
  diagnostik SWAN yang tidak dipropagasikan.
- `nest_boundary`: perbedaan median `Hs` antara grid induk dan grid bersarang (nested grid) 10% atau lebih;
  `FAIL` bila 90% atau lebih.

Pemeriksaan lain, toleransi, dan cara mengatasi `FAIL` dijelaskan di
[docs/kb/run-checks.md](kb/run-checks.md) dan
[docs/kb/guides/troubleshooting.md](kb/guides/troubleshooting.md). Jika `FAIL`, langkah pertama:
baca `report.txt`, cari baris pertama yang `FAIL`, lalu buka berkas `PRINT` SWAN di folder
eksekusi dan cari `Error` serta `Warning`.

## Sebelum studi untuk lokasi nyata

`swan-agent` mengisi input yang tidak Anda berikan dengan data global terbuka dan nilai bawaan
(default) kode, lalu menandainya di `standards_meta` dan laporan. Untuk studi nyata, isi konteks
proyek (tujuan, lokasi, tahap proyek, struktur, standar, dan data yang Anda punya) dengan
template
[docs/kb/guides/project-context-template.md](kb/guides/project-context-template.md); contoh yang
sudah diisi ada di
[docs/examples/project-context-pelabuhanratu.md](examples/project-context-pelabuhanratu.md).

## Ke mana selanjutnya (where to go next)

| Tujuan | Baca |
|---|---|
| Pemasangan lengkap, SWAN, kunci CDS, offline, conda, MPI | [docs/install.md](install.md) |
| Semua perintah, format request YAML, gambar, batch, sweep | [docs/usage.md](usage.md) |
| Semua alur kerja: contoh pertanyaan, perintah, input, keluaran | [docs/cheatsheet.md](cheatsheet.md) |
| Basis pengetahuan per alur kerja: metode, bawaan, batas, referensi | [docs/kb/README.md](kb/README.md) |
| Peta halaman: halaman mana untuk pertanyaan mana | [docs/kb/guides/start-here.md](kb/guides/start-here.md) |
| Arti `PASS` / `WARN` / `FAIL` dan toleransinya | [docs/kb/run-checks.md](kb/run-checks.md) |
| Mengatasi kegagalan berdasarkan gejala | [docs/kb/guides/troubleshooting.md](kb/guides/troubleshooting.md) |
| Konvensi datum vertikal, arah, satuan, dan waktu | [docs/kb/guides/conventions.md](kb/guides/conventions.md) |
| Menggunakan skill dengan asisten AI (Claude, Antigravity, dll.) | [docs/ai-assistants.md](ai-assistants.md) |
| Contoh laporan lokasi Pelabuhan Ratu, Jawa Barat | [docs/examples/pelabuhanratu/report.md](examples/pelabuhanratu/report.md) |
| Ingin berkontribusi atau melaporkan masalah | [CONTRIBUTING.md](../CONTRIBUTING.md) dan [GitHub Issues](https://github.com/EinggrauMFW/swan-agent/issues) |

Halaman ini ditulis untuk **v0.3.1**; versi paket ada di `pyproject.toml` dan
`src/swanagent/__init__.py`.
