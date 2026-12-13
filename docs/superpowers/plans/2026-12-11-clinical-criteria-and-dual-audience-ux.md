# FST Medical Clinical Criteria & Dual-Audience UI/UX Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Align Fukuda Stepping Test (FST) clinical evaluation with medical standards (adaptive 50-step `30° / 50 cm` and 100-step `45° / 100 cm` protocols, 2D displacement radius, 4-level clinical status with new SPSS code `3`), lock Settings to standard medical protocols, and upgrade Review/History/Test UI/UX with human-readable summaries, 4 primary metric cards, and a 3-tab visualization panel (`Peta Lantai Fukuda`, `Grafik Waktu`, `Rincian Klinis`).

**Architecture:** Phase 1 (`Tasks 1–2`) introduces a pure-Python clinical criteria & interpretation engine (`app/core/clinical_criteria.py`), wires adaptive thresholds & 2D displacement into `FSTSessionEngine`, locks `SettingsStore` & `SettingsDialog` to standard `50`/`100`-step protocols, and extends CSV/Excel/SPSS exporters with backward-compatible code `3` plus displacement/threshold columns. Phase 2 (`Tasks 3–4`) adds reusable `QPainter`-based `FukudaFloorMapWidget`, dynamic threshold support in `MetricsChart`, `ResultVisualizationTabs` (3 tabs), and updated semantic styling/precision formatting in `app/ui/styles.py`. Phase 3 (`Tasks 5–6`) integrates the dual-audience banner, 4-card top row, and 3-tab panel into `ReviewScreen` and `HistoryScreen` (preserving historical DB flags), adds subtle active-protocol threshold feedback on `TestScreen`, updates docs, and verifies full regression tests, `1366×768` @ 125% DPI geometry, lazy-import startup, and `< 100 KB` patch size.

**Tech Stack:** Python 3.12 (`uv`), PySide6 (`QPainter`, `QTabWidget`, `QComboBox`, `QScrollArea`), SQLite3, `openpyxl`, `pytest`, `pytest-qt`.

**Spec:** [2026-12-11-clinical-criteria-and-dual-audience-ux-design.md](file:///c:/projects/fukuda/docs/superpowers/specs/2026-12-11-clinical-criteria-and-dual-audience-ux-design.md)

## Global Constraints

- **Platform & Shell:** Windows 10/11 64-bit, Python `>=3.12,<3.13` via `uv`, Windows PowerShell 5.1 (use `;`, never `&&`; set `$env:QT_QPA_PLATFORM="offscreen"` for headless Qt tests).
- **Zero New Dependencies:** Pure Python + existing PySide6 (`QPainter`), no matplotlib/pyqtgraph or new packages.
- **Startup Lazy-Import Contract:** `mediapipe`, `cv2`, `openpyxl`, and `PySide6.QtMultimedia` MUST NOT be imported before `MainWindow` first paint (`tests/test_performance_optimizations.py` must stay green).
- **Code-Only Patch Limit:** `dist/FukudaFST-Patch.zip` (`app/**/*.py` only) MUST stay strictly `< 150 KB` (`153,600 bytes`). Keep new modules concise and DRY.
- **Historical DB Immutability:** Do NOT mutate existing `clinical_flag` rows in `data/fukuda.db`. Compute derived 2D displacement, thresholds, floor map, and narrative on read in `HistoryScreen` and exporters.
- **Anatomical Coordinate Sign Contract:** `< 0` = anatomical Left (`Kiri`), `> 0` = anatomical Right (`Kanan`) for `yaw_deg`, `tilt_deg`, `sway_cm`, and `est_lateral_shift_cm`; `> 0` = Forward (`Maju`), `< 0` = Backward (`Mundur`) for `est_forward_shift_cm`.
- **Viewport Target:** `ReviewScreen` and `HistoryScreen` must fit cleanly with zero clipped primary controls at `(1092, 560)` (`1366×768` @ 125% DPI) and `(920, 540)` minimum window size.

## Review Focus

- **Boundary precision at both 30° and 45°:** `format_clinical_angle_deg(44.96, threshold_deg=45.0)` must render `+44.96°` (never `+45.0°` while classified `Normal`), and `classify_clinical_flag(44.9, 100, 100)` must return `"Normal"` while `45.0` returns `"Deviasi Signifikan"`.
- **2D displacement priority vs Yaw priority:** On 50-step protocol, `yaw=10°`, `lateral=30 cm`, `forward=40 cm` (`total=50.0 cm`) → `"Perlu Perhatian (Pergeseran)"` (SPSS code `3`); `yaw=35°`, `lateral=40 cm`, `forward=40 cm` (`total=56.6 cm`) → `"Deviasi Signifikan"` (SPSS code `2`) AND `displacement_flag == "Perlu Perhatian"` (code `2`) with narrative explicitly mentioning BOTH rotation and displacement.
- **Historical DB sessions in `HistoryScreen`:** A legacy row with `clinical_flag="Normal"` and `est_lateral_shift_cm=60.0` keeps its stored pill `"Referensi: Normal"`, while the interpretation note transparently surfaces the displacement evaluation without mutating SQLite.
- **Legacy `settings.json` coercion:** Loading `{"target_steps": 70}` normalizes to `50`; loading `{"target_steps": 120}` normalizes to `100`.
- **Patch zip budget:** Verify `FukudaFST-Patch.zip` remains `< 153,600 bytes` after adding all new `.py` files.

---

## File Structure Overview

- **Create:** `app/core/clinical_criteria.py` — Protocol thresholds (`50`/`100` steps), 2D displacement radius, 4-level clinical flag classifier, displacement flag classifier, protocol normalizer, and dual-audience Indonesian narrative interpreter.
- **Modify:** `app/core/__init__.py` — Lazy re-exports for `clinical_criteria` symbols if needed.
- **Modify:** `app/core/session_engine.py` — Delegate `classify_clinical_flag()` to `app.core.clinical_criteria` (backward-compatible signature) and pass `est_lateral_shift_cm`/`est_forward_shift_cm` in `_build_summary()`.
- **Modify:** `app/data/settings_store.py` — Normalize persisted `target_steps` to standard medical protocols `(50, 100)`.
- **Modify:** `app/data/exporter.py` — Add SPSS `clinical_flag_code = 3` (`Perlu Perhatian (Pergeseran)`), `displacement_flag` + `displacement_flag_code`, `total_displacement_cm`, `yaw_threshold_deg`, `displacement_threshold_cm`, and updated `Keterangan` sheet.
- **Modify:** `app/ui/styles.py` — Support `"Perlu Perhatian (Pergeseran)"` variant, threshold-aware `format_clinical_angle_deg(..., threshold_deg=30.0)`, and QSS rules for `InterpretationBanner`, `MicroBadge`, and `ResultTabs`.
- **Create:** `app/ui/widgets/fukuda_floor_map.py` — Pure-`QPainter` minimalist top-down Fukuda mat diagram (origin, 50/100 cm circle, ±30°/±45° sector, displacement vector, final position + heading arrow, monocular forward-estimate footnote).
- **Modify:** `app/ui/widgets/metrics_chart.py` — Dynamic `yaw_threshold_deg` reference lines (`±30°`/`±45°`) and optional lateral threshold context.
- **Create:** `app/ui/widgets/result_tabs.py` — Reusable 3-tab widget (`Peta Lantai Fukuda` default, `Grafik Waktu (Yaw & Sway)`, `Rincian Klinis`) shared by `ReviewScreen` and `HistoryScreen`.
- **Modify:** `app/ui/widgets/__init__.py` — Export new widgets cleanly.
- **Modify:** `app/ui/screens/review_screen.py` — Compact Interpretation Banner, 1×4 primary metric cards with badges & tooltips, and `ResultVisualizationTabs`.
- **Modify:** `app/ui/screens/history_screen.py` — Interpretation Banner (`use_stored_flag=True`) and `ResultVisualizationTabs` in the session detail pane.
- **Modify:** `app/ui/screens/test_screen.py` — Subtle active protocol threshold hint (`50 langkah: ≤30° & <50 cm` vs `100 langkah: ≤45° & <100 cm`) and live Yaw threshold highlight.
- **Modify:** `app/ui/main_window.py` — Replace `SettingsDialog` free `QSpinBox` with standard 50/100-step protocol `QComboBox`.
- **Modify/Create Tests:** `tests/test_clinical_criteria.py` (new), `tests/test_session_engine.py`, `tests/test_exporter.py`, `tests/test_ui_screens.py`, `tests/test_performance_optimizations.py`, `tests/test_packaging.py`.
- **Modify Docs:** `README.md`, `docs/DOKUMENTASI_PROYEK.md`, `scripts/templates/PANDUAN_PENGGUNA.txt`.

---

## Phase 1 — Clinical Criteria Core, Protocol Lock, & SPSS/Excel Export

### Task 1: Create `app/core/clinical_criteria.py` & Integrate into `FSTSessionEngine`

**Files:**
- Create: `app/core/clinical_criteria.py`
- Modify: `app/core/session_engine.py:58-80, 610-625`
- Create Test: `tests/test_clinical_criteria.py`
- Modify Test: `tests/test_session_engine.py`

**Interfaces:**
- Produces in `app/core/clinical_criteria.py`:
  - `STANDARD_PROTOCOL_STEPS = (50, 100)`
  - `CLINICAL_FLAG_INCOMPLETE = "Tidak Lengkap"`
  - `CLINICAL_FLAG_NORMAL = "Normal"`
  - `CLINICAL_FLAG_SIGNIFICANT = "Deviasi Signifikan"`
  - `CLINICAL_FLAG_DISPLACEMENT = "Perlu Perhatian (Pergeseran)"`
  - `DISPLACEMENT_FLAG_INCOMPLETE = "Tidak Lengkap"`
  - `DISPLACEMENT_FLAG_NORMAL = "Normal"`
  - `DISPLACEMENT_FLAG_ATTENTION = "Perlu Perhatian"`
  - `ClinicalThresholds`, `ClinicalInterpretation` frozen dataclasses
  - `normalize_protocol_steps(target_steps: int) -> int`
  - `resolve_clinical_thresholds(target_steps: int, *, yaw_threshold_override_deg: float | None = None, displacement_threshold_override_cm: float | None = None, neutral_deadzone_deg: float = 5.0) -> ClinicalThresholds`
  - `compute_total_displacement_cm(lateral_shift_cm: float, forward_shift_cm: float) -> float`
  - `classify_displacement_flag(lateral_shift_cm: float, forward_shift_cm: float, step_count: int, target_steps: int, *, threshold_cm: float | None = None) -> str`
  - `classify_clinical_flag(final_yaw_deg: float, step_count: int, target_steps: int, threshold_deg: float | None = None, *, lateral_shift_cm: float = 0.0, forward_shift_cm: float = 0.0, displacement_threshold_cm: float | None = None) -> str`
  - `interpret_test_summary(summary: TestSummary, *, use_stored_flag: bool = False) -> ClinicalInterpretation`

- [ ] **Step 1: Write failing unit tests in `tests/test_clinical_criteria.py`** covering:
  - `resolve_clinical_thresholds(50)` → `(50, 30.0, 50.0)` and `resolve_clinical_thresholds(100)` → `(100, 45.0, 100.0)`.
  - `normalize_protocol_steps`: `10 -> 50`, `50 -> 50`, `74 -> 50`, `75 -> 100`, `100 -> 100`, `200 -> 100`.
  - `compute_total_displacement_cm(30.0, 40.0) == 50.0` and NaN/inf safety.
  - `classify_clinical_flag` across all 4 states for both 50-step and 100-step protocols (including `35°` on 100-step = `Normal`, `45°` on 100-step = `Deviasi Signifikan`, `10°` + `(30, 40) cm` on 50-step = `Perlu Perhatian (Pergeseran)`, `35°` + `(40, 40) cm` on 50-step = `Deviasi Signifikan`).
  - `interpret_test_summary` narratives for all 5 clinical cases (`Tidak Lengkap`, `Normal`, `Perlu Perhatian (Pergeseran)`, `Deviasi Signifikan` rotation-only, `Deviasi Signifikan` rotation+displacement) and `use_stored_flag=True` historical mismatch note.
- [ ] **Step 2: Run targeted pytest to confirm tests fail** (`uv run pytest tests/test_clinical_criteria.py`).
- [ ] **Step 3: Implement `app/core/clinical_criteria.py`** cleanly with full docstrings and finite/positive input validation.
- [ ] **Step 4: Wire `classify_clinical_flag` in `app/core/session_engine.py`** so `FSTSessionEngine._build_summary()` passes `lateral_shift_cm=est_lateral_shift_cm`, `forward_shift_cm=est_forward_shift_cm` with adaptive protocol thresholds, and add integration tests in `tests/test_session_engine.py` verifying 50-step displacement trigger and 100-step `45°` threshold.
- [ ] **Step 5: Run `uv run pytest tests/test_clinical_criteria.py tests/test_session_engine.py`** and confirm all pass.

---

### Task 2: Lock Settings Protocol to 50/100 Steps & Extend CSV/Excel/SPSS Exporter

**Files:**
- Modify: `app/data/settings_store.py:10-56`
- Modify: `app/data/exporter.py:21-105, 124-222, 320-350`
- Modify: `app/ui/main_window.py:76-132, 556-590`
- Modify Tests: `tests/test_exporter.py`, `tests/test_ui_screens.py`

**Interfaces:**
- `SettingsStore._coerce_settings()` uses `normalize_protocol_steps()` so `UserSettings.target_steps` is always `50` or `100`.
- `SettingsDialog` replaces `target_steps_spin` with `protocol_combo` (`50` / `100`) and exposes `selected_target_steps() -> int`.
- `app/data/exporter.py`:
  - `_CLINICAL_FLAG_CODES` adds `"Perlu Perhatian (Pergeseran)": 3`.
  - `_DISPLACEMENT_FLAG_CODES = {"Tidak Lengkap": 0, "Normal": 1, "Perlu Perhatian": 2}`.
  - Adds columns `"Ambang Yaw Protokol (deg)"`, `"Ambang Pergeseran Protokol (cm)"`, `"Jarak Pergeseran Total 2D (cm)"`, `"Status Pergeseran (Referensi)"` to `_EXPORT_HEADERS` and corresponding snake_case columns (`yaw_threshold_deg`, `displacement_threshold_cm`, `total_displacement_cm`, `displacement_flag`, `displacement_flag_code`) to `_SPSS_HEADERS`.
  - Updates `Keterangan` sheet documentation cleanly.

- [ ] **Step 1: Write failing tests** in `tests/test_exporter.py` (checking code `3`, `displacement_flag_code`, `total_displacement_cm`, 50 vs 100 step thresholds, updated `Keterangan` sheet) and in `tests/test_ui_screens.py` (checking `SettingsStore` legacy coercion `70->50`, `120->100` and `SettingsDialog` protocol combo selection).
- [ ] **Step 2: Run targeted pytest to confirm failure.**
- [ ] **Step 3: Implement changes in `app/data/settings_store.py`, `app/ui/main_window.py`, and `app/data/exporter.py`.**
- [ ] **Step 4: Run `uv run pytest tests/test_exporter.py tests/test_ui_screens.py`** and confirm all pass.

---

## Phase 2 — Styling, Top-Down Fukuda Floor Map, Dynamic Chart, & Reusable 3-Tab Widget

### Task 3: Update `app/ui/styles.py` & `app/ui/widgets/metrics_chart.py`

**Files:**
- Modify: `app/ui/styles.py:95-145, 380-409`
- Modify: `app/ui/widgets/metrics_chart.py:13-136`
- Modify Test: `tests/test_ui_screens.py`

**Interfaces:**
- `clinical_flag_variant(clinical_flag: str) -> str`: maps `"Normal" -> "ok"`, `"Deviasi Signifikan" -> "error"`, `"Perlu Perhatian (Pergeseran)" -> "warn"`, `"Tidak Lengkap" -> "warn"`.
- `format_clinical_angle_deg(value_deg: float, *, threshold_deg: float = 30.0) -> str`: preserves 2-decimal truncation near `5.0°` and near `threshold_deg` (`threshold_deg - 0.05 <= abs_val < threshold_deg`).
- `CLINICAL_STYLESHEET`: adds compact rules for `QFrame#InterpretationBanner[statusVariant=...]`, `QLabel#MicroBadge[statusVariant=...]`, and `QTabWidget#ResultTabs`.
- `MetricsChart.set_timeseries(points, *, yaw_threshold_deg: float = 30.0, lateral_threshold_cm: float | None = None)`: renders dynamic `±yaw_threshold_deg` lines on Yaw plot and displays threshold reference in titles.

- [ ] **Step 1: Write failing tests** for `format_clinical_angle_deg(44.96, threshold_deg=45.0) == "+44.96°"`, `clinical_flag_variant("Perlu Perhatian (Pergeseran)") == "warn"`, and `MetricsChart` painting with `yaw_threshold_deg=45.0`.
- [ ] **Step 2: Implement updates in `app/ui/styles.py` and `app/ui/widgets/metrics_chart.py`.**
- [ ] **Step 3: Run offscreen Qt tests** (`$env:QT_QPA_PLATFORM="offscreen"; uv run pytest tests/test_ui_screens.py`).

---

### Task 4: Build `FukudaFloorMapWidget` & `ResultVisualizationTabs`

**Files:**
- Create: `app/ui/widgets/fukuda_floor_map.py`
- Create: `app/ui/widgets/result_tabs.py`
- Modify: `app/ui/widgets/__init__.py`
- Modify Test: `tests/test_ui_screens.py`

**Interfaces:**
- `FukudaFloorMapWidget(QWidget)`:
  - `set_result(summary: TestSummary, interpretation: ClinicalInterpretation | None = None) -> None`
  - `clear() -> None`
  - Renders clean top-down Fukuda mat in `paintEvent` (origin `(0,0)`, forward-up axis, concentric `50 cm` / `100 cm` threshold ring, `±30°` / `±45°` normal angle sector, displacement line from origin to `(est_lateral_shift_cm, est_forward_shift_cm)`, final body/heading arrow rotated by `final_yaw_deg`, semantic coloring, compact legend + footnote *"Geser maju = estimasi kamera tunggal"*).
- `ResultVisualizationTabs(QTabWidget)`:
  - Tabs in order: `0: "Peta Lantai Fukuda"` (default), `1: "Grafik Waktu (Yaw & Sway)"`, `2: "Rincian Klinis"`.
  - Exposes `.floor_map`, `.metrics_chart`, `.clinical_details_label`.
  - `set_result(summary: TestSummary, interpretation: ClinicalInterpretation, *, examiner_notes: str = "", timeseries: Sequence[TimeseriesPoint] | None = None) -> None`
  - `clear() -> None`

- [ ] **Step 1: Write failing offscreen Qt tests** in `tests/test_ui_screens.py` verifying:
  - `FukudaFloorMapWidget` renders cleanly (`grab()` / `repaint()`) for empty state, 50-step Normal, 50-step `Perlu Perhatian (Pergeseran)`, and 100-step `Deviasi Signifikan` (including large displacements > 120 cm auto-scaling).
  - `ResultVisualizationTabs` defaults to index `0` (`Peta Lantai Fukuda`), has 3 tabs, updates `metrics_chart` with protocol-matched `yaw_threshold_deg`, and populates `Rincian Klinis` with all medical metrics.
- [ ] **Step 2: Implement `app/ui/widgets/fukuda_floor_map.py`, `app/ui/widgets/result_tabs.py`, and export them in `app/ui/widgets/__init__.py`.**
- [ ] **Step 3: Run offscreen Qt tests and confirm green.**

---

## Phase 3 — Screen Integration (`ReviewScreen`, `HistoryScreen`, `TestScreen`), Docs, & Final Verification

### Task 5: Upgrade `ReviewScreen`, `HistoryScreen`, & `TestScreen`

**Files:**
- Modify: `app/ui/screens/review_screen.py`
- Modify: `app/ui/screens/history_screen.py`
- Modify: `app/ui/screens/test_screen.py`
- Modify Test: `tests/test_ui_screens.py`

**Interfaces:**
- `ReviewScreen`:
  - Adds compact `interpretation_banner` (`QFrame#InterpretationBanner` with `interpretation_headline_label`, `interpretation_body_label`, and compact `disclaimer_label`).
  - Replaces 2×4 card grid with **1×4 primary metric cards**:
    1. `Langkah & Protokol` (`steps_value_label`)
    2. `Putaran Badan (Yaw)` (`yaw_value_label` + `yaw_badge_label`)
    3. `Pergeseran Posisi (2D)` (`displacement_value_label` + `displacement_badge_label`)
    4. `Stabilitas Tubuh` (`stability_value_label`)
    Each card includes a concise Indonesian `setToolTip(...)` explaining the metric in plain language.
  - Lower-left uses `self.result_tabs = ResultVisualizationTabs()` and keeps `self.metrics_chart = self.result_tabs.metrics_chart` alias for backward compatibility.
- `HistoryScreen`:
  - Detail pane renders `detail_interpretation_banner` (`use_stored_flag=True` to keep stored DB `clinical_flag` untouched!) + `self.detail_tabs = ResultVisualizationTabs()` (keeps `self.detail_chart = self.detail_tabs.metrics_chart` alias).
- `TestScreen`:
  - Adds subtle `self.protocol_hint_label` showing active protocol thresholds (`Protokol 50 langkah · Batas referensi ≤ 30° & < 50 cm` or `100 langkah · ≤ 45° & < 100 cm`), updated dynamically by `set_target_steps()`, `show_calibrating()`, and `update_live_metrics()`.
  - Applies subtle semantic highlight on `yaw_value_label` when `abs(metrics.yaw_deg) >= active_yaw_threshold`.

- [ ] **Step 1: Write/update offscreen Qt tests in `tests/test_ui_screens.py`** checking:
  - `ReviewScreen` renders all 4 states (`Normal`, `Perlu Perhatian (Pergeseran)`, `Deviasi Signifikan`, `Tidak Lengkap`) with plain-language summary, 4 primary cards, default tab `0` (`Peta Lantai Fukuda`), and fits cleanly at `(1092, 560)` (`1366×768` @ 125% DPI) without clipped save buttons.
  - `HistoryScreen` preserves legacy stored `clinical_flag` while rendering the floor map, narrative, and clinical details tab.
  - `TestScreen` updates `protocol_hint_label` when switching between 50 and 100 steps.
- [ ] **Step 2: Implement updates to `review_screen.py`, `history_screen.py`, and `test_screen.py`.**
- [ ] **Step 3: Run offscreen Qt tests and confirm all pass.**

---

### Task 6: Documentation Sync & Full Verification Gate (Tests, Startup Lazy-Import, & `< 150 KB` Patch)

**Files:**
- Modify: `README.md`
- Modify: `docs/DOKUMENTASI_PROYEK.md`
- Modify: `scripts/templates/PANDUAN_PENGGUNA.txt`

- [ ] **Step 1: Update user & developer documentation** (`README.md`, `docs/DOKUMENTASI_PROYEK.md`, `scripts/templates/PANDUAN_PENGGUNA.txt`) to document:
  - Standard 50-step (`≤ 30°`, `< 50 cm`) and 100-step (`≤ 45°`, `< 100 cm`) clinical criteria.
  - 4 clinical status categories & SPSS variable codes (`0..3`, plus `displacement_flag_code`).
  - How to read the new `Peta Lantai Fukuda`, `Grafik Waktu`, and `Rincian Klinis` tabs.
- [ ] **Step 2: Run full test suite** (`$env:QT_QPA_PLATFORM="offscreen"; uv run pytest`) including `tests/test_performance_optimizations.py` and `tests/test_packaging.py`.
- [ ] **Step 3: Verify code-only patch size `< 150 KB`** by checking `scripts/build_portable.ps1` patch build (or running the packaging test that validates `< 153,600 bytes`).
- [ ] **Step 4: Final review** of `git status` and `git diff --stat` to confirm everything is clean, minimal, and matches the approved design spec.
