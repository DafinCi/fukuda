# FST Audit Remediation (Math, ArUco 3D, Audio-State, SPSS Data, & 1366×768 UX) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remediate all 24 mathematical, biomechanical, ArUco/Pose CV, audio-state synchronization, SQLite/SPSS export, and `1366×768` clinical UX audit findings across 3 isolated waves, then rebuild the portable Windows distribution.

**Architecture:** Wave 1 (`Tasks 1–4`) hardens pure math, CV sensors, pre-test/auto-start geometry, and session kinematics (`CameraStream` 720p, lens-profile focal estimation, anti-pose-flip IPPE + single post-offset EMA smoother with dual ArUco/Pose zero-offsets, head-landmark sync, isotropic `AutoStartTracker`, anthropometric + 3D perspective ray sway/shift, OLS detrended sway, yaw phase-unwrapping, 2-step landing median lock, and dual-profile per-side `StepCounter`). Wave 2 (`Tasks 5–6`) introduces the `READY_COUNTDOWN` eyes-close transition state with regenerated short `kalibrasi.wav`, trimmed `mulai.wav`, `gagal.wav` alert, `▲ ATAS` ArUco PDF, SQLite participant snapshots, and 3-tab `.xlsx` (`Data FST`, `Data SPSS`, `Keterangan`) + formula-safe CSV export. Wave 3 (`Tasks 7–9`) adds `data/settings.json` persistence, visual-only vs CV-input mirror separation, `1366×768` @ 125% DPI responsive layout with sticky `Mulai Kalibrasi`, camera-probe concurrency guards, destructive-action confirmations, 3 Review save actions, updated docs, and verified `< 100 KB` patch + full portable bundle rebuild.

**Tech Stack:** Python 3.12 (`uv`), PySide6 (`QThread`, `QSoundEffect`, `QPainter`, `QScrollArea`), OpenCV (`cv2.aruco`, `solvePnPGeneric`), MediaPipe (`PoseLandmarker`), NumPy, SQLite3 (`WAL`), `openpyxl`, `fpdf2`, `pytest`, `pytest-qt`.

**Spec:** [2026-12-09-audit-remediation-design.md](file:///c:/projects/fukuda/docs/superpowers/specs/2026-12-09-audit-remediation-design.md)

## Global Constraints

- **Platform & Shell:** Windows 10/11 64-bit, Python `>=3.12,<3.13` via `uv`, Windows PowerShell 5.1 (never use `&&`; use `;` and `$env:QT_QPA_PLATFORM="offscreen"` for headless Qt tests).
- **Zero New Runtime Dependencies:** Do not add packages beyond existing `pyproject.toml`.
- **Startup Lazy-Import Contract:** `mediapipe`, `cv2`, `openpyxl`, and `PySide6.QtMultimedia` MUST NOT be imported before `MainWindow` first paint (`tests/test_performance_optimizations.py::test_startup_main_window_defers_heavy_modules_and_secondary_screens` must keep passing; preserve lazy `__getattr__` in `app/core/__init__.py`, `app/sensors/__init__.py`, `app/data/__init__.py`).
- **Code-Only Patch Limit:** `dist/FukudaFST-Patch.zip` (`app/**/*.py` only) MUST remain strictly `< 100 KB` (`102,400 bytes`). Keep code DRY and concise.
- **Anatomical Coordinate Sign Contract:** `< 0` = participant's anatomical Left (`Kiri`), `> 0` = participant's anatomical Right (`Kanan`) across `yaw_deg`, `tilt_deg`, `sway_cm`, and `est_lateral_shift_cm`. `preview_mirror` flips ONLY `VideoCanvas` rendering and NEVER touches `VisionWorker` CV frames.
- **Clinical Reference Thresholds:** Default `target_steps = 50`, `yaw_neutral_deadzone_deg = 5.0` (`|yaw| < 5.0°` → `"Netral"`), `yaw_clinical_threshold_deg = 30.0` (`|final_yaw_deg| >= 30.0°` → `"Deviasi Signifikan"`, `< 30.0°` → `"Normal"`, `step_count < target_steps` → `"Tidak Lengkap"`).
- **Minimum Window Target:** `MainWindow.setMinimumSize(920, 540)` so every primary button fits above the Windows taskbar on `1366×768` at `125%` DPI (`1092×560` usable viewport).

## Review Focus

- **Single-frame opposite-sign IPPE pose-flip at 3.5 m under `0.35 px` corner jitter:** `ArucoOrientationProvider` must reject transient 1-frame sign flips (`+25° → -25°`) via widened tie-break thresholds and 3-frame opposite-sign confirmation unless `pose_raw` agrees (`Task 2`).
- **Off-axis straight-ahead forward walk (`hip_x = 0.41`, `+100 cm` forward, `0 cm` true lateral shift):** 3D perspective ray compensation `(cx - u) * cm_per_px / scale_factor` must report `~0.0 cm` lateral shift instead of `+17.8 cm` phantom shift (`Task 4`).
- **ArUco card covered by hands for `>= 1.0 s` while participant stays standing in center frame during `DISARMED`:** `AutoStartTracker` must NOT falsely re-arm (`step-out` requires `pose is None`, missing torso, or `torso_cx` outside `[0.15, 0.85]`) (`Task 3`).
- **Toggling sensor mode / rotation / `SettingsDialog` while `_populate_cameras()` is probing DirectShow off-thread:** `MainWindow._camera_probing` guard must prevent `VisionWorker.start()` until probing completes (`Task 8`).
- **Participant `NIM = "=1+1"` and clinical note `"- Pasien pusing"` exported to `.xlsx` and `.csv`:** CSV prefixes `'=1+1` and `'- Pasien pusing`; `.xlsx` stores `data_type == "s"` (NEVER `'f'`) and keeps `cell.value == "- Pasien pusing"` without literal leading `'` pollution (`Task 6`).

---

## File Structure Overview

- `app/config.py` — Add `start_countdown_duration_s: float = 6.0`, `lens_profile: str = "auto"`, `step_sensitivity: str = "standard"` to `AppConfig`.
- `app/models/domain.py` — Extend `PoseFrame` (`world_landmarks`), `CalibrationBaseline` (`baseline_pose_yaw_deg`, `baseline_pose_tilt_deg`, `optical_center_x_px`, `baseline_distance_cm`), and add `UserSettings` frozen dataclass.
- `app/sensors/base.py`, `app/sensors/__init__.py` — Add `estimate_focal_px()` and `circular_mean_deg()`.
- `app/core/camera.py`, `app/core/pose_detector.py` — Negotiate `MJPG` + `1280×720` in `CameraStream.open()`; extract `pose_world_landmarks` in `OfflinePoseDetector.detect()`.
- `app/sensors/pose_provider.py`, `app/sensors/aruco_provider.py` — `world_landmarks` 3D yaw in Pose; lens-profile focal matrix, `SOLVEPNP_ITERATIVE` `NaN` fallback, anti-pose-flip selector + 3-frame flip guard, `"rotated"` (`|roll| > 45°`) & mirror-first diagnostics, torso-nearest marker pick, and dual zero-offset + single post-offset `OrientationSmoother` in ArUco.
- `app/core/precheck.py`, `app/core/auto_start.py` — Mandatory head landmark check, `16:9` vs `9:16` body-span bounds, torso-ROI lighting + backlight check, `"rotated"` guidance; isotropic pixel-space stillness & true torso step-out in `AutoStartTracker`.
- `app/core/calibration.py`, `app/core/step_counter.py`, `app/core/session_engine.py` — Anthropometric fraction (`0.897`/`0.876`), dynamic $Z_0$, circular mean dual baselines & ArUco sample requirement; dual-profile (`standard`/`low_lift`) per-side `StepCounter` with latch fix & 3-frame knee debounce; `READY_COUNTDOWN` state, yaw phase-unwrapping, 3D perspective sway + OLS detrended `sway_range_cm`/`sway_rms_cm`, and 2-step landing median lock.
- `scripts/generate_assets.py`, `app/assets/*`, `app/audio/cue_player.py`, `app/workers/vision_worker.py`, `scripts/build_portable.ps1` — Short `kalibrasi.wav`, trimmed `mulai.wav`, new `gagal.wav`, `▲ ATAS` ArUco PDF; worker integration for `READY_COUNTDOWN`, dual baselines, `lens_profile`, `step_sensitivity`, and `stop_worker() -> bool`.
- `app/data/database.py`, `app/data/exporter.py`, `app/data/settings_store.py`, `app/data/__init__.py` — Idempotent `test_sessions` snapshot migration; 3-tab `.xlsx` (`Data FST`, `Data SPSS`, `Keterangan`) & safe CSV exporter; `SettingsStore` JSON persistence.
- `app/ui/styles.py`, `app/ui/widgets/video_canvas.py`, `app/ui/screens/*.py`, `app/ui/main_window.py` — `format_clinical_angle_deg`, visual-only `VideoCanvas.set_preview_mirror`, sticky `Mulai Kalibrasi` footer for `1366×768` @ 125% DPI, camera-probe race guard, destructive-action confirmations, and 3 Review save buttons.
- `README.md`, `docs/DOKUMENTASI_PROYEK.md`, `scripts/templates/PANDUAN_PENGGUNA.txt`, `tests/*.py` — Full regression tests, updated guides, and rebuilt portable bundles.

---

## Wave 1 — Core Math, Biomechanics, CV Sensors, Precheck, AutoStart, & HD Camera

### Task 1: Config, Domain Extensions, Lens Focal Helper, & HD `CameraStream`

**Files:**
- Modify: `app/config.py:7-36`
- Modify: `app/models/domain.py:34-47, 89-103, 161-175`
- Modify: `app/models/__init__.py`
- Modify: `app/sensors/base.py:42-57`
- Modify: `app/sensors/__init__.py`
- Modify: `app/core/camera.py:47-110`
- Modify: `app/core/pose_detector.py:75-100`
- Test: `tests/test_config_and_domain.py`
- Test: `tests/test_camera_and_precheck.py`

**Interfaces:**
- Produces:
  - `AppConfig`: adds `start_countdown_duration_s: float = 6.0`, `lens_profile: str = "auto"`, `step_sensitivity: str = "standard"`
  - `PoseFrame`: adds `world_landmarks: dict[str, Landmark2D] | None = None`
  - `CalibrationBaseline`: adds `baseline_pose_yaw_deg: float = 0.0`, `baseline_pose_tilt_deg: float = 0.0`, `optical_center_x_px: float | None = None`, `baseline_distance_cm: float = 300.0`
  - `UserSettings` (frozen dataclass in `app.models.domain`, re-exported in `app.models`): `(camera_index: int = 0, rotation_deg: int = 0, unmirror_input: bool = False, preview_mirror: bool = False, sensor_mode: str = "camera_pose", lens_profile: str = "auto", auto_start_enabled: bool = False, target_steps: int = 50, muted: bool = False, step_sensitivity: str = "standard")`
  - `app/sensors/base.py`: `SUPPORTED_LENS_PROFILES = ("auto", "webcam", "phone")`, `estimate_focal_px(width: int, height: int, lens_profile: str = "auto") -> float`, `circular_mean_deg(angles_deg: Sequence[float]) -> float` (re-exported lazily in `app/sensors/__init__.py`)
  - `CameraStream.open()`: requests `MJPG` + `1280×720` via `cap.set(...)` (NOT during `list_cameras()`)
  - `OfflinePoseDetector.detect()`: populates `PoseFrame.world_landmarks` when `result.pose_world_landmarks` is non-empty

- [ ] **Step 1: Write failing tests in `tests/test_config_and_domain.py` and `tests/test_camera_and_precheck.py`**

```python
# In tests/test_config_and_domain.py:
def test_new_config_defaults_user_settings_and_focal_estimation():
    from app.models.domain import UserSettings
    from app.sensors.base import circular_mean_deg, estimate_focal_px

    cfg = load_config()
    assert cfg.start_countdown_duration_s == 6.0
    assert cfg.lens_profile == "auto"
    assert cfg.step_sensitivity == "standard"

    us = UserSettings()
    assert us.preview_mirror is False and us.unmirror_input is False

    # auto selects webcam (62 deg) on landscape 1280x720 and phone (75 deg) on portrait 720x1280
    assert estimate_focal_px(1280, 720, "auto") == pytest.approx(estimate_focal_px(1280, 720, "webcam"))
    assert estimate_focal_px(720, 1280, "auto") == pytest.approx(estimate_focal_px(720, 1280, "phone"))
    assert estimate_focal_px(1280, 720, "webcam") > estimate_focal_px(1280, 720, "phone")
    # circular mean across +-180 wrap-around must be ~180/-180, NOT 0.0!
    assert abs(abs(circular_mean_deg([179.0, -179.0])) - 180.0) < 0.5

# In tests/test_camera_and_precheck.py:
def test_camera_stream_requests_720p_mjpg_on_open_but_not_during_list_cameras(monkeypatch):
    set_calls: list[tuple[int, int, float]] = []
    # Extend FakeCapture with def set(self, prop_id, value): set_calls.append((self.index, prop_id, value)); return True
    # Assert list_cameras(max_index=2) triggers 0 set_calls, while CameraStream(0).open() sets FOURCC, FRAME_WIDTH=1280, FRAME_HEIGHT=720.
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --no-sync pytest tests/test_config_and_domain.py tests/test_camera_and_precheck.py -v`
Expected: FAIL (`ImportError: cannot import name 'UserSettings'` / missing `estimate_focal_px`)

- [ ] **Step 3: Implement config/domain fields, `estimate_focal_px`, `circular_mean_deg`, HD `CameraStream.open`, and `world_landmarks` extraction**

- In `app/sensors/base.py`:
  - `estimate_focal_px(width, height, lens_profile="auto")`: validate `lens_profile in ("auto", "webcam", "phone")`; resolve `"auto"` to `"phone"` when `height > width` else `"webcam"`; use `fov_deg = 75.0 if resolved == "phone" else 62.0`; return `(max(float(width), float(height)) / 2.0) / math.tan(math.radians(fov_deg / 2.0))`.
  - `circular_mean_deg(angles_deg)`: filter finite values; if empty return `0.0`; compute `wrap_angle_deg(math.degrees(math.atan2(sum(sin), sum(cos))))`.
- In `app/core/camera.py`: add `_configure_hd_capture(cap)` called only inside `CameraStream.open()` (checking `if hasattr(cap, "set"):`) to set `CAP_PROP_FOURCC` (`MJPG`), `CAP_PROP_FRAME_WIDTH` (`1280`), `CAP_PROP_FRAME_HEIGHT` (`720`).
- In `app/core/pose_detector.py`: if `getattr(result, "pose_world_landmarks", None)` has index `0`, map `_LANDMARK_INDEX_MAP` into `world_landmarks` dict on `PoseFrame` (else `None`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run --no-sync pytest tests/test_config_and_domain.py tests/test_camera_and_precheck.py -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/config.py app/models/domain.py app/models/__init__.py app/sensors/base.py app/sensors/__init__.py app/core/camera.py app/core/pose_detector.py tests/test_config_and_domain.py tests/test_camera_and_precheck.py
git commit -m "feat(core,sensors): add lens focal estimator, circular mean, HD 720p capture, and world landmarks"
```

---

### Task 2: Anti-Pose-Flip `ArucoOrientationProvider`, Unified EMA + Dual Zero-Offset, & `world_landmarks` Pose Yaw

**Files:**
- Modify: `app/sensors/pose_provider.py:32-71, 95-141`
- Modify: `app/sensors/aruco_provider.py:1-266`
- Test: `tests/test_orientation_providers.py`

**Interfaces:**
- Consumes: `estimate_focal_px`, `wrap_angle_deg`, `OrientationSmoother` (`app.sensors.base`), `PoseFrame.world_landmarks` (`app.models.domain`)
- Produces:
  - `PoseOrientationProvider.estimate_raw(pose: PoseFrame | None) -> tuple[float, float, float] | None` (uses `pose.world_landmarks` for 3D `yaw_rad` when available, 2D `pose.landmarks` for frontal `tilt_rad` and fallback)
  - `ArucoOrientationProvider(marker_size_m: float = 0.14, marker_id: int = 0, fallback_provider: PoseOrientationProvider | None = None, ema_alpha: float = 0.3, lens_profile: str = "auto")`
    - Methods: `set_lens_profile(lens_profile: str) -> None`, `set_zero_offset(yaw_deg: float, tilt_deg: float) -> None`, `set_dual_zero_offset(aruco_yaw_deg: float, aruco_tilt_deg: float, pose_yaw_deg: float, pose_tilt_deg: float) -> None`
    - Properties: `last_used_fallback: bool`, `last_diagnostic: str` (`"detected" | "mirrored" | "rotated" | "wrong_id" | "not_found"`), `last_detected_id: int | None`, `last_unoffset_aruco: tuple[float, float] | None`, `last_unoffset_pose: tuple[float, float] | None`

- [ ] **Step 1: Write failing tests in `tests/test_orientation_providers.py`**

Add tests pinning:
1. `test_aruco_ippe_resists_noisy_pose_flip_at_3_5m()`: Monte Carlo (`N = 200`, `1280×720`, `Z = 3.5 m`, `σ = 0.35 px`, `true_yaw = +20.0°`) seeded with initial `+20.0°` frame: flip rate to `< -2.0°` MUST be `< 2.0%` (down from `~14–23%`).
2. `test_aruco_pose_occlusion_reacquisition_has_no_ema_jump_and_separates_zero_offsets()`: calibrate ArUco at `+10.0°` and Pose at `-8.0°` via `set_dual_zero_offset(10.0, 0.0, -8.0, 0.0)` with `ema_alpha = 0.3`; neutral standing outputs `~0.0°` on BOTH ArUco and occluded Pose fallback; after rotating during 25 occluded frames to `+40°` relative (`pose_raw = +32°`), re-acquiring ArUco at `+40°` relative (`aruco_raw = +50°`) changes output by `< 3.0°` (no `-28°` frozen-EMA jump!).
3. `test_aruco_precheck_detects_upside_down_or_90deg_rotated_card_and_prioritizes_mirror_over_wrong_id()`: marker rotated `180°` or `90°` in-plane with `diagnose_mirror=True` returns `None` and sets `last_diagnostic == "rotated"`; frame containing BOTH an unmirrored wrong ID `5` AND a mirrored target ID `0` reports `last_diagnostic == "mirrored"`.
4. `test_pose_provider_uses_world_landmarks_for_yaw_when_present()`: when `pose.world_landmarks` encodes `+30°` yaw while 2D `pose.landmarks` has distorted `z = 0.0`, `PoseOrientationProvider` returns `~+30°` yaw.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --no-sync pytest tests/test_orientation_providers.py -v`
Expected: FAIL (`set_dual_zero_offset` / `"rotated"` not implemented; flip rate & EMA jump assertions fail)

- [ ] **Step 3: Implement `PoseOrientationProvider` world-landmark yaw and `ArucoOrientationProvider` anti-flip + unified smoother**

- In `app/sensors/pose_provider.py`: when `pose.world_landmarks` has finite `left_shoulder`/`right_shoulder` (or hips) with `visibility >= 0.2`, compute `yaw_rad = atan2(right_w.z - left_w.z, left_w.x - right_w.x)` from `world_landmarks` while keeping `tilt_rad` from isotropic 2D image `pose.landmarks`.
- In `app/sensors/aruco_provider.py`:
  - Build `camera_matrix` using `focal = estimate_focal_px(width, height, self._lens_profile)`.
  - Set `_AMBIGUITY_ABS_ERR_DIFF_PX = 0.65`, `_AMBIGUITY_RATIO = 3.5`, `_MAX_SINGLE_FRAME_FLIP_DEG = 35.0`, `_FLIP_CONFIRM_FRAMES = 3`, `_MAX_UPRIGHT_ROLL_DEG = 45.0`.
  - If `solvePnPGeneric(..., SOLVEPNP_IPPE_SQUARE)` yields no finite candidates, try `cv2.solvePnP(..., flags=cv2.SOLVEPNP_ITERATIVE)` and extract its candidate.
  - In `_select_candidate(candidates, pose_raw)`: trigger continuity comparison whenever `near_tie` holds OR both `err0 < 1.5` and `err1 < 1.5`; if the winning candidate jumps `> 35°` opposite to `self._last_raw_yaw_deg` (and disagrees in sign with `pose_raw` when `pose_raw` has `|yaw| >= 8°`), require `3` consecutive frames (`self._flip_streak`) before accepting the sign flip and updating `self._last_raw_yaw_deg`.
  - In `_estimate_marker_pose`:
    - If `matches.size == 0` and `diagnose_mirror`: check `cv2.flip(gray, 1)` for `self.marker_id` **before** reporting `"wrong_id"` from `flat_ids`.
    - If `matches.size > 1` and `pose` has shoulders/hips, pick the match whose 4-corner mean is closest in pixels to torso center.
    - If `diagnose_mirror` and `abs(marker_roll_deg) > _MAX_UPRIGHT_ROLL_DEG`: set `self._last_diagnostic = "rotated"` and return `None`.
  - Store `self._last_unoffset_aruco = (raw_yaw_deg, raw_tilt_deg)` when marker found (else `None`) and `self._last_unoffset_pose = (pose_raw[0], pose_raw[1])` when `pose_raw` found (else `None`).
  - Subtract `(_aruco_zero_yaw, _aruco_zero_tilt)` from raw ArUco (or `(_pose_zero_yaw, _pose_zero_tilt)` from raw Pose on fallback) via `wrap_angle_deg`, then feed the zero-centered `(cal_yaw, cal_tilt)` into a **single** `self._smoother` (`OrientationSmoother(ema_alpha)` whose internal zero-offsets stay `0.0`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run --no-sync pytest tests/test_orientation_providers.py -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/sensors/pose_provider.py app/sensors/aruco_provider.py tests/test_orientation_providers.py
git commit -m "fix(sensors): eliminate IPPE pose-flip and fallback EMA jumps with unified smoother and dual offsets"
```

---

### Task 3: Synchronized `PreTestChecker` (Head Requirement, 9:16 Scale, Torso-ROI Lighting) & Isotropic `AutoStartTracker`

**Files:**
- Modify: `app/core/precheck.py:10-260`
- Modify: `app/core/auto_start.py:23-60, 274-330, 349-434`
- Test: `tests/test_camera_and_precheck.py`
- Test: `tests/test_auto_start.py`

**Interfaces:**
- Consumes: `PoseFrame`, `PrecheckStatus`, `AutoStartStatus` (`app.models.domain`)
- Produces:
  - `PreTestChecker.evaluate(...)`: enforces head landmark visibility (`nose`/`left_ear`/`right_ear`), aspect-aware `body_span` (`0.38..0.88` landscape, `0.30..0.86` portrait), torso-ROI lighting & backlight detection, and `aruco_issue == "rotated"` guidance
  - `AutoStartTracker.update(...)`: isotropic pixel stillness and physical torso-absence step-out recovery

- [ ] **Step 1: Write failing tests in `tests/test_camera_and_precheck.py` and `tests/test_auto_start.py`**

Add tests pinning:
1. `test_precheck_fails_when_head_cut_off_and_passes_portrait_9_16_at_0_34_span()`: pose with shoulders..ankles in `[0.15, 0.90]` but `nose`/`ears` at `y = -0.01` (or `vis = 0.1`) MUST return `full_body_visible is False` and `ready is False` with `"kepala"` in message; portrait `720×1280` pose with `body_span = 0.34` returns `scale_ok is True`, whereas landscape `1280×720` at `0.34` returns `scale_ok is False`.
2. `test_precheck_detects_backlit_silhouette_and_rotated_aruco_guidance()`: bright background (`230`) with dark torso box (`25`) returns `lighting_ok is False` with `"siluet"` or `"cahaya latar"` in message; `aruco_issue="rotated"` produces `aruco_issue == "rotated"` and `"▲ ATAS"` / `"miring"` guidance.
3. `test_auto_start_stillness_is_isotropic_across_16_9_and_9_16_and_disarm_ignores_in_place_aruco_cover()`: identical physical pixel/cm horizontal shift relative to vertical body height yields identical `is_still` results on `1280×720` and `720×1280`; when `DISARMED`, passing `precheck_ready=False` for `2.0 s` while `pose` remains centered at `hip_x = 0.50` MUST stay `"DISARMED"` (does NOT rearm until `pose is None` or `torso_cx` moves outside `[0.15, 0.85]` for `>= 1.0 s`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --no-sync pytest tests/test_camera_and_precheck.py tests/test_auto_start.py -v`
Expected: FAIL

- [ ] **Step 3: Update `app/core/precheck.py` and `app/core/auto_start.py`**

- In `app/core/precheck.py`:
  - Require `_has_visible_head(pose, min_visibility)` (at least one of `"left_ear"`, `"right_ear"`, `"nose"` with `vis >= min_visibility` and `0.02 <= x, y <= 0.98`) inside `_check_core_landmarks`, remove shoulder fallback in `_check_scale`, and update message to `"Seluruh tubuh dari kepala hingga pergelangan kaki harus terlihat jelas dan tidak terpotong."`
  - In `_check_scale`: use `(0.30, 0.86)` when `pose.frame_height > pose.frame_width` else `(0.38, 0.88)`.
  - In `_check_lighting(frame_bgr, pose) -> tuple[bool, str]`: if `pose` has valid shoulders & hips inside frame, compute `torso_mean` on `[min_x..max_x, min_y..max_y]` (clamped to image bounds, min `8×8` px): fail if `torso_mean < 40.0` (`"Pencahayaan pada tubuh terlalu gelap..."`) or if `frame_mean >= 150.0 and torso_mean < 50.0 and frame_mean / max(torso_mean, 1.0) >= 3.2` (`"Cahaya latar di belakang peserta terlalu silau (backlight)..."`).
  - In `_aruco_failure_guidance`: handle `aruco_issue == "rotated"` returning `("Kartu ArUco tertempel miring atau terbalik. Putar kartu hingga tanda ▲ ATAS menghadap lurus ke atas.", "rotated")`.
- In `app/core/auto_start.py`:
  - Compute displacement in pixel space using `W = float(pose.frame_width)` (`>0`, default `1.0`) and `H = float(pose.frame_height)` (`>0`, default `1.0`): `math.hypot((cx - ref_x) * W, (cy - ref_y) * H) / max(1.0, ref_span * H)`.
  - In `DISARMED` branch: define `stepped_out = (geometry is None) or not (0.15 <= geometry[0] <= 0.85)`; only advance `_step_out_start_s` when `stepped_out` is `True` (resetting `_step_out_start_s = None` when `stepped_out` is `False`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run --no-sync pytest tests/test_camera_and_precheck.py tests/test_auto_start.py -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/core/precheck.py app/core/auto_start.py tests/test_camera_and_precheck.py tests/test_auto_start.py
git commit -m "fix(precheck,auto_start): sync head landmark requirement, 9:16 scale, backlight check, and isotropic stillness"
```

---

### Task 4: Anthropometric `CalibrationEngine`, Overhauled `StepCounter`, & Perspective/Detrended/Unwrapped `FSTSessionEngine`

**Files:**
- Modify: `app/core/calibration.py:1-276`
- Modify: `app/core/step_counter.py:1-242`
- Modify: `app/core/session_engine.py:1-624`
- Test: `tests/test_calibration_and_steps.py`
- Test: `tests/test_session_engine.py`

**Interfaces:**
- Consumes: `estimate_focal_px`, `circular_mean_deg`, `wrap_angle_deg` (`app.sensors.base`), `CalibrationBaseline`, `LiveMetrics`, `TestSummary` (`app.models.domain`)
- Produces:
  - `CalibrationEngine(participant_height_cm: float, duration_s: float = 3.0, *, min_samples: int = 5, min_visibility: float = 0.5, require_aruco: bool = False, lens_profile: str = "auto")`:
    - `add_sample(pose, orientation, now_s, *, pose_raw_angles: tuple[float, float] | None = None, aruco_valid: bool = False) -> tuple[bool, float]` (keeping prior 3-arg call compatible via defaults!)
    - Populates `cm_per_px` with `0.897` (ear) / `0.876` (nose) anthropometric span fraction, `optical_center_x_px`, `baseline_distance_cm`, and circular-mean `baseline_yaw_deg` / `baseline_tilt_deg` / `baseline_pose_yaw_deg` / `baseline_pose_tilt_deg`.
  - `StepCounter(baseline: CalibrationBaseline, min_interval_s: float = 0.25, *, sensitivity: str = "standard")`:
    - Properties: `step_count: int`, `used_knee_fallback: bool`, `is_any_foot_up: bool`, `cycle_window_start_s: float | None`
  - `FSTSessionEngine`:
    - States: `"IDLE" | "PRECHECK" | "CALIBRATING" | "READY_COUNTDOWN" | "RUNNING" | "REVIEW"`
    - `begin_precheck(participant_height_cm: float, sensor_mode: str, target_steps: int | None = None, *, step_sensitivity: str | None = None, lens_profile: str | None = None) -> None`
    - `process_frame(pose, orientation, now_s, aruco_fallback_used: bool = False, *, unoffset_aruco: tuple[float, float] | None = None, unoffset_pose: tuple[float, float] | None = None) -> tuple[LiveMetrics, str | None]` (emits `"calibration_done"`, `"running_started"`, `"halfway"`, `"completed"`, `"calibration_failed"`)

- [ ] **Step 1: Write failing tests in `tests/test_calibration_and_steps.py` and `tests/test_session_engine.py`**

Add tests pinning:
1. `test_calibration_applies_anthropometric_span_fraction_and_aruco_requirement()`: ear-visible pose yields `cm_per_px == pytest.approx((170.0 * 0.897) / base.height_px)`; nose-only pose yields `(170.0 * 0.876) / base.height_px`; `require_aruco=True` with `aruco_valid=False` raises `ValueError`.
2. `test_step_counter_fixes_fast_latch_drop_1frame_knee_flicker_low_lift_and_side_occlusion()`:
   - Sequence `Left @ 1.00s`, `Right @ 1.23..1.35s` (still up at `1.30s >= 1.25s`), `Left @ 1.75s` counts all **3** steps (0 dropped!).
   - 1-frame ankle visibility dip mid-air (`hip_flex=15°, knee_flex=55°`) does NOT set `used_knee_fallback` and does NOT double-count.
   - `7.0 cm` ankle lift counts in `"standard"` (`0.075`) and `4.8 cm` counts in `"low_lift"` (`0.052`).
   - Sideways `90°` occlusion (`right_ankle.vis = 0.1, right_knee.vis = 0.1`, left leg stepping every `1.0 s`) continues incrementing steps via per-side tracking.
3. `test_engine_ready_countdown_unwraps_past_180_eliminates_phantom_shift_detrends_sway_and_locks_2step_median()`:
   - With `start_countdown_duration_s = 2.0`, `calibration_done` transitions to `"READY_COUNTDOWN"` (steps & `duration_s` stay `0` during those `2.0 s`), then emits `"running_started"` into `"RUNNING"` so 4 steps taking `3.0 s` yield `duration_s == pytest.approx(3.0)`.
   - Monotonic Right rotation `+45° → +110° → +165° → +195°` (wrapped `-165°` from provider) produces `final_yaw_deg > +185.0` and `rotation_direction == "Kanan"`.
   - Off-axis straight forward walk (`hip_x_0 = 0.40`, `Z: 350 → 250 cm`, `X = const`) produces `abs(summary.est_lateral_shift_cm) < 0.5` (zero phantom shift!), while smooth linear diagonal drift (`y_lat = 2.0 * t`, zero oscillation) yields `est_lateral_shift_cm > 10.0` and `sway_rms_cm < 0.2` (detrended!).
   - Single-frame yaw spike (`+75°`) on the airborne frame of the final step while surrounding 2-step cycle frames are `+20°` locks `final_yaw_deg == pytest.approx(20.0)` upon foot landing.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --no-sync pytest tests/test_calibration_and_steps.py tests/test_session_engine.py -v`
Expected: FAIL

- [ ] **Step 3: Implement updates in `calibration.py`, `step_counter.py`, and `session_engine.py`**

- In `app/core/calibration.py`:
  - `_resolve_head_y` returns `tuple[float, float] | None` of `(head_y_norm, span_fraction)` with `0.897` when ear(s) used and `0.876` when nose used.
  - Compute per-frame `cm_per_px = (participant_height_cm * span_fraction) / height_px`, `focal_px = estimate_focal_px(width, height, self._lens_profile)`, and `baseline_distance_cm = max(120.0, min(600.0, focal_px * median_cm_per_px))`.
  - Use `circular_mean_deg` for primary & pose orientation baselines; when `self._require_aruco` is `True`, require `self._aruco_valid_count >= self._min_samples`.
- In `app/core/step_counter.py`:
  - Profile map `_PROFILES = {"standard": (0.075, 0.030, 0.080, 0.035), "low_lift": (0.052, 0.020, 0.055, 0.022)}`; `_SAME_FOOT_RECOVERY_TIMEOUT_S = 0.95`; `_KNEE_FALLBACK_DEBOUNCE_FRAMES = 3`.
  - Keep separate `self._ankle_state` and `self._knee_state`; only latch `"UP"` inside `if self._can_count_step(side, ts):`; track `self._step_timestamps: list[float]` (`cycle_window_start_s` = `self._step_timestamps[-2]` when `len >= 2` else `self._step_timestamps[-1]` when `len == 1` else `None`).
  - Support independent single-side `(hip, ankle)` (or `(hip, knee)` once `_missing_ankle_streak >= 3`) when the contralateral leg is occluded (`~90°`), caching `self._last_scale_factor`.
- In `app/core/session_engine.py`:
  - Add `"READY_COUNTDOWN"` phase when `self._config.start_countdown_duration_s > 0.0` (if `<= 0.0`, jump directly to `"RUNNING"` so fast unit tests with `replace(cfg, start_countdown_duration_s=0.0)` work seamlessly; update `_calibrate` helper in `tests/test_session_engine.py` or default `READY_COUNTDOWN` handling accordingly).
  - Unwrap yaw during `RUNNING`: `self._unwrapped_yaw = raw_yaw if self._prev_wrapped_yaw is None else self._unwrapped_yaw + wrap_angle_deg(raw_yaw - self._prev_wrapped_yaw)`.
  - Compute perspective-compensated lateral position $y_{\text{lat}}(t) = (c_x - u_t)\frac{\text{cm\_per\_px}_0}{s_t} - (c_x - u_0)\text{cm\_per\_px}_0$ (using `cx = baseline.optical_center_x_px` when not `None`, else `width / 2.0`) and dynamic forward shift `baseline.baseline_distance_cm * (1.0 - clamped_ratio)`.
  - Detrend `(t_i, y_lat_i)` via linear OLS $\hat{y}(t) = a + b t$ for `sway_range_cm` and `sway_rms_cm`.
  - When `step_count >= target_steps`: record `self._target_reached_s` on first reach; finalize into `"REVIEW"` once `not self._step_counter.is_any_foot_up` OR `(elapsed_s - self._target_reached_s) >= 0.80`; compute `final_yaw_deg`, `est_lateral_shift_cm`, and `est_forward_shift_cm` via `statistics.median` over samples with `t >= window_start_elapsed_s`; append/update final `TimeseriesPoint` at `elapsed_s` with locked `final_yaw_deg` and `est_lateral_shift_cm`.

- [ ] **Step 4: Run Wave 1 test suite**

Run: `uv run --no-sync pytest tests/test_config_and_domain.py tests/test_orientation_providers.py tests/test_camera_and_precheck.py tests/test_auto_start.py tests/test_calibration_and_steps.py tests/test_session_engine.py -W error -v`
Expected: PASS (all Wave 1 core/sensor tests green, 0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/core/calibration.py app/core/step_counter.py app/core/session_engine.py tests/test_calibration_and_steps.py tests/test_session_engine.py
git commit -m "fix(core): add anthropometric perspective sway, detrending, yaw unwrapping, READY_COUNTDOWN, and robust StepCounter"
```

---

## Wave 2 — Offline Assets, Worker Pipeline, SQLite Snapshot, & 3-Tab SPSS/Excel Export

### Task 5: Regenerated Offline Assets (`kalibrasi.wav`, `mulai.wav`, `gagal.wav`, `▲ ATAS` ArUco PDF), `AudioCuePlayer`, & `VisionWorker` Integration

**Files:**
- Modify: `scripts/generate_assets.py:37-120, 405-566, 606-637`
- Modify (generated): `app/assets/audio/kalibrasi.wav`
- Modify (generated): `app/assets/audio/mulai.wav`
- Create (generated): `app/assets/audio/gagal.wav`
- Modify (generated): `app/assets/aruco_marker_14cm.pdf`
- Modify: `app/audio/cue_player.py:8-15`
- Modify: `app/workers/vision_worker.py:75-200, 302-475`
- Modify: `scripts/build_portable.ps1:187-199`
- Test: `tests/test_audio_and_worker.py`

**Interfaces:**
- Consumes: `ArucoOrientationProvider.set_dual_zero_offset`, `ArucoOrientationProvider.set_lens_profile`, `ArucoOrientationProvider.last_unoffset_aruco`, `ArucoOrientationProvider.last_unoffset_pose` (`Task 2`), `FSTSessionEngine` `"READY_COUNTDOWN"` & `"running_started"` (`Task 4`)
- Produces:
  - `app/assets/audio/kalibrasi.wav` (`<= 2.60 s`, `"Kalibrasi tiga detik, tetap diam."`), `mulai.wav` (silence-trimmed `<= 6.10 s`), `gagal.wav` (`<= 3.20 s`, `"Tes terhenti, silakan buka mata."`)
  - `app/assets/aruco_marker_14cm.pdf` (`140×140 mm` black marker + `"ATAS"` orientation header inside cut guide + waist placement instructions)
  - `AudioCuePlayer.DEFAULT_CUE_NAMES`: `("kalibrasi", "mulai", "setengah", "selesai", "siap_beep", "gagal")`
  - `VisionWorker`:
    - `configure(camera_index: int, rotation_deg: int, mirror: bool, sensor_mode: str, lens_profile: str = "auto") -> None`
    - `begin_precheck(height_cm: float, sensor_mode: str, target_steps: int | None = None, step_sensitivity: str = "standard", lens_profile: str = "auto") -> None`
    - `set_step_sensitivity(sensitivity: str) -> None`, `set_lens_profile(lens_profile: str) -> None`
    - `stop_worker(timeout_ms: int = 3000) -> bool` (returns `finished` boolean)

- [ ] **Step 1: Update `scripts/generate_assets.py` & `scripts/build_portable.ps1` and regenerate offline assets**

- In `scripts/generate_assets.py`:
  - Update `CUE_PHRASES_ID["kalibrasi"] = "Kalibrasi tiga detik, tetap diam."` and add `"gagal": "Tes terhenti, silakan buka mata."` (with `_CHIME_PATTERNS["gagal"] = ((659.25, 0.16, 0.06), (440.00, 0.30, 0.0))` and `_MIN_SPEECH_DURATION_S = 1.1`).
  - Add `_trim_wav_silence(path: Path, threshold: int = 260, pad_s: float = 0.12) -> None` to strip excess leading/trailing TTS silence while keeping a smooth 15 ms fade-out so `kalibrasi.wav <= 2.6 s` and `mulai.wav <= 6.1 s`.
  - In `generate_aruco_pdf`: extend the top cut rectangle upward by `7.0 mm` (`marker_y - quiet_margin_mm - 7.0`, height `marker_size_mm + 2*quiet_margin_mm + 7.0`) while keeping the `10.0 mm` pure-white quiet zone untouched around the `140×140 mm` black marker, and print bold `"^ ATAS - TEMPEL TEGAK DI PINGGANG / PERUT ATAS ^"` (ASCII/Latin-1 safe for Helvetica FPDF) inside that top strip; update instruction line 3 to recommend waist/upper-abdomen below outstretched arms at camera height `90-105 cm`.
- In `scripts/build_portable.ps1`: include `gagal.wav` and `siap_beep.wav` in `$requiredAssets`.
- Run: `uv run --no-sync python scripts/generate_assets.py --force-audio`
  Expected: `kalibrasi.wav` (`<= 2.6 s`), `mulai.wav` (`<= 6.1 s`), `gagal.wav`, and `aruco_marker_14cm.pdf` generated cleanly.

- [ ] **Step 2: Write failing tests in `tests/test_audio_and_worker.py`**

Add/update tests pinning:
1. `kalibrasi.wav` duration `1.1 <= dur <= 2.65 s` (`< 3.0 s` calibration window!), `mulai.wav <= 6.15 s`, `gagal.wav` valid non-silent WAV playable via `AudioCuePlayer.play("gagal")`, and `aruco_marker_14cm.pdf` still detects ID `0` at `139.0..141.0 mm` while containing `"ATAS"` text.
2. `VisionWorker` in `camera_aruco` mode forwards `aruco_issue == "rotated"` during `PRECHECK`, passes both `unoffset_aruco` and `unoffset_pose` into `FSTSessionEngine` during `CALIBRATING`, applies `set_dual_zero_offset` on `"calibration_done"`, transitions through `"READY_COUNTDOWN"` → `"running_started"` → `"RUNNING"`, and `stop_worker()` returns `True` when stopped cleanly.

- [ ] **Step 3: Run tests to verify they fail**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_audio_and_worker.py -v`
Expected: FAIL (`AudioCuePlayer` missing `"gagal"` / `VisionWorker` missing `"rotated"`, dual zero-offset, & `READY_COUNTDOWN` wiring)

- [ ] **Step 4: Update `app/audio/cue_player.py` and `app/workers/vision_worker.py`**

- Add `"gagal"` to `DEFAULT_CUE_NAMES` in `app/audio/cue_player.py`.
- In `app/workers/vision_worker.py`:
  - Forward `aruco_issue = diag if diag in ("mirrored", "wrong_id", "rotated") else None` in `PRECHECK`.
  - Pass `aruco_fallback_used`, `unoffset_aruco`, and `unoffset_pose` into `self._engine.process_frame(...)` in `"CALIBRATING"`, `"READY_COUNTDOWN"`, and `"RUNNING"`.
  - On `event == "calibration_done"`: call `self._aruco_provider.set_dual_zero_offset(baseline.baseline_yaw_deg, baseline.baseline_tilt_deg, baseline.baseline_pose_yaw_deg, baseline.baseline_pose_tilt_deg)` when `aruco_mode` else `provider.set_zero_offset(baseline.baseline_yaw_deg, baseline.baseline_tilt_deg)`.
  - Return `bool(finished)` from `stop_worker()`.
  - Note: in existing `VisionWorker` tests that use `calibration_duration_s=0.10`, pass `start_countdown_duration_s=0.05` (or `0.0`) in `replace(load_config(), ...)` so fast worker unit tests don't wait 6 seconds!

- [ ] **Step 5: Run tests to verify they pass**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_audio_and_worker.py -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 6: Commit**

```powershell
git add scripts/generate_assets.py scripts/build_portable.ps1 app/assets/audio/ app/assets/aruco_marker_14cm.pdf app/audio/cue_player.py app/workers/vision_worker.py tests/test_audio_and_worker.py
git commit -m "feat(assets,worker): synchronize audio cue durations, add gagal.wav and ATAS ArUco PDF, wire READY_COUNTDOWN"
```

---

### Task 6: SQLite Participant Snapshot Migration & 3-Tab SPSS/Excel + Safe CSV Exporter

**Files:**
- Modify: `app/data/database.py:15-124, 187-255, 344-412`
- Modify: `app/data/exporter.py:1-203`
- Test: `tests/test_database.py`
- Test: `tests/test_exporter.py`

**Interfaces:**
- Consumes: `format_sensor_mode_id`, `format_completion_status_id` (move pure label mappers to `app/models/domain.py` or `app/data/exporter.py` and re-use in `app/ui/styles.py` so `app/data/` NEVER imports `PySide6`!)
- Produces:
  - `Database.initialize()`: idempotently adds & backfills `participant_name_snapshot`, `participant_age_snapshot`, `participant_gender_snapshot`, `participant_height_cm_snapshot` on `test_sessions`
  - `SessionRepository.save_session(...)`: snapshots participant profile at save time so future `ParticipantRepository.upsert(...)` edits never mutate historical `TestSessionRecord` rows
  - `export_sessions_csv(sessions, output_path) -> Path`: sanitizes `participant_nim`, `participant_name`, `quality_notes`, `examiner_notes` and writes Indonesian display labels for sensor mode & completion status
  - `export_sessions_xlsx(sessions, output_path) -> Path`: writes 3 sheets (`"Data FST"`, `"Data SPSS"`, `"Keterangan"`) with pure string cells (`data_type == "s"`, `quotePrefix = True` on formula prefixes, zero `'f'` formula cells, and zero literal leading `'` pollution inside `cell.value`)

- [ ] **Step 1: Write failing tests in `tests/test_database.py` and `tests/test_exporter.py`**

Add tests pinning:
1. `test_updating_participant_height_and_age_preserves_historical_session_snapshot(tmp_path)`: save session #1 for `NIM="220101"` (`age=20, height_cm=160.0`), then `upsert` `NIM="220101"` with `age=21, height_cm=165.0` and save session #2; `get_session(sid1)` and `list_sessions()` MUST still report `(20, 160.0)` for session #1 and `(21, 165.0)` for session #2; legacy SQLite DB created without the 4 snapshot columns migrates cleanly on `Database.initialize()`.
2. `test_exporter_sanitizes_nim_formula_avoids_xlsx_apostrophe_pollution_and_builds_spss_sheet(tmp_path)`:
   - Record with `participant_nim="=1+1"`, `participant_name="+Budi"`, `examiner_notes="- Pasien pusing"`, `sensor_mode="camera_aruco"`, `completion_status="manual_stop"`:
   - CSV: `rows[0]["NIM"] == "'=1+1"`, `rows[0]["Mode Sensor"] == "Kamera + ArUco"`, `rows[0]["Status Penyelesaian"] == "Dihentikan Manual"`.
   - XLSX: `wb.sheetnames == ["Data FST", "Data SPSS", "Keterangan"]`; in both `"Data FST"` and `"Data SPSS"`, cell for `NIM` has `cell.data_type == "s"` (NEVER `"f"`!) and cell for `Catatan Pemeriksa` / `examiner_notes` has `cell.value == "- Pasien pusing"` (no literal `'` inside the string!) with `cell.quotePrefix is True`; `"Data SPSS"` headers are valid lowercase `snake_case` identifiers (`^[a-z][a-z0-9_]*$`) with integer code columns (`sensor_mode_code`, `completion_code`, `direction_code`, `clinical_flag_code`) documented in `"Keterangan"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --no-sync pytest tests/test_database.py tests/test_exporter.py -v`
Expected: FAIL

- [ ] **Step 3: Implement SQLite snapshot migration and 3-tab Excel / safe CSV exporter**

- Define pure string helpers `format_sensor_mode_label(sensor_mode: str) -> str` and `format_completion_status_label(completion_status: str) -> str` in `app/models/domain.py` (delegated to by `app/ui/styles.py` so `app/data/exporter.py` stays 100% Qt-free).
- In `app/data/database.py`:
  - Include snapshot columns in `_SCHEMA_SQL`; in `Database.initialize()`, inspect `{r["name"] for r in conn.execute("PRAGMA table_info(test_sessions)")}`, run `ALTER TABLE test_sessions ADD COLUMN ...` for any missing snapshot column, and backfill NULL snapshot rows from `participants`.
  - In `SessionRepository.save_session()`, query `(full_name, age, gender, height_cm)` for `norm_nim` (if absent, let `INSERT` trigger the existing `FOREIGN KEY` `IntegrityError`) and store them in the 4 snapshot columns; use `COALESCE(s.participant_name_snapshot, p.full_name)` etc. in `_SESSION_SELECT_SQL` and `_SESSION_SUMMARY_SELECT_SQL`.
- In `app/data/exporter.py`:
  - Apply `sanitize_spreadsheet_cell(record.participant_nim)` in CSV row builder and format `Mode Sensor` / `Status Penyelesaian` with Indonesian labels.
  - Add `_write_safe_excel_row(ws, values)` for `.xlsx`: append values without `'`, then for any `str` cell set `cell.data_type = "s"`, and if `val.lstrip(" ").startswith(_DANGEROUS_CELL_PREFIXES)` set `cell.quotePrefix = True`.
  - Build `"Data SPSS"` sheet with `snake_case` headers and integer codes (`sensor_mode_code`: `1=camera_pose, 2=camera_aruco, 3=imu_6dof`; `completion_code`: `1=completed, 2=manual_stop`; `direction_code`: `0=Netral, 1=Kiri, 2=Kanan`; `clinical_flag_code`: `0=Tidak Lengkap, 1=Normal, 2=Deviasi Signifikan`), and document the full codebook + detrended Sway definition in `"Keterangan"`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run --no-sync pytest tests/test_database.py tests/test_exporter.py -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/models/domain.py app/ui/styles.py app/data/database.py app/data/exporter.py tests/test_database.py tests/test_exporter.py
git commit -m "feat(data): snapshot participant profile per session and add 3-tab SPSS/Excel safe exporter"
```

---

## Wave 3 — `settings.json`, `1366×768` (`125%` DPI) UX, Visual vs CV Mirror, & Portable Bundle

### Task 7: `SettingsStore` JSON Persistence (`data/settings.json`) & Boundary Angle Formatter

**Files:**
- Create: `app/data/settings_store.py`
- Modify: `app/data/__init__.py`
- Modify: `app/ui/styles.py:378-403`
- Test: `tests/test_config_and_domain.py`

**Interfaces:**
- Consumes: `UserSettings` (`app.models.domain`)
- Produces:
  - `app/data/settings_store.py`: `SettingsStore(path: Path)` with `load() -> UserSettings` and `save(settings: UserSettings) -> None` (atomic write, clamps/validates enum & numeric ranges, returns default `UserSettings()` if missing or corrupted)
  - `app/ui/styles.py`: `format_clinical_angle_deg(value_deg: float) -> str` (returns `:+.2f°` when `4.95 <= abs(v) < 5.0` or `29.95 <= abs(v) < 30.0`, else `:+.1f°`, eliminating `+30.0° Normal` and `-5.0° Netral` display paradoxes)

- [ ] **Step 1: Write failing tests in `tests/test_config_and_domain.py`**

Add tests verifying `SettingsStore` round-trip persistence, fallback on corrupt JSON / out-of-range values (`rotation_deg=45` → `0`, `target_steps=-5` → `50`), and `format_clinical_angle_deg(29.96) == "+29.96°"`, `format_clinical_angle_deg(-4.96) == "-4.96°"`, `format_clinical_angle_deg(30.0) == "+30.0°"`, `format_clinical_angle_deg(-12.34) == "-12.3°"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --no-sync pytest tests/test_config_and_domain.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.data.settings_store'`)

- [ ] **Step 3: Implement `SettingsStore` and `format_clinical_angle_deg`**

Implement `SettingsStore` in `app/data/settings_store.py` (register lazily in `app/data/__init__.py`) using `json` + atomic `.tmp` rename, and implement `format_clinical_angle_deg` in `app/ui/styles.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run --no-sync pytest tests/test_config_and_domain.py -W error -v`
Expected: PASS (0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/data/settings_store.py app/data/__init__.py app/ui/styles.py tests/test_config_and_domain.py
git commit -m "feat(settings,ui): add persistent UserSettings JSON store and boundary-safe clinical angle formatter"
```

---

### Task 8: `1366×768` (`125%` DPI) Responsive UI, Visual vs CV Mirror Split, Concurrency Guard, Confirmations, & 3 Save Actions

**Files:**
- Modify: `app/ui/widgets/video_canvas.py:11-50`
- Modify: `app/ui/screens/prep_screen.py:30-610`
- Modify: `app/ui/screens/test_screen.py:130-269`
- Modify: `app/ui/screens/review_screen.py:26-222`
- Modify: `app/ui/screens/history_screen.py:248-599`
- Modify: `app/ui/main_window.py:74-858`
- Test: `tests/test_ui_screens.py`

**Interfaces:**
- Consumes: `SettingsStore` (`Task 7`), `format_clinical_angle_deg` (`Task 7`), `VisionWorker` `lens_profile` / `step_sensitivity` / `READY_COUNTDOWN` / `stop_worker() -> bool` (`Task 5`)
- Produces:
  - `VideoCanvas.set_preview_mirror(enabled: bool) -> None` & property `preview_mirror: bool` (flips `QImage` visually via `image.mirrored(True, False)` only for display)
  - `PrepScreen`:
    - `preview_mirror_checkbox` (`"Tampilan Layar Seperti Cermin (Hanya Visual)"`) + signal `preview_mirror_changed = Signal(bool)` + `is_preview_mirrored() -> bool`
    - `mirror_checkbox` relabeled `"Koreksi Input Kamera Depan Terbalik (Un-Mirror Sensor)"`
    - Sticky `action_row` (`back_button`, `start_calibration_button`) placed **outside** `ctrl_scroll` at bottom of right panel so it never scrolls out of sight on `1366×768`
    - Handles `aruco_issue == "rotated"` pill (`"Marker ArUco: Miring / Terbalik"`, `"warn"`)
  - `SettingsDialog`: adds `step_sensitivity_combo` (`"standard"` / `"low_lift"`) and `lens_profile_combo` (`"auto"` / `"webcam"` / `"phone"`)
  - `ReviewScreen`:
    - 3 buttons: `save_new_button` (`"Simpan & Peserta Baru"`, primary), `save_repeat_button` (`"Simpan & Ulangi Peserta Ini"`), `save_button` (`"Simpan & Lihat Riwayat"`, alias preserved for clean clarity + signal `save_with_action_requested = Signal(str, str)` emitting `(examiner_notes, action)` where `action in ("new_participant", "repeat_participant", "history")`, while keeping `save_requested` emitted on `save_button` if needed)
    - Confirmation `QMessageBox.question` on `discard_button` (`Buang & Ulangi Tes`)
  - `TestScreen`:
    - Eyes-open `CALIBRATING` overlay vs eyes-closed `READY_COUNTDOWN` overlay (`"TUTUP MATA — {secs}..."`)
    - Confirmation `QMessageBox.question` on `cancel_button` (`Batalkan / Ulangi`) when `state == "RUNNING"` or `step_count > 0`
  - `HistoryScreen`: compact default column widths (`<= 530 px` total), age/gender in detail header, dynamic filtered count on export buttons when filter text is non-empty
  - `MainWindow`: `setMinimumSize(920, 540)`, `self._camera_probing` guard blocking `worker.start()` mid-probe, `gagal` audio cue on `calibration_failed` & locked `_on_worker_error`, `SettingsStore` load/save wiring, and 3 post-save navigation flows.

- [ ] **Step 1: Write failing tests in `tests/test_ui_screens.py`**

Add tests pinning:
1. `test_1366x768_125dpi_layout_keeps_start_calibration_visible_and_fits_viewport(qtbot, tmp_path)`: resize `MainWindow` to `1092×560` (`1366×768` @ 125% DPI minus taskbar): `win.minimumSizeHint().height() <= 560`, `prep.start_calibration_button` is NOT inside `prep._ctrl_scroll` and its geometry lies 100% within `prep.rect()`, and `HistoryScreen` sum of fixed column widths `<= 540`.
2. `test_visual_preview_mirror_does_not_toggle_worker_cv_mirror_and_settings_persist(qtbot, tmp_path)`: checking `prep.preview_mirror_checkbox` flips `prep.video_canvas.preview_mirror` & `test.video_canvas.preview_mirror` to `True` while `worker.configured_calls[-1][2]` (`mirror`) stays `False`; closing and reopening `MainWindow` against the same `tmp_path` restores `preview_mirror`, `lens_profile`, `step_sensitivity`, `target_steps`, and `muted` from `data/settings.json`.
3. `test_camera_probing_guard_blocks_premature_worker_start_when_controls_change(qtbot, tmp_path)`: while a slow `camera_lister` is running inside `_populate_cameras()`, toggling `prep.aruco_radio` or `prep.rotation_combo` MUST NOT call `worker.start()` until `camera_lister` returns.
4. `test_ready_countdown_overlay_error_audio_confirmations_and_three_review_save_flows(qtbot, tmp_path, monkeypatch)`:
   - `CALIBRATING` shows `"Mata tetap terbuka"`, `READY_COUNTDOWN` shows `"TUTUP MATA"`; `calibration_failed` and `error_occurred` during test play `"gagal"`.
   - Clicking `discard_button` on `ReviewScreen` or `cancel_button` during `RUNNING` with `QMessageBox.No` aborts cancellation; `QMessageBox.Yes` proceeds.
   - `save_new_button` saves session, clears `ParticipantScreen` form, and navigates to `ParticipantScreen`; `save_repeat_button` saves session, keeps `active_participant`, and navigates to `PrepScreen`; `save_button` saves session and navigates to `HistoryScreen`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_ui_screens.py -v`
Expected: FAIL

- [ ] **Step 3: Implement UI updates across `video_canvas.py`, screens, and `main_window.py`**

- Update any existing `tests/test_ui_screens.py` clicks on `cancel_button` / `discard_button` where needed (only prompt confirmation on `TestScreen` when `_current_state == "RUNNING"` or `_current_steps > 0`, and mock/accept `QMessageBox.question` in tests exercising `ReviewScreen.discard_button`).
- Ensure `_FakeVisionWorker` in `tests/test_ui_screens.py` accepts the optional `lens_profile` / `step_sensitivity` parameters cleanly with defaults so all existing UI tests remain green.
- Apply `setWordWrap(True)` on `PrepScreen.participant_banner` and `ReviewScreen.participant_summary_label`, reduce `ReviewScreen` metric card minimum height slightly (`62 px`) and `MetricsChart` minimum height (`180 px`) so `win.minimumSizeHint()` fits `<= 920×540`.

- [ ] **Step 4: Run full UI and performance test suites**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_ui_screens.py tests/test_performance_optimizations.py -W error -v`
Expected: PASS (including `test_startup_main_window_defers_heavy_modules_and_secondary_screens`, 0 warnings)

- [ ] **Step 5: Commit**

```powershell
git add app/ui/widgets/video_canvas.py app/ui/screens/prep_screen.py app/ui/screens/test_screen.py app/ui/screens/review_screen.py app/ui/screens/history_screen.py app/ui/main_window.py tests/test_ui_screens.py
git commit -m "feat(ui): optimize 1366x768 125% DPI layout, split visual vs CV mirror, add settings persistence and 3 save flows"
```

---

### Task 9: Documentation Sync, Portable Bundle Rebuild (`< 100 KB` Patch Check), & Full Suite Verification

**Files:**
- Modify: `README.md`
- Modify: `docs/DOKUMENTASI_PROYEK.md`
- Modify: `scripts/templates/PANDUAN_PENGGUNA.txt`
- Modify: `tests/test_packaging.py`

**Interfaces:**
- Consumes: `scripts/build_portable.ps1` and all Wave 1–3 modules
- Produces: Synchronized user/developer documentation and freshly rebuilt `dist/FukudaFST-Full.zip` & `dist/FukudaFST-Patch.zip` (`< 100 KB`)

- [ ] **Step 1: Update `README.md`, `docs/DOKUMENTASI_PROYEK.md`, `scripts/templates/PANDUAN_PENGGUNA.txt`, and `tests/test_packaging.py`**

- Update camera distance & height recommendations (`Webcam laptop 16:9: 3,0–3,8 m`, `HP portrait 9:16: 2,0–2,7 m`, `tinggi kamera ±90–105 cm`), waist/upper-abdomen ArUco placement with `▲ ATAS` label, visual-only mirror vs front-camera sensor un-mirror explanation, eyes-open 3s calibration → eyes-closed countdown workflow, `gagal.wav` audio alert, 3-tab Excel/SPSS export (`Data FST`, `Data SPSS`, `Keterangan`), and 3 post-test save actions.
- Extend `tests/test_packaging.py` to assert `FukudaFST/app/assets/audio/gagal.wav` and `FukudaFST/app/assets/audio/siap_beep.wav` are bundled inside `dist/FukudaFST-Full.zip` while `dist/FukudaFST-Patch.zip` stays `< 100 * 1024` bytes.

- [ ] **Step 2: Rebuild Full & Patch portable archives**

Run: `powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1`
Expected: `Built Full archive : ...\dist\FukudaFST-Full.zip` and `Built Patch archive: ...\dist\FukudaFST-Patch.zip` (`< 100 KB`), exit code `0`.

- [ ] **Step 3: Run complete repository test suite with warnings-as-errors**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest -W error -v`
Expected: 100% PASS across all test modules, `0` warnings, `0` failures.

- [ ] **Step 4: Commit**

```powershell
git add README.md docs/DOKUMENTASI_PROYEK.md scripts/templates/PANDUAN_PENGGUNA.txt tests/test_packaging.py
git commit -m "docs,build: update clinical user guides for audit remediation and verify portable bundle"
```
