# Fukuda Stepping Test (FST) — Aplikasi Desktop Fisioterapi

Aplikasi desktop Windows **100% offline** untuk membantu pengukuran **Fukuda Stepping Test (FST)** secara objektif, konsisten, dan ramah bagi pengguna non-developer (mahasiswa/praktisi fisioterapi).

Aplikasi menghitung langkah kaki di tempat pada **2 protokol medis baku** (**50 langkah** atau **100 langkah** dengan mata tertutup dan lengan lurus ke depan), memantau sudut rotasi badan (*yaw* & arah anatomi **Kiri/Kanan/Netral**), pergeseran 2D (*samping* & estimasi *maju*), kemiringan badan (*tilt*), goyangan lateral (*sway*), serta menampilkan hasil secara ramah bagi pengguna awam maupun tenaga medis melalui **Banner Interpretasi**, **Peta Lantai Fukuda (tampak atas)**, **Grafik Waktu**, dan **Rincian Klinis**, lalu menyimpan riwayat ke **SQLite lokal** dengan ekspor **CSV** dan **Excel (`.xlsx`)** siap olah SPSS.

> **Catatan Klinis:** Hasil ini merupakan data bantu pengukuran Fukuda Stepping Test, bukan diagnosis medis mandiri. Metrik perpindahan lateral dan maju dari kamera tunggal dilabeli sebagai **Estimasi**.

---

## Fitur Utama (Fase 1 — Full Software)

- **Deteksi Pose & Orientasi Offline:** Menggunakan MediaPipe `PoseLandmarker` lokal (tanpa internet) dengan dua pilihan mode pelacakan:
  - **Kamera Pose:** Tanpa marker tambahan di baju.
  - **Kamera + ArUco 3D (Akurasi Tinggi):** Menggunakan 1 kartu marker ArUco cetak (`14 × 14 cm`, template siap cetak di [`app/assets/aruco_marker_14cm.pdf`](app/assets/aruco_marker_14cm.pdf)) dengan *fallback* otomatis ke Pose apabila marker sesaat tertutup lengan.
- **Siap Webcam Laptop maupun iPhone:** Mendukung kamera *landscape* `16:9` dan *portrait* `9:16` (DroidCam/Camo USB), dengan resolusi kamera terkunci `720p MJPG`, kontrol **Rotasi (`0°/90°/180°/270°`)**, pemisahan antara **Koreksi Un-Mirror Sensor** dan **Tampilan Layar Seperti Cermin (Hanya Visual)**, serta pilihan **Profil Lensa ArUco** (`auto`/`webcam`/`phone`).
- **Kalibrasi Dua Fase & Mode Auto-Start Opsional:**
  1. **Fase Baseline (3 detik, mata terbuka):** Menyesuaikan skala antropometrik adaptif (`50–250 cm`), merekam *baseline* tungkai/torso, serta *zero-offset* orientasi.
  2. **Fase Hitung Mundur Kesiapan (6 detik, mata tertutup):** Memberi waktu tenang bagi peserta menutup mata setelah aba-aba *Mulai* diputar hingga *beep* dimulainya penghitungan langkah.
  Tersedia pilihan **`Manual (Klik Tombol)`** (default) atau **`Otomatis (Tahan Diam 3 Detik)`** pada layar `2. Persiapan` untuk memudahkan uji coba sendirian (*hands-free*):
  - Menghitung mundur `3... 2... 1...` dengan overlay besar + bunyi beep pendek (`siap_beep.wav`) apabila seluruh indikator pra-tes hijau stabil dan tubuh berdiri diam.
  - Tidak pernah aktif saat `Mode Darurat` dicentang, dan otomatis **dijeda (`DISARMED`)** bila kalibrasi gagal / tes dibatalkan / hasil dibuang hingga peserta melangkah keluar frame `≥ 1 detik` atau operator menekan **`Aktifkan Auto-Start Lagi`**.
- **Penghitung Langkah Tahan Gangguan:** Dilengkapi *hysteresis*, alternasi kiri–kanan, **kompensasi skala maju/mundur** (*forward-drift perspective scale*), pilihan sensitivitas langkah (`Standar ~6,5 cm` vs `Langkah Rendah / Lansia ~4,5 cm`), *debounce* pergantian lutut/mata kaki, serta *fallback* otomatis ke lutut apabila pergelangan kaki terpotong *frame*.
- **Aba-aba Suara Bahasa Indonesia Offline:** Memutar file `.wav` bawaan saat kalibrasi, mulai tes, setengah target langkah, selesai, serta peringatan gagal (`gagal.wav`) bila kalibrasi gagal atau kamera terputus saat tes berlangsung.
- **Standar Klinis Adaptif & Visualisasi Dual-Audience:** Mendukung protokol **50 langkah** (normal `≤ 30°` & `< 50 cm`) dan **100 langkah** (normal `≤ 45°` & `< 100 cm`) dengan klasifikasi 4 status (`Normal`, `Perlu Perhatian (Pergeseran)`, `Deviasi Signifikan`, `Tidak Lengkap`) serta tab **Peta Lantai Fukuda**, **Grafik Waktu (Yaw & Sway)**, dan **Rincian Klinis**.
- **Alur Pasca-Tes Fleksibel & Pengaman Demo:** Menyediakan 3 tombol aksi setelah tes (`Simpan & Peserta Baru`, `Simpan & Ulangi Peserta Ini`, `Simpan & Lihat Riwayat`), stop manual (`Tidak Lengkap`), konfirmasi pembatalan/pembuangan, dan persistensi preferensi lokal (`data/settings.json`).
- **Penyimpanan Lokal & Ekspor SPSS:** Deduplikasi peserta berbasis NIM dengan snapshot profil (`nama`, `usia`, `jenis kelamin`, `tinggi badan`) per sesi di SQLite (`data/fukuda.db`), dan ekspor **CSV (UTF-8-SIG)** serta **Excel (`.xlsx` 3 tab: `Data FST`, `Data SPSS`, `Keterangan`)** lengkap dengan `total_displacement_cm`, `displacement_flag_code`, ambang protokol, dan kode SPSS `clinical_flag_code` (`0..3`).
- **Siap Paket Portabel Windows & Fase 2 IMU:** Dibungkus sebagai folder portabel Windows tanpa perlu instalasi Python di laptop teman, serta sudah menyertakan arsitektur `OrientationProvider` + library `bleak` & `pyserial` untuk integrasi opsional sensor **IMU 6-DOF** pada tahap selanjutnya.

---

## Dokumentasi Lengkap

- **[Dokumentasi Teknis & Panduan Proyek Lengkap](docs/DOKUMENTASI_PROYEK.md)** — Arsitektur modul, alur 5 layar, kontrak koordinat anatomi, algoritma kalibrasi & hitung langkah, skema SQLite, format ekspor SPSS, dan strategi paket portabel.
- **[Panduan Pengguna Non-Developer](scripts/templates/PANDUAN_PENGGUNA.txt)** — Panduan ringkas instalasi zip, setup jarak kamera, cetak marker ArUco, update patch WhatsApp, dan troubleshooting.
- **[Dokumen Desain Sistem](docs/superpowers/specs/2026-12-04-fukuda-fst-design.md)** & **[Rencana Implementasi Fase 1](docs/superpowers/plans/2026-12-04-fukuda-fst-phase1.md)**.
- **[Desain Auto-Start Kalibrasi](docs/superpowers/specs/2026-12-05-auto-calibration-design.md)** & **[Rencana Implementasi Auto-Start](docs/superpowers/plans/2026-12-05-auto-calibration.md)**.

---

## Langkah-Langkah Menjalankan Project (Untuk Developer)

### Prasyarat
- **OS:** Windows 10 / Windows 11 (64-bit)
- **Package Manager:** [`uv`](https://docs.astral.sh/uv/) (otomatis mengunduh/mengelola **Python 3.12** 64-bit sesuai `pyproject.toml`)
- **Kamera:** Webcam laptop atau iPhone via DroidCam / Camo USB

### 1. Clone Repository
```powershell
git clone https://github.com/DafinCi/fukuda.git
cd fukuda
```

### 2. Sinkronisasi Environment Python 3.12
> Wajib menggunakan Python 3.12 (`>=3.12,<3.13`) demi kompatibilitas `PySide6`, `mediapipe`, dan `opencv-contrib-python`.
```powershell
uv sync --python 3.12
```

### 3. Verifikasi Aset Offline (Opsional — Sudah Tersedia di Repo)
Aset model MediaPipe (`pose_landmarker_full.task`), PDF marker ArUco 14 cm (dengan label `▲ ATAS` di dalam garis potong), 6 file audio WAV offline (`app/assets/audio/*.wav`) sudah dibundel di repository. Jika ingin mengulang pembuatan aset (misalnya memperbarui audio TTS), jalankan:
```powershell
uv run python scripts/generate_assets.py
```
Tambahkan `--force-audio` untuk menimpa ulang seluruh file `.wav` di `app/assets/audio/`.

### 4. Menjalankan Aplikasi Desktop
```powershell
uv run python -m app.main
```

### 5. Menjalankan Automated Test Suite
```powershell
$env:QT_QPA_PLATFORM="offscreen"
uv run --no-sync pytest -W error -v
```
*(Seluruh automated unit, UI, auto-start, worker, dan packaging test harus lulus tanpa warning.)*

### 6. Membuat Paket Portabel Windows (Untuk Laptop Non-Developer)
- **Build Paket Penuh (`FukudaFST-Full.zip` ~385 MB) + Patch (`FukudaFST-Patch.zip` ~64 KB):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1
  ```
- **Build Patch Update Cepat (`FukudaFST-Patch.zip` `< 150 KB`, hanya folder `app/*.py`):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1 -PatchOnly
  ```
  Tambahkan `-IncludeAssets` apabila perubahan ikut menyentuh file di `app/assets/`.

---

## Langkah-Langkah Menjalankan Aplikasi (Untuk Pengguna Non-Developer / Demo)

1. Ekstrak `FukudaFST-Full.zip` ke `C:\` sehingga terbentuk folder `C:\FukudaFST\`.
2. Klik ganda **`C:\FukudaFST\Mulai_Fukuda_FST.bat`** (bisa dibuat shortcut ke Desktop melalui klik kanan → *Send to* → *Desktop*).
   - Jika muncul peringatan Windows SmartScreen, pilih *More info* → *Run anyway*.
   - Jika terjadi error dan ingin melihat log di konsol, jalankan **`Debug_Fukuda_FST.bat`** dan cek file `data\logs\app.log`.
3. **Setup Posisi Kamera (tinggi kamera ±90–105 cm, seluruh tubuh dari kepala hingga mata kaki terlihat; kartu ArUco di pinggang/perut atas dengan label `▲ ATAS` menghadap ke atas):**
   - **Webcam laptop (*landscape* 16:9):** Jarak **3,0–3,8 meter** dari peserta.
   - **Kamera HP via DroidCam / Camo USB (*portrait* 9:16):** Jarak **2,0–2,7 meter** dari peserta.
4. Di layar **2. Persiapan**, pilih kamera (**Kamera Belakang** HP disarankan saat memakai DroidCam). Bila memakai kamera depan yang terbalik cermin, centang **`Koreksi Input Kamera Depan Terbalik (Un-Mirror Sensor)`** (berbeda dari opsi **`Tampilan Layar Seperti Cermin (Hanya Visual)`** yang hanya membalik tampilan preview tanpa mengubah perhitungan sudut/ArUco). Aplikasi otomatis menampilkan tombol cepat **`Aktifkan Cermin Horizontal Sekarang`**, diagnosis **`Salah ID`**, atau **`Miring / Terbalik`**. Pastikan seluruh indikator kesiapan berwarna hijau, lalu klik **Mulai Kalibrasi** — atau pilih **`Otomatis (Tahan Diam 3 Detik)`** jika menguji sendirian (berdiri diam 3 detik sampai beep & countdown selesai; jika gagal/batal, melangkah keluar frame ≥ 1 detik atau klik **Aktifkan Auto-Start Lagi**).
5. **Update Kode Cepat (tanpa menghapus data tes):** Ekstrak `FukudaFST-Patch.zip` langsung ke dalam `C:\FukudaFST\` dan pilih **Replace / Timpa** (*database di `data\fukuda.db` dan `runtime\` tetap aman*).

---

## Struktur Proyek

```text
fukuda/
├── app/
│   ├── main.py                  # Entry point, logging ke data/logs/app.log, error dialog
│   ├── config.py                # Resolusi path (app/, data/) & konstanta klinis
│   ├── assets/                  # Aset 100% offline (model .task, audio .wav, PDF ArUco 14 cm)
│   ├── audio/cue_player.py      # Pemutar aba-aba .wav via QSoundEffect
│   ├── core/                    # Camera, PoseLandmarker, Precheck, Calibration, StepCounter, SessionEngine
│   ├── data/                    # SQLite repositories (database.py), settings_store.py, & exporter.py
│   ├── models/domain.py         # Dataclass domain bersama & clinical disclaimer
│   ├── sensors/                 # Abstraksi OrientationProvider, PoseProvider, ArucoProvider
│   ├── ui/                      # MainWindow, QSS theme, widget grafik/video, & 5 layar alur tes
│   └── workers/vision_worker.py # QThread pemrosesan kamera & pose non-blocking
├── docs/                        # Dokumentasi proyek, design spec, & implementation plan
├── scripts/                     # Generator aset offline & packager portabel Windows (.ps1)
├── tests/                       # Automated unit, CV, UI, worker, & packaging test suites (pytest)
└── pyproject.toml               # Konfigurasi proyek & dependensi Python 3.12
```
