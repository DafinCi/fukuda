# Dokumentasi Proyek — Fukuda Stepping Test (FST) Desktop

Dokumentasi ini menjelaskan arsitektur teknis, alur kerja klinis, kontrak koordinat, mekanisme kalibrasi & penghitungan langkah, skema data, serta strategi distribusi aplikasi **Fukuda Stepping Test (FST)** (Fase 1 — Full Software).

---

## 1. Gambaran Sistem & Tujuan

Aplikasi dirancang untuk membantu pengukuran **Fukuda Stepping Test** di lingkungan kuliah/klinik fisioterapi pada laptop Windows 64-bit secara **100% offline**:

- **Protokol FST:** Peserta berdiri menghadap kamera dengan dua lengan diluruskan ke depan dan mata tertutup, lalu berjalan di tempat sebanyak target langkah (default **50 langkah**).
- **Target Pengguna:** Pengembang mengelola kode & paket rilis di lingkungan `uv` Python 3.12, sementara operator/pengguna akhir (non-developer) menjalankan paket portabel langsung melalui klik ganda `Mulai_Fukuda_FST.bat`.
- **Ketahanan Demo:** Tidak bergantung koneksi internet (model MediaPipe, suara `.wav`, dan SQLite berjalan lokal), UI tidak membeku (*anti-freeze*), dan tersedia mekanisme stop manual apabila peserta berhenti lebih awal atau rotasi ekstrem menghalangi kamera.

---

## 2. Arsitektur Aplikasi & Concurrency

```text
+-------------------------------------------------------------------+
|                        Main UI Thread (PySide6)                   |
|  MainWindow -> [1.Peserta] [2.Persiapan] [3.Tes] [4.Review] [5.Riwayat]
|                     ^              ^            |                 |
|         QImage (<25 FPS)    LiveMetrics / Events|  Commands       |
+---------------------+--------------+------------+-----------------+
                      |              |            v
+---------------------+--------------+------------------------------+
|                     VisionWorker (QThread)                        |
|  CameraStream -> transform_frame(rot, mirror)                     |
|       -> OfflinePoseDetector (MediaPipe PoseLandmarker .task)     |
|       -> OrientationProvider (Pose / ArUco 3D)                    |
|       -> PreTestChecker / FSTSessionEngine                        |
+-------------------------------------------------------------------+
                      |                           |
                      v                           v
        SQLite (`data/fukuda.db`)     Exporter (`CSV UTF-8-SIG` / `.xlsx`)
```

### Komponen Utama
| Modul | Tanggung Jawab |
|---|---|
| [`app/config.py`](../app/config.py) | Resolusi direktori `app/` dan `data/` terpisah serta konstanta default (`target_steps=50`, `calibration_duration_s=3.0`, `auto_start_hold_s=3.0`, `auto_start_step_out_s=1.0`, `auto_start_stillness_ratio=0.04`, `yaw_neutral_deadzone_deg=5.0`, `yaw_clinical_threshold_deg=30.0`, `aruco_marker_size_m=0.14`, `enable_imu_ui=False`). |
| [`app/workers/vision_worker.py`](../app/workers/vision_worker.py) | Loop pembacaan kamera non-blocking pada `QThread`, transformasi orientasi frame, inferensi MediaPipe, *throttling* & *deep-copy* `QImage` (`<= 25 FPS`), integrasi `AutoStartTracker` saat `PRECHECK`, isolasi `sensor_mode` di worker thread agar pergantian mode saat tes berjalan tidak merusak kalibrasi, serta deteksi putus kamera (*consecutive read failures*). |
| [`app/core/auto_start.py`](../app/core/auto_start.py) | State machine opsional `AutoStartTracker` (`DISABLED \| ARMED \| COUNTDOWN \| DISARMED \| TRIGGERED`) untuk memverifikasi kesiapan pra-tes + posisi diam stabil 3 detik, tick beep `3-2-1`, dan pemulihan *step-out* `>= 1.0 s` anti infinite-loop. |
| [`app/sensors/`](../app/sensors/base.py) | Protokol `OrientationProvider` dengan implementasi `PoseOrientationProvider` (bahu 65% + pinggul 35% + EMA smoothing) dan `ArucoOrientationProvider` (`DICT_4X4_50`, ID `0`, `cv2.solvePnP` `SOLVEPNP_IPPE_SQUARE`, fallback otomatis ke Pose saat tertutup lengan). |
| [`app/core/camera.py`](../app/core/camera.py) | Penemuan kamera (`list_cameras`, prioritas `cv2.CAP_DSHOW` di Windows dengan fallback default) dan `transform_frame(frame_bgr, rotation_deg, mirror)` yang dijalankan **sebelum** deteksi Pose/ArUco. |
| [`app/core/pose_detector.py`](../app/core/pose_detector.py) | Pembungkus MediaPipe `PoseLandmarker` (`RunningMode.VIDEO`) dengan validasi keberadaan file `.task` lokal (`FileNotFoundError` bila tidak ada; tidak pernah mengunduh saat runtime). |
| [`app/core/precheck.py`](../app/core/precheck.py) | Memeriksa visibilitas 8 *landmark* inti (bahu, pinggul, lutut, pergelangan kaki), posisi tengah pinggul, skala tinggi tubuh di frame, kecerahan frame, serta visibilitas marker jika mode ArUco dipilih. |
| [`app/core/calibration.py`](../app/core/calibration.py) | Kalibrasi diam 3 detik memakai nilai median (minimal 5 frame valid) untuk menghitung `height_px`, `torso_px`, `leg_length_px`, `thigh_length_px`, `cm_per_px`, `baseline_hip_center_x`, `baseline_yaw_deg`, dan `baseline_tilt_deg`. |
| [`app/core/step_counter.py`](../app/core/step_counter.py) | Penghitung langkah kaki dengan normalisasi panjang tungkai, kompensasi skala maju/mundur berbasis `torso_px`, *hysteresis*, interval minimal antar langkah (`0.25 s`), alternasi kiri–kanan, dan fallback otomatis ke angkat lutut. |
| [`app/core/session_engine.py`](../app/core/session_engine.py) | State machine `IDLE -> PRECHECK -> CALIBRATING -> RUNNING -> REVIEW`, penguncian snapshot metrik tepat di langkah target, stop manual aman (termasuk `0` langkah / durasi `0.0 s`), serta downsampling `timeseries` `<= 5 Hz`. |
| [`app/audio/cue_player.py`](../app/audio/cue_player.py) | Pemutar 4 aba-aba `.wav` offline melalui `PySide6.QtMultimedia.QSoundEffect` dengan dukungan mute dan penanganan aman apabila driver audio tidak tersedia. |
| [`app/data/database.py`](../app/data/database.py) | Layer SQLite (`WAL` mode + `foreign_keys=ON`) dengan normalisasi NIM (`strip().upper()`) untuk mencegah duplikasi peserta akibat spasi/huruf besar-kecil. |
| [`app/data/exporter.py`](../app/data/exporter.py) | Ekspor **CSV (`utf-8-sig`)** dan **Excel (`.xlsx`)** 1 baris per sesi dengan sanitasi karakter awalan formula (`=`, `+`, `-`, `@`, `\t`, `\r`) pada kolom teks bebas. |

---

## 3. Kontrak Koordinat Anatomi & Metrik Klinis

### Kontrak Arah Anatomi Peserta
Seluruh provider orientasi (`PoseOrientationProvider`, `ArucoOrientationProvider`, maupun modul IMU Fase 2 nantinya), grafik, layar Review, dan ekspor menggunakan konvensi tanda yang identik berdasarkan **sisi anatomi peserta** (bukan kanan/kiri layar kamera):

| Parameter | Nilai Negatif (`< 0`) | Nilai Positif (`> 0`) |
|---|---|---|
| **Sudut Rotasi (`yaw_deg`)** | Berputar ke **Kiri** anatomi peserta | Berputar ke **Kanan** anatomi peserta |
| **Kemiringan Frontal (`tilt_deg`)** | Condong ke **Kiri** anatomi peserta | Condong ke **Kanan** anatomi peserta |
| **Pergeseran Lateral (`est_lateral_shift_cm`)** | Bergeser ke **Kiri** anatomi peserta | Bergeser ke **Kanan** anatomi peserta |

### Aturan Klasifikasi & Metrik yang Disimpan
- **Arah Rotasi (`rotation_direction`):** `'Netral'` jika `|final_yaw_deg| < 5.0°`, `'Kiri'` jika `<= -5.0°`, `'Kanan'` jika `>= 5.0°`.
- **Status Klinis Referensi (`clinical_flag`):**
  - `'Tidak Lengkap'`: apabila `step_count < target_steps` (mis. berhenti manual lebih awal).
  - `'Deviasi Signifikan'`: apabila `step_count >= target_steps` dan `|final_yaw_deg| >= 30.0°`.
  - `'Normal'`: apabila `step_count >= target_steps` dan `|final_yaw_deg| < 30.0°`.
- **Ringkasan Kemiringan (*Tilt*):** Menyimpan tiga angka sekaligus — `mean_tilt_deg` (bertanda, menunjukkan arah condong rata-rata), `mean_abs_tilt_deg` (absolut, rata-rata besar goyangan), dan `max_abs_tilt_deg` (absolut, puncak kemiringan).
- **Goyangan & Pergeseran:** `sway_range_cm`, `sway_rms_cm`, serta `est_lateral_shift_cm` dan `est_forward_shift_cm` yang secara eksplisit dilabeli **"Estimasi"**.

---

## 4. Kalibrasi Adaptif & Penghitungan Langkah

1. **Kalibrasi 3 Detik (`CalibrationEngine`):**
   - Peserta berdiri tegak di titik awal selama 3 detik dengan dua lengan lurus ke depan.
   - Menggunakan **median** landmark valid (`>= 5` frame) untuk menghitung faktor konversi piksel ke cm (`cm_per_px = participant_height_cm / height_px`) serta baseline panjang tungkai (`leg_length_px`) dan paha (`thigh_length_px`).
   - Saat kalibrasi selesai, `VisionWorker` langsung menerapkan `provider.set_zero_offset(baseline_yaw_deg, baseline_tilt_deg)` sehingga sudut nol berada tepat pada posisi awal peserta.
2. **Deteksi 50 Langkah & Ketahanan Kondisi Kelas (`StepCounter`):**
   - **Kompensasi Skala Maju/Mundur:** Saat peserta bergerak maju menuju kamera selama FST, tinggi tubuh di layar membesar. `StepCounter` menghitung rasio `current_torso_px / baseline.torso_px` (dibatasi pada rentang `[0.5, 2.0]`) untuk menskalakan panjang referensi tungkai sehingga langkah tetap akurat meski peserta bergeser maju 30–80 cm.
   - **Hysteresis & Alternasi:** Menggunakan ambang angkat dan turun berbeda (`0.12 / 0.05` untuk pergelangan kaki) serta jeda minimal `0.25 s` antar langkah agar getaran kamera atau noise pose tidak terhitung ganda, dengan pemulihan otomatis apabila satu kaki sempat tertutup `> 1.2 s`.
   - **Cropped-Body Knee Fallback:** Apabila peserta maju terlalu dekat sehingga mata kaki keluar dari batas bawah kamera, deteksi otomatis beralih ke angkat lutut terhadap `thigh_length_px` (`0.15 / 0.06`) dan mencatat informasi tersebut ke `quality_notes`.

---

## 5. Alur Pengguna 5 Layar (`MainWindow`)

1. **`1. Peserta` (`ParticipantScreen`):** Input & cek **NIM** (otomatis dinormalisasi `strip().upper()`). Jika NIM sudah terdaftar, profil terisi otomatis beserta jumlah riwayat tes; jika baru, isi Nama, Usia (opsional), Jenis Kelamin, dan **Tinggi Badan (`50–250 cm`)**.
2. **`2. Persiapan` (`PrepScreen`):** Pilih perangkat kamera + tombol `Refresh Kamera` (aman terhadap DirectShow karena worker dihentikan sementara saat probing), atur `Rotasi` (`0°/90°/180°/270°`) dan `Mirror/Flip`, pilih mode sensor (`Kamera Pose` / `Kamera + ArUco`), pilih **Mode Mulai Kalibrasi** (`Manual (Klik Tombol)` sebagai default, atau `Otomatis (Tahan Diam 3 Detik)` untuk uji coba sendirian dengan overlay countdown + beep tiap detik), dan verifikasi 5 lampu indikator kesiapan (tersedia `Mode Darurat` yang menonaktifkan pemicu otomatis). Setelah gagal kalibrasi, batal, atau buang hasil, auto-start otomatis dijeda hingga peserta melangkah keluar frame `≥ 1 detik` atau menekan `Aktifkan Auto-Start Lagi`. Tombol `Mulai Kalibrasi` tetap dapat diklik manual kapan saja.
3. **`3. Tes FST` (`TestScreen`):** Hitung mundur kalibrasi 3 detik → aba-aba mulai → tampilan counter besar `XX / 50` agar terbaca dari jarak 3–4 meter + indikator arah anatomi & nilai live `Yaw`, `Tilt`, `Sway`. Tersedia tombol **`Selesaikan & Review Sekarang`** (stop manual) dan **`Batalkan / Ulangi`**.
4. **`4. Review` (`ReviewScreen`):** Menampilkan seluruh kartu metrik, status referensi klinis + disclaimer non-diagnostik, grafik `Yaw (°)` & `Sway (cm)` terhadap waktu (`MetricsChart`), kolom `Catatan Pemeriksa`, serta pilihan **`Simpan Hasil`** (terikat pada peserta yang melakukan tes meskipun operator sempat mengecek peserta lain) atau **`Buang & Ulangi Tes`**.
5. **`5. Riwayat` (`HistoryScreen`):** Pencarian berdasarkan NIM/Nama & filter tanggal, tabel riwayat, pratinjau grafik sesi terpilih, hapus sesi dengan konfirmasi, serta tombol **`Export CSV`** dan **`Export Excel (.xlsx)`** (otomatis tersimpan ke `data/exports/`).

Dialog **Pengaturan** di bilah atas memungkinkan perubahan `target_steps` (1–500, default 50) dan toggle mute audio aba-aba.

---

## 6. Skema Database SQLite (`data/fukuda.db`)

- **`participants`:** `nim` (`TEXT PRIMARY KEY`), `full_name` (`TEXT NOT NULL`), `age` (`INTEGER`), `gender` (`TEXT`), `height_cm` (`REAL NOT NULL`), `created_at` (`TEXT NOT NULL`), `updated_at` (`TEXT NOT NULL`).
- **`test_sessions`:** `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`), `participant_nim` (`REFERENCES participants(nim) ON DELETE CASCADE`), `tested_at`, `sensor_mode`, `completion_status` (`'completed'` | `'manual_stop'`), `target_steps`, `step_count`, `duration_s`, `cadence_spm`, `final_yaw_deg`, `max_abs_yaw_deg`, `rotation_direction`, `clinical_flag`, `mean_tilt_deg`, `mean_abs_tilt_deg`, `max_abs_tilt_deg`, `sway_range_cm`, `sway_rms_cm`, `est_lateral_shift_cm`, `est_forward_shift_cm`, `quality_notes`, `examiner_notes`, `timeseries_json`.

---

## 7. Aset Offline, Packaging Portabel & Kesiapan Fase 2 (IMU)

### Aset Offline (`app/assets/`)
- **Model Pose:** `app/assets/models/pose_landmarker_full.task` (~9,4 MB).
- **Marker ArUco:** `app/assets/aruco_marker_14cm.pdf` (A4 dengan kotak marker `DICT_4X4_50` ID `0` berukuran tepat `140 × 140 mm` dan garis verifikasi `5,0 cm`).
- **Aba-aba Suara Bahasa Indonesia & Beep:** 5 file WAV PCM 22050 Hz mono di `app/assets/audio/`:
  - `kalibrasi.wav` — *"Berdiri tegak, luruskan tangan ke depan, tahan tiga detik."*
  - `mulai.wav` — *"Tutup mata. Tiga, dua, satu, mulai!"*
  - `setengah.wav` — *"Setengah target langkah tercapai."*
  - `selesai.wav` — *"Selesai! Berhenti dan buka mata."*
  - `siap_beep.wav` — Beep pendek 880 Hz (~120 ms) per detik saat countdown mode auto-start (`3`, `2`, `1`). (Bila patch kode `< 100 KB` diterapkan pada instalasi lama sebelum `siap_beep.wav` ada, aplikasi tetap berjalan normal tanpa error dengan countdown visual.)

### Strategi Distribusi Portabel (`scripts/build_portable.ps1`)
| Paket | Isi | Ukuran Perkiraan | Kegunaan |
|---|---|---|---|
| `dist/FukudaFST-Full.zip` | `FukudaFST/` (`runtime/` Python 3.12 relocatable tanpa `pyvenv.cfg` + `app/` + folder `data/` kosong + `Mulai_Fukuda_FST.bat` + `Debug_Fukuda_FST.bat` + `PANDUAN_PENGGUNA.txt`) | ~385 MB | Pengiriman 1× pertama kali ke laptop non-developer. |
| `dist/FukudaFST-Patch.zip` | `app/` (kode `.py` saja secara default; tambahkan `-IncludeAssets` jika aset ikut berubah) | ~64 KB (`< 100 KB`) | Update kode cepat (mis. via WhatsApp) dengan menimpa ke `C:\FukudaFST\` tanpa menyentuh `data/fukuda.db` maupun `runtime/`. |

### Kesiapan Fase 2 (Hardware IMU 6-DOF Opsional)
- Seluruh konsumsi orientasi sudah terisolasi melalui antarmuka `OrientationProvider` di [`app/sensors/base.py`](../app/sensors/base.py).
- Library `bleak` dan `pyserial` sudah dibundel di dalam `pyproject.toml` dan `runtime/` portabel, sementara kontrol UI IMU disembunyikan oleh flag `AppConfig.enable_imu_ui = False`. Apabila modul **ESP32 + IMU 6-DOF** (non-magnetometer agar kebal logam meja/kursi kelas) ditambahkan di tahap selanjutnya, implementasi baru dapat dikirim hanya melalui `FukudaFST-Patch.zip`.
