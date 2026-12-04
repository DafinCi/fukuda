# Desain Sistem: Aplikasi Fukuda Stepping Test (FST)

**Tanggal:** 2026-12-04  
**Status:** Siap Ditinjau & Disetujui (Telah Melalui Builder Review)  
**Ukuran Proyek:** Proyek Penuh (Target 3 Minggu: Fokus Rencana Awal 100% Fase 1 Full Software; Fase 2 IMU 6-DOF Modular Terpisah di Minggu ke-3 bila Jadi)

---

## 1. Tujuan & Konteks (Intent & Why)

Aplikasi desktop Windows untuk membantu pengukuran **Fukuda Stepping Test (FST)** secara objektif, konsisten, dan mudah digunakan untuk proyek tugas mata kuliah **Prodi Fisioterapi** (kelompok 2 mahasiswa, topik bebas, budget maksimal Rp500.000).

- **Pengembang:** Developer menggunakan laptop Windows (webcam bawaan rusak; pengujian kamera memakai iPhone via DroidCam/Camo USB).
- **Pengguna Akhir:** Teman mahasiswa Fisioterapi (**non-developer**) di laptop Windows tanpa Python, Git, maupun VS Code, untuk pengambilan data dan demo di ruang kelas/lab kampus.
- **Definisi Sukses:** Proyek **berjalan stabil, mudah dioperasikan oleh non-dev, dan fungsional** saat demo. Akurasi pengukuran klinis yang baik menjadi nilai tambah utama.

---

## 2. Goals, Non-Goals, & Anti-Goals

### Goals
1. **Pengukuran FST Otomatis & Adaptif:** Menghitung 50 langkah kaki di tempat (mata tertutup, dua lengan lurus ke depan) serta mengukur sudut rotasi badan (*yaw* + arah Kiri/Kanan), kemiringan badan frontal (*trunk tilt*), goyangan lateral (*mediolateral sway*), durasi/*cadence*, dan estimasi perpindahan posisi—secara adaptif terhadap berbagai tinggi badan peserta lewat kalibrasi 3 detik.
2. **Panduan Operator & Peserta yang Aman:** Verifikasi kamera & posisi seluruh tubuh sebelum mulai (*pre-test check*), aba-aba suara Bahasa Indonesia **100% offline** (karena mata peserta tertutup), serta layar review hasil sebelum disimpan agar tes yang gagal bisa diulang tanpa mengotori database.
3. **Database Lokal Offline + Ekspor Data Kuliah:** Manajemen peserta berbasis NIM (cegah duplikasi NIM, dukung riwayat multi-tes per peserta) memakai **SQLite lokal** dengan ekspor langsung ke **CSV dan Excel (`.xlsx`)**.
4. **Arsitektur Sensor Modular (Siap Fase 2 IMU):** Fase 1 berjalan 100% *full software* (Kamera + MediaPipe Pose, plus dukungan opsional 1 kartu ArUco cetak untuk stabilitas *yaw*). Fase 2 (Minggu ke-3, opsional) dapat menambahkan 1 modul **ESP32 + IMU 6-DOF** di pinggang/dada tanpa mengubah UI, algoritma hitung langkah, maupun database, serta memiliki *fallback* 1-klik kembali ke mode kamera.
5. **Deployment Tanpa Drama untuk Non-Dev:** Berjalan dari 1 folder portabel tanpa instalasi Python/tool dev, minim risiko diblokir antivirus, dan dapat menerima perbaikan kode (*hotfix*) berukuran `< 100 KB` tanpa menghapus data tes.

### Non-Goals
- **Bukan alat diagnosis medis tersertifikasi:** Aplikasi menampilkan angka pengukuran dan indikator referensi literatur FST disertai catatan (*disclaimer*) bahwa hasil bukan diagnosis medis mandiri.
- **Tanpa cloud/internet wajib:** Tidak menggunakan Supabase atau sinkronisasi daring; semua operasional dan model AI berjalan 100% offline.
- **Tanpa akun/login multi-user:** Digunakan langsung di satu laptop pemeriksa.
- **Bukan sistem *motion capture* presisi milimeter:** Perpindahan linear (maju/samping) dari kamera tunggal secara jujur dilabeli sebagai **estimasi**.
- **Tidak memakai IMU 9-DOF (magnetometer):** Sengaja dihindari karena ruang kelas banyak besi meja-kursi yang merusak bacaan kompas.

### Anti-Goals (Gagal Secara Nyata Meski Kode Jalan)
- UI *freeze* atau FPS anjlok saat kamera + deteksi pose berjalan.
- Demo terganggu oleh Wi-Fi kampus mati, Windows Defender menghapus file `.exe`, model MediaPipe gagal unduh saat offline, atau suara aba-aba tidak terdengar/terlambat.
- Data peserta/hasil tes terhapus saat melakukan update kode menjelang demo.
- Masalah baterai/koneksi IMU Fase 2 membuat seluruh aplikasi tidak bisa dipakai saat demo.

---

## 3. Batasan Nyata (Constraints)

| Aspek | Batasan |
|---|---|
| **Budget** | Ketat di bawah **Rp500.000** untuk seluruh komponen hardware Fase 2 + aksesori (target realistis Rp120.000–Rp200.000). |
| **Jadwal** | **3 minggu** (Minggu 1–2: Fase 1 full software tuntas & diuji di laptop teman; Minggu 3: stabilisasi + opsional rencana terpisah Fase 2 IMU 6-DOF jika komponen dibeli). Saat ini **belum ada komponen hardware yang dibeli**. |
| **Ruang Demo & Kamera** | Ruang kelas/lab kampus yang **cukup luas & lebar** (banyak besi meja/kursi, pencahayaan standar, Wi-Fi tidak stabil). Aplikasi **wajib siap memakai kedua jenis kamera** (webcam laptop landscape 16:9 maupun iPhone via DroidCam/Camo USB dalam orientasi portrait 9:16 atau landscape 16:9). Jarak kamera yang direkomendasikan: **3,5–4,0 m** untuk webcam laptop (16:9) atau **2,5–3,0 m** untuk iPhone portrait (9:16), dengan tinggi kamera ~100–120 cm (setinggi pinggang/dada). |
| **Device Dev** | Windows 64-bit (Python default sistem 3.15.2; sudah tersedia `uv` dan `Astral/CPython 3.12.13`; webcam internal rusak → memakai iPhone via DroidCam/Camo USB). |
| **Device User** | Laptop Windows 10/11 milik teman **non-developer** (tanpa Python/Git/VS Code); kamera memakai webcam internal laptop atau iPhone USB. |

---

## 4. Pendekatan yang Dipertimbangkan & Dipilih (Approaches)

### A. Pendekatan Aplikasi & Deployment

| Pendekatan | Ringkasan | Trade-off | Keputusan |
|---|---|---|---|
| **A. PySide6 + PyInstaller (`--onedir` + Installer)** | Aplikasi desktop Python + PySide6 dibungkus menjadi `.exe` via PyInstaller & Inno Setup. | *Plus:* Satu bahasa Python, terasa seperti installer native. *Minus:* Ukuran 300–450 MB; `.exe` tanpa *code-signing* sering memicu peringatan Windows Defender/SmartScreen; setiap revisi kecil H-1 harus rebuild & kirim ulang ratusan MB. | Ditolak |
| **B. PySide6 + Paket Portabel Python (Tanpa PyInstaller)** | Aplikasi PySide6 yang sama, tetapi dikemas sebagai 1 folder portabel berisi runtime Python 3.12 resmi + library terpasang (`runtime/`), kode aplikasi (`app/`), data (`data/`), dan launcher klik-ganda. | *Plus:* Satu stack murni Python (paling siap untuk OpenCV, ArUco, SciPy, & IMU Fase 2); nyaris nol *false positive* antivirus (memakai binary Python resmi bertanda tangan digital); kirim penuh cukup 1x (~350 MB), sedangkan revisi kode H-1 cukup kirim folder `app/` (**< 100 KB** via WhatsApp) tanpa menyentuh database. *Minus:* File `.py` terlihat terbuka di folder `app/` (bukan isu untuk proyek kuliah bersama teman). | **DIPILIH** |
| **C. Web App Lokal (Chrome + MediaPipe JS)** | Pose berjalan di browser dengan JavaScript/WASM. | *Plus:* Ringan & mudah dibuka. *Minus:* Integrasi OpenCV ArUco 3D dan komunikasi hardware IMU 6-DOF (BLE/Serial/UDP) di browser Windows rumit dan memaksa 2 *tech stack* (JS + Python) di tenggat 3 minggu. | Ditolak |

### B. Pendekatan Penyimpanan Data
- **Opsi 1 (DIPILIH): SQLite Lokal (`data/fukuda.db`) + Export CSV/Excel (`.xlsx`)** — Dipilih agar 100% kebal internet kampus yang tidak stabil, bebas risiko *auto-pause* free-tier Supabase, dan paling hemat waktu untuk jadwal 3 minggu.
- **Opsi 2 (Ditolak):** Hybrid Offline-First (SQLite + Sync Supabase) — Tidak diperlukan karena pengambilan data & demo berpusat di 1 laptop teman.
- **Opsi 3 (Ditolak):** Supabase online-only / Firebase / Google Sheets — Terlalu berisiko gagal simpan saat Wi-Fi ruang kelas putus atau token/project *pause*.

---

## 5. Arsitektur Teknis & Desain Komponen

### 5.1 Runtime & Stack Utama
- **Python Version *(keputusan arsitek)*:** Pin ke **Python 3.12 (64-bit)** (tersedia di mesin dev via `uv` / `Astral/CPython 3.12.13`), bukan Python sistem 3.15.2, demi kompatibilitas penuh wheel Windows untuk `PySide6`, `mediapipe`, dan `opencv-contrib-python`.
- **UI Framework:** `PySide6`.
- **Computer Vision:** `opencv-contrib-python` (dukungan kamera + modul ArUco) dan `mediapipe` (Pose Landmarker; file model `.task` / graph wajib dibundel lokal di `app/assets/models/` agar 100% offline).
- **Signal & Data:** `numpy`, `scipy` (opsional untuk filtering), `sqlite3` (stdlib), `csv` (stdlib), `openpyxl` (export `.xlsx`).
- **Kesiapan Runtime Fase 2 *(keputusan arsitek)*:** Library ringan komunikasi hardware (`bleak`, `pyserial`) disertakan sejak build `runtime/` pertama (~2 MB) agar bila Fase 2 IMU jadi ditambahkan di Minggu ke-3, pembaruan di laptop teman cukup lewat patch folder `app/` (`< 100 KB`) tanpa kirim ulang ~350 MB.
- **Audio Offline:** File `.wav` Bahasa Indonesia di `app/assets/audio/` diputar via `PySide6.QtMultimedia.QSoundEffect` (nol *lag*, tidak bergantung TTS sistem Windows).

### 5.2 Model Threading Real-Time & Penanganan Kamera (Anti-Freeze PySide6)
1. **Main UI Thread:** Hanya merender widget PySide6 (termasuk viewport video **adaptif untuk 16:9 maupun 9:16**), menerima sinyal status/metrik, dan menangani interaksi tombol. Tidak boleh menjalankan inferensi MediaPipe atau pembacaan kamera blocking.
2. **`VisionWorker(QThread)`:**
   - Membuka kamera dengan deteksi otomatis device index (prioritas backend Windows yang responsif untuk DroidCam/Camo USB & webcam laptop).
   - Menerapkan transformasi input sebelum CV: **rotasi frame (`0° / 90° / 180° / 270°`)** dan **toggle un-mirror** agar orientasi DroidCam/Camo maupun webcam laptop selalu tegak dan tidak terbalik sebelum masuk MediaPipe Pose & OpenCV ArUco (input ter-mirror akan membalik arah Kiri/Kanan dan merusak deteksi ArUco jika tidak dinormalkan dulu).
   - Menjalankan loop frame → MediaPipe Pose (+ deteksi ArUco jika mode tersebut aktif) → membaca sampel terbaru dari `OrientationProvider` → menjalankan `CalibrationEngine` / `StepCounter` / `MetricsAggregator`.
   - Memancarkan sinyal ke UI (`frame_ready`, `precheck_updated`, `calibration_tick`, `live_metrics_updated`, `step_count_changed`, `test_finished`, `error_occurred`) dengan *frame-dropping* bila UI belum selesai merender frame sebelumnya agar memori tidak menumpuk.
3. **`ImuWorker(QThread)` *(Di luar lingkup rencana Fase 1 — disiapkan di Fase 2 terpisah)*:**
   - Antarmuka `OrientationProvider` siap menerima worker 100 Hz non-blocking + *sensor fusion* bila Fase 2 IMU 6-DOF dikerjakan di Minggu ke-3. Pada Fase 1, kontrol UI IMU disembunyikan (di balik *feature flag* internal) agar tampilan demo bersih.

### 5.3 Abstraksi Sensor Modular (`OrientationProvider`)
Seluruh logika tes, UI, dan database **hanya bergantung pada interface tunggal**:

```python
@dataclass(frozen=True)
class OrientationSample:
    timestamp_s: float
    yaw_deg: float         # Relatif terhadap kalibrasi 0°; negatif = Kiri, positif = Kanan
    tilt_deg: float        # Kemiringan frontal (derajat); negatif = Kiri, positif = Kanan
    confidence: float      # 0.0 - 1.0
    source: str            # "camera_pose" | "camera_aruco" | "imu_6dof"
```

Tiga implementasi bertahap:
1. **`PoseOrientationProvider` (Fase 1 — Default):**
   - *Yaw:* Estimasi dari orientasi vektor bahu & pinggul MediaPipe Pose (dengan smoothing EMA/low-pass dan *zero-offset* dari kalibrasi). Cocok sebagai *baseline* tanpa alat tempel, dengan pemahaman batas akurasi ±10°–25° pada rotasi besar atau *occlusion* lengan.
   - *Tilt:* Sudut garis bahu/pinggul terhadap sumbu horizontal di bidang 2D kamera (stabil & akurat).
2. **`ArucoOrientationProvider` (Fase 1 — Sangat Direkomendasikan, Biaya ~Rp0):**
   - Menggunakan 1 kartu marker ArUco cetak (`DICT_4X4_50`, ukuran fisik 14×14 cm, template PDF siap cetak dibundel di `app/assets/`) yang ditempel di dada atau pinggang peserta.
   - Menghitung sudut *yaw* 3D melalui `cv2.solvePnP` (error jauh lebih rendah, ~±3°–7° hingga sudut ±65°).
   - **Fallback otomatis:** Jika marker sesaat tertutup lengan (*occlusion*), otomatis menahan/beralih halus ke `PoseOrientationProvider` dan mencatat peringatan kualitas ringan.
3. **`Imu6DofProvider` (Fase 2 — Minggu ke-3, Opsional, Budget ~Rp120rb–200rb):**
   - Hardware: 1 modul **ESP32 / ESP32-C3 + IMU 6-DOF** (seperti BMI160, ICM-20689, atau MPU6050) + baterai LiPo + *charger* + strap pinggang/dada. **Tanpa magnetometer (bukan 9-DOF)** sehingga kebal terhadap besi meja-kursi kelas.
   - Selama fase kalibrasi diam 3 detik sebelum tes, dilakukan **kalibrasi bias gyroscope (*zero-velocity bias calibration*)**. Untuk durasi FST ~35–50 detik, *gyro yaw drift* terjaga sekitar 1°–3° dan tetap akurat hingga rotasi ±180° meski lengan menutupi kamera.
   - **Graceful fallback:** Jika IMU gagal konek atau putus di hari-H, operator cukup 1 klik mengganti mode ke *Kamera + ArUco* atau *Kamera Pose* tanpa menutup aplikasi.

### 5.4 Metrik, Kontrak Koordinat Klinis, Kalibrasi Adaptif & Pengaman Tes

#### Kontrak Koordinat & Arah Klinis *(keputusan arsitek — standar klinis FST)*
- **Arah Kiri / Kanan = Kiri / Kanan Anatomi Peserta** (bukan kiri/kanan layar kamera):
  - `yaw_deg < 0`: peserta berputar ke arah **bahu kiri peserta (`Kiri`)**.
  - `yaw_deg > 0`: peserta berputar ke arah **bahu kanan peserta (`Kanan`)**.
  - **Deadzone `'Netral'`:** `|final_yaw_deg| < 5.0°` diklasifikasikan sebagai `'Netral'` agar noise kecil tidak salah dilabeli Kiri/Kanan.
- **Konvensi Tilt:** `tilt_deg < 0` berarti condong ke sisi kiri anatomi peserta, `tilt_deg > 0` ke sisi kanan anatomi peserta. Semua implementasi `OrientationProvider` (Pose, ArUco, maupun IMU nanti) wajib mengikuti konvensi tanda yang identik.

#### Kalibrasi Pra-Tes (3 Detik)
1. **Pre-Test Check:** Sistem memastikan *keypoint* utama (bahu kiri/kanan, pinggul kiri/kanan, lutut kiri/kanan, pergelangan kaki kiri/kanan) terdeteksi dengan *visibility* memadai dan peserta berada di tengah *frame*.
2. **Rekam Baseline (3 Detik Diam):** Peserta berdiri tegak di titik awal dengan dua lengan lurus ke depan. Sistem merekam rata-rata:
   - `height_px` (jarak kepala/telinga ke mata kaki) dan `torso_px` (jarak bahu-tengah ke pinggul-tengah sebagai cadangan skala) → menghitung faktor skala `cm_per_px = participant_height_cm / height_px` *(membuat metrik adaptif terhadap tinggi badan setiap peserta)*.
   - `leg_length_px` (jarak pinggul ke pergelangan kaki) & `thigh_length_px` (jarak pinggul ke lutut) → menormalisasi ambang angkat kaki untuk deteksi langkah.
   - `baseline_hip_center_x`, `baseline_yaw_deg`, `baseline_tilt_deg` (serta `gyro_bias_xyz` bila IMU aktif di Fase 2).

#### Algoritma Hitung Langkah (Target 50 Langkah) & Fallback Pengaman
- **Mode Utama:** Melacak ketinggian relatif lutut & pergelangan kaki kiri dan kanan terhadap posisi pinggul (`normalized_lift = delta_y / leg_length_px`) dengan **hysteresis**, **minimum interval antar-langkah** (~0,25–0,30 detik), serta **alternasi kiri–kanan**.
- **Fallback Tubuh Terpotong (*Cropped-Body Fallback*):** Apabila selama tes peserta melangkah maju mendekati webcam laptop landscape sehingga pergelangan kaki atau kepala keluar dari *frame*, sistem **otomatis beralih ke pelacakan angkat lutut relatif terhadap pinggul (`thigh_length_px`)** dan memakai rasio `torso_px` untuk estimasi skala maju—sambil mencatat kejadian ini di `quality_notes`.
- **Stop Otomatis vs Stop Manual *(keputusan arsitek)*:**
  - Tepat pada langkah ke-50 (`target_steps`, default 50 dan bisa diubah di pengaturan lanjutan), sistem otomatis mengunci metrik akhir (`completion_status = 'completed'`) dan memutar aba-aba *"Selesai, berhenti dan buka mata"*.
  - Operator juga memiliki tombol **Selesaikan & Review Sekarang (Stop Manual)** di Layar 3 (terpisah dari **Batalkan / Ulangi**) untuk menangani kondisi lapangan—misalnya peserta kehilangan keseimbangan lebih awal atau rotasi ekstrem > 80° menghambat deteksi langkah terakhir—sehingga demo tidak pernah macet. Tes stop manual ditandai `completion_status = 'manual_stop'`; jika `step_count < target_steps`, `clinical_flag` otomatis diisi `'Tidak Lengkap'` agar tidak mencemari analisis SPSS sebagai `'Normal'`.

#### Daftar Metrik yang Dihitung & Disimpan
| Metrik | Deskripsi & Satuan | Catatan Akurasi / Label |
|---|---|---|
| `step_count` & `completion_status` | Jumlah langkah terdeteksi (target 50) & status (`completed` / `manual_stop`) | Tinggi; ada fallback lutut bila mata kaki terpotong |
| `duration_s` & `cadence_spm` | Durasi tes (detik) & irama (langkah/menit) | Tinggi |
| `final_yaw_deg` & `rotation_direction` | Sudut rotasi akhir (°) & arah anatomi peserta (`Kiri` / `Kanan` / `Netral` jika `< 5°`) | `< 0` Kiri anatomi, `> 0` Kanan anatomi |
| `max_abs_yaw_deg` | Sudut rotasi absolut maksimum selama tes (°) | Berguna jika peserta sempat berputar lalu balik |
| `clinical_flag` | Referensi klinis FST: `'Normal'` (`|final_yaw| < 30°`), `'Deviasi Signifikan'` (`≥ 30°`), atau `'Tidak Lengkap'` (jika `step_count < target_steps`) *(keputusan arsitek)* | Wajib disertai *disclaimer* non-diagnostik |
| `mean_tilt_deg` | Kemiringan badan frontal rata-rata **bertanda** (°) — menunjukkan arah bias condong kiri/kanan | Tinggi (kamera & IMU) |
| `mean_abs_tilt_deg` & `max_abs_tilt_deg` | Kemiringan badan frontal rata-rata & puncak **absolut** (°) — menunjukkan besar ketidakstabilan total | Tinggi (kamera & IMU) |
| `sway_range_cm` & `sway_rms_cm` | Rentang & RMS goyangan lateral pinggul (estimasi cm) | Dikalibrasi dengan tinggi badan peserta |
| `est_lateral_shift_cm` | Estimasi pergeseran posisi ke samping dari titik awal (cm) | Dilabeli *"Estimasi"* |
| `est_forward_shift_cm` | Estimasi kasar perpindahan maju dari perubahan skala tinggi tubuh / torso di kamera (cm) | Dilabeli *"Estimasi"* |
| `sensor_mode` & `quality_notes` | Sumber sensor aktif & catatan otomatis jika terjadi *occlusion* / *fallback* tubuh terpotong | Transparansi data untuk analisis fisioterapi |

---

## 6. Alur Pengguna (UX Flow — 5 Tahap)

1. **Peserta (Cek & Registrasi NIM):**
   - Operator memasukkan **NIM**. Sistem langsung mengecek SQLite:
     - Jika NIM sudah ada → profil terisi otomatis (Nama, Usia, Jenis Kelamin, Tinggi Badan) dan muncul ringkasan jumlah tes sebelumnya.
     - Jika NIM baru → operator melengkapi profil (Tinggi Badan dalam `cm` wajib diisi untuk kalibrasi skala) lalu simpan.
2. **Persiapan (Pre-Test Check):**
   - Pilih kamera dari *dropdown* (otomatis mendeteksi webcam internal maupun DroidCam/Camo iPhone) + tombol *Refresh Kamera* + kontrol **Rotasi (`0°/90°/180°/270°`)** dan **Mirror/Flip**.
   - Pilih mode sensor Fase 1 (*Kamera Pose* atau *Kamera + ArUco*; mode IMU disembunyikan sampai Fase 2 diaktifkan).
   - Live video preview (adaptif 16:9 dan 9:16) menampilkan kerangka tubuh (*skeleton*) + lampu indikator kesiapan (Seluruh Tubuh Terlihat, Jarak/Skala OK, Marker OK) + panduan jarak singkat di layar. Tombol **Mulai Kalibrasi** aktif setelah kondisi siap (dengan opsi *override* jika darurat).
3. **Kalibrasi 3 Detik & Tes 50 Langkah:**
   - Hitung mundur visual + aba-aba suara Bahasa Indonesia: kalibrasi diam 3 detik → *"Tutup mata... 3, 2, 1, mulai!"*.
   - Selama tes: angka counter **`XX / 50`** tampil besar agar terbaca operator dari jarak 3–4 meter, disertai indikator *yaw* + panah arah anatomi peserta, *tilt*, *sway*, tombol **Selesaikan & Review Sekarang** (stop manual jika peserta berhenti lebih awal atau counter tertahan), dan tombol **Batalkan / Ulangi** (buang percobaan).
   - Tepat langkah ke-50: bunyi *"Selesai, berhenti dan buka mata"* → hasil langsung dikunci dan pindah ke layar Review.
4. **Review Hasil (Sebelum Simpan):**
   - Menampilkan kartu metrik lengkap, grafik *Yaw* & *Sway* terhadap waktu, indikator referensi klinis + *disclaimer*, dan kolom **Catatan Pemeriksa** opsional.
   - Dua tombol tegas: **Simpan Hasil** (menyimpan ke SQLite) atau **Buang & Ulangi Tes** (tidak mencemari database).
5. **Riwayat & Ekspor:**
   - Tabel daftar seluruh hasil tes dengan pencarian/filter berdasarkan NIM, Nama, atau Tanggal.
   - Klik satu baris untuk melihat ulang detail & grafik sesi tersebut (serta opsi hapus sesi yang keliru).
   - Tombol **Export CSV** dan **Export Excel (.xlsx)** yang menghasilkan tabel rapi siap diolah di Excel/SPSS (1 baris = 1 sesi tes lengkap dengan profil peserta + semua metrik + catatan).

---

## 7. Skema Database (SQLite — `data/fukuda.db`)

```sql
CREATE TABLE participants (
    nim TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    age INTEGER,
    gender TEXT,                   -- 'L' / 'P' / Lainnya
    height_cm REAL NOT NULL,
    created_at TEXT NOT NULL,      -- ISO-8601
    updated_at TEXT NOT NULL
);

CREATE TABLE test_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_nim TEXT NOT NULL REFERENCES participants(nim) ON DELETE CASCADE,
    tested_at TEXT NOT NULL,       -- ISO-8601
    sensor_mode TEXT NOT NULL,     -- 'camera_pose' | 'camera_aruco' | 'imu_6dof'
    completion_status TEXT NOT NULL, -- 'completed' | 'manual_stop'
    target_steps INTEGER NOT NULL DEFAULT 50,
    step_count INTEGER NOT NULL,
    duration_s REAL NOT NULL,
    cadence_spm REAL NOT NULL,
    final_yaw_deg REAL NOT NULL,
    max_abs_yaw_deg REAL NOT NULL,
    rotation_direction TEXT NOT NULL, -- 'Kiri' | 'Kanan' | 'Netral'
    clinical_flag TEXT NOT NULL,   -- 'Normal' | 'Deviasi Signifikan' | 'Tidak Lengkap'
    mean_tilt_deg REAL NOT NULL,   -- bertanda (bias arah kiri/kanan)
    mean_abs_tilt_deg REAL NOT NULL, -- absolut (ketidakstabilan rata-rata)
    max_abs_tilt_deg REAL NOT NULL,  -- absolut (puncak kemiringan)
    sway_range_cm REAL NOT NULL,
    sway_rms_cm REAL NOT NULL,
    est_lateral_shift_cm REAL,
    est_forward_shift_cm REAL,
    quality_notes TEXT,
    examiner_notes TEXT,
    timeseries_json TEXT NOT NULL  -- Array ringkas (~5-10 Hz): [{t, yaw, tilt, sway_cm, steps}, ...]
);
```

---

## 8. Strategi Packaging, Deployment & Update (Laptop Non-Dev)

### Struktur Folder Distribusi (`C:\FukudaFST\`)
```text
FukudaFST/
├── runtime/                 # Python 3.12 portabel + venv/site-packages lengkap (kirim 1x)
├── app/                     # Kode aplikasi + assets/ (audio .wav, model MediaPipe, PDF ArUco)
├── data/                    # Terpisah dari app/ agar aman saat update!
│   ├── fukuda.db            # Database SQLite
│   ├── exports/             # Hasil export CSV/Excel
│   └── logs/                # Log error untuk troubleshooting cepat
├── Mulai_Fukuda_FST.bat     # Launcher klik-ganda (menjalankan runtime\pythonw.exe app\main.py)
├── Debug_Fukuda_FST.bat     # Launcher dengan konsol jika perlu cek error
└── PANDUAN_PENGGUNA.txt     # Panduan ringkas setup kamera iPhone/webcam (jarak 2.5-3 m portrait / 3.5-4 m landscape), print ArUco, & cara update
```

### Alur Pengiriman & Update
1. **Rilis Pertama:** Developer menjalankan skrip `scripts/build_portable.ps1` untuk menghasilkan `FukudaFST-Full.zip` (~350 MB). Teman cukup ekstrak ke `C:\FukudaFST\` dan klik ganda `Mulai_Fukuda_FST.bat` (atau buat shortcut ke Desktop).
2. **Update / Hotfix Menjelang Demo:** Skrip menghasilkan `FukudaFST-Patch.zip` yang **hanya berisi folder `app/`** (`< 100 KB`), dikirim lewat WhatsApp. Teman cukup ekstrak/timpa folder `app/` — `runtime/` dan `data/fukuda.db` tidak tersentuh.

---

## 9. Rencana Bertahap (3 Minggu)

- **Minggu 1 (Fondasi & Core CV — Fokus 100% Fase 1):** Setup repo & environment Python 3.12 (`uv`), skema SQLite + CRUD NIM, struktur 5 layar PySide6 (termasuk viewport adaptif 16:9 & 9:16 + rotasi/un-mirror), `VisionWorker` + MediaPipe Pose, kalibrasi 3 detik, dan algoritma hitung 50 langkah beserta *cropped-body fallback*.
- **Minggu 2 (Metrik Lengkap, UX, & Distribusi Non-Dev):** Perhitungan metrik lengkap (*yaw* Pose + opsi ArUco 3D, *tilt* bertanda & absolut, *sway*, estimasi perpindahan), tombol Stop Manual + status `Tidak Lengkap`, audio aba-aba `.wav` offline, layar Review + grafik + Export CSV/Excel, skrip build paket portabel (menyertakan `bleak`/`pyserial` di `runtime/`), dan **uji coba langsung di laptop teman** (baik webcam laptop 3,5–4 m maupun iPhone DroidCam/Camo 2,5–3 m).
- **Minggu 3 (Stabilisasi & Rencana Terpisah Fase 2 Opsional):** Perbaikan hasil uji coba lapangan di ruang kelas + *dry run* demo. Jika pada titik ini Anda memutuskan membeli komponen **ESP32 + IMU 6-DOF**, penyusunan rencana & implementasi firmware + `Imu6DofProvider` dikerjakan sebagai tahap terpisah yang dikirim lewat patch `app/` (`< 100 KB`) tanpa mengganggu kestabilan Fase 1.

---

## 10. Hal yang Diserahkan ke Implementer (Left to the Builder)

- Pemilihan API spesifik MediaPipe Pose (`mp.tasks.vision.PoseLandmarker` vs `mp.solutions.pose`) dan tingkat kompleksitas model yang memberikan FPS paling lancar di CPU laptop standar tanpa GPU diskrit.
- Tuning numerik parameter *signal processing* (faktor smoothing EMA/cutoff *low-pass*, ambang *hysteresis* step detector, dan batas *visibility* pre-test check) berdasarkan pengujian video nyata.
- Pemilihan komponen grafik ringan di PySide6 (mis. `pyqtgraph` atau custom `QPainter` / `matplotlib`) untuk layar Review & Riwayat.
- Detail desain visual/QSS PySide6 selama alur 5 layar bersih, ramah non-dev, dan counter langkah terbaca dari jarak 2–3 meter.
- Pemilihan protokol transport spesifik untuk Fase 2 IMU (BLE via `bleak`, Wi-Fi UDP via hotspot lokal, atau serial) serta pilihan board/sensor 6-DOF spesifik yang tersedia di toko lokal Indonesia di bawah Rp200.000.
- Metode pembuatan file audio `.wav` Bahasa Indonesia saat *build/authoring* (mis. pra-generate via TTS offline/online sekali saja lalu dibundel sebagai file `.wav` statis di `app/assets/audio/`).
