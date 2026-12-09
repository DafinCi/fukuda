# Desain Sistem: Remediasi Menyeluruh Hasil Audit Matematika, ArUco 3D, Audio-State, Data SPSS, & UX Klinik

**Tanggal:** 2026-12-09  
**Status:** Disetujui melalui `/grill-me` (Pendekatan A — 3 Gelombang Terisolasi)  
**Dokumen Acuan Audit:** [2026-12-08-audit-matematika-aruco-ux.md](file:///c:/projects/fukuda/docs/audit/2026-12-08-audit-matematika-aruco-ux.md)  
**Ukuran Pekerjaan:** Proyek Penuh (3 Gelombang / 9 Task)

---

## 1. Tujuan & Konteks (Intent & Why)

Berdasarkan audit teknis, matematis, Computer Vision, dan UX pada `2026-12-08`, aplikasi **Fukuda Stepping Test (FST)** sudah memiliki arsitektur dasar *100% offline* yang solid, namun masih menyimpan **24 temuan (`5 Kritis`, `8 Tinggi`, `7 Sedang`, `4 Rendah`)** yang berisiko:
1. Membalik tanda arah klinis **Kiri ↔ Kanan** secara diam-diam (akibat *pose-flip* planar `SOLVEPNP_IPPE_SQUARE`, penyatuan *visual mirror* dengan *CV un-mirror*, dan *wrap-around* sudut melewati `±180°`).
2. Menimbulkan lonjakan sudut (*yaw jump* hingga `27,8°`), *dead-end loop* kalibrasi saat kepala terpotong padahal lampu pra-tes hijau, serta kegagalan deteksi ArUco akibat resolusi kamera default DirectShow `640×480` dan oklusi lengan lurus di depan dada.
3. Mendistorsi metrik penelitian (`duration_s` `+22%`, `cadence_spm` `-18%`, `sway_cm` `+56%` + *phantom lateral shift* `17,8 cm`, langkah rendah/menyamping `90°` tidak terhitung, mutasi retroaktif tinggi/usia riwayat peserta, dan tabrakan tampilan pada laptop `1366×768` @ `125%` DPI).

Dokumen ini mengunci spesifikasi teknis lengkap untuk memperbaiki seluruh temuan tersebut sebelum pengambilan data resmi dan demo mata kuliah **Prodi Fisioterapi** dimulai.

---

## 2. Goals, Non-Goals, & Anti-Goals

### Goals
1. **Akurasi Tanda & Sudut Orientasi Klinis Tanpa Flip/Jump:** Menjamin konvensi tanda `< 0` Kiri anatomi dan `> 0` Kanan anatomi bebas dari *IPPE pose-flip*, bebas dari jebakan tombol cermin visual, mendukung putaran kumulatif melewati `±180°` (*phase-unwrapping*), memiliki satu filter EMA terpadu dengan `zero_offset` terpisah antara ArUco dan Pose, serta mengunci metrik akhir pada median 1 siklus dua langkah terakhir hingga kaki ke-50 menapak.
2. **Akurasi Biomekanika Skala, Perspektif 3D, Sway, & Langkah:** Mengoreksi skala antropometri `cm_per_px` (`0,897 H` / `0,876 H`), mengkompensasi perspektif sinar pusat optik pada geser samping & maju, memisahkan *detrended postural sway* (`Sway Rentang & RMS`) dari perpindahan posisi bersih (`Estimasi Geser Samping`), serta menjadikan `StepCounter` andal pada langkah santai (`~6,5 cm`), langkah lansia (`~4,5 cm`), langkah cepat, maupun saat rotasi menyamping `~90°`.
3. **Sinkronisasi Utuh Pra-Tes, Audio Offline, & State Machine:** Menyelaraskan syarat head-landmark `PreTestChecker` dengan `CalibrationEngine`, menyesuaikan batas skala portrait `9:16` (`2,0–2,7 m`) & profil FOV lensa, memisahkan fase `CALIBRATING` (mata terbuka, `kalibrasi.wav` `< 2,5 dtk`) dari fase `READY_COUNTDOWN` (`mulai.wav` *"Tutup mata... mulai!"*) sebelum stopwatch `RUNNING` berjalan, serta menambahkan peringatan suara `gagal.wav` saat gagal/putus kamera.
4. **Integritas Data Longitudinal & Ekspor Siap Excel + IBM SPSS:** Menyimpan *snapshot* profil peserta per sesi di `test_sessions`, mengamankan CSV (termasuk `NIM`) dari injeksi formula tanpa mengotori sel teks `.xlsx` dengan karakter `'`, dan mengekspor `.xlsx` 3-tab (`Data FST`, `Data SPSS`, `Keterangan`).
5. **Ergonomi Klinik `1366×768` (`125%` DPI) & Pengujian Multi-Trial:** Menjadikan tombol `Mulai Kalibrasi` *sticky* tanpa tertutup scroll/taskbar, menyimpan setelan kamera ke `data/settings.json`, memberi konfirmasi pada tombol `Batalkan`/`Buang`, menyediakan 3 aksi simpan di layar Review, dan membangun ulang `FukudaFST-Full.zip` serta `FukudaFST-Patch.zip` (`< 100 KB`).

### Non-Goals
- **Tidak mengekspor deret waktu (`timeseries` 5 Hz) ke file eksternal:** Pemilik proyek memutuskan ringkasan 1 baris per sesi pada `Data FST` & `Data SPSS` sudah mencukupi.
- **Tidak mengubah kriteria `clinical_flag` menjadi bergantung pada `est_forward_shift_cm`:** Klasifikasi referensi tetap `50 langkah` default, deadzone `|yaw| < 5,0° = Netral`, dan `|final_yaw_deg| >= 30,0° = Deviasi Signifikan`.
- **Tidak mengimplementasikan hardware IMU Fase 2 pada proyek ini:** Tetap menjaga kompatibilitas protokol `OrientationProvider`.

### Anti-Goals
- Merusak *lazy-loading* startup (`mediapipe`, `cv2`, `openpyxl`, dan `PySide6.QtMultimedia` dilarang terimpor sebelum *first paint* `MainWindow`).
- Membengkakkan ukuran `dist/FukudaFST-Patch.zip` (kode `.py` saja) melewati batas `< 100 KB` (`102.400 byte`).
- Membiarkan pengguna salah mencentang cermin pratinjau sehingga membalik arah Kiri/Kanan klinis di database.
- Membekukan GUI thread atau memicu tabrakan *handle* kamera DirectShow saat probing kamera berjalan di latar belakang.

---

## 3. Batasan Global (Constraints)

- **Lingkungan & Runtime:** Windows 10/11 64-bit, Python `>=3.12,<3.13` dikelola dengan `uv`, tanpa dependensi paket pihak ketiga baru di luar `pyproject.toml` saat ini.
- **100% Offline:** Seluruh model AI, audio `.wav`, PDF marker ArUco, SQLite, dan ekspor berjalan tanpa jaringan internet.
- **Resolusi Target Minimum UI:** Harus muat penuh dan seluruh tombol utama dapat diklik tanpa tertutup taskbar pada layar laptop `1366×768` dengan Windows Display Scaling `100%` (`1366×720` efektif) maupun `125%` (`1093×566` efektif) → `MainWindow.setMinimumSize(920, 540)`.
- **Batas Ukuran Patch:** `FukudaFST-Patch.zip` (hanya `.py` di `app/`) wajib `< 100 KB`; seluruh perubahan aset masuk ke build ulang `FukudaFST-Full.zip` (dan didukung via `-IncludeAssets`).

---

## 4. Pendekatan Pengerjaan yang Dipilih (Approaches)

| Pendekatan | Ringkasan | Trade-off | Keputusan |
|---|---|---|---|
| **A. 3 Gelombang Terisolasi dalam Satu Siklus Rilis** | Gelombang 1: Core Matematika, Biomekanika, CV ArUco/Pose, Precheck, AutoStart, & Kamera HD. Gelombang 2: State `READY_COUNTDOWN`, regenerasi aset `.wav`/`.pdf`, SQLite snapshot, & Ekspor Excel 3-Tab/CSV. Gelombang 3: UI/UX `1366×768`, pemisahan cermin visual vs CV, `settings.json`, 3 aksi simpan, & rebuild `FukudaFST-Full.zip`. | *Plus:* Batas antar-lapisan (`core/sensors` → `data/assets/worker` → `ui/packaging`) sangat bersih, setiap gelombang terverifikasi TDD penuh sebelum lapisan di atasnya menyentuhnya, dan hanya satu kali distribusi ulang `FukudaFST-Full.zip`. *Minus:* Dokumen rencana mencakup ~9 task terstruktur. | **DIPILIH** |
| **B. 2 Proyek Terpisah (Akurasi Dulu, UX & SPSS Menyusul)** | Memisahkan perbaikan matematika/CV dan perbaikan UI/SPSS menjadi dua siklus spesifikasi & rilis berbeda. | *Plus:* Lingkup per siklus lebih kecil. *Minus:* Memaksa dua kali uji lapangan dan dua kali pengiriman `Full.zip` ~385 MB ke laptop teman padahal belum ada data resmi yang perlu dipertahankan. | Ditolak |

---

## 5. Spesifikasi Teknis Rinci (Keputusan Pemilik Proyek & Arsitektur)

### 5.1 Gelombang 1 — Kamera HD, Profil Lensa, Anti-Flip ArUco, & Unifikasi Orientasi

1. **Negosiasi Kamera HD `1280×720` (`app/core/camera.py`):**
   - Pada `CameraStream.open()` (bukan `list_cameras()`, agar enumerasi perangkat tetap cepat), setelah handle `cv2.VideoCapture` terbuka, jika objek memiliki metode `.set`, minta:
     - `cv2.CAP_PROP_FOURCC = cv2.VideoWriter_fourcc(*"MJPG")`
     - `cv2.CAP_PROP_FRAME_WIDTH = 1280`
     - `cv2.CAP_PROP_FRAME_HEIGHT = 720`
   - Bila kamera hanya mendukung resolusi lebih rendah (mis. `640×480`), OpenCV secara alami tetap memakai resolusi yang didukung perangkat tanpa gagal.

2. **Profil Lensa Kamera (`lens_profile`) & Estimasi Panjang Fokus Konsisten (`app/sensors/base.py`, `app/sensors/aruco_provider.py`, `app/core/calibration.py`):**
   - Sediakan fungsi murni `estimate_focal_px(width: int, height: int, lens_profile: str = "auto") -> float` dengan pilihan valid `("auto", "webcam", "phone")`:
     - `"webcam"`: FOV sisi panjang `62,0°` → $f = \frac{\max(W, H) / 2}{\tan(31,0^\circ)} \approx 0,8324 \cdot \max(W, H)$.
     - `"phone"`: FOV sisi panjang `75,0°` → $f = \frac{\max(W, H) / 2}{\tan(37,5^\circ)} \approx 0,6516 \cdot \max(W, H)$.
     - `"auto"` (default): otomatis memilih `"phone"` ketika `height > width` (orientasi portrait `9:16`), dan `"webcam"` ketika `width >= height` (landscape `16:9` / `4:3`).
   - Fungsi yang sama dipakai baik oleh matriks kamera `ArucoOrientationProvider` maupun estimasi jarak awal $Z_0$ pada `CalibrationEngine`.

3. **Anti-*Pose-Flip* IPPE, Fallback Singularitas `NaN`, & Diagnostik Kartu Terputar (`app/sensors/aruco_provider.py`):**
   - **Fallback Singularitas `NaN`:** Jika `cv2.solvePnPGeneric(..., cv2.SOLVEPNP_IPPE_SQUARE)` mengembalikan kandidat kosong/non-finite (mis. singularitas `Y = cy` pada OpenCV 5.x), jalankan fallback `cv2.solvePnP(..., flags=cv2.SOLVEPNP_ITERATIVE)` sebelum beralih ke `PoseOrientationProvider`.
   - **Pemilihan Kandidat Anti-Flip (`_select_candidate`):**
     - Perlebar ambang ambiguitas planar menjadi `_AMBIGUITY_ABS_ERR_DIFF_PX = 0.65` dan `_AMBIGUITY_RATIO = 3.5` (atau aktifkan *continuity tie-break* kapan pun kedua kandidat IPPE memiliki `reproj_err < 1.5 px`).
     - Gunakan referensi kontinuitas `ref_yaw` dari `self._last_raw_yaw_deg` (jika tersedia) atau `pose_raw[0]` (jika `abs(pose_raw[0]) >= 5.0`).
     - **Outlier Flip-Latch Guard:** Jika kandidat terpilih melompat berlawanan tanda sejauh `abs(wrap_angle_deg(candidate_yaw - self._last_raw_yaw_deg)) > 35.0` sementara terdapat kandidat kedua yang berjarak `< 25.0°` dari `_last_raw_yaw_deg`, tolak lonjakan 1-frame tersebut kecuali dikonfirmasi searah oleh `pose_raw` atau bertahan selama `>= 3` frame ArUco berturut-turut (`_FLIP_CONFIRM_FRAMES = 3`).
   - **Diagnostik Prioritas Mirror, Multi-Marker, & Kartu Terputar (`diagnose_mirror=True` saat `PRECHECK`):**
     - Jika ID target (`0`) tidak ada di `flat_ids`, periksa `cv2.flip(gray, 1)` terlebih dahulu untuk mencari ID `0` (`_last_diagnostic = "mirrored"`) sebelum melaporkan `"wrong_id"` (agar *false-positive* latar belakang `DICT_4X4_50` tidak menutupi kondisi kamera depan *mirrored*).
     - Jika ditemukan `> 1` marker ID `0`, pilih marker yang titik tengah pikselnya paling dekat dengan titik pusat pinggul–bahu `pose` (bila `pose` tersedia).
     - Jika marker ID `0` terdeteksi pada `PRECHECK` (`diagnose_mirror=True`) tetapi `abs(marker_roll_deg) > 45.0`, tetapkan `_last_diagnostic = "rotated"` dan kembalikan `None` agar `PreTestChecker` memblokir kesiapan dengan `aruco_issue = "rotated"` dan pesan: *"Kartu ArUco tertempel miring atau terbalik. Putar kartu hingga tanda ▲ ATAS menghadap lurus ke atas."*

4. **Pemisahan `zero_offset` ArUco vs Pose & Satu `OrientationSmoother` Terpadu (`app/sensors/aruco_provider.py`, `app/core/calibration.py`, `app/models/domain.py`):**
   - `ArucoOrientationProvider` menyimpan dua pasang offset terpisah: `(_aruco_zero_yaw, _aruco_zero_tilt)` dan `(_pose_zero_yaw, _pose_zero_tilt)` melalui metode `set_dual_zero_offset(aruco_yaw_deg: float, aruco_tilt_deg: float, pose_yaw_deg: float, pose_tilt_deg: float) -> None` (metode `set_zero_offset(yaw, tilt)` tetap didukung dan mengisi keduanya untuk kompatibilitas protokol `OrientationProvider`), serta mengekspos pembacaan mentah tak-tersaring melalui `estimate_raw_aruco_and_pose(...)` atau atribut sampel mentah terakhir.
   - Pengurangan `zero_offset` dilakukan **pada masing-masing sumber mentah terlebih dahulu**, baru kemudian hasilnya dimasukkan ke **satu `OrientationSmoother` terpadu** (`self._smoother` dengan offset internal `0.0`):
     - Saat ArUco tampak: $\psi_{\text{cal}} = \operatorname{wrap}(\psi_{\text{raw,aruco}} - \psi_{0,\text{aruco}})$.
     - Saat ArUco tertutup (fallback Pose): $\psi_{\text{cal}} = \operatorname{wrap}(\psi_{\text{raw,pose}} - \psi_{0,\text{pose}})$.
     - Hasil akhir: $(\psi_{\text{out}}, \phi_{\text{out}}) = \text{UnifiedSmoother.apply}(\psi_{\text{cal}}, \phi_{\text{cal}})$.
   - Selama `CALIBRATING` dalam mode `camera_aruco`, `CalibrationEngine` **wajib** memperoleh minimal `5` frame dengan deteksi ArUco asli (`not aruco_fallback_used`); jika kurang dari `5` (misal marker tertutup lengan sepanjang kalibrasi), `finalize()` gagal (`ValueError`) sehingga pengguna diminta merapikan posisi marker/lengan. `CalibrationBaseline` menyimpan `baseline_yaw_deg` & `baseline_tilt_deg` (sumber utama) sekaligus `baseline_pose_yaw_deg: float = 0.0` & `baseline_pose_tilt_deg: float = 0.0` (menggunakan *circular median/mean* $\operatorname{atan2}(\sum\sin\theta_i, \sum\cos\theta_i)$ agar aman di sekitar `±180°`).

5. **Ekstraksi Opsional `pose_world_landmarks` (`app/core/pose_detector.py`, `app/models/domain.py`, `app/sensors/pose_provider.py`):**
   - Tambahkan field opsional default `world_landmarks: dict[str, Landmark2D] | None = None` pada `PoseFrame`.
   - `OfflinePoseDetector.detect()` mengekstrak `result.pose_world_landmarks[0]` bila tersedia. `PoseOrientationProvider` memakai `world_landmarks` untuk perhitungan `yaw_rad = atan2(dz, dx)` ketika `world_landmarks` tersedia (karena koordinat metrik meter bebas distorsi crop aspek rasio), dan otomatis fallback ke `landmarks` biasa jika `world_landmarks` bernilai `None` (menjaga kompatibilitas penuh seluruh unit test sintetis).

### 5.2 Gelombang 1 (Lanjutan) — Precheck, AutoStart Isotropik, Perspektif/Sway, Unwrapping, & StepCounter

1. **Sinkronisasi `PreTestChecker` & Pencahayaan ROI Torso (`app/core/precheck.py`):**
   - **Wajib Kepala Terlihat:** `full_body_visible` mewajibkan 8 landmark inti (`shoulders`, `hips`, `knees`, `ankles`) **ditambah minimal 1 landmark kepala** (`left_ear`, `right_ear`, atau `nose`) berada dalam `[_FRAME_MARGIN_MIN, _FRAME_MARGIN_MAX]` (`0.02..0.98`) dengan `visibility >= min_visibility` (`0.5`). Fallback bahu pada `_check_scale` dihapus, dan pesan diperbarui menjadi: *"Seluruh tubuh dari kepala hingga pergelangan kaki harus terlihat jelas dan tidak terpotong."*
   - **Batas Skala Sadar-Aspek Rasio (`16:9` vs `9:16`):**
     - Landscape (`frame_width >= frame_height`): `0.38 <= body_span <= 0.88`.
     - Portrait (`frame_height > frame_width`): `0.30 <= body_span <= 0.86`.
   - **Pencahayaan ROI Torso & Deteksi Backlight:** Bila bahu dan pinggul peserta terdeteksi di dalam frame, hitung rata-rata luminansi `torso_mean` pada kotak pembatas bahu–pinggul: wajib `torso_mean >= 40.0`, serta tolak dengan pesan khusus *backlight* apabila `frame_mean >= 150.0` sementara `torso_mean < 50.0` (`frame_mean / max(torso_mean, 1.0) >= 3.2`).

2. **`AutoStartTracker` Isotropik & Pemulihan Step-Out Sejati (`app/core/auto_start.py`):**
   - Normalisasi jarak diam dalam ruang piksel isotropik:
     $$d_{\text{norm}} = \frac{\sqrt{((c_x - c_{x,0}) W)^2 + ((c_y - c_{y,0}) H)^2}}{\max(1,0,\; \text{ref\_span} \cdot H)} \le \text{stillness\_ratio}$$
     sehingga toleransi fisik horizontal dan vertikal konsisten (`~±6 cm`) baik pada kamera `16:9` maupun `9:16`.
   - Saat `state == "DISARMED"`, syarat *step-out recovery* (`>= 1,0 dtk`) hanya berjalan apabila **peserta benar-benar keluar dari posisi tengah/frame** (`pose is None`, atau geometri torso tidak terdeteksi, atau `not (0.15 <= torso_cx <= 0.85)`), **bukan** sekadar `not precheck_ready` (sehingga menutup marker ArUco dengan tangan sambil tetap berdiri di tempat tidak memicu *false rearm*).

3. **Antropometri `cm_per_px`, Perspektif 3D, Detrended Sway, Unwrapping `> 180°`, & Penguncian Siklus Akhir (`app/core/calibration.py`, `app/core/session_engine.py`):**
   - **Koreksi Fraksi Antropometri & $Z_0$:**
     - Rentang telinga-ke-mata kaki dikalikan fraksi `0.897` (`_EAR_ANKLE_HEIGHT_FRACTION = 0.897`), sedangkan fallback hidung-ke-mata kaki dikalikan `0.876` (`_NOSE_ANKLE_HEIGHT_FRACTION = 0.876`): $\text{cm\_per\_px}_i = \frac{H_{\text{peserta}} \cdot \text{fraksi}_i}{h_{\text{px},i}}$.
     - Simpan `optical_center_x_px: float = width / 2.0` dan `baseline_distance_cm: float = clamp(focal_px * cm_per_px, 120.0, 600.0)` (default `300.0` untuk konstruksi manual di test lama) pada `CalibrationBaseline`.
   - **Koreksi Perspektif Geser Samping & Maju:**
     - Dengan rasio skala torso $s_t = \operatorname{clamp}(\text{current\_torso\_px} / \text{baseline\_torso\_px},\; 0.5,\; 2.0)$ dan pusat optik $c_x$:
       $$X_0 = (c_x - u_0)\,\text{cm\_per\_px}_0, \qquad X_t = (c_x - u_t)\,\frac{\text{cm\_per\_px}_0}{s_t}, \qquad y_{\text{lat}}(t) = X_t - X_0$$
     - `est_forward_shift_cm` menggunakan `baseline.baseline_distance_cm * (1.0 - clamped_ratio)` dengan `ratio = baseline.torso_px / current_torso_px`.
   - **Detrended Postural Sway vs `Estimasi Geser Samping`:**
     - Kumpulkan pasangan `(elapsed_s, y_lat)` selama `RUNNING`.
     - Regresi linear OLS $\hat{y}(t) = a + b t$ terhadap waktu sesi memisahkan tren jalan miring dari osilasi tubuh per langkah $r_i = y_{\text{lat}}(t_i) - \hat{y}(t_i)$:
       $$\text{sway\_range\_cm} = \max_i r_i - \min_i r_i, \qquad \text{sway\_rms\_cm} = \sqrt{\frac{1}{N}\sum_{i=1}^N r_i^2}$$
     - Sementara `LiveMetrics.sway_cm` dan `TimeseriesPoint.sway_cm` menampilkan perpindahan lateral terkoreksi $y_{\text{lat}}(t)$.
   - **Continuous Phase-Unwrapping Sudut `yaw_deg`:**
     - Selama `RUNNING`, `FSTSessionEngine` membuka lipatan sudut dari sampel `orientation.yaw_deg`:
       $$\psi_{\text{unwrapped}}[k] = \psi_{\text{unwrapped}}[k-1] + \operatorname{wrap}_{[-180, 180)}\!\left(\psi_{\text{raw}}[k] - \psi_{\text{raw}}[k-1]\right)$$
       sehingga putaran monotonik `+200°` ke Kanan tetap bernilai `+200,0°` (`rotation_direction = "Kanan"`, `clinical_flag = "Deviasi Signifikan"`).
   - **Penguncian Hasil pada Pendaratan Langkah Ke-50 & Median 1 Siklus Dua Langkah Terakhir:**
     - Ketika `step_count >= target_steps`, engine menunggu kaki langkah ke-`target_steps` kembali menapak (`not step_counter.is_any_foot_up`) atau maksimal `0.80 detik` (*landing timeout* agar tidak pernah menggantung bila visibilitas kaki hilang di akhir tes), memastikan titik akhir juga tercatat ke `self._timeseries`, lalu menghitung `final_yaw_deg`, `est_lateral_shift_cm`, dan `est_forward_shift_cm` menggunakan **median** dari sampel selama jendela 2 langkah terakhir (`t >= step_N_minus_1_s`, atau sampel terakhir bila target 1 langkah).

4. **Perbaikan Menyeluruh `StepCounter` (`app/core/step_counter.py`):**
   - **Profil Sensitivitas (`sensitivity: str = "standard"`):**
     - `"standard"` (default): `ankle_up = 0.075, ankle_down = 0.030` (`~6,3 cm` pada tinggi `170 cm`), `knee_up = 0.080, knee_down = 0.035` (`~23°` fleksi paha).
     - `"low_lift"` (*Mode Langkah Rendah / Lansia*): `ankle_up = 0.052, ankle_down = 0.020` (`~4,3 cm`), `knee_up = 0.055, knee_down = 0.022` (`~19°` fleksi paha).
   - **Perbaikan Bug Latch `< min_interval_s`:** `self._foot_state[side] = "UP"` **hanya** dieksekusi apabila `self._can_count_step(side, ts)` mengembalikan `True`.
   - **Pemisahan State Ankle vs Lutut & Debounce 3 Frame:** Simpan `_ankle_state` dan `_knee_state` secara terpisah; hanya beralih ke fallback lutut (dan menandai `used_knee_fallback = True`) setelah mata kaki gagal terdeteksi selama `>= 3` frame berturut-turut (`_KNEE_FALLBACK_DEBOUNCE_FRAMES = 3`).
   - **Pelacakan Per-Sisi Saat *Self-Occlusion* (`~90°`):** Evaluasi tungkai kiri dan tungkai kanan secara independen (jika hanya satu sisi `(hip, ankle)` atau `(hip, knee)` yang memiliki `visibility >= 0.45`, tetap proses sisi tersebut memakai `scale_factor` valid terakhir, dengan `_SAME_FOOT_RECOVERY_TIMEOUT_S = 0.95` detik agar langkah tungkai depan tetap terhitung stabil saat tungkai belakang tertutup).
   - Ekspos properti `is_any_foot_up: bool` dan `cycle_window_start_s: float | None` (waktu angkatan langkah ke-`max(1, step_count - 1)`) untuk dipakai `FSTSessionEngine`.

### 5.3 Gelombang 2 — State `READY_COUNTDOWN`, Regenerasi Aset `.wav`/`.pdf`, SQLite Snapshot, & Ekspor 3-Tab

1. **Siklus State Baru `PRECHECK → CALIBRATING → READY_COUNTDOWN → RUNNING → REVIEW` (`app/core/session_engine.py`, `app/config.py`, `app/workers/vision_worker.py`, `app/ui/main_window.py`, `app/ui/screens/test_screen.py`):**
   - Tambahkan `AppConfig.start_countdown_duration_s: float = 6.0` (dapat disetel `0.0` di unit test cepat untuk langsung masuk `RUNNING`).
   - **Tahap `CALIBRATING` (`3,0 dtk`):**
     - `MainWindow.start_calibration()` memutar `kalibrasi.wav` (frasa baru singkat `< 2,5 dtk`: *"Kalibrasi tiga detik, tetap diam."*).
     - Overlay `TestScreen`: `"KALIBRASI DIAM — {secs}\nMata tetap terbuka, luruskan kedua lengan ke depan."`
   - **Transisi `calibration_done` → `READY_COUNTDOWN`:**
     - `VisionWorker` langsung menerapkan `zero_offset` (`set_dual_zero_offset` / `set_zero_offset`).
     - `MainWindow` memutar `mulai.wav` (*"Tutup mata. Tiga, dua, satu, mulai!"*, dipangkas *trailing silence* berlebih menjadi `~5,9 dtk` sehingga selaras dengan `start_countdown_duration_s = 6.0` detik!).
     - Selama `state == "READY_COUNTDOWN"`, `LiveMetrics.calibration_remaining_s` membawa sisa hitung mundur mulai (`6..1`), `TestScreen` menampilkan overlay `"TUTUP MATA — {secs}\nBersiap jalan di tempat saat aba-aba Mulai!"`, tombol `Selesaikan & Review Sekarang` masih nonaktif, sedangkan `duration_s`, `step_count`, dan sampel metrik belum mulai direkam (`0`). Jika `start_countdown_duration_s <= 0.0`, engine langsung masuk `RUNNING`.
   - **Transisi `READY_COUNTDOWN` → `RUNNING` (`event == "running_started"`):**
     - Stopwatch `_run_start_s` dimulai tepat di sini (`elapsed_s = 0.0`), overlay ditutup, tombol `Selesaikan & Review Sekarang` aktif, dan perhitungan langkah + metrik dimulai bersih tanpa waktu tunggu audio.
   - **Aba-Aba Peringatan Gagal (`gagal.wav`):**
     - `scripts/generate_assets.py` menghasilkan `app/assets/audio/gagal.wav` (*"Tes terhenti, silakan buka mata."* dengan fallback nada peringatan turun 2-nada `659 Hz → 440 Hz` bila TTS tidak tersedia) dan `AudioCuePlayer.DEFAULT_CUE_NAMES` memuat `"gagal"`.
     - `MainWindow` memutar `"gagal"` pada `event == "calibration_failed"` dan pada `_on_worker_error` bila sesi sedang terkunci (`_test_locked == True`).

2. **Pembaruan PDF Kartu ArUco `14×14 cm` (`scripts/generate_assets.py`, `app/assets/aruco_marker_14cm.pdf`):**
   - Kotak hitam marker tetap tepat **`140,0 × 140,0 mm`** dengan zona tenang putih bersih minimal `10,0 mm` di keempat sisi dan penggaris verifikasi `5,0 cm`.
   - Perluas garis potong abu-abu sisi atas sebesar `7 mm` sehingga di dalam area kartu hasil guntingan tercetak jelas tulisan tebal **`"▲ ATAS — TEMPEL TEGAK DI PINGGANG / PERUT ATAS ▲"`** tanpa mengganggu *quiet zone* `10 mm` ArUco.
   - Perbarui butir panduan cetak di halaman PDF dan `PANDUAN_PENGGUNA.txt` agar menempelkan kartu di **pinggang / perut atas (di bawah garis lengan lurus)** dengan tinggi kamera `±90–105 cm`.

3. **Snapshot Profil Peserta di SQLite (`app/data/database.py`):**
   - Tambahkan 4 kolom pada DDL `test_sessions`:
     `participant_name_snapshot TEXT`, `participant_age_snapshot INTEGER`, `participant_gender_snapshot TEXT`, `participant_height_cm_snapshot REAL`.
   - Pada `Database.initialize()`, jalankan migrasi otomatis non-destruktif (`PRAGMA table_info(test_sessions)` → `ALTER TABLE` bila kolom belum ada → `UPDATE` backfill dari `participants`).
   - Pada `SessionRepository.save_session()`, ambil profil peserta aktif dari `participants` saat sesi disimpan dan tulis ke keempat kolom snapshot; pada `_SESSION_SELECT_SQL` dan `_SESSION_SUMMARY_SELECT_SQL`, gunakan `COALESCE(s.participant_name_snapshot, p.full_name)` dst. sehingga pembaruan usia/tinggi badan peserta di masa depan **tidak pernah mengubah riwayat sesi lama**.

4. **Ekspor CSV & Excel 3-Tab Bebas Polusi Kutip (`app/data/exporter.py`):**
   - **CSV (`export_sessions_csv`):**
     - Terapkan `sanitize_spreadsheet_cell()` pada **semua** kolom teks/ID termasuk `participant_nim`, `participant_name`, `quality_notes`, dan `examiner_notes`.
     - Gunakan label Bahasa Indonesia yang identik dengan UI pada kolom `Mode Sensor` (`format_sensor_mode_id`) dan `Status Penyelesaian` (`format_completion_status_id`).
   - **Excel (`export_sessions_xlsx`) — 3 Sheet:**
     - **Tanpa polusi karakter `'` di dalam nilai string:** Tulis string asli tanpa awalan `'`, lalu pastikan setiap sel teks disetel eksplisit `cell.data_type = "s"` (dan `cell.quotePrefix = True` apabila diawali `=`, `+`, `-`, `@`, `\t`, `\r`) sehingga formula seperti `NIM = "=1+1"` **100% mati** (`data_type == "s"`), sementara catatan klinis `"- Pasien pusing"` tetap bersih tanpa karakter `'` saat dibuka di Excel maupun IBM SPSS.
     - **Sheet 1 (`Data FST`):** Header & nilai kategori Bahasa Indonesia penuh sesuai layar aplikasi untuk laporan/tabel presentasi.
     - **Sheet 2 (`Data SPSS`):** Header baris 1 berupa nama variabel pendek `snake_case` valid SPSS (`session_id`, `nim`, `full_name`, `age_years`, `gender`, `height_cm`, `tested_at`, `sensor_mode`, `sensor_mode_code`, `completion_status`, `completion_code`, `target_steps`, `step_count`, `duration_s`, `cadence_spm`, `final_yaw_deg`, `max_abs_yaw_deg`, `rotation_direction`, `direction_code`, `clinical_flag`, `clinical_flag_code`, `mean_tilt_deg`, `mean_abs_tilt_deg`, `max_abs_tilt_deg`, `sway_range_cm`, `sway_rms_cm`, `est_lateral_shift_cm`, `est_forward_shift_cm`, `quality_notes`, `examiner_notes`) lengkap dengan pengodean angka bulat (`1/2/3`) standar statistik.
     - **Sheet 3 (`Keterangan`):** Memuat Disclaimer Klinis, Konvensi Tanda Koordinat, Ambang Referensi, Penjelasan *Detrended Sway* vs *Estimasi Geser Samping*, serta **Kamus Kode Variabel `Data SPSS`** lengkap.

### 5.4 Gelombang 3 — UI/UX `1366×768` (`125%` DPI), Pemisahan Cermin, `settings.json`, & Rebuild Paket Portabel

1. **Penyimpanan Preferensi Otomatis (`app/data/settings_store.py`):**
   - Dataclass immutable `UserSettings`: `camera_index: int = 0`, `rotation_deg: int = 0`, `unmirror_input: bool = False`, `preview_mirror: bool = False`, `sensor_mode: str = "camera_pose"`, `lens_profile: str = "auto"`, `auto_start_enabled: bool = False`, `target_steps: int = 50`, `muted: bool = False`, `step_sensitivity: str = "standard"`.
   - Disimpan atomik ke `data/settings.json` setiap pengguna mengubah pengaturan kamera/sensor/dialog `Pengaturan`, dan dimuat otomatis saat `MainWindow` inisialisasi (tahan file korup/hilang tanpa crash).

2. **Pemisahan Kontrol Cermin Visual vs Input Sensor (`app/ui/widgets/video_canvas.py`, `app/ui/screens/prep_screen.py`, `app/ui/main_window.py`):**
   - `VideoCanvas.set_preview_mirror(enabled: bool) -> None`: mencerminkan gambar secara horizontal (`QImage.mirrored(True, False)`) **hanya saat menggambar di layar** pada `PrepScreen` dan `TestScreen`, sama sekali tidak menyentuh `frame_bgr` di `VisionWorker` sehingga arah Kiri/Kanan klinis 100% aman.
   - Di `PrepScreen`:
     - Checkbox 1 (`preview_mirror_checkbox`): **`"Tampilan Layar Seperti Cermin (Hanya Visual)"`** — aman dicentang kapan saja untuk kenyamanan *self-view*.
     - Checkbox 2 (`mirror_checkbox`): **`"Koreksi Kamera Depan Terbalik (Un-Mirror Sensor)"`** — diberi petunjuk jelas *"Hanya centang untuk kamera depan/selfie yang membalik tulisan di kertas/baju"*, serta teks banner kuning ArUco diperjelas agar pengguna mengecek keterbacaan tulisan pada kartu terlebih dahulu.

3. **Optimasi Tata Letak `1366×768` (`100%` & `125%` DPI), Pengaman Konkurensi, & 3 Aksi Simpan (`app/ui/`):**
   - **`MainWindow`:**
     - `self.setMinimumSize(920, 540)` dan kebijakan ukuran label header fleksibel (`wordWrap` / `Minimum` horizontal policy) agar tinggi minimum tidak melebihi `566 px` (`1366×768` @ 125% DPI).
     - Guard `self._camera_probing: bool` mencegah `_on_camera_config_changed` dan `open_settings_dialog` menyalakan `VisionWorker` selama `list_cameras()` masih berjalan di `QThreadPool`; `VisionWorker.stop_worker()` mengembalikan `bool` (`finished`) dan melepaskan `setParent(None)` bila timeout saat penutupan aplikasi untuk mencegah crash `QThread`.
   - **`PrepScreen`:**
     - Pindahkan baris tombol **`Kembali`** + **`Mulai Kalibrasi`** keluar dari `QScrollArea` menjadi *sticky footer* tetap di bawah `ctrl_scroll` pada kolom kanan sehingga tombol `Mulai Kalibrasi` selalu tampak tanpa perlu scroll di `1366×768`.
     - Perbarui banner panduan jarak: *"Webcam laptop (16:9): 3,0–3,8 m | Kamera HP portrait (9:16): 2,0–2,7 m (Tinggi kamera ±90–105 cm, seluruh tubuh dari kepala hingga mata kaki terlihat; kartu ArUco di pinggang/perut atas)."*
   - **`SettingsDialog`:**
     - Tambahkan dropdown `Sensitivitas Langkah` (`Standar (~6,5 cm)` | `Langkah Rendah / Lansia (~4,5 cm)`) dan `Profil Lensa Kamera` (`Otomatis` | `Webcam Laptop (~62°)` | `Kamera HP (~75°)`).
   - **`TestScreen`, `ReviewScreen`, & `HistoryScreen`:**
     - Helper format sudut `format_clinical_angle_deg(value_deg: float)` yang menampilkan 2 desimal (`:+.2f`) khusus saat nilai berada di zona batas tipis `[4.95, 5.00)` atau `[29.95, 30.00)` (dan `:+.1f` di luar itu) sehingga layar tidak pernah menampilkan paradoks `+30.0°` berstatus `Normal` atau `-5.0°` berstatus `Netral`.
     - Konfirmasi `QMessageBox.question` sebelum `Batalkan / Ulangi` di `TestScreen` (ketika sudah masuk `RUNNING` atau `step_count > 0`) dan sebelum `Buang & Ulangi Tes` di `ReviewScreen`.
     - Tampilkan `Usia` dan `Jenis Kelamin` (bila diisi) pada ringkasan peserta di `ReviewScreen` dan `HistoryScreen`.
     - Ganti tombol simpan tunggal di `ReviewScreen` dengan 3 aksi jelas:
       1. **`Simpan & Peserta Baru`** (`role="primary"`): simpan ke SQLite → reset form `ParticipantScreen` → pindah ke `1. Peserta`.
       2. **`Simpan & Ulangi Peserta Ini`**: simpan ke SQLite → pertahankan peserta aktif → langsung pindah ke `2. Persiapan` siap melakukan trial berikutnya.
       3. **`Simpan & Lihat Riwayat`**: simpan ke SQLite → pindah ke `5. Riwayat`.
     - Di `HistoryScreen`: rapatkan lebar default kolom tabel (`total <= 530 px`) agar seluruh kolom terbaca di `1366×768`, dan perbarui label tombol ekspor secara dinamis bila filter aktif (mis. `"Export Excel (4 Sesi)"`).

---

## 6. Hal yang Diserahkan ke Implementer (Left to the Builder)

- Pemilihan warna/gaya QSS minor pada 3 tombol simpan di `ReviewScreen` dan penataan padding vertikal kompak (`6–10 px`) selama memenuhi uji geometri `1092×560` (`1366×768` @ 125% DPI) dan konsisten dengan `CLINICAL_STYLESHEET`.
- Implementasi pemangkasan *trailing silence* PCM pada `scripts/generate_assets.py` (ambang amplitudo & *fade-out* `15–20 ms`) selama `kalibrasi.wav` berdurasi `1,5–2,5 dtk`, `mulai.wav` selaras dengan `start_countdown_duration_s`, dan `gagal.wav` terdengar jelas.
- Pengkodean angka spesifik pada kolom `*_code` di sheet `Data SPSS` (mis. `1 = Normal, 2 = Deviasi Signifikan, 0 = Tidak Lengkap`) selama didokumentasikan secara eksak dan konsisten pada sheet `Keterangan`.
