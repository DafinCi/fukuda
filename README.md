# Fukuda Stepping Test (FST) — Aplikasi Desktop Fisioterapi

Aplikasi desktop Windows **100% offline** untuk membantu pengukuran **Fukuda Stepping Test (FST)** secara objektif, konsisten, dan ramah bagi pengguna non-developer (mahasiswa/praktisi fisioterapi).

Aplikasi menghitung langkah kaki di tempat (default **50 langkah** dengan mata tertutup dan lengan lurus ke depan), memantau sudut rotasi badan (*yaw* & arah anatomi **Kiri/Kanan/Netral**), kemiringan badan (*tilt*), goyangan lateral (*sway*), serta menyimpan riwayat peserta & hasil tes ke **SQLite lokal** dengan ekspor langsung ke **CSV** dan **Excel (`.xlsx`)** siap olah di SPSS/Excel.

> **Catatan Klinis:** Hasil ini merupakan data bantu pengukuran Fukuda Stepping Test, bukan diagnosis medis mandiri. Metrik perpindahan lateral dan maju dari kamera tunggal dilabeli sebagai **Estimasi**.

---

## Fitur Utama (Fase 1 — Full Software)

- **Deteksi Pose & Orientasi Offline:** Menggunakan MediaPipe `PoseLandmarker` lokal (tanpa internet) dengan dua pilihan mode pelacakan:
  - **Kamera Pose:** Tanpa marker tambahan di baju.
  - **Kamera + ArUco 3D (Akurasi Tinggi):** Menggunakan 1 kartu marker ArUco cetak (`14 × 14 cm`, template siap cetak di [`app/assets/aruco_marker_14cm.pdf`](app/assets/aruco_marker_14cm.pdf)) dengan *fallback* otomatis ke Pose apabila marker sesaat tertutup lengan.
- **Siap Webcam Laptop maupun iPhone:** Mendukung kamera *landscape* `16:9` dan *portrait* `9:16` (DroidCam/Camo USB), lengkap dengan kontrol **Rotasi (`0°/90°/180°/270°`)** dan **Mirror/Flip** sebelum pemrosesan CV.
- **Kalibrasi Adaptif 3 Detik & Mode Auto-Start Opsional:** Menyesuaikan skala piksel-ke-sentimeter terhadap tinggi badan peserta (`50–250 cm`), merekam *baseline* panjang tungkai/torso, serta *zero-offset* orientasi. Tersedia pilihan **`Manual (Klik Tombol)`** (default) atau **`Otomatis (Tahan Diam 3 Detik)`** pada layar `2. Persiapan` untuk memudahkan uji coba sendirian (*hands-free*):
  - Menghitung mundur `3... 2... 1...` dengan overlay besar + bunyi beep pendek (`siap_beep.wav`) apabila seluruh indikator pra-tes hijau stabil dan tubuh berdiri diam.
  - Tidak pernah aktif saat `Mode Darurat` dicentang, dan otomatis **dijeda (`DISARMED`)** bila kalibrasi gagal / tes dibatalkan / hasil dibuang hingga peserta melangkah keluar frame `≥ 1 detik` atau operator menekan **`Aktifkan Auto-Start Lagi`**.
- **Penghitung Langkah Tahan Gangguan:** Dilengkapi *hysteresis*, alternasi kiri–kanan, **kompensasi skala maju/mundur** (*forward-drift perspective scale*), dan *fallback* otomatis ke pelacakan lutut apabila pergelangan kaki terpotong *frame*.
- **Aba-aba Suara Bahasa Indonesia Offline:** Memutar file `.wav` bawaan saat kalibrasi, mulai tes, setengah target langkah, dan selesai (mengunci metrik akhir tepat di langkah target sebelum peserta membuka mata).
- **Pengaman Demo:** Tersedia tombol **Selesaikan & Review Sekarang** (stop manual jika tes berhenti lebih awal — otomatis ditandai `Tidak Lengkap` bila di bawah target) dan **Buang & Ulangi Tes** agar database tidak tercemar.
- **Penyimpanan Lokal & Ekspor SPSS:** Deduplikasi peserta berbasis NIM, penyimpanan SQLite (`data/fukuda.db`), dan ekspor **CSV (UTF-8-SIG)** / **Excel (`.xlsx`)** dengan sanitasi formula.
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
Aset model MediaPipe (`pose_landmarker_full.task`), PDF marker ArUco 14 cm, 4 file suara Bahasa Indonesia, dan beep hitung mundur (`app/assets/audio/*.wav`) sudah dibundel di repository. Jika ingin mengulang pembuatan aset (misalnya memperbarui audio TTS), jalankan:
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
- **Build Patch Update Cepat (`FukudaFST-Patch.zip` `< 100 KB`, hanya folder `app/*.py`):**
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
3. **Setup Posisi Kamera (tinggi kamera ±100–120 cm, seluruh tubuh dari kepala/bahu hingga mata kaki masuk frame):**
   - **Webcam laptop (*landscape* 16:9):** Jarak **3,5–4,0 meter** dari peserta.
   - **iPhone via DroidCam / Camo USB (*portrait* 9:16):** Jarak **2,5–3,0 meter** dari peserta.
4. Di layar **2. Persiapan**, pilih kamera (**Kamera Belakang** HP disarankan saat memakai DroidCam; bila memakai kamera depan yang mirror atau webcam selfie, centang **Cerminkan Horizontal (Mirror / Flip)** agar arah Kiri/Kanan akurat dan marker ArUco terbaca — aplikasi juga otomatis menampilkan tombol cepat **`Aktifkan Cermin Horizontal Sekarang`** / diagnosis **`Salah ID`** bila terdeteksi). Pastikan seluruh indikator kesiapan berwarna hijau, lalu klik **Mulai Kalibrasi** — atau pilih **`Otomatis (Tahan Diam 3 Detik)`** jika menguji sendirian (berdiri diam 3 detik sampai beep & countdown selesai; jika gagal/batal, melangkah keluar frame ≥ 1 detik atau klik **Aktifkan Auto-Start Lagi**).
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
│   ├── data/                    # SQLite repositories (database.py) & CSV/Excel exporter (exporter.py)
│   ├── models/domain.py         # Dataclass domain bersama & clinical disclaimer
│   ├── sensors/                 # Abstraksi OrientationProvider, PoseProvider, ArucoProvider
│   ├── ui/                      # MainWindow, QSS theme, widget grafik/video, & 5 layar alur tes
│   └── workers/vision_worker.py # QThread pemrosesan kamera & pose non-blocking
├── docs/                        # Dokumentasi proyek, design spec, & implementation plan
├── scripts/                     # Generator aset offline & packager portabel Windows (.ps1)
├── tests/                       # 71 automated tests (pytest & pytest-qt)
└── pyproject.toml               # Konfigurasi proyek & dependensi Python 3.12
```
