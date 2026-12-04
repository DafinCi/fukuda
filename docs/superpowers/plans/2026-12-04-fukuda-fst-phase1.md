# Fukuda Stepping Test (FST) Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and package the offline Windows desktop application (Phase 1 Full Software) for Fukuda Stepping Test measurement using PySide6, OpenCV/ArUco, MediaPipe Pose, SQLite, CSV/Excel export, and a portable Python 3.12 deployment bundle for non-developer physiotherapy students.

**Architecture:** A single-language Python 3.12 PySide6 desktop app structured around a non-blocking `VisionWorker(QThread)` pipeline feeding a modular `OrientationProvider` interface (`PoseOrientationProvider` and `ArucoOrientationProvider`, ready for Phase 2 `Imu6DofProvider`), an adaptive `CalibrationEngine` + `StepCounter` (with cropped-body knee fallback), and an `FSTSessionEngine` backed by local SQLite (`data/fukuda.db`). Packaging separates `runtime/` (portable Python 3.12 + dependencies including `bleak`/`pyserial`), `app/` (application code + offline assets), and `data/` so initial delivery is one zip and pre-demo hotfixes are `< 100 KB` code patches.

**Tech Stack:** Python 3.12 (64-bit, managed via `uv`), PySide6, `opencv-contrib-python`, `mediapipe` (Tasks `PoseLandmarker` with local `.task` model), `numpy`, `sqlite3`, `openpyxl`, `pytest`, `pytest-qt`, PowerShell portable packager.

**Spec:** [2026-12-04-fukuda-fst-design.md](file:///c:/projects/fukuda/docs/superpowers/specs/2026-12-04-fukuda-fst-design.md)

## Global Constraints

- **Python Runtime:** Pin strictly to Python 3.12 (64-bit) via `uv`; never rely on system Python 3.15.2.
- **100% Offline Runtime:** MediaPipe `.task` model, Indonesian `.wav` voice cues, and SQLite database MUST work with zero internet access on Windows 10/11.
- **Anatomical Coordinate Contract:** `yaw_deg < 0` = participant's anatomical Left (`Kiri`), `yaw_deg > 0` = participant's anatomical Right (`Kanan`); `tilt_deg < 0` = lean toward anatomical Left, `> 0` = Right; `|final_yaw_deg| < 5.0°` = `'Netral'`.
- **Clinical Classification Contract:** Default `target_steps = 50`; `clinical_flag` is `'Tidak Lengkap'` when `step_count < target_steps`, else `'Deviasi Signifikan'` when `|final_yaw_deg| >= 30.0`, else `'Normal'`; UI and exports MUST display a non-diagnostic disclaimer and label lateral/forward displacement as `"Estimasi"`.
- **Camera Compatibility:** Must support both landscape 16:9 laptop webcams (recommended 3.5–4.0 m) and portrait 9:16 / landscape iPhone feeds via DroidCam/Camo USB (recommended 2.5–3.0 m), with frame rotation (`0/90/180/270`) and un-mirroring applied BEFORE MediaPipe Pose and OpenCV ArUco.
- **Phase 1 Scope & Phase 2 Readiness:** Hide IMU UI controls behind `enable_imu_ui: bool = False`, keep `OrientationProvider` modular, and pre-bundle `bleak` and `pyserial` in portable `runtime/` so future Phase 2 IMU updates ship via `FukudaFST-Patch.zip` (`< 100 KB`).
- **Data Safety on Updates:** All user data (`fukuda.db`, `exports/`, `logs/`) MUST live in `data/` outside `app/` so extracting a code patch never overwrites participant records.

## Review Focus

- **Mid-test camera disconnect (iPhone USB bumped / DroidCam drops):** `VisionWorker` detects consecutive frame read failures, stops cleanly without hanging the UI thread, and emits a clear Indonesian error message (`Task 8`).
- **Manual stop with 0 steps or 0.0 s duration:** `FSTSessionEngine` avoids `ZeroDivisionError` and empty-sequence exceptions, producing safe `0.0` cadence/tilt/sway metrics and `clinical_flag = 'Tidak Lengkap'` (`Task 7`).
- **Duplicate NIM caused by whitespace or case differences (`" 2201 "` vs `"2201"`, `"a12"` vs `"A12"`):** Database layer normalizes NIM (`strip().upper()`) on all lookups and writes so duplicate participants cannot be created (`Task 2`).
- **Invalid participant height or empty pose frames during 3-second calibration:** Participant form rejects heights outside `50–250 cm` (`Task 9`), and `CalibrationEngine` returns a structured calibration failure instead of dividing by zero when landmarks are missing (`Task 6`).
- **CSV/Excel export with Indonesian punctuation, quotes, or Excel formula prefixes (`=`, `+`, `-`, `@` in notes):** Exporter writes UTF-8 with BOM for CSV and neutralizes formula prefixes in free-text columns so Excel Windows opens files cleanly without formula execution (`Task 3`).

---

## File Structure Overview

- `pyproject.toml`, `.gitignore` — `uv` Python 3.12 configuration and dev/runtime dependencies.
- `app/config.py` — Path resolution (`APP_DIR`, `DATA_DIR`, `ASSETS_DIR`), `AppConfig`, clinical constants.
- `app/models/domain.py` — Immutable dataclasses shared across CV, storage, and UI layers.
- `app/data/database.py` — SQLite schema initialization, `ParticipantRepository`, `SessionRepository`.
- `app/data/exporter.py` — SPSS-ready CSV (UTF-8-SIG) and Excel (`.xlsx`) exporters.
- `app/sensors/base.py`, `pose_provider.py`, `aruco_provider.py` — `OrientationProvider` protocol and Phase 1 implementations.
- `app/core/camera.py`, `pose_detector.py`, `precheck.py` — Camera discovery/transform, offline MediaPipe PoseLandmarker, pre-test readiness checker.
- `app/core/calibration.py`, `step_counter.py`, `session_engine.py` — 3 s calibration, adaptive 50-step detector with knee fallback, FST state machine & metrics aggregator.
- `app/audio/cue_player.py`, `app/workers/vision_worker.py` — Offline `.wav` playback and real-time `QThread` worker.
- `app/ui/styles.py`, `widgets/{video_canvas,metrics_chart}.py`, `screens/{participant,prep,test,review,history}_screen.py`, `main_window.py`, `app/main.py` — 5-screen PySide6 desktop app.
- `scripts/generate_assets.py`, `scripts/build_portable.ps1`, `scripts/templates/PANDUAN_PENGGUNA.txt` — Offline assets generation and Windows portable/patch packager.

---

### Task 1: Project Scaffolding, Configuration & Domain Models

**Files:**
- Create: `pyproject.toml`
- Modify: `.gitignore`
- Create: `app/__init__.py`
- Create: `app/config.py`
- Create: `app/models/__init__.py`
- Create: `app/models/domain.py`
- Test: `tests/test_config_and_domain.py`

**Interfaces:**
- Consumes: none
- Produces:
  - `app/config.py`: `AppConfig` dataclass (`base_dir`, `app_dir`, `data_dir`, `assets_dir`, `db_path`, `exports_dir`, `logs_dir`, `model_path`, `audio_dir`, `target_steps: int = 50`, `calibration_duration_s: float = 3.0`, `yaw_neutral_deadzone_deg: float = 5.0`, `yaw_clinical_threshold_deg: float = 30.0`, `aruco_marker_size_m: float = 0.14`, `enable_imu_ui: bool = False`), `load_config(base_dir: Path | None = None) -> AppConfig`
  - `app/models/domain.py`: `Participant`, `Landmark2D`, `PoseFrame`, `OrientationSample`, `PrecheckStatus`, `CalibrationBaseline`, `LiveMetrics`, `TimeseriesPoint`, `TestSummary`, `TestSessionRecord`, `CLINICAL_DISCLAIMER_ID: str`

- [ ] **Step 1: Initialize git repo, update `.gitignore`, and create `pyproject.toml`**

Initialize git (`git init`) if `.git` does not exist. Expand `.gitignore` to ignore `.agents`, `.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `data/`, `dist/`, `build/`.
Create `pyproject.toml` with `requires-python = ">=3.12,<3.13"`, runtime dependencies: `PySide6>=6.7`, `opencv-contrib-python>=4.10`, `mediapipe>=0.10.14`, `numpy>=1.26`, `openpyxl>=3.1`, `bleak>=0.22`, `pyserial>=3.5`, and dev dependencies: `pytest>=8.3`, `pytest-qt>=4.4`, `fpdf2>=2.8`. Configure `[tool.pytest.ini_options]` with `pythonpath = ["."]`.

- [ ] **Step 2: Sync the Python 3.12 environment with `uv`**

Run: `uv sync --python 3.12`
Expected: Virtual environment `.venv` created on CPython 3.12 with all packages resolved cleanly (exit code 0).

- [ ] **Step 3: Write failing tests in `tests/test_config_and_domain.py`**

```python
from pathlib import Path
from app.config import load_config
from app.models.domain import CLINICAL_DISCLAIMER_ID, OrientationSample, Participant

def test_load_config_defaults_and_separated_data_dir(tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    assert cfg.data_dir == tmp_path / "data"
    assert cfg.db_path == tmp_path / "data" / "fukuda.db"
    assert cfg.app_dir == tmp_path / "app"
    assert cfg.target_steps == 50
    assert cfg.calibration_duration_s == 3.0
    assert cfg.yaw_neutral_deadzone_deg == 5.0
    assert cfg.yaw_clinical_threshold_deg == 30.0
    assert cfg.aruco_marker_size_m == 0.14
    assert cfg.enable_imu_ui is False

def test_domain_models_and_disclaimer():
    p = Participant(nim="220101", full_name="Budi", age=21, gender="L", height_cm=170.0)
    s = OrientationSample(timestamp_s=1.0, yaw_deg=-12.5, tilt_deg=2.0, confidence=0.9, source="camera_pose")
    assert p.height_cm == 170.0
    assert s.yaw_deg == -12.5
    assert "bukan diagnosis" in CLINICAL_DISCLAIMER_ID.lower()
```

- [ ] **Step 4: Run test to verify it fails**

Run: `uv run pytest tests/test_config_and_domain.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app'`

- [ ] **Step 5: Implement `app/config.py` and `app/models/domain.py`**

Implement `load_config(base_dir: Path | None = None) -> AppConfig` in `app/config.py`, defaulting `base_dir` to `Path(__file__).resolve().parent.parent` (so both dev repo root and deployed `C:\FukudaFST\` resolve `app/` and `data/` consistently) and providing `ensure_data_dirs()` to create `data/`, `data/exports/`, and `data/logs/`.
Define frozen dataclasses in `app/models/domain.py`:
- `Participant(nim: str, full_name: str, age: int | None, gender: str | None, height_cm: float, created_at: str = "", updated_at: str = "")`
- `Landmark2D(x: float, y: float, z: float, visibility: float)`
- `PoseFrame(timestamp_s: float, landmarks: dict[str, Landmark2D], frame_width: int, frame_height: int)` (key names: `"nose"`, `"left_ear"`, `"right_ear"`, `"left_shoulder"`, `"right_shoulder"`, `"left_hip"`, `"right_hip"`, `"left_knee"`, `"right_knee"`, `"left_ankle"`, `"right_ankle"`)
- `OrientationSample(timestamp_s: float, yaw_deg: float, tilt_deg: float, confidence: float, source: str)`
- `PrecheckStatus(full_body_visible: bool, centered: bool, scale_ok: bool, lighting_ok: bool, aruco_visible: bool | None, ready: bool, messages: tuple[str, ...])`
- `CalibrationBaseline(participant_height_cm: float, height_px: float, torso_px: float, leg_length_px: float, thigh_length_px: float, cm_per_px: float, baseline_hip_center_x: float, baseline_yaw_deg: float, baseline_tilt_deg: float, sample_count: int)`
- `LiveMetrics(state: str, step_count: int, target_steps: int, elapsed_s: float, calibration_remaining_s: float, yaw_deg: float, tilt_deg: float, sway_cm: float, rotation_direction: str, fallback_active: bool, quality_warnings: tuple[str, ...])`
- `TimeseriesPoint(t: float, yaw: float, tilt: float, sway_cm: float, steps: int)`
- `TestSummary(sensor_mode: str, completion_status: str, target_steps: int, step_count: int, duration_s: float, cadence_spm: float, final_yaw_deg: float, max_abs_yaw_deg: float, rotation_direction: str, clinical_flag: str, mean_tilt_deg: float, mean_abs_tilt_deg: float, max_abs_tilt_deg: float, sway_range_cm: float, sway_rms_cm: float, est_lateral_shift_cm: float, est_forward_shift_cm: float, quality_notes: str, timeseries: tuple[TimeseriesPoint, ...])`
- `TestSessionRecord(id: int, participant_nim: str, participant_name: str, participant_age: int | None, participant_gender: str | None, participant_height_cm: float, tested_at: str, summary: TestSummary, examiner_notes: str)`
- `CLINICAL_DISCLAIMER_ID = "Catatan: Hasil ini merupakan data bantu pengukuran Fukuda Stepping Test, bukan diagnosis medis mandiri."`

- [ ] **Step 6: Run tests and verify they pass**

Run: `uv run pytest tests/test_config_and_domain.py -v`
Expected: PASS (2 passed)

- [ ] **Step 7: Commit**

```powershell
git add .gitignore pyproject.toml uv.lock app/__init__.py app/config.py app/models/__init__.py app/models/domain.py tests/test_config_and_domain.py
git commit -m "chore: scaffold Python 3.12 project, config, and domain models"
```

---

### Task 2: SQLite Database Layer (Participants & Test Sessions)

**Files:**
- Create: `app/data/__init__.py`
- Create: `app/data/database.py`
- Test: `tests/test_database.py`

**Interfaces:**
- Consumes: `Participant`, `TestSummary`, `TestSessionRecord`, `TimeseriesPoint` from `app.models.domain`
- Produces:
  - `normalize_nim(nim: str) -> str`
  - `Database(db_path: Path)`: `initialize() -> None`, `close() -> None`
  - `ParticipantRepository(db: Database)`: `get_by_nim(nim: str) -> Participant | None`, `upsert(participant: Participant) -> Participant`, `count_sessions(nim: str) -> int`, `list_all() -> list[Participant]`
  - `SessionRepository(db: Database)`: `save_session(nim: str, summary: TestSummary, examiner_notes: str = "", tested_at: str | None = None) -> int`, `get_session(session_id: int) -> TestSessionRecord | None`, `list_sessions(query: str = "", date_prefix: str = "") -> list[TestSessionRecord]`, `delete_session(session_id: int) -> bool`

- [ ] **Step 1: Write failing tests in `tests/test_database.py`**

```python
from pathlib import Path
import pytest
from app.data.database import Database, ParticipantRepository, SessionRepository, normalize_nim
from app.models.domain import Participant, TestSummary, TimeseriesPoint

def _sample_summary(step_count: int = 50, completion_status: str = "completed", clinical_flag: str = "Normal") -> TestSummary:
    return TestSummary(
        sensor_mode="camera_pose", completion_status=completion_status, target_steps=50,
        step_count=step_count, duration_s=42.5, cadence_spm=70.6, final_yaw_deg=-14.2,
        max_abs_yaw_deg=18.0, rotation_direction="Kiri", clinical_flag=clinical_flag,
        mean_tilt_deg=-1.5, mean_abs_tilt_deg=2.1, max_abs_tilt_deg=5.4,
        sway_range_cm=6.2, sway_rms_cm=1.8, est_lateral_shift_cm=-3.0,
        est_forward_shift_cm=22.0, quality_notes="",
        timeseries=(TimeseriesPoint(t=0.0, yaw=0.0, tilt=0.0, sway_cm=0.0, steps=0),),
    )

def test_nim_normalization_prevents_whitespace_and_case_duplicates(tmp_path: Path):
    db = Database(tmp_path / "nested" / "fukuda.db")
    db.initialize()
    repo = ParticipantRepository(db)
    repo.upsert(Participant(nim="  fis001 ", full_name="Ani", age=20, gender="P", height_cm=160.0))
    found = repo.get_by_nim("FIS001")
    assert found is not None
    assert found.nim == "FIS001"
    assert found.full_name == "Ani"
    repo.upsert(Participant(nim="fis001", full_name="Ani Updated", age=21, gender="P", height_cm=161.0))
    assert len(repo.list_all()) == 1
    assert repo.get_by_nim("FIS001").full_name == "Ani Updated"
    db.close()

def test_save_list_filter_and_delete_sessions(tmp_path: Path):
    db = Database(tmp_path / "fukuda.db")
    db.initialize()
    p_repo, s_repo = ParticipantRepository(db), SessionRepository(db)
    p_repo.upsert(Participant(nim="220101", full_name="Budi Santoso", age=22, gender="L", height_cm=172.0))
    sid1 = s_repo.save_session("220101", _sample_summary(), examiner_notes="Stabil", tested_at="2026-12-04T10:00:00")
    sid2 = s_repo.save_session("220101", _sample_summary(30, "manual_stop", "Tidak Lengkap"), examiner_notes="Pusing", tested_at="2026-12-05T11:00:00")
    assert p_repo.count_sessions("220101") == 2
    assert len(s_repo.list_sessions(query="budi")) == 2
    assert len(s_repo.list_sessions(date_prefix="2026-12-05")) == 1
    rec = s_repo.get_session(sid2)
    assert rec is not None and rec.summary.completion_status == "manual_stop"
    assert rec.summary.clinical_flag == "Tidak Lengkap"
    assert rec.summary.mean_abs_tilt_deg == 2.1
    assert len(rec.summary.timeseries) == 1
    assert s_repo.delete_session(sid1) is True
    assert p_repo.count_sessions("220101") == 1
    db.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_database.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.data'`

- [ ] **Step 3: Implement `app/data/database.py`**

Implement `normalize_nim(nim: str) -> str` (`nim.strip().upper()`, raising `ValueError` if empty).
Implement `Database` creating parent directories automatically, enabling `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL`, and executing the exact `participants` and `test_sessions` DDL from Section 7 of the spec (including `completion_status`, `mean_tilt_deg`, `mean_abs_tilt_deg`, `max_abs_tilt_deg`, `timeseries_json`).
Implement `ParticipantRepository` and `SessionRepository` serializing/deserializing `timeseries` to compact JSON (`[{"t":..., "yaw":..., "tilt":..., "sway_cm":..., "steps":...}]`) and ordering `list_sessions()` newest-first (`tested_at DESC, id DESC`).

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_database.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```powershell
git add app/data/__init__.py app/data/database.py tests/test_database.py
git commit -m "feat: add SQLite repositories for participants and FST sessions"
```

---

### Task 3: SPSS-Ready CSV & Excel Exporter

**Files:**
- Create: `app/data/exporter.py`
- Test: `tests/test_exporter.py`

**Interfaces:**
- Consumes: `TestSessionRecord`, `CLINICAL_DISCLAIMER_ID` from `app.models.domain`
- Produces:
  - `sanitize_spreadsheet_cell(value: str) -> str`
  - `export_sessions_csv(sessions: list[TestSessionRecord], output_path: Path) -> Path`
  - `export_sessions_xlsx(sessions: list[TestSessionRecord], output_path: Path) -> Path`

- [ ] **Step 1: Write failing tests in `tests/test_exporter.py`**

```python
import csv
from pathlib import Path
import openpyxl
from app.data.exporter import export_sessions_csv, export_sessions_xlsx
from app.models.domain import CLINICAL_DISCLAIMER_ID, TestSessionRecord, TestSummary

def _record(notes: str = "Normal, stabil") -> TestSessionRecord:
    return TestSessionRecord(
        id=1, participant_nim="220101", participant_name="Siti, A.", participant_age=21,
        participant_gender="P", participant_height_cm=162.0, tested_at="2026-12-04T10:15:00",
        examiner_notes=notes,
        summary=TestSummary(
            sensor_mode="camera_aruco", completion_status="completed", target_steps=50,
            step_count=50, duration_s=40.0, cadence_spm=75.0, final_yaw_deg=34.5,
            max_abs_yaw_deg=36.0, rotation_direction="Kanan", clinical_flag="Deviasi Signifikan",
            mean_tilt_deg=1.2, mean_abs_tilt_deg=2.4, max_abs_tilt_deg=6.1,
            sway_range_cm=7.5, sway_rms_cm=2.2, est_lateral_shift_cm=4.0,
            est_forward_shift_cm=30.0, quality_notes="", timeseries=(),
        ),
    )

def test_exporter_sanitizes_formula_injection_and_handles_csv_special_chars(tmp_path: Path):
    csv_path = export_sessions_csv([_record(notes='=SUM(A1:A2), "ok"')], tmp_path / "out.csv")
    raw = csv_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8-SIG for Windows Excel
    rows = list(csv.DictReader(csv_path.open("r", encoding="utf-8-sig", newline="")))
    assert len(rows) == 1
    assert rows[0]["NIM"] == "220101"
    assert rows[0]["Status Klinis (Referensi)"] == "Deviasi Signifikan"
    assert "Estimasi" in " ".join(rows[0].keys())
    assert rows[0]["Catatan Pemeriksa"].startswith("'=SUM")

def test_export_xlsx_creates_data_and_info_sheets(tmp_path: Path):
    xlsx_path = export_sessions_xlsx([_record()], tmp_path / "out.xlsx")
    wb = openpyxl.load_workbook(xlsx_path)
    assert "Data FST" in wb.sheetnames
    assert "Keterangan" in wb.sheetnames
    ws = wb["Data FST"]
    headers = [cell.value for cell in ws[1]]
    assert "Yaw Akhir (deg)" in headers
    assert "Tilt Rata-rata Absolut (deg)" in headers
    assert "Estimasi Geser Samping (cm)" in headers
    assert "Estimasi Maju (cm)" in headers
    assert ws.max_row == 2
    info_text = " ".join(str(cell.value or "") for row in wb["Keterangan"].iter_rows() for cell in row)
    assert CLINICAL_DISCLAIMER_ID in info_text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_exporter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.data.exporter'`

- [ ] **Step 3: Implement `app/data/exporter.py`**

Implement `sanitize_spreadsheet_cell(value: str) -> str` prefixing a single quote `'` when a stripped text value begins with `=`, `+`, `-`, `@`, `\t`, or `\r` (only applied to free-text fields like `participant_name`, `examiner_notes`, `quality_notes`, NOT numeric columns).
Implement `export_sessions_csv` (encoding `utf-8-sig`, 1 row per session with all participant + metric columns, explicitly labeling displacement columns `"Estimasi Geser Samping (cm)"` and `"Estimasi Maju (cm)"` and handling empty lists by still writing the header row).
Implement `export_sessions_xlsx` using `openpyxl` with styled bold header row, auto-fitted column widths, frozen top row on sheet `"Data FST"`, and a second `"Keterangan"` sheet containing `CLINICAL_DISCLAIMER_ID`, coordinate sign explanation (`< 0` Kiri anatomi, `> 0` Kanan anatomi), and threshold notes (`< 5°` Netral, `>= 30°` Deviasi Signifikan).

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_exporter.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```powershell
git add app/data/exporter.py tests/test_exporter.py
git commit -m "feat: add SPSS-ready CSV and Excel exporters with formula sanitization"
```

---

### Task 4: Modular Orientation Providers (Pose & ArUco 3D)

**Files:**
- Create: `app/sensors/__init__.py`
- Create: `app/sensors/base.py`
- Create: `app/sensors/pose_provider.py`
- Create: `app/sensors/aruco_provider.py`
- Test: `tests/test_orientation_providers.py`

**Interfaces:**
- Consumes: `PoseFrame`, `Landmark2D`, `OrientationSample` from `app.models.domain`
- Produces:
  - `app/sensors/base.py`: `OrientationProvider(Protocol)` with `source_name: str`, `set_zero_offset(yaw_deg: float, tilt_deg: float) -> None`, `reset() -> None`, `update(frame_bgr: np.ndarray | None, pose: PoseFrame | None, timestamp_s: float) -> OrientationSample | None`
  - `app/sensors/pose_provider.py`: `PoseOrientationProvider(ema_alpha: float = 0.25)`
  - `app/sensors/aruco_provider.py`: `ArucoOrientationProvider(marker_size_m: float = 0.14, marker_id: int = 0, fallback_provider: PoseOrientationProvider | None = None, ema_alpha: float = 0.3)` plus `last_used_fallback: bool` property

- [ ] **Step 1: Write failing tests in `tests/test_orientation_providers.py`**

```python
import cv2
import numpy as np
from app.models.domain import Landmark2D, PoseFrame
from app.sensors.aruco_provider import ArucoOrientationProvider
from app.sensors.pose_provider import PoseOrientationProvider

def _pose_with_turn(yaw_rad: float = 0.0, tilt_rad: float = 0.0) -> PoseFrame:
    # Unmirrored camera facing participant: anatomical LEFT shoulder is on image RIGHT (+x).
    # Turning toward anatomical LEFT moves left shoulder BACK (+z) and right shoulder FORWARD (-z).
    half_w = 0.15
    dx = half_w * np.cos(yaw_rad)
    dz = half_w * np.sin(yaw_rad)
    dy = half_w * np.sin(tilt_rad)
    # Anatomical Left lean (tilt < 0): left shoulder drops lower (larger image y).
    lm = {
        "left_shoulder": Landmark2D(x=0.5 + dx, y=0.3 - dy, z=-dz, visibility=0.95),
        "right_shoulder": Landmark2D(x=0.5 - dx, y=0.3 + dy, z=+dz, visibility=0.95),
        "left_hip": Landmark2D(x=0.5 + 0.8 * dx, y=0.6 - 0.8 * dy, z=-0.8 * dz, visibility=0.95),
        "right_hip": Landmark2D(x=0.5 - 0.8 * dx, y=0.6 + 0.8 * dy, z=+0.8 * dz, visibility=0.95),
    }
    return PoseFrame(timestamp_s=1.0, landmarks=lm, frame_width=640, frame_height=480)

def test_pose_provider_anatomical_left_right_and_tilt_signs():
    p = PoseOrientationProvider(ema_alpha=1.0)
    left_turn = p.update(None, _pose_with_turn(yaw_rad=-np.deg2rad(30.0)), 1.0)
    assert left_turn is not None and left_turn.yaw_deg < -20.0
    p.reset()
    right_turn = p.update(None, _pose_with_turn(yaw_rad=np.deg2rad(30.0)), 2.0)
    assert right_turn is not None and right_turn.yaw_deg > 20.0
    p.reset()
    left_lean = p.update(None, _pose_with_turn(tilt_rad=-np.deg2rad(10.0)), 3.0)
    assert left_lean is not None and left_lean.tilt_deg < -5.0

def test_pose_provider_applies_zero_offset():
    p = PoseOrientationProvider(ema_alpha=1.0)
    p.set_zero_offset(yaw_deg=10.0, tilt_deg=-2.0)
    sample = p.update(None, _pose_with_turn(yaw_rad=np.deg2rad(10.0), tilt_rad=-np.deg2rad(2.0)), 1.0)
    assert sample is not None
    assert abs(sample.yaw_deg) < 2.0
    assert abs(sample.tilt_deg) < 1.0

def test_aruco_provider_detects_marker_and_falls_back_on_occlusion():
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    marker_img = cv2.aruco.generateImageMarker(aruco_dict, 0, 160)
    canvas = np.full((480, 640, 3), 255, dtype=np.uint8)
    canvas[160:320, 240:400] = cv2.cvtColor(marker_img, cv2.COLOR_GRAY2BGR)
    provider = ArucoOrientationProvider(marker_size_m=0.14, ema_alpha=1.0)
    pose = _pose_with_turn(yaw_rad=0.0)
    s_visible = provider.update(canvas, pose, 1.0)
    assert s_visible is not None and s_visible.source == "camera_aruco"
    assert abs(s_visible.yaw_deg) < 5.0 and provider.last_used_fallback is False
    # Blank frame simulates arm occlusion -> seamless fallback to PoseOrientationProvider
    blank = np.full((480, 640, 3), 255, dtype=np.uint8)
    s_occluded = provider.update(blank, _pose_with_turn(yaw_rad=np.deg2rad(25.0)), 1.1)
    assert s_occluded is not None and provider.last_used_fallback is True
    assert s_occluded.yaw_deg > 15.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_orientation_providers.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.sensors'`

- [ ] **Step 3: Implement `base.py`, `pose_provider.py`, and `aruco_provider.py`**

- In `app/sensors/base.py`: define `OrientationProvider(Protocol)`.
- In `app/sensors/pose_provider.py`: compute anatomical yaw using weighted shoulder (0.65) + hip (0.35) horizontal & depth vector on unmirrored frames (`atan2(z_right - z_left, x_left - x_right)` in degrees so turning toward participant's anatomical Left gives `< 0` and Right gives `> 0`); compute anatomical frontal tilt (`atan2(y_right - y_left, x_left - x_right)` in degrees so leaning toward participant's anatomical Left gives `< 0` and Right gives `> 0`); apply EMA smoothing (`ema_alpha`) and subtract `zero_offset`.
- In `app/sensors/aruco_provider.py`: detect `DICT_4X4_50` marker ID `marker_id` via `cv2.aruco.ArucoDetector`, estimate 3D pose with `cv2.solvePnP` (`SOLVEPNP_IPPE_SQUARE`) using pinhole intrinsics derived from frame width/height (`fx = fy = 0.9 * max(w, h)`), extract anatomical yaw from `cv2.Rodrigues(rvec)` matching the exact same sign contract (`< 0` anatomical Left, `> 0` anatomical Right), and take frontal tilt from pose when available (or marker roll otherwise). When marker is absent, delegate cleanly to `fallback_provider` and set `last_used_fallback = True`.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_orientation_providers.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```powershell
git add app/sensors/__init__.py app/sensors/base.py app/sensors/pose_provider.py app/sensors/aruco_provider.py tests/test_orientation_providers.py
git commit -m "feat: add modular OrientationProvider with Pose and ArUco 3D implementations"
```

---

### Task 5: Camera Pipeline, Offline Pose Detector & Pre-Test Checker

**Files:**
- Create: `app/core/__init__.py`
- Create: `app/core/camera.py`
- Create: `app/core/pose_detector.py`
- Create: `app/core/precheck.py`
- Test: `tests/test_camera_and_precheck.py`

**Interfaces:**
- Consumes: `Landmark2D`, `PoseFrame`, `PrecheckStatus` from `app.models.domain`
- Produces:
  - `app/core/camera.py`: `CameraDevice(index: int, name: str)`, `list_cameras(max_index: int = 6) -> list[CameraDevice]`, `transform_frame(frame_bgr: np.ndarray, rotation_deg: int = 0, mirror: bool = False) -> np.ndarray`, `CameraStream(index: int)` (`open() -> bool`, `read() -> tuple[bool, np.ndarray | None]`, `release() -> None`)
  - `app/core/pose_detector.py`: `OfflinePoseDetector(model_path: Path)` (`detect(frame_bgr: np.ndarray, timestamp_ms: int) -> PoseFrame | None`, `close() -> None`), `draw_pose_overlay(frame_bgr: np.ndarray, pose: PoseFrame | None) -> np.ndarray`
  - `app/core/precheck.py`: `PreTestChecker(require_aruco: bool = False, min_visibility: float = 0.5)` with `evaluate(frame_bgr: np.ndarray, pose: PoseFrame | None, aruco_detected: bool | None = None) -> PrecheckStatus`

- [ ] **Step 1: Write failing tests in `tests/test_camera_and_precheck.py`**

```python
from pathlib import Path
import numpy as np
import pytest
from app.core.camera import transform_frame
from app.core.pose_detector import OfflinePoseDetector
from app.core.precheck import PreTestChecker
from app.models.domain import Landmark2D, PoseFrame

def _full_body_pose(ankle_vis: float = 0.9, hip_x: float = 0.5, head_y: float = 0.12, ankle_y: float = 0.88) -> PoseFrame:
    lm = {
        "nose": Landmark2D(hip_x, head_y, 0.0, 0.95),
        "left_ear": Landmark2D(hip_x + 0.03, head_y, 0.0, 0.9),
        "right_ear": Landmark2D(hip_x - 0.03, head_y, 0.0, 0.9),
        "left_shoulder": Landmark2D(hip_x + 0.10, 0.28, 0.0, 0.95),
        "right_shoulder": Landmark2D(hip_x - 0.10, 0.28, 0.0, 0.95),
        "left_hip": Landmark2D(hip_x + 0.08, 0.52, 0.0, 0.95),
        "right_hip": Landmark2D(hip_x - 0.08, 0.52, 0.0, 0.95),
        "left_knee": Landmark2D(hip_x + 0.08, 0.70, 0.0, 0.95),
        "right_knee": Landmark2D(hip_x - 0.08, 0.70, 0.0, 0.95),
        "left_ankle": Landmark2D(hip_x + 0.08, ankle_y, 0.0, ankle_vis),
        "right_ankle": Landmark2D(hip_x - 0.08, ankle_y, 0.0, ankle_vis),
    }
    return PoseFrame(timestamp_s=0.0, landmarks=lm, frame_width=640, frame_height=480)

def test_transform_frame_rotation_and_mirror():
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    img[0, 0] = (10, 20, 30)
    rot90 = transform_frame(img, rotation_deg=90, mirror=False)
    assert rot90.shape == (200, 100, 3)
    flipped = transform_frame(img, rotation_deg=0, mirror=True)
    assert tuple(flipped[0, 199]) == (10, 20, 30)

def test_offline_pose_detector_raises_clear_error_when_model_missing(tmp_path: Path):
    with pytest.raises(FileNotFoundError, match="pose_landmarker"):
        OfflinePoseDetector(tmp_path / "pose_landmarker_full.task")

def test_precheck_passes_for_centered_full_body_and_fails_on_clipped_ankles_or_dark_frame():
    bright = np.full((480, 640, 3), 140, dtype=np.uint8)
    dark = np.full((480, 640, 3), 15, dtype=np.uint8)
    checker = PreTestChecker(require_aruco=True)
    ok = checker.evaluate(bright, _full_body_pose(), aruco_detected=True)
    assert ok.ready is True and ok.full_body_visible is True and ok.lighting_ok is True
    clipped = checker.evaluate(bright, _full_body_pose(ankle_vis=0.1), aruco_detected=True)
    assert clipped.ready is False and clipped.full_body_visible is False
    dim = checker.evaluate(dark, _full_body_pose(), aruco_detected=True)
    assert dim.ready is False and dim.lighting_ok is False
    no_marker = checker.evaluate(bright, _full_body_pose(), aruco_detected=False)
    assert no_marker.ready is False and no_marker.aruco_visible is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_camera_and_precheck.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.core'`

- [ ] **Step 3: Implement `camera.py`, `pose_detector.py`, and `precheck.py`**

- In `app/core/camera.py`: implement `transform_frame` supporting `rotation_deg in {0, 90, 180, 270}` (`cv2.rotate`) and horizontal flip (`cv2.flip(..., 1)`); implement `CameraStream` trying `cv2.CAP_DSHOW` on Windows with fallback to default backend; implement `list_cameras(max_index=6)` probing available indices safely without leaving open handles.
- In `app/core/pose_detector.py`: validate `model_path.exists()` (raising `FileNotFoundError` immediately so it never tries downloading online), initialize `mediapipe.tasks.vision.PoseLandmarker` in `RunningMode.VIDEO` with `base_options=BaseOptions(model_asset_path=str(model_path))`, convert BGR->RGB, enforce monotonically increasing `timestamp_ms`, map the 11 required MediaPipe landmark indices (`0, 7, 8, 11, 12, 23, 24, 25, 26, 27, 28`) into `PoseFrame`, and provide `draw_pose_overlay`.
- In `app/core/precheck.py`: check all 8 required core landmarks (shoulders, hips, knees, ankles) have `visibility >= min_visibility` and lie inside `[0.02, 0.98]`, hip center `x` within `[0.25, 0.75]`, vertical body span within `[0.40, 0.92]` of frame height (guidance to step closer/farther), mean grayscale luminance `>= 40`, and ArUco status if `require_aruco` is True; populate Indonesian guidance strings in `messages`.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_camera_and_precheck.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```powershell
git add app/core/__init__.py app/core/camera.py app/core/pose_detector.py app/core/precheck.py tests/test_camera_and_precheck.py
git commit -m "feat: add camera transform, offline MediaPipe Pose wrapper, and pre-test checker"
```

---

### Task 6: Adaptive 3-Second Calibration & Step Counter (with Cropped-Body Fallback)

**Files:**
- Create: `app/core/calibration.py`
- Create: `app/core/step_counter.py`
- Test: `tests/test_calibration_and_steps.py`

**Interfaces:**
- Consumes: `PoseFrame`, `OrientationSample`, `CalibrationBaseline` from `app.models.domain`
- Produces:
  - `app/core/calibration.py`: `CalibrationEngine(participant_height_cm: float, duration_s: float = 3.0)` with `start(now_s: float) -> None`, `add_sample(pose: PoseFrame | None, orientation: OrientationSample | None, now_s: float) -> tuple[bool, float]` (`done, remaining_s`), `finalize() -> CalibrationBaseline` (raises `ValueError` if insufficient valid samples)
  - `app/core/step_counter.py`: `StepCounter(baseline: CalibrationBaseline, min_interval_s: float = 0.25)` with `update(pose: PoseFrame | None, timestamp_s: float) -> int` (returns total `step_count`), properties `step_count: int`, `used_knee_fallback: bool`

- [ ] **Step 1: Write failing tests in `tests/test_calibration_and_steps.py`**

```python
import numpy as np
import pytest
from app.core.calibration import CalibrationEngine
from app.core.step_counter import StepCounter
from app.models.domain import Landmark2D, OrientationSample, PoseFrame

def _standing_pose(t: float, left_lift: float = 0.0, right_lift: float = 0.0, ankle_vis: float = 0.95, scale: float = 1.0) -> PoseFrame:
    # Vertical height in normalized coords: ear at 0.15, ankle at 0.15 + 0.70*scale
    hip_y = 0.15 + 0.35 * scale
    knee_y = 0.15 + 0.53 * scale
    ankle_y = 0.15 + 0.70 * scale
    lm = {
        "nose": Landmark2D(0.5, 0.15, 0.0, 0.95),
        "left_ear": Landmark2D(0.53, 0.15, 0.0, 0.95),
        "right_ear": Landmark2D(0.47, 0.15, 0.0, 0.95),
        "left_shoulder": Landmark2D(0.58, 0.15 + 0.12 * scale, 0.0, 0.95),
        "right_shoulder": Landmark2D(0.42, 0.15 + 0.12 * scale, 0.0, 0.95),
        "left_hip": Landmark2D(0.56, hip_y, 0.0, 0.95),
        "right_hip": Landmark2D(0.44, hip_y, 0.0, 0.95),
        "left_knee": Landmark2D(0.56, knee_y - left_lift * 0.8, 0.0, 0.95),
        "right_knee": Landmark2D(0.44, knee_y - right_lift * 0.8, 0.0, 0.95),
        "left_ankle": Landmark2D(0.56, ankle_y - left_lift, 0.0, ankle_vis),
        "right_ankle": Landmark2D(0.44, ankle_y - right_lift, 0.0, ankle_vis),
    }
    return PoseFrame(timestamp_s=t, landmarks=lm, frame_width=640, frame_height=480)

def test_calibration_scales_adaptively_for_short_and_tall_participants():
    for height_cm, scale in [(150.0, 0.8), (185.0, 1.0)]:
        cal = CalibrationEngine(participant_height_cm=height_cm, duration_s=3.0)
        cal.start(0.0)
        for i in range(31):
            t = i * 0.1
            done, _ = cal.add_sample(_standing_pose(t, scale=scale), OrientationSample(t, 4.0, -1.5, 0.9, "camera_pose"), t)
        assert done is True
        base = cal.finalize()
        assert abs(base.cm_per_px * base.height_px - height_cm) < 0.5
        assert abs(base.baseline_yaw_deg - 4.0) < 0.1
        assert base.torso_px > 0 and base.thigh_length_px > 0

def test_calibration_fails_gracefully_when_no_valid_frames():
    cal = CalibrationEngine(participant_height_cm=170.0, duration_s=3.0)
    cal.start(0.0)
    cal.add_sample(None, None, 3.1)
    with pytest.raises(ValueError, match="kalibrasi"):
        cal.finalize()

def test_step_counter_counts_50_steps_ignores_jitter_and_handles_cropped_ankles():
    cal = CalibrationEngine(participant_height_cm=170.0, duration_s=1.0)
    cal.start(0.0)
    for i in range(11):
        cal.add_sample(_standing_pose(i * 0.1), OrientationSample(i * 0.1, 0.0, 0.0, 0.9, "camera_pose"), i * 0.1)
    counter = StepCounter(cal.finalize(), min_interval_s=0.25)
    t = 1.0
    # Micro-jitter should yield 0 steps
    for _ in range(10):
        counter.update(_standing_pose(t, left_lift=0.005, right_lift=0.005), t)
        t += 0.1
    assert counter.step_count == 0
    # 50 alternating steps; ankles disappear after step 30 to test cropped-body knee fallback
    for step_idx in range(50):
        ankle_vis = 0.95 if step_idx < 30 else 0.05
        is_left = (step_idx % 2 == 0)
        for lift in (0.0, 0.08, 0.0):
            counter.update(
                _standing_pose(t, left_lift=lift if is_left else 0.0, right_lift=0.0 if is_left else lift, ankle_vis=ankle_vis),
                t,
            )
            t += 0.15
    assert counter.step_count == 50
    assert counter.used_knee_fallback is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_calibration_and_steps.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.core.calibration'`

- [ ] **Step 3: Implement `app/core/calibration.py` and `app/core/step_counter.py`**

- In `app/core/calibration.py`: accumulate valid frames where hips, shoulders, knees, and ankles have `visibility >= 0.5`; use medians across collected frames to compute `height_px` (mid-ear/nose to mid-ankle in pixels), `torso_px` (mid-shoulder to mid-hip in pixels), `leg_length_px`, `thigh_length_px`, `cm_per_px = participant_height_cm / height_px`, `baseline_hip_center_x`, `baseline_yaw_deg`, and `baseline_tilt_deg`. Require at least 5 valid frames (or raise `ValueError("Data kalibrasi tidak cukup...")` with Indonesian message).
- In `app/core/step_counter.py`: track per-foot lift state (`DOWN` / `UP`) using hysteresis (`up_thresh = 0.12`, `down_thresh = 0.05` normalized by `leg_length_px` when both ankles are visible `>= 0.45`, or automatically switching to knee lift vs hip normalized by `thigh_length_px` with `up_thresh = 0.15`, `down_thresh = 0.06` when an ankle drops out of frame—setting `used_knee_fallback = True`). Increment `step_count` on `DOWN -> UP` transition when `(timestamp_s - last_step_time) >= min_interval_s` and alternating foot (with safe timeout `> 1.2s` to allow same-foot recovery if one side was momentarily occluded).

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_calibration_and_steps.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```powershell
git add app/core/calibration.py app/core/step_counter.py tests/test_calibration_and_steps.py
git commit -m "feat: add 3-second adaptive calibration and step counter with knee fallback"
```

---

### Task 7: FST Session State Machine & Metrics Aggregator

**Files:**
- Create: `app/core/session_engine.py`
- Test: `tests/test_session_engine.py`

**Interfaces:**
- Consumes: `AppConfig` (`app.config`), `PoseFrame`, `OrientationSample`, `CalibrationBaseline`, `LiveMetrics`, `TestSummary`, `TimeseriesPoint` (`app.models.domain`), `CalibrationEngine` (`app.core.calibration`), `StepCounter` (`app.core.step_counter`)
- Produces:
  - `classify_rotation_direction(final_yaw_deg: float, neutral_deadzone_deg: float = 5.0) -> str`
  - `classify_clinical_flag(final_yaw_deg: float, step_count: int, target_steps: int, threshold_deg: float = 30.0) -> str`
  - `FSTSessionEngine(config: AppConfig)`:
    - States: `"IDLE" | "PRECHECK" | "CALIBRATING" | "RUNNING" | "REVIEW"`
    - `begin_precheck(participant_height_cm: float, sensor_mode: str, target_steps: int | None = None) -> None`
    - `start_calibration(now_s: float) -> None`
    - `process_frame(pose: PoseFrame | None, orientation: OrientationSample | None, now_s: float, aruco_fallback_used: bool = False) -> tuple[LiveMetrics, str | None]` (2nd value emits event cue: `None | "calibration_done" | "calibration_failed" | "halfway" | "completed"`)
    - `stop_manual(now_s: float) -> TestSummary`
    - `cancel() -> None`
    - `get_summary() -> TestSummary | None`
    - `get_calibration_baseline() -> CalibrationBaseline | None`

- [ ] **Step 1: Write failing tests in `tests/test_session_engine.py`**

```python
from app.config import load_config
from app.core.session_engine import FSTSessionEngine, classify_clinical_flag, classify_rotation_direction
from app.models.domain import Landmark2D, OrientationSample, PoseFrame

def _pose(t: float, left_lift: float = 0.0, right_lift: float = 0.0, hip_x: float = 0.5, scale: float = 1.0) -> PoseFrame:
    lm = {
        "nose": Landmark2D(hip_x, 0.15, 0.0, 0.95),
        "left_ear": Landmark2D(hip_x + 0.03, 0.15, 0.0, 0.95),
        "right_ear": Landmark2D(hip_x - 0.03, 0.15, 0.0, 0.95),
        "left_shoulder": Landmark2D(hip_x + 0.08, 0.15 + 0.12 * scale, 0.0, 0.95),
        "right_shoulder": Landmark2D(hip_x - 0.08, 0.15 + 0.12 * scale, 0.0, 0.95),
        "left_hip": Landmark2D(hip_x + 0.06, 0.15 + 0.35 * scale, 0.0, 0.95),
        "right_hip": Landmark2D(hip_x - 0.06, 0.15 + 0.35 * scale, 0.0, 0.95),
        "left_knee": Landmark2D(hip_x + 0.06, 0.15 + 0.53 * scale - left_lift * 0.8, 0.0, 0.95),
        "right_knee": Landmark2D(hip_x - 0.06, 0.15 + 0.53 * scale - right_lift * 0.8, 0.0, 0.95),
        "left_ankle": Landmark2D(hip_x + 0.06, 0.15 + 0.70 * scale - left_lift, 0.0, 0.95),
        "right_ankle": Landmark2D(hip_x - 0.06, 0.15 + 0.70 * scale - right_lift, 0.0, 0.95),
    }
    return PoseFrame(timestamp_s=t, landmarks=lm, frame_width=640, frame_height=480)

def test_clinical_and_direction_boundary_contracts():
    assert classify_rotation_direction(-4.9) == "Netral"
    assert classify_rotation_direction(4.9) == "Netral"
    assert classify_rotation_direction(-5.0) == "Kiri"
    assert classify_rotation_direction(5.0) == "Kanan"
    assert classify_clinical_flag(29.9, step_count=50, target_steps=50) == "Normal"
    assert classify_clinical_flag(-30.0, step_count=50, target_steps=50) == "Deviasi Signifikan"
    assert classify_clinical_flag(5.0, step_count=32, target_steps=50) == "Tidak Lengkap"

def test_engine_locks_snapshot_at_target_steps_and_ignores_post_completion_movement():
    cfg = load_config()
    engine = FSTSessionEngine(cfg)
    engine.begin_precheck(participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=4)
    engine.start_calibration(0.0)
    t = 0.0
    for _ in range(32):
        engine.process_frame(_pose(t), OrientationSample(t, 0.0, 0.0, 0.95, "camera_pose"), t)
        t += 0.1
    assert engine.state == "RUNNING"
    events = []
    for i in range(4):
        is_left = (i % 2 == 0)
        for lift in (0.0, 0.08, 0.0):
            _, ev = engine.process_frame(
                _pose(t, left_lift=lift if is_left else 0.0, right_lift=0.0 if is_left else lift, hip_x=0.5 + 0.01 * i),
                OrientationSample(t, yaw_deg=9.0 * (i + 1), tilt_deg=-2.0 if is_left else 4.0, confidence=0.95, source="camera_pose"),
                t,
            )
            if ev:
                events.append(ev)
            t += 0.15
    assert "completed" in events and engine.state == "REVIEW"
    locked = engine.get_summary()
    assert locked is not None and locked.completion_status == "completed" and locked.step_count == 4
    # Movement after step 4 MUST NOT alter locked snapshot
    engine.process_frame(_pose(t + 1.0), OrientationSample(t + 1.0, yaw_deg=120.0, tilt_deg=25.0, confidence=0.9, source="camera_pose"), t + 1.0)
    assert engine.get_summary().final_yaw_deg == locked.final_yaw_deg
    assert locked.mean_abs_tilt_deg > abs(locked.mean_tilt_deg)

def test_manual_stop_with_zero_steps_and_zero_duration_is_safe():
    engine = FSTSessionEngine(load_config())
    engine.begin_precheck(participant_height_cm=170.0, sensor_mode="camera_pose", target_steps=50)
    engine.start_calibration(0.0)
    for i in range(32):
        t = i * 0.1
        engine.process_frame(_pose(t), OrientationSample(t, 0.0, 0.0, 0.9, "camera_pose"), t)
    summary = engine.stop_manual(now_s=3.1)
    assert summary.completion_status == "manual_stop"
    assert summary.clinical_flag == "Tidak Lengkap"
    assert summary.step_count == 0
    assert summary.cadence_spm == 0.0
    assert summary.sway_rms_cm == 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_session_engine.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.core.session_engine'`

- [ ] **Step 3: Implement `app/core/session_engine.py`**

Implement `classify_rotation_direction`, `classify_clinical_flag`, and `FSTSessionEngine`.
- On `CALIBRATING` completion: finalize `CalibrationBaseline`, initialize `StepCounter`, transition to `RUNNING`, emit `"calibration_done"`. If `finalize()` raises `ValueError`, revert to `PRECHECK` and emit `"calibration_failed"`.
- During `RUNNING`: track yaw samples, signed/abs tilt samples, lateral hip displacement `(hip_center_x_px - baseline_hip_center_x) * cm_per_px` (with anatomical sign), forward displacement estimate using `torso_px` scale ratio (`baseline_distance_cm * (1 - baseline_torso_px / current_torso_px)` using a nominal 300 cm reference or height ratio clamped safely), downsample `timeseries` at `<= 5 Hz` (every `0.2 s`), emit `"halfway"` once when `step_count == target_steps // 2` (for `target_steps >= 10`), and immediately lock `TestSummary` + transition to `REVIEW` + emit `"completed"` upon reaching `target_steps`.
- On `stop_manual(now_s)`: safely compute `TestSummary` with `completion_status="manual_stop"`, guarding `duration_s <= 0` and empty sample lists against division by zero, and transition to `REVIEW`.
- Record automatic `quality_notes` whenever `StepCounter.used_knee_fallback` or `aruco_fallback_used` occurs.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_session_engine.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```powershell
git add app/core/session_engine.py tests/test_session_engine.py
git commit -m "feat: implement FST session state machine, clinical classification, and metrics aggregator"
```

---

### Task 8: Offline Assets Generator, Audio Cue Player & `VisionWorker` QThread

**Files:**
- Create: `scripts/generate_assets.py`
- Create: `app/audio/__init__.py`
- Create: `app/audio/cue_player.py`
- Create: `app/workers/__init__.py`
- Create: `app/workers/vision_worker.py`
- Create (generated): `app/assets/audio/{kalibrasi,mulai,setengah,selesai}.wav`
- Create (generated): `app/assets/aruco_marker_14cm.pdf`
- Create (fetched offline bundle): `app/assets/models/pose_landmarker_full.task`
- Test: `tests/test_audio_and_worker.py`

**Interfaces:**
- Consumes: `AppConfig` (`app.config`), `CameraStream`, `transform_frame`, `OfflinePoseDetector`, `draw_pose_overlay`, `PreTestChecker` (`app.core.*`), `PoseOrientationProvider`, `ArucoOrientationProvider` (`app.sensors.*`), `FSTSessionEngine` (`app.core.session_engine`), domain models (`app.models.domain`)
- Produces:
  - `app/audio/cue_player.py`: `AudioCuePlayer(audio_dir: Path, parent: QObject | None = None)` with `play(cue_name: str) -> bool` (`"kalibrasi" | "mulai" | "setengah" | "selesai"`), `set_muted(muted: bool) -> None`
  - `app/workers/vision_worker.py`: `VisionWorker(QThread)` accepting injectable `camera_factory` & `pose_detector_factory` (for deterministic testing!), signals `frame_ready(QImage)`, `precheck_updated(object)`, `live_metrics_updated(object)`, `session_event(str)`, `summary_ready(object)`, `error_occurred(str)`, and thread-safe slots/methods `configure(camera_index, rotation_deg, mirror, sensor_mode)`, `begin_precheck(height_cm, sensor_mode, target_steps)`, `start_calibration()`, `stop_manual()`, `cancel_test()`, `stop_worker()`

- [ ] **Step 1: Write `scripts/generate_assets.py` and generate bundled offline assets**

Implement `scripts/generate_assets.py` to:
1. Generate 4 offline Indonesian `.wav` cues in `app/assets/audio/` using Windows SAPI (`System.Speech` via PowerShell / `win32com` if Indonesian voice installed, with clean fallback to synthesized pleasant multi-tone WAV chimes if no Indonesian SAPI voice exists—never failing on headless CI) so audio files always exist as valid PCM `.wav`.
2. Generate `app/assets/aruco_marker_14cm.pdf` using `fpdf2` + `cv2.aruco.generateImageMarker(DICT_4X4_50, 0, 1000)` centered on an A4 page at **exact 140 mm × 140 mm** with a printed 5 cm verification ruler and wearing instructions in Indonesian.
3. Download `pose_landmarker_full.task` from Google's official MediaPipe Storage URL into `app/assets/models/pose_landmarker_full.task` if not already present (skip if already downloaded).

Run: `uv run python scripts/generate_assets.py`
Expected: `app/assets/audio/{kalibrasi,mulai,setengah,selesai}.wav`, `app/assets/aruco_marker_14cm.pdf`, and `app/assets/models/pose_landmarker_full.task` exist and are non-empty.

- [ ] **Step 2: Write failing tests in `tests/test_audio_and_worker.py`**

```python
import wave
from pathlib import Path
import numpy as np
from app.audio.cue_player import AudioCuePlayer
from app.config import load_config
from app.workers.vision_worker import VisionWorker

class _FlakyCamera:
    def __init__(self, frames_before_fail: int = 3):
        self.count = 0
        self.frames_before_fail = frames_before_fail
        self.released = False
    def open(self) -> bool:
        return True
    def read(self):
        self.count += 1
        if self.count <= self.frames_before_fail:
            return True, np.full((240, 320, 3), 120, dtype=np.uint8)
        return False, None
    def release(self) -> None:
        self.released = True

class _NoopPoseDetector:
    def detect(self, frame_bgr, timestamp_ms):
        return None
    def close(self):
        pass

def test_bundled_offline_assets_exist_and_are_valid_wavs():
    cfg = load_config()
    assert cfg.model_path.exists() and cfg.model_path.stat().st_size > 1_000_000
    assert (cfg.assets_dir / "aruco_marker_14cm.pdf").exists()
    for name in ("kalibrasi", "mulai", "setengah", "selesai"):
        wav_path = cfg.audio_dir / f"{name}.wav"
        assert wav_path.exists()
        with wave.open(str(wav_path), "rb") as w:
            assert w.getnframes() > 0

def test_audio_cue_player_safe_when_missing_or_muted(qtbot):
    cfg = load_config()
    player = AudioCuePlayer(cfg.audio_dir)
    assert player.play("nonexistent") is False
    player.set_muted(True)
    assert player.play("mulai") is False

def test_vision_worker_handles_mid_test_camera_disconnect(qtbot):
    cfg = load_config()
    fake_cam = _FlakyCamera(frames_before_fail=2)
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: fake_cam,
        pose_detector_factory=lambda path: _NoopPoseDetector(),
        max_consecutive_failures=5,
    )
    errors = []
    worker.error_occurred.connect(errors.append)
    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_pose")
    worker.start()
    qtbot.waitUntil(lambda: len(errors) > 0, timeout=4000)
    worker.stop_worker()
    assert fake_cam.released is True
    assert "kamera" in errors[0].lower()
```

- [ ] **Step 3: Run test to verify it fails**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run pytest tests/test_audio_and_worker.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.audio'`

- [ ] **Step 4: Implement `app/audio/cue_player.py` and `app/workers/vision_worker.py`**

- In `app/audio/cue_player.py`: preload `QSoundEffect` instances from `audio_dir / f"{name}.wav"`, wrap calls safely so missing audio drivers never crash, respect `set_muted`.
- In `app/workers/vision_worker.py`: run capture loop inside `QThread.run()`, apply `transform_frame` BEFORE pose/ArUco, emit `frame_ready(QImage)` throttled to `<= 25 FPS` (copying `QImage` safely across thread boundary and skipping emission if the previous frame was emitted `< 40 ms` ago), track consecutive read failures (`>= max_consecutive_failures` -> emit Indonesian `"Koneksi kamera terputus..."` error via `error_occurred` and exit loop cleanly), and guarantee `camera.release()` + `pose_detector.close()` in a `finally:` block. Apply `provider.set_zero_offset(baseline.baseline_yaw_deg, baseline.baseline_tilt_deg)` right when calibration transitions to `RUNNING`.

- [ ] **Step 5: Run tests and verify they pass**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run pytest tests/test_audio_and_worker.py -v`
Expected: PASS (3 passed)

- [ ] **Step 6: Commit**

```powershell
git add scripts/generate_assets.py app/assets/ app/audio/ app/workers/ tests/test_audio_and_worker.py
git commit -m "feat: add offline audio/ArUco/MediaPipe assets, AudioCuePlayer, and VisionWorker QThread"
```

---

### Task 9: PySide6 5-Screen Clinical UI & `MainWindow` Orchestration

**Files:**
- Create: `app/ui/__init__.py`
- Create: `app/ui/styles.py`
- Create: `app/ui/widgets/__init__.py`
- Create: `app/ui/widgets/video_canvas.py`
- Create: `app/ui/widgets/metrics_chart.py`
- Create: `app/ui/screens/__init__.py`
- Create: `app/ui/screens/participant_screen.py`
- Create: `app/ui/screens/prep_screen.py`
- Create: `app/ui/screens/test_screen.py`
- Create: `app/ui/screens/review_screen.py`
- Create: `app/ui/screens/history_screen.py`
- Create: `app/ui/main_window.py`
- Create: `app/main.py`
- Test: `tests/test_ui_screens.py`

**Interfaces:**
- Consumes: `AppConfig` (`app.config`), `Database`, `ParticipantRepository`, `SessionRepository` (`app.data.database`), `export_sessions_csv`, `export_sessions_xlsx` (`app.data.exporter`), `AudioCuePlayer` (`app.audio.cue_player`), `VisionWorker` (`app.workers.vision_worker`), `list_cameras` (`app.core.camera`), domain dataclasses (`app.models.domain`)
- Produces:
  - `MainWindow(config: AppConfig, db: Database, start_camera: bool = True, worker_factory: Callable | None = None)` with `QStackedWidget` managing Screens 1–5, top nav bar + settings dialog (configurable `target_steps`, default 50), and `closeEvent` cleanly stopping `VisionWorker` and closing SQLite.
  - `app/main.py`: `main() -> int` bootstrapping `sys.path` to include repo/bundle root, setting up file logging in `data/logs/app.log`, loading `AppConfig`, initializing `Database`, launching `MainWindow`.

- [ ] **Step 1: Write failing tests in `tests/test_ui_screens.py`**

```python
from pathlib import Path
from PySide6.QtGui import QImage
from app.config import load_config
from app.data.database import Database, ParticipantRepository, SessionRepository
from app.models.domain import LiveMetrics, TestSummary, TimeseriesPoint
from app.ui.main_window import MainWindow
from app.ui.widgets.video_canvas import VideoCanvas

def _dummy_summary() -> TestSummary:
    return TestSummary(
        sensor_mode="camera_pose", completion_status="manual_stop", target_steps=50,
        step_count=48, duration_s=39.0, cadence_spm=73.8, final_yaw_deg=-35.0,
        max_abs_yaw_deg=37.0, rotation_direction="Kiri", clinical_flag="Tidak Lengkap",
        mean_tilt_deg=-1.1, mean_abs_tilt_deg=2.0, max_abs_tilt_deg=4.5,
        sway_range_cm=5.0, sway_rms_cm=1.5, est_lateral_shift_cm=-2.5,
        est_forward_shift_cm=18.0, quality_notes="",
        timeseries=(TimeseriesPoint(0.0, 0.0, 0.0, 0.0, 0), TimeseriesPoint(10.0, -35.0, -1.1, 2.0, 48)),
    )

def test_video_canvas_handles_both_16_9_and_9_16_frames(qtbot):
    canvas = VideoCanvas()
    qtbot.addWidget(canvas)
    canvas.resize(640, 480)
    canvas.set_frame(QImage(640, 360, QImage.Format_RGB888))
    assert canvas.last_aspect_ratio > 1.5
    canvas.set_frame(QImage(360, 640, QImage.Format_RGB888))
    assert canvas.last_aspect_ratio < 0.7

def test_participant_screen_rejects_invalid_height(qtbot, tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)
    ps = win.participant_screen
    ps.nim_input.setText("220999")
    ps.name_input.setText("Test")
    ps.height_input.setText("30")  # invalid (< 50 cm)
    assert ps.validate_and_save() is False
    ps.height_input.setText("168")
    assert ps.validate_and_save() is True
    assert ParticipantRepository(db).get_by_nim("220999") is not None
    win.close()

def test_review_discard_vs_save_and_history_export(qtbot, tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    win = MainWindow(cfg, db, start_camera=False)
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220101")
    win.participant_screen.name_input.setText("Dewi")
    win.participant_screen.height_input.setText("165")
    assert win.participant_screen.validate_and_save() is True
    # Enter review and discard -> DB remains empty
    win.show_review(_dummy_summary())
    win.review_screen.discard_button.click()
    assert len(SessionRepository(db).list_sessions()) == 0
    # Enter review and save -> DB has 1 record visible in History
    win.show_review(_dummy_summary())
    win.review_screen.notes_input.setPlainText("Cukup stabil")
    win.review_screen.save_button.click()
    assert len(SessionRepository(db).list_sessions()) == 1
    win.show_history()
    assert win.history_screen.table.rowCount() == 1
    win.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run pytest tests/test_ui_screens.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.ui'`

- [ ] **Step 3: Implement UI widgets, 5 screens, `MainWindow`, and `app/main.py`**

- `app/ui/styles.py`: crisp clinical light theme (high-contrast slate/teal palette, clear green/red status pills, huge `64pt+` step counter typography readable from 3–4 m).
- `app/ui/widgets/video_canvas.py`: scales `QImage` with `Qt.KeepAspectRatio` inside any container without distorting 16:9 or 9:16 feeds; tracks `last_aspect_ratio`.
- `app/ui/widgets/metrics_chart.py`: pure-`QPainter` dual chart displaying `Yaw (°)` and `Sway (cm)` over time (no matplotlib/pyqtgraph bloat).
- `app/ui/screens/participant_screen.py` (Screen 1): NIM input with live lookup (`Cek NIM` + Enter key), auto-populates existing participant & displays session count badge, validates `height_cm` strictly in `[50.0, 250.0]` with inline Indonesian error banner.
- `app/ui/screens/prep_screen.py` (Screen 2): camera dropdown + `Refresh Kamera`, rotation selector (`0°/90°/180°/270°`), mirror checkbox, sensor mode radio (`Kamera Pose` / `Kamera + ArUco`, hiding IMU when `config.enable_imu_ui` is False), distance guidance banner (`Webcam laptop: 3,5–4,0 m | iPhone portrait: 2,5–3,0 m`), live `VideoCanvas`, readiness status pills, emergency override checkbox, `Mulai Kalibrasi` button.
- `app/ui/screens/test_screen.py` (Screen 3): live `VideoCanvas`, 3-second calibration countdown overlay, giant `XX / 50` counter, anatomical L/R directional indicator + live `Yaw`, `Tilt`, `Sway` readouts, prominent `Selesaikan & Review Sekarang` (manual stop) and `Batalkan / Ulangi` buttons.
- `app/ui/screens/review_screen.py` (Screen 4): metric summary cards (explicit `"Estimasi"` labels on lateral/forward displacement, `clinical_flag` pill, `CLINICAL_DISCLAIMER_ID` banner), `MetricsChart`, `Catatan Pemeriksa` text box, `Simpan Hasil` and `Buang & Ulangi Tes` buttons.
- `app/ui/screens/history_screen.py` (Screen 5): search box (NIM/Nama) + date filter, sortable sessions table, side/bottom detail viewer with `MetricsChart`, delete confirmation dialog, `Export CSV` and `Export Excel (.xlsx)` buttons saving to `data/exports/` by default.
- `app/ui/main_window.py` & `app/main.py`: connect all 5 screens, wire `AudioCuePlayer` explicitly (`start_calibration` -> `"kalibrasi"`, `session_event == "calibration_done"` -> `"mulai"`, `"halfway"` -> `"setengah"`, `"completed"` -> `"selesai"`, `"calibration_failed"` -> show retry banner), provide a clean Settings dialog to adjust `target_steps`, accept `start_camera: bool = True` for headless tests, ensure `app/main.py` adds parent directory to `sys.path`, and log unhandled exceptions to `data/logs/app.log`.

- [ ] **Step 4: Run full UI & unit test suite to verify they pass**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run pytest -v`
Expected: PASS (all tests across Tasks 1–9 green)

- [ ] **Step 5: Commit**

```powershell
git add app/ui/ app/main.py tests/test_ui_screens.py
git commit -m "feat: implement 5-screen PySide6 clinical UI and MainWindow orchestration"
```

---

### Task 10: Portable Windows Packaging (`build_portable.ps1`), Launchers & User Guide

**Files:**
- Create: `scripts/templates/PANDUAN_PENGGUNA.txt`
- Create: `scripts/build_portable.ps1`
- Test: `tests/test_packaging.py`

**Interfaces:**
- Consumes: `pyproject.toml`, `app/` (including `app/assets/`), `Astral/CPython 3.12` via `uv`
- Produces:
  - `dist/FukudaFST-Full.zip`: self-contained folder `FukudaFST/` containing `runtime/` (relocatable Python 3.12 + full `site-packages` including `bleak` & `pyserial`), `app/`, empty `data/{exports,logs}/`, `Mulai_Fukuda_FST.bat`, `Debug_Fukuda_FST.bat`, `PANDUAN_PENGGUNA.txt`.
  - `dist/FukudaFST-Patch.zip`: `< 100 KB` code-only archive of `FukudaFST/app/` (excluding static `app/assets/models/` and `app/assets/audio/` unless `-IncludeAssets` is passed) so extracting over `C:\` updates code in 5 seconds without touching `data/` or `runtime/`.

- [ ] **Step 1: Write `scripts/templates/PANDUAN_PENGGUNA.txt` and `scripts/build_portable.ps1`**

- `PANDUAN_PENGGUNA.txt` (concise 1-page Indonesian guide for non-dev physiotherapy student):
  1. Cara instal pertama kali (ekstrak `FukudaFST-Full.zip` ke `C:\FukudaFST\`, klik kanan `Mulai_Fukuda_FST.bat` -> Send to Desktop).
  2. Setup kamera: webcam laptop landscape 16:9 jarak **3,5–4,0 m** (tinggi 100–120 cm), atau iPhone via DroidCam/Camo USB portrait 9:16 jarak **2,5–3,0 m** (ingat atur rotasi & nonaktifkan mirror bila perlu di Layar Persiapan).
  3. Cara cetak & tempel marker ArUco (`app\assets\aruco_marker_14cm.pdf`, print skala 100% / Actual Size, cek garis 5 cm).
  4. Cara update dari WhatsApp (`FukudaFST-Patch.zip` ekstrak timpa ke `C:\FukudaFST\` — data tes di `data\fukuda.db` aman).
  5. Troubleshooting cepat (`Debug_Fukuda_FST.bat` + kirim isi `data\logs\app.log` jika ada error).
- `scripts/build_portable.ps1` supporting switches `-PatchOnly` and `-IncludeAssets`:
  - Uses `uv python find 3.12` (Astral relocatable standalone CPython 3.12) to copy the standalone Python 3.12 interpreter into `dist/FukudaFST/runtime/` and installs project runtime dependencies (`PySide6`, `opencv-contrib-python`, `mediapipe`, `numpy`, `openpyxl`, `bleak`, `pyserial`) into `runtime/Lib/site-packages` using `uv pip install --python ...`.
  - Copies `app/` cleanly (excluding `__pycache__`), creates `data/exports` and `data/logs`, generates `Mulai_Fukuda_FST.bat` (sets `PYTHONPATH=%~dp0`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, launches `start "" "%~dp0runtime\pythonw.exe" -m app.main`), `Debug_Fukuda_FST.bat` (same env + `"%~dp0runtime\python.exe" -m app.main` + `pause`), and copies `PANDUAN_PENGGUNA.txt`.
  - Packages `dist/FukudaFST-Full.zip` and `dist/FukudaFST-Patch.zip` (code-only `app/*.py`, guaranteed `< 100 KB`).

- [ ] **Step 2: Write failing test in `tests/test_packaging.py`**

```python
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def test_patch_zip_is_under_100kb_and_excludes_data_and_heavy_assets():
    patch_zip = ROOT / "dist" / "FukudaFST-Patch.zip"
    assert patch_zip.exists(), "Run scripts/build_portable.ps1 first"
    assert patch_zip.stat().st_size < 100 * 1024
    with zipfile.ZipFile(patch_zip) as zf:
        names = zf.namelist()
        assert any(n.endswith("app/main.py") for n in names)
        assert not any("/data/" in n or n.startswith("data/") for n in names)
        assert not any(n.endswith(".task") for n in names)

def test_portable_runtime_imports_all_phase1_and_phase2_deps_isolated():
    portable_python = ROOT / "dist" / "FukudaFST" / "runtime" / "python.exe"
    assert portable_python.exists()
    cmd = [
        str(portable_python), "-I", "-c",
        "import PySide6, cv2, mediapipe, numpy, openpyxl, bleak, serial, app.main; print('OK')",
    ]
    env = {"SYSTEMROOT": "C:\\Windows", "PYTHONPATH": str(ROOT / "dist" / "FukudaFST")}
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=30)
    assert res.returncode == 0, res.stderr
    assert "OK" in res.stdout
```

- [ ] **Step 3: Run `scripts/build_portable.ps1` and verify packaging tests pass**

Run: `powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1`
Expected: `dist/FukudaFST-Full.zip` and `dist/FukudaFST-Patch.zip` (`< 100 KB`) built with exit code 0.

Run: `uv run pytest tests/test_packaging.py -v`
Expected: PASS (2 passed)

- [ ] **Step 4: Run complete test suite across the whole repository**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run pytest -v`
Expected: All tests pass with 0 failures.

- [ ] **Step 5: Commit**

```powershell
git add scripts/templates/PANDUAN_PENGGUNA.txt scripts/build_portable.ps1 tests/test_packaging.py
git commit -m "feat: add portable Python 3.12 Windows packager, launchers, and user guide"
```
