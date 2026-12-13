# Desain Sistem: Standarisasi Kriteria Klinis Fukuda Stepping Test & UI/UX Dual-Audience (Medis & Non-Medis)

**Tanggal:** 2026-12-11  
**Status:** Disetujui melalui `/grill-me`  
**Ukuran Pekerjaan:** Fitur Menengah–Besar (3 Fase / 6 Task Terstruktur)

---

## 1. Tujuan & Konteks (Intent & Why)

Berdasarkan audit terhadap basis kode saat ini (`app/core/session_engine.py`, `app/ui/screens/review_screen.py`, `app/data/exporter.py`), evaluasi hasil akhir **Fukuda Stepping Test (FST)** masih memiliki keterbatasan klinis dan UX:

1. **Klasifikasi terlalu sempit & statis:** `classify_clinical_flag()` hanya memeriksa apakah `|final_yaw_deg| >= 30.0°` secara *hardcoded*, tanpa menyesuaikan ambang protokol **50 langkah** (`30°`, `50 cm`) vs **100 langkah** (`45°`, `100 cm`) sebagaimana standar medis Fukuda (1959), dan mengabaikan pergeseran posisi (`est_lateral_shift_cm` & `est_forward_shift_cm`).
2. **Pengaturan langkah terlalu bebas untuk konteks klinis:** `SettingsDialog` mengizinkan input angka kustom `1–500` langkah sehingga pengguna berisiko menjalankan protokol non-standar dengan ambang evaluasi yang tidak valid.
3. **Hasil kurang ramah bagi pengguna non-medis sekaligus kurang cepat dibaca secara visual oleh klinisi:** Layar Review saat ini menampilkan 8 kartu sejajar penuh jargon teknis (*Yaw*, *Tilt Frontal*, *Sway RMS*, *Kadensi*) tanpa ringkasan bahasa manusia, tanpa batas normal per metrik, dan tanpa diagram **Peta Lantai Fukuda (tampak atas)** yang menjadi standar visualisasi klinis.

Dokumen ini mengunci spesifikasi lengkap hasil diskusi `/grill-me` untuk menyelaraskan kriteria evaluasi FST dengan standar medis, memperluas ekspor SPSS/Excel secara *backward-compatible*, dan merombak tampilan hasil agar mudah dipahami baik oleh tenaga medis/peneliti maupun pengguna awam pada layar laptop klinik `1366×768`.

---

## 2. Goals, Non-Goals, & Anti-Goals

### Goals
1. **Kriteria Klinis Adaptif Sesuai Standar Medis Fukuda:**
   - Mengunci pilihan protokol pada Pengaturan ke **2 protokol medis baku**:
     - **50 Langkah (Standar):** Batas Rotasi `≤ 30°` (`≥ 30°` deviasi), Batas Pergeseran 2D `< 50 cm` (`≥ 50 cm` deviasi).
     - **100 Langkah (Lanjutan):** Batas Rotasi `≤ 45°` (`≥ 45°` deviasi), Batas Pergeseran 2D `< 100 cm` (`≥ 100 cm` deviasi).
   - Menerapkan klasifikasi **4 status utama** berbasis rotasi (*Yaw*) dan radius pergeseran 2D ($\sqrt{\text{samping}^2 + \text{maju}^2}$):
     - `Tidak Lengkap`
     - `Normal`
     - `Perlu Perhatian (Pergeseran)` *(rotasi masih normal, tetapi radius pergeseran 2D ≥ batas protokol)*
     - `Deviasi Signifikan` *(rotasi ≥ batas protokol, baik disertai pergeseran berlebih maupun tidak)*
2. **Ekspor Excel & IBM SPSS yang Backward-Compatible & Lebih Kaya:**
   - Mempertahankan kode SPSS lama (`0 = Tidak Lengkap`, `1 = Normal`, `2 = Deviasi Signifikan`) dan menambahkan kode baru **`3 = Perlu Perhatian (Pergeseran)`**.
   - Menambahkan kolom turunan di CSV, `Data FST`, dan `Data SPSS`: `total_displacement_cm`, `displacement_flag`, `displacement_flag_code`, `yaw_threshold_deg`, dan `displacement_threshold_cm`, serta memperbarui kamus variabel pada sheet `Keterangan`.
3. **Integritas Data Historis SQLite:**
   - Tidak memutasi paksa nilai `clinical_flag` sesi lama di `data/fukuda.db`. Sesi lama tetap menampilkan status historisnya di `HistoryScreen`, sambil tetap memperoleh visualisasi Peta Lantai, perhitungan jarak 2D, dan narasi interpretasi.
4. **UI/UX Dual-Audience (Medis & Non-Medis) yang Lega di `1366×768`:**
   - Menyediakan **Banner Ringkasan Interpretasi** berbahasa Indonesia yang jelas (1–2 kalimat otomatis menjelaskan hasil, batas normal, dan catatan estimasi geser maju monokular).
   - Memadatkan bagian atas `ReviewScreen` menjadi **1 baris berisi 4 kartu metrik utama** (bahasa awam + istilah medis + badge batas + tooltip) agar area visualisasi di bawahnya tampil lega.
   - Menyediakan komponen **Tab Visualisasi Reusable (`ResultVisualizationTabs`)** di `ReviewScreen` **dan** `HistoryScreen`:
     - **Tab 1 (Default):** `Peta Lantai Fukuda` — diagram tampak atas bersih & minimalis (titik awal, lingkaran batas `50`/`100 cm`, sektor sudut normal `±30°`/`±45°`, garis perpindahan, posisi & panah arah hadap akhir; tanpa jejak lintasan *trajectory* agar tidak berisik oleh noise estimasi maju per-frame).
     - **Tab 2:** `Grafik Waktu (Yaw & Sway)` — `MetricsChart` dengan garis ambang dinamis (`±30°` atau `±45°`).
     - **Tab 3:** `Rincian Klinis` — ringkasan angka teknis lengkap bagi tenaga medis/peneliti (`Kadensi`, detail `Tilt`, `Sway Range/RMS`, rincian `Samping/Maju/2D`, `Ambang Protokol`, `Mode Sensor`, `Catatan Kualitas`).
   - Menambahkan info protokol & ambang referensi aktif secara halus di `TestScreen`.

### Non-Goals
- **Tidak menambah kolom baru pada tabel `test_sessions` di SQLite:** Semua metrik baru (`total_displacement_cm`, `displacement_flag`, `thresholds`, `narasi`) bersifat deterministik dari kolom yang sudah tersimpan (`target_steps`, `step_count`, `final_yaw_deg`, `est_lateral_shift_cm`, `est_forward_shift_cm`), sehingga nol risiko migrasi skema DB.
- **Tidak menyimpan `forward_cm` per-frame di `TimeseriesPoint` / `timeseries_json`:** Peta Lantai Fukuda sengaja dibuat bersih (titik awal → posisi & arah akhir) untuk menghindari noise visual dan menjaga kompatibilitas 100% dengan sesi lama.
- **Tidak mengubah algoritma Computer Vision (ArUco/MediaPipe/StepCounter):** Fokus penuh pada lapisan kriteria klinis, pengaturan protokol, ekspor data, dan UI/UX interpretasi hasil.

### Anti-Goals
- Merusak kontrak *lazy-import* startup (`mediapipe`, `cv2`, `openpyxl`, `PySide6.QtMultimedia` tetap tidak boleh terimpor sebelum *first paint* `MainWindow`).
- Melewati batas ukuran paket patch kode `dist/FukudaFST-Patch.zip` (`< 150 KB` / `153.600 byte`).
- Membuat layar Review terpotong atau membutuhkan scroll vertikal pada resolusi laptop klinik `1366×768` @ `100%` maupun `125%` DPI (`920×540` minimum viewport).
- Menyatakan hasil aplikasi sebagai diagnosis medis final (tetap wajib mempertahankan `CLINICAL_DISCLAIMER_ID` dan penandaan bahwa geser maju adalah estimasi kamera monokular).

---

## 3. Batasan Global (Constraints)

- **Lingkungan & Runtime:** Windows 10/11 64-bit, Python `>=3.12,<3.13` via `uv`, tanpa penambahan dependensi baru di `pyproject.toml` (seluruh visualisasi memakai `QPainter` bawaan PySide6).
- **100% Offline:** Tidak ada aset eksternal maupun pemanggilan jaringan.
- **Konvensi Tanda Anatomi:** Tetap konsisten — `< 0` = **Kiri** anatomi, `> 0` = **Kanan** anatomi untuk `yaw_deg`, `tilt_deg`, `sway_cm`, dan `est_lateral_shift_cm`; untuk `est_forward_shift_cm`, `> 0` = **Maju** (mendekati kamera), `< 0` = **Mundur**.
- **Kompatibilitas Pengujian Engine:** Meskipun UI Pengaturan mengunci pilihan protokol ke `50` atau `100` langkah, `FSTSessionEngine.begin_precheck()` di level kode Python tetap menerima `target_steps >= 1` agar pengujian unit cepat (`target_steps=4` atau `10`) tetap berjalan tanpa modifikasi destruktif.

---

## 4. Spesifikasi Teknis Rinci

### 4.1 Modul Kriteria & Interpretasi Klinis (`app/core/clinical_criteria.py`)

Buat modul pure-Python baru `app/core/clinical_criteria.py` (tanpa import Qt/CV/openpyxl) sebagai **single source of truth** bagi engine, exporter, dan UI:

1. **Konstanta Protokol:**
   - `STANDARD_PROTOCOL_STEPS: tuple[int, ...] = (50, 100)`
   - `CLINICAL_FLAG_INCOMPLETE = "Tidak Lengkap"`
   - `CLINICAL_FLAG_NORMAL = "Normal"`
   - `CLINICAL_FLAG_SIGNIFICANT = "Deviasi Signifikan"`
   - `CLINICAL_FLAG_DISPLACEMENT = "Perlu Perhatian (Pergeseran)"`
   - `DISPLACEMENT_FLAG_INCOMPLETE = "Tidak Lengkap"`
   - `DISPLACEMENT_FLAG_NORMAL = "Normal"`
   - `DISPLACEMENT_FLAG_ATTENTION = "Perlu Perhatian"`

2. **Model Data Immutable:**
   ```python
   @dataclass(frozen=True)
   class ClinicalThresholds:
       protocol_steps: int            # 50 atau 100
       yaw_threshold_deg: float       # 30.0 atau 45.0
       displacement_threshold_cm: float  # 50.0 atau 100.0
       neutral_deadzone_deg: float = 5.0

   @dataclass(frozen=True)
   class ClinicalInterpretation:
       thresholds: ClinicalThresholds
       total_displacement_cm: float
       yaw_exceeded: bool
       displacement_exceeded: bool
       displacement_flag: str         # "Tidak Lengkap" | "Normal" | "Perlu Perhatian"
       clinical_flag: str             # Nilai referensi aktif (atau historis bila use_stored_flag=True)
       evaluated_flag: str            # Hasil evaluasi aturan medis terkini
       lateral_direction: str         # "Kiri" | "Kanan" | "Netral" (deadzone 5.0 cm)
       forward_direction: str         # "Maju" | "Mundur" | "Netral" (deadzone 5.0 cm)
       headline: str                  # Judul singkat 1 baris untuk banner
       plain_summary: str             # 1–2 kalimat ramah awam + angka & batas normal
       clinical_note: str             # Catatan klinis ringkas (vestibular/postural & keterbatasan kamera)
   ```

3. **Aturan Resolusi Ambang (`resolve_clinical_thresholds`):**
   - `target_steps >= 100` → `ClinicalThresholds(protocol_steps=100, yaw_threshold_deg=45.0, displacement_threshold_cm=100.0)`
   - `target_steps < 100` → `ClinicalThresholds(protocol_steps=50, yaw_threshold_deg=30.0, displacement_threshold_cm=50.0)`
   - Mendukung parameter opsional `yaw_threshold_override_deg` dan `displacement_threshold_override_cm` (validasi harus finite dan `> 0.0`, jika tidak lempar `ValueError`).
   - Helper `normalize_protocol_steps(steps: int) -> int`: mengembalikan `100` bila `steps >= 75`, selain itu `50` (digunakan oleh `SettingsStore` dan `SettingsDialog`).

4. **Perhitungan Radius Total 2D (`compute_total_displacement_cm`):**
   - $d_{2D} = \sqrt{x_{\text{lateral}}^2 + y_{\text{maju}}^2}$
   - Jika salah satu input non-finite (`NaN`/`inf`), komponen non-finite diperlakukan `0.0` (aman dari `NaN` propagation).

5. **Klasifikasi Status Klinis (`classify_clinical_flag`):**
   - Tetap diekspor di `app/core/session_engine.py` dengan kompatibilitas penuh terhadap pemanggil lama:
     ```python
     def classify_clinical_flag(
         final_yaw_deg: float,
         step_count: int,
         target_steps: int,
         threshold_deg: float | None = None,
         *,
         lateral_shift_cm: float = 0.0,
         forward_shift_cm: float = 0.0,
         displacement_threshold_cm: float | None = None,
     ) -> str:
     ```
   - Urutan evaluasi:
     1. Validasi override `threshold_deg` & `displacement_threshold_cm` bila bukan `None` (harus finite & `> 0.0`).
     2. Jika `int(target_steps) <= 0` atau `int(step_count) < int(target_steps)` atau `not math.isfinite(final_yaw_deg)` → `"Tidak Lengkap"`.
     3. Ambil ambang adaptif `th = resolve_clinical_thresholds(target_steps, ...)`.
     4. Jika `abs(final_yaw_deg) >= th.yaw_threshold_deg` → `"Deviasi Signifikan"`.
     5. Jika `compute_total_displacement_cm(lateral_shift_cm, forward_shift_cm) >= th.displacement_threshold_cm` → `"Perlu Perhatian (Pergeseran)"`.
     6. Selain itu → `"Normal"`.
   - Di `FSTSessionEngine._build_summary()`, panggil `classify_clinical_flag` dengan meneruskan `lateral_shift_cm=est_lateral_shift_cm`, `forward_shift_cm=est_forward_shift_cm`, dan `threshold_deg=None` (kecuali bila `self._config.yaw_clinical_threshold_deg` berbeda dari default `30.0`? Tidak — gunakan ambang adaptif standar medis `resolve_clinical_thresholds(self._target_steps)` agar protokol 100 langkah otomatis memakai `45°` dan `100 cm`).

6. **Generator Narasi Dual-Audience (`interpret_test_summary`):**
   - Menghasilkan teks Indonesia yang ringkas, faktual, tidak mendiagnosis, dan langsung menjawab *"Apakah normal? Kenapa? Apa artinya?"*:
     - **Tidak Lengkap:** *"Tes berhenti sebelum target terpenuhi ({step}/{target} langkah). Status referensi klinis memerlukan tes selesai penuh."*
     - **Normal:** *"Dalam batas normal untuk protokol {proto} langkah. Putaran badan {yaw} ({arah}, batas ≤ {y_th}°) dan pergeseran posisi {disp} cm (batas < {d_th} cm)."*
     - **Perlu Perhatian (Pergeseran):** *"Putaran badan masih normal ({yaw}, batas ≤ {y_th}°), namun posisi tubuh bergeser jauh {disp} cm (batas < {d_th} cm; samping {lat}, estimasi maju {fwd}). Dapat berkaitan dengan stabilitas langkah/postur; catatan: jarak maju merupakan estimasi kamera tunggal."*
     - **Deviasi Signifikan (Rotasi saja):** *"Terdeteksi putaran badan signifikan {yaw} ke {arah} (melewati batas {y_th}°), sementara pergeseran posisi masih dalam batas ({disp} cm < {d_th} cm). Pada FST, putaran konsisten ke satu sisi merupakan indikator skrining potensi ketidakseimbangan vestibular sisi {arah} — disarankan evaluasi tenaga medis."*
     - **Deviasi Signifikan (Rotasi & Pergeseran sekaligus):** *"Terdeteksi putaran badan signifikan {yaw} ke {arah} (melewati batas {y_th}°) sekaligus pergeseran posisi {disp} cm (melewati batas {d_th} cm). Disarankan evaluasi keseimbangan lanjutan oleh tenaga medis (catatan: jarak maju merupakan estimasi kamera tunggal)."*
   - Jika `use_stored_flag=True` dan `summary.clinical_flag != evaluated_flag` (kasus sesi historis dari versi aplikasi sebelumnya), tambahkan catatan transparan pada `clinical_note`: *"Status tersimpan historis: '{stored}'. Berdasarkan kriteria standar medis terbaru ({proto} langkah), pengukuran ini dievaluasi sebagai '{evaluated}'."*

### 4.2 Penguncian Protokol Medis Baku (`SettingsStore` & `SettingsDialog`)

- **`app/data/settings_store.py`:**
  - Normalisasi `target_steps` melalui `normalize_protocol_steps(...)` sehingga nilai lama di `data/settings.json` selain `50`/`100` otomatis dipetakan ke protokol baku terdekat (`50` atau `100`).
- **`app/ui/main_window.py` (`SettingsDialog`):**
  - Ganti `target_steps_spin` (`QSpinBox`) menjadi `protocol_combo` (`QComboBox`) dengan 2 pilihan baku:
    - `50`: `"Protokol 50 Langkah — Standar (Batas ≤ 30°, < 50 cm)"`
    - `100`: `"Protokol 100 Langkah — Lanjutan (Batas ≤ 45°, < 100 cm)"`
  - Tambahkan properti/helper `selected_target_steps() -> int` agar pembacaan bersih dan mudah diuji.

### 4.3 Ekspor CSV & Excel 3-Tab (`app/data/exporter.py`)

- **Pemetaan Kode SPSS (`_CLINICAL_FLAG_CODES` & `_DISPLACEMENT_FLAG_CODES`):**
  - `_CLINICAL_FLAG_CODES`:
    - `0`: `"Tidak Lengkap"`
    - `1`: `"Normal"`
    - `2`: `"Deviasi Signifikan"` *(tetap sama untuk backward-compatibility)*
    - `3`: `"Perlu Perhatian (Pergeseran)"` *(kode baru)*
  - `_DISPLACEMENT_FLAG_CODES`:
    - `0`: `"Tidak Lengkap"`
    - `1`: `"Normal"`
    - `2`: `"Perlu Perhatian"`
- **Penambahan Kolom (append setelah kolom terkait atau di akhir blok metrik agar tidak merusak nama kolom lama):**
  - Di `_EXPORT_HEADERS` (CSV & sheet `Data FST`):
    - `"Ambang Yaw Protokol (deg)"`
    - `"Ambang Pergeseran Protokol (cm)"`
    - `"Jarak Pergeseran Total 2D (cm)"`
    - `"Status Pergeseran (Referensi)"`
  - Di `_SPSS_HEADERS` (sheet `Data SPSS`):
    - `"yaw_threshold_deg"`
    - `"displacement_threshold_cm"`
    - `"total_displacement_cm"`
    - `"displacement_flag"`
    - `"displacement_flag_code"`
- **Sheet `Keterangan`:**
  - Perbarui deskripsi ambang protokol 50 langkah (`≤ 30°`, `< 50 cm`) & 100 langkah (`≤ 45°`, `< 100 cm`), rumus jarak total 2D ($\sqrt{\text{samping}^2 + \text{maju}^2}$), catatan keterbatasan estimasi geser maju kamera monokular, serta kamus kode `clinical_flag_code` (`0..3`) dan `displacement_flag_code` (`0..2`).

### 4.4 Widget Visualisasi Baru & Pembaruan Styling

1. **`app/ui/styles.py`:**
   - `clinical_flag_variant(clinical_flag)`:
     - `"Normal"` → `"ok"`
     - `"Deviasi Signifikan"` → `"error"`
     - `"Perlu Perhatian (Pergeseran)"` → `"warn"`
     - `"Tidak Lengkap"` → `"warn"`
   - `format_clinical_angle_deg(value_deg, *, threshold_deg=30.0)`:
     - Tambah presisi 2 desimal dekat ambang `5.0°` **dan** `threshold_deg` (`threshold_deg - 0.05 <= abs_val < threshold_deg`), sehingga `44.96°` pada protokol 100 langkah tidak membulat menyesatkan menjadi `+45.0°` padahal statusnya `Normal`!
   - Tambahkan gaya QSS untuk `QFrame#InterpretationBanner` (dengan properti `statusVariant`: `ok`, `warn`, `error`, `neutral`) dan `QLabel#MicroBadge` (badge batas normal di dalam kartu metrik), serta `QTabWidget#ResultTabs` yang bersih dan kompak.

2. **`app/ui/widgets/fukuda_floor_map.py` (Baru — pure `QPainter`):**
   - Widget `FukudaFloorMapWidget(QWidget)` menerima `set_summary(summary: TestSummary, interpretation: ClinicalInterpretation)`.
   - Tata letak tampak atas (*bird's-eye view* — atas = depan/arah hadap awal, kiri = kiri anatomi peserta, kanan = kanan anatomi peserta):
     - Sumbu grid tipis (`Depan / Maju`, `Belakang`, `Kiri`, `Kanan`).
     - **Lingkaran batas protokol** (`r = 50 cm` untuk 50 langkah; `r = 50 cm` putus-putus + `r = 100 cm` tegas untuk 100 langkah) dengan isi hijau lembut transparan di zona aman.
     - **Sektor kipas sudut normal** (`±30°` atau `±45°` dari sumbu depan) dengan garis batas kuning/oranye putus-putus dan label sudut (`-30°`, `+30°` atau `-45°`, `+45°`).
     - **Titik awal `(0, 0)`** dengan tanda silang/titik abu-abu gelap + panah tipis lurus ke atas (`0°`).
     - **Garis perpindahan** dari `(0, 0)` ke `(est_lateral_shift_cm, est_forward_shift_cm)` dengan label jarak `d = XX,X cm`.
     - **Penanda posisi & orientasi akhir:** ikon bahu/panah berputar sesuai `final_yaw_deg` (positif = searah jarum jam ke Kanan, negatif = berlawanan jarum jam ke Kiri) berwarna semantik (`#16A34A` hijau, `#D97706` amber, `#DC2626` merah).
     - **Skala otomatis:** radius kanvas = `max(threshold_cm * 1.35, total_displacement_cm * 1.25)` agar titik akhir selalu terlihat nyaman di dalam area gambar.
     - **Panel legenda ringkas** di sisi kanan/bawah kanvas + catatan mikro: *"Posisi maju merupakan estimasi kamera tunggal."*

3. **`app/ui/widgets/metrics_chart.py`:**
   - Perluas `set_timeseries(points, *, yaw_threshold_deg: float = 30.0, lateral_threshold_cm: float | None = None)`:
     - Garis referensi panel Yaw menggunakan `(-yaw_threshold_deg, yaw_threshold_deg)` secara dinamis (`±30°` atau `±45°`) dan label judul mencantumkan batasnya.
     - Panel Sway/Geser menampilkan garis batas `±lateral_threshold_cm` apabila rentang data mendekati batas atau `min_half_span` tetap proporsional agar osilasi kecil tetap terbaca jelas.

4. **`app/ui/widgets/result_tabs.py` (Baru — reusable untuk `ReviewScreen` & `HistoryScreen`):**
   - Widget `ResultVisualizationTabs(QTabWidget)` dengan 3 tab:
     1. **`Peta Lantai Fukuda`** *(default aktif)* → `FukudaFloorMapWidget`
     2. **`Grafik Waktu (Yaw & Sway)`** → `MetricsChart`
     3. **`Rincian Klinis`** → `QScrollArea` berisi tabel 2 kolom bersih untuk seluruh metrik medis & teknis (Langkah/Status/Protokol, Durasi & Kadensi, Yaw Akhir/Arah/Puncak, Tilt Rata-rata/Absolut/Puncak, Sway Rentang/RMS, Geser Samping, Estimasi Geser Maju, Jarak Total 2D & Status Pergeseran, Mode Sensor, Catatan Kualitas, Catatan Pemeriksa bila ada).
   - Mengekspos properti `floor_map`, `metrics_chart`, dan `clinical_details_label` (atau grid) agar mudah diakses & diuji dari unit test.

### 4.5 Pembaruan Layar UI (`ReviewScreen`, `HistoryScreen`, `TestScreen`)

1. **`ReviewScreen` (`app/ui/screens/review_screen.py`):**
   - **Header:** Judul + ringkasan peserta + pil status utama (`Referensi: ...`).
   - **Banner Interpretasi & Disclaimer:** 1 kartu berwarna semantik menampilkan `headline` (bold) + `plain_summary` (1–2 kalimat) + catatan klinis & disclaimer ringkas di bawahnya (menghemat ruang vertikal dibanding 2 banner terpisah yang lebar!).
   - **1 Baris × 4 Kartu Metrik Utama** (masing-masing dengan label awam+medis, nilai utama, badge status batas, dan `setToolTip(...)` penjelasan singkat):
     1. `Langkah & Protokol` → `50 / 50 langkah` · `Protokol 50 (≤30°, <50 cm)`
     2. `Putaran Badan (Yaw)` → `+14,2° (Kanan)` · badge `Normal (≤ 30°)` / `Signifikan (≥ 30°)`
     3. `Pergeseran Posisi (2D)` → `24,8 cm` · `Samping +12,0 · Maju +21,7*` · badge `Normal (< 50 cm)` / `Perlu Perhatian`
     4. `Stabilitas Tubuh` → `Sway RMS 2,1 cm` · `Tilt maks 4,5°`
   - **Area Bawah:** Kiri (`stretch=3`) = `ResultVisualizationTabs` (Tab 1 `Peta Lantai Fukuda` aktif default); Kanan (`stretch=2`) = kartu `Catatan Pemeriksa` + 4 tombol Simpan/Buang.
   - Pastikan seluruh atribut publik penting yang direferensikan test lama (seperti `metrics_chart`, `clinical_flag_pill`, `steps_value_label`, `yaw_value_label`, `save_button`, dll.) tetap tersedia atau terhubung bersih.

2. **`HistoryScreen` (`app/ui/screens/history_screen.py`):**
   - Panel kanan detail sesi terpilih diperbarui memakai:
     - Header peserta & pil status historis (`Referensi: ...`).
     - **Banner Ringkasan Interpretasi** ringkas (`use_stored_flag=True`).
     - **`ResultVisualizationTabs`** (Tab 1 `Peta Lantai Fukuda` default, Tab 2 `Grafik Waktu`, Tab 3 `Rincian Klinis` termasuk `Catatan Pemeriksa` dan `Catatan Kualitas`).
   - Kolom tabel riwayat tetap ringan & cepat (tidak menambah kueri SQLite tambahan; `timeseries_json` tetap *lazy-loaded* saat baris dipilih).

3. **`TestScreen` (`app/ui/screens/test_screen.py`):**
   - Tambahkan label halus `protocol_hint_label` di panel kanan (mis. `"Protokol 50 langkah · Batas referensi ≤ 30° & < 50 cm"` atau `"Protokol 100 langkah · Batas referensi ≤ 45° & < 100 cm"`) yang otomatis diperbarui oleh `set_target_steps()`, `show_calibrating()`, dan `update_live_metrics()`.
   - Beri sorotan warna halus pada angka `Yaw (Rotasi)` saat `abs(metrics.yaw_deg)` melewati ambang protokol aktif agar operator langsung sadar selama tes berlangsung.

---

## 5. Risiko, Mitigasi, & Strategi Verifikasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| Estimasi geser maju monokular berisik saat peserta membungkuk | Memicu `Perlu Perhatian (Pergeseran)` secara keliru | Tidak pernah memicu status merah `Deviasi Signifikan`; di banner narasi, kartu metrik, Peta Lantai, dan sheet `Keterangan` selalu diberi catatan eksplisit bahwa jarak maju adalah estimasi kamera tunggal. |
| Ukuran `FukudaFST-Patch.zip` melewati `< 100 KB` karena penambahan 2 file widget baru | Gagal uji packaging `test_packaging.py` | Tulis `clinical_criteria.py`, `fukuda_floor_map.py`, dan `result_tabs.py` secara DRY & ringkas tanpa teks boilerplate berlebihan; verifikasi ukuran `.zip` langsung di akhir implementasi. |
| Kontrak *lazy-import* startup terlanggar | Startup lambat & gagal `test_performance_optimizations.py` | Pastikan `clinical_criteria.py` pure Python dan widget baru hanya mengimpor `PySide6` + `app.core.clinical_criteria` (tidak pernah mengimpor `cv2`/`mediapipe`/`openpyxl`), serta `ReviewScreen`/`HistoryScreen` tetap *lazy-instantiated*. |
| Layar `ReviewScreen` / `HistoryScreen` sesak di `1366×768` @ 125% DPI | Tombol Simpan terpotong di bawah viewport | Padatkan kartu dari 2×4 menjadi 1×4, gabung banner interpretasi + disclaimer secara kompak, dan jalankan tes geometris PySide6 offscreen pada ukuran `(1092, 560)` dan `(920, 540)`. |
| Regresi test lama yang memanggil `classify_clinical_flag` atau mengecek widget `ReviewScreen`/`HistoryScreen` | Suite `pytest` gagal | Pertahankan signature backward-compatible `classify_clinical_flag`, simpan referensi `self.metrics_chart` di `ReviewScreen` dan `self.detail_chart` di `HistoryScreen`, lalu jalankan seluruh suite `pytest` (`uv run pytest`). |
