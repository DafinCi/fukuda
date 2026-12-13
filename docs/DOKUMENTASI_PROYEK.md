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
| [`app/config.py`](../app/config.py) | Resolusi direktori `app/` dan `data/` terpisah serta konstanta default (`target_steps=50`, `calibration_duration_s=3.0`, `start_countdown_duration_s=6.0`, `lens_profile='auto'`, `step_sensitivity='standard'`, `auto_start_hold_s=3.0`, `auto_start_step_out_s=1.0`, `auto_start_stillness_ratio=0.04`, `yaw_neutral_deadzone_deg=5.0`, `yaw_clinical_threshold_deg=30.0`, `aruco_marker_size_m=0.14`, `enable_imu_ui=False`). |
| [`app/workers/vision_worker.py`](../app/workers/vision_worker.py) | Loop pembacaan kamera non-blocking pada `QThread`, transformasi orientasi frame, inferensi MediaPipe + `pose_world_landmarks`, *throttling* & *deep-copy* `QImage` (`<= 25 FPS`), integrasi `AutoStartTracker` saat `PRECHECK`, dua fase kalibrasi (`CALIBRATING` → `READY_COUNTDOWN`), dukungan profil lensa (`auto`/`webcam`/`phone`) & sensitivitas langkah (`standard`/`low_lift`), serta timeout aman `stop_worker() -> bool`. |
| [`app/core/auto_start.py`](../app/core/auto_start.py) | State machine opsional `AutoStartTracker` (`DISABLED \| ARMED \| COUNTDOWN \| DISARMED \| TRIGGERED`) untuk kesiapan pra-tes, pengukuran stillness isotropik berbasis jarak Euclidean piksel, dan deteksi keluar-frame torso sejati untuk pemulihan `DISARMED`. |
| [`app/sensors/`](../app/sensors/base.py) | Protokol `OrientationProvider` dengan `PoseOrientationProvider` (bahu 3D `world_landmarks` + fallback terproyeksi), `ArucoOrientationProvider` (`DICT_4X4_50`, ID `0`, `cv2.solvePnP` + `SOLVEPNP_ITERATIVE` fallback, anti-flip margin + latch guard, profil lensa, deteksi mirror & orientasi `rotated`, pemilihan marker terdekat torso), serta zero-offset dual sinkron. |
| [`app/core/camera.py`](../app/core/camera.py) | Penemuan kamera (`list_cameras`, prioritas `cv2.CAP_DSHOW` di Windows), penguncian resolusi `1280x720` (`MJPG`) di `CameraStream.open()`, dan `transform_frame(frame_bgr, rotation_deg, mirror)`. |
| [`app/core/pose_detector.py`](../app/core/pose_detector.py) | Pembungkus MediaPipe `PoseLandmarker` (`RunningMode.VIDEO`) mengekstrak landmark 2D & `pose_world_landmarks` 3D lokal tanpa akses internet. |
| [`app/core/precheck.py`](../app/core/precheck.py) | Memeriksa visibilitas wajib bahu–mata kaki + minimal 1 landmark kepala, batas skala teradaptasi rasio aspek `16:9` vs `9:16`, pencahayaan pada ROI torso (*anti-backlight*), serta diagnosis ArUco (`mirrored`, `wrong_id`, `rotated`). |
| [`app/core/calibration.py`](../app/core/calibration.py) | Kalibrasi diam 3 detik memakai median (`>= 5` frame valid), proporsi antropometrik terstandar (`0.897`/`0.876`), `circular_mean_deg` untuk sudut, dan jarak kamera dinamis (`baseline_distance_cm`) via pin-hole atau PnP ArUco. |
| [`app/core/step_counter.py`](../app/core/step_counter.py) | Penghitung langkah kaki dengan kompensasi skala maju/mundur, pilihan sensitivitas `standard` (`0.075 / 0.030`) vs `low_lift` (`0.052 / 0.020`), fiksasi fast-step latch, debounce perpindahan lutut/mata kaki 3 frame, dan pelacakan oklusi per kaki (`0.95 s`). |
| [`app/core/clinical_criteria.py`](../app/core/clinical_criteria.py) | Standar medis adaptif (50 langkah: `≤ 30°`, `< 50 cm`; 100 langkah: `≤ 45°`, `< 100 cm`), radius perpindahan 2D, klasifikasi 4 status klinis, normalisasi protokol, dan generator narasi dual-audience (`interpret_test_summary`). |
| [`app/core/session_engine.py`](../app/core/session_engine.py) | State machine `IDLE -> PRECHECK -> CALIBRATING -> READY_COUNTDOWN -> RUNNING -> REVIEW`, *phase unwrapping* sudut yaw, `est_lateral_shift_cm` & `est_forward_shift_cm` perspekif dinamis, `sway` OLS detrended, dan penguncian metrik 2-step landing median tepat di langkah target. |
| [`app/audio/cue_player.py`](../app/audio/cue_player.py) | Pemutar 6 file `.wav` offline (`kalibrasi`, `mulai`, `setengah`, `selesai`, `siap_beep`, `gagal`) melalui `PySide6.QtMultimedia.QSoundEffect` (*lazy-loaded* pasca first-paint) dengan dukungan mute. |
| [`app/data/database.py`](../app/data/database.py) | Layer SQLite (`WAL` mode + `foreign_keys=ON`) dengan kolom snapshot (`participant_name_snapshot`, `participant_age_snapshot`, `participant_gender_snapshot`, `participant_height_cm_snapshot`) dan migrasi/backfill otomatis. |
| [`app/data/settings_store.py`](../app/data/settings_store.py) | Persistensi atomik preferensi operator (`UserSettings`: kamera, rotasi, un-mirror, preview mirror, sensor, profil lensa, auto-start, target langkah, mute, sensitivitas langkah) di `data/settings.json`. |
| [`app/data/exporter.py`](../app/data/exporter.py) | Ekspor **CSV (`utf-8-sig`)** dan **Excel (`.xlsx` 3 tab: `Data FST`, `Data SPSS`, `Keterangan`)** dengan label Indonesia, numeric `NIM` aman tanpa tanda petik visual, dan sanitasi formula Excel (`=`, `+`, `-`, `@`). |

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
- **Ambang Protokol Baku (`resolve_clinical_thresholds`):**
  - **50 Langkah (Standar):** Batas rotasi `30,0°`, batas pergeseran 2D `50,0 cm`.
  - **100 Langkah (Lanjutan):** Batas rotasi `45,0°`, batas pergeseran 2D `100,0 cm`.
- **Jarak Pergeseran Total 2D:** `sqrt(est_lateral_shift_cm^2 + est_forward_shift_cm^2)` (dengan catatan geser maju adalah estimasi kamera tunggal).
- **Status Klinis Referensi (`clinical_flag` & kode SPSS `clinical_flag_code`):**
  - `'Tidak Lengkap'` (`0`): apabila `step_count < target_steps` (mis. berhenti manual lebih awal).
  - `'Normal'` (`1`): apabila selesai penuh, `|final_yaw_deg| < batas_yaw`, dan `total_displacement_cm < batas_geser`.
  - `'Deviasi Signifikan'` (`2`): apabila selesai penuh dan `|final_yaw_deg| >= batas_yaw` (baik disertai geser berlebih maupun tidak).
  - `'Perlu Perhatian (Pergeseran)'` (`3`): apabila selesai penuh, `|final_yaw_deg| < batas_yaw`, tetapi `total_displacement_cm >= batas_geser`.
- **Status Pergeseran Terpisah (`displacement_flag` & kode SPSS `displacement_flag_code`):** `0 = Tidak Lengkap`, `1 = Normal`, `2 = Perlu Perhatian`. Data historis di SQLite tetap dipertahankan apa adanya (*immutable*) saat dibaca di `5. Riwayat` maupun diekspor.
- **Ringkasan Kemiringan (*Tilt*):** Menyimpan tiga angka sekaligus — `mean_tilt_deg` (bertanda, menunjukkan arah condong rata-rata), `mean_abs_tilt_deg` (absolut, rata-rata besar goyangan), dan `max_abs_tilt_deg` (absolut, puncak kemiringan).
- **Goyangan & Pergeseran:** `sway_range_cm`, `sway_rms_cm`, serta `est_lateral_shift_cm` dan `est_forward_shift_cm` yang secara eksplisit dilabeli **"Estimasi"**.

---

## 4. Kalibrasi Adaptif & Penghitungan Langkah

1. **Kalibrasi 3 Detik (`CalibrationEngine`):**
   - Peserta berdiri tegak di titik awal selama 3 detik dengan dua lengan lurus ke depan.
   - Menggunakan **median** landmark valid (`>= 5` frame) serta proporsi antropometrik terstandar (`0.897` untuk `16:9` / `0.876` untuk `9:16`) untuk menghitung tinggi utuh `height_px` dan faktor konversi piksel ke cm (`cm_per_px = participant_height_cm / height_px`), `baseline_distance_cm`, serta baseline panjang tungkai (`leg_length_px`) dan paha (`thigh_length_px`).
   - Saat kalibrasi selesai, `VisionWorker` langsung menerapkan `set_zero_offset(baseline_yaw_deg, baseline_tilt_deg)` secara terpisah pada `PoseOrientationProvider` maupun `ArucoOrientationProvider` sehingga sudut nol berada tepat pada posisi awal peserta dan mode fallback tetap akurat.
2. **Deteksi 50 Langkah & Ketahanan Kondisi Kelas (`StepCounter`):**
   - **Kompensasi Skala Maju/Mundur:** Saat peserta bergerak maju menuju kamera selama FST, tinggi tubuh di layar membesar. `StepCounter` menghitung rasio `current_torso_px / baseline.torso_px` (dibatasi pada rentang `[0.5, 2.0]`) untuk menskalakan panjang referensi tungkai sehingga langkah tetap akurat meski peserta bergeser maju 30–80 cm.
   - **Hysteresis & Alternasi:** Menggunakan ambang angkat dan turun berbeda (`0.075 / 0.030` pada profil `standard` ~6,5 cm, atau `0.052 / 0.020` pada profil `low_lift` ~4,5 cm) serta jeda minimal `0.25 s` antar langkah agar getaran kamera atau noise pose tidak terhitung ganda, dengan pemulihan oklusi per sisi (`0.95 s`).
   - **Cropped-Body Knee Fallback:** Apabila peserta maju terlalu dekat sehingga mata kaki keluar dari batas bawah kamera, deteksi otomatis beralih dengan *debounce* 3 frame ke angkat lutut terhadap `thigh_length_px` (`0.080 / 0.035` pada `standard`, `0.055 / 0.022` pada `low_lift`) dan mencatat informasi tersebut ke `quality_notes`.

---

## 5. Alur Pengguna 5 Layar (`MainWindow`)

1. **`1. Peserta` (`ParticipantScreen`):** Input & cek **NIM** (otomatis dinormalisasi `strip().upper()`). Jika NIM sudah terdaftar, profil terisi otomatis beserta jumlah riwayat tes; jika baru, isi Nama, Usia (opsional), Jenis Kelamin, dan **Tinggi Badan (`50–250 cm`)**.
2. **`2. Persiapan` (`PrepScreen`):** Pilih perangkat kamera + tombol `Refresh Kamera` (dilindungi `_camera_probing` agar worker tidak menyala prematur saat probing DirectShow), atur `Rotasi` (`0°/90°/180°/270°`), pisahkan **`Koreksi Input Kamera Depan Terbalik (Un-Mirror Sensor)`** (komputasi CV) dan **`Tampilan Layar Seperti Cermin (Hanya Visual)`** (preview VideoCanvas), pilih mode sensor (`Kamera Pose` / `Kamera + ArUco`), pilih **Mode Mulai Kalibrasi** (`Manual` atau `Otomatis`), dan verifikasi 5 lampu indikator kesiapan (termasuk diagnosis `Terbalik`, `Salah ID`, `Miring / Terbalik`, dan `Mode Darurat`). Sticky tombol `Mulai Kalibrasi` berada di luar area gulir agar selalu terlihat pada layar `1366×768` (`125% DPI`).
3. **`3. Tes FST` (`TestScreen`):** Kalibrasi dua fase — 3 detik mata terbuka untuk baseline (`KALIBRASI DIAM — Mata tetap terbuka...`) dilanjutkan fase `READY_COUNTDOWN` (`TUTUP MATA — ...`) setelah aba-aba *Mulai* diputar hingga *beep* tanda langkah dimulai; menampilkan counter besar `XX / target`, info batas protokol aktif (`30°/50 cm` atau `45°/100 cm`), arah anatomi & nilai live (`Yaw`, `Tilt`, `Sway`, `Durasi`). Tombol `Batalkan / Ulangi` meminta konfirmasi bila tes berjalan atau sudah merekam langkah.
4. **`4. Review` (`ReviewScreen`):** Menampilkan banner interpretasi bahasa manusia + disclaimer, 1 baris 4 kartu metrik utama dengan badge batas normal & tooltip, komponen tab `ResultVisualizationTabs` (**Tab 1: `Peta Lantai Fukuda`**, **Tab 2: `Grafik Waktu (Yaw & Sway)`**, **Tab 3: `Rincian Klinis`**), `Catatan Pemeriksa`, serta 3 opsi simpan (`Simpan & Peserta Baru`, `Simpan & Ulangi Peserta Ini`, `Simpan & Lihat Riwayat`) atau `Buang & Ulangi Tes` (dengan dialog konfirmasi).
5. **`5. Riwayat` (`HistoryScreen`):** Pencarian NIM/Nama & filter tanggal dengan label dinamis jumlah sesi pada tombol ekspor saat terfilter, banner interpretasi historis (tanpa mengubah `clinical_flag` lama di DB) + `ResultVisualizationTabs`, hapus sesi, serta ekspor **`Export CSV`** dan **`Export Excel (.xlsx)`** ke `data/exports/`.

Dialog **Pengaturan** di bilah atas mengunci **Protokol Tes FST** ke 2 standar medis (**50 Langkah** atau **100 Langkah**), **Sensitivitas Langkah** (`standard` / `low_lift`), **Profil Lensa ArUco** (`auto` / `webcam` / `phone`), dan mute audio, dengan seluruh preferensi tersimpan otomatis ke `data/settings.json`.

---

## 6. Skema Database SQLite (`data/fukuda.db`)

- **`participants`:** `nim` (`TEXT PRIMARY KEY`), `full_name` (`TEXT NOT NULL`), `age` (`INTEGER`), `gender` (`TEXT`), `height_cm` (`REAL NOT NULL`), `created_at` (`TEXT NOT NULL`), `updated_at` (`TEXT NOT NULL`).
- **`test_sessions`:** `id` (`INTEGER PRIMARY KEY AUTOINCREMENT`), `participant_nim` (`REFERENCES participants(nim) ON DELETE CASCADE`), `participant_name_snapshot`, `participant_age_snapshot`, `participant_gender_snapshot`, `participant_height_cm_snapshot`, `tested_at`, `sensor_mode`, `completion_status` (`'completed'` | `'manual_stop'`), `target_steps`, `step_count`, `duration_s`, `cadence_spm`, `final_yaw_deg`, `max_abs_yaw_deg`, `rotation_direction`, `clinical_flag`, `mean_tilt_deg`, `mean_abs_tilt_deg`, `max_abs_tilt_deg`, `sway_range_cm`, `sway_rms_cm`, `est_lateral_shift_cm`, `est_forward_shift_cm`, `quality_notes`, `examiner_notes`, `timeseries_json`.

---

## 7. Aset Offline, Packaging Portabel & Kesiapan Fase 2 (IMU)

### Aset Offline (`app/assets/`)
- **Model Pose:** `app/assets/models/pose_landmarker_full.task` (~9,4 MB).
- **Marker ArUco:** `app/assets/aruco_marker_14cm.pdf` (A4 dengan kotak marker `DICT_4X4_50` ID `0` berukuran tepat `140 × 140 mm`, penanda arah **`▲ ATAS ▲`** di dalam garis potong agar orientasi tegak tidak tertukar, dan penggaris verifikasi `5,0 cm`).
- **Aba-aba Suara Bahasa Indonesia & Beep:** 6 file WAV PCM 22050 Hz mono di `app/assets/audio/`:
  - `kalibrasi.wav` — *"Kalibrasi tiga detik, tetap diam."*
  - `mulai.wav` — *"Tutup mata. Tiga, dua, satu, mulai!"*
  - `setengah.wav` — *"Setengah target langkah tercapai."*
  - `selesai.wav` — *"Selesai! Berhenti dan buka mata."*
  - `siap_beep.wav` — Beep pendek 880 Hz (~120 ms) per detik saat countdown mode auto-start (`3`, `2`, `1`).
  - `gagal.wav` — *"Tes terhenti, silakan buka mata."* (sinyal suara saat kalibrasi gagal atau kamera terputus ketika tes terkunci).

### Strategi Distribusi Portabel (`scripts/build_portable.ps1`)
| Paket | Isi | Ukuran Perkiraan | Kegunaan |
|---|---|---|---|
| `dist/FukudaFST-Full.zip` | `FukudaFST/` (`runtime/` Python 3.12 relocatable tanpa `pyvenv.cfg` + `app/` + folder `data/` kosong + `Mulai_Fukuda_FST.bat` + `Debug_Fukuda_FST.bat` + `PANDUAN_PENGGUNA.txt`) | ~385 MB | Pengiriman 1× pertama kali ke laptop non-developer. |
| `dist/FukudaFST-Patch.zip` | `app/` (kode `.py` saja secara default; tambahkan `-IncludeAssets` jika aset ikut berubah) | ~64 KB (`< 100 KB`) | Update kode cepat (mis. via WhatsApp) dengan menimpa ke `C:\FukudaFST\` tanpa menyentuh `data/fukuda.db` maupun `runtime/`. |

### Kesiapan Fase 2 (Hardware IMU 6-DOF Opsional)
- Seluruh konsumsi orientasi sudah terisolasi melalui antarmuka `OrientationProvider` di [`app/sensors/base.py`](../app/sensors/base.py).
- Library `bleak` dan `pyserial` sudah dibundel di dalam `pyproject.toml` dan `runtime/` portabel, sementara kontrol UI IMU disembunyikan oleh flag `AppConfig.enable_imu_ui = False`. Apabila modul **ESP32 + IMU 6-DOF** (non-magnetometer agar kebal logam meja/kursi kelas) ditambahkan di tahap selanjutnya, implementasi baru dapat dikirim hanya melalui `FukudaFST-Patch.zip`.
