# ArUco Mirror & Wrong-ID Pre-Test Diagnostics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Diagnose horizontally mirrored and wrong-ID ArUco markers during `PRECHECK` in `Kamera + ArUco` mode, surface clear Indonesian guidance with a sticky 1-click horizontal-flip action on `PrepScreen`, and document rear-vs-front DroidCam orientation without impacting active test FPS or clinical Left/Right correctness.

**Architecture:** Extend `ArucoOrientationProvider` (`app/sensors/aruco_provider.py`) to expose 1-pass diagnostic state (`last_diagnostic`, `last_detected_id`) and an optional `diagnose_mirror` check used exclusively by `VisionWorker` in `PRECHECK`. Carry `aruco_issue` and `aruco_detected_id` via backwards-compatible optional fields on `PrecheckStatus` (`app/models/domain.py`), format mirror-state-aware Indonesian guidance in `PreTestChecker` (`app/core/precheck.py`), and add a sticky amber warning banner + 1-click toggle button in `PrepScreen` (`app/ui/screens/prep_screen.py`).

**Tech Stack:** Python 3.12, PySide6 (`QtWidgets`), OpenCV `cv2.aruco` (`DICT_4X4_50`), `pytest`, `pytest-qt`, PowerShell portable packager (`scripts/build_portable.ps1`).

**Spec:** `docs/superpowers/specs/2026-12-05-aruco-mirror-diagnostics-design.md`

## Global Constraints

- Platform & Runtime: Windows desktop, Python `3.12`, PySide6 `6.12+`, OpenCV `cv2.aruco` (`DICT_4X4_50`, target `marker_id = 0`, 14 cm printout at `app/assets/aruco_marker_14cm.pdf`), 100% offline.
- Language: All user-facing UI labels, status pills, banners, buttons, tooltips, and documentation must be in clear, natural Bahasa Indonesia.
- Clinical Safety: Never accept a mirrored ArUco marker as valid orientation (`ready` must remain `False`, Auto-Start must not count down or trigger, and `ArucoOrientationProvider.update()` must never return a mirrored pose).
- Runtime Performance: Never run the extra `cv2.flip` + `detectMarkers` pass during `CALIBRATING` or `RUNNING`.
- Backwards Compatibility: New `PrecheckStatus` fields must default to `None`; `OrientationProvider` protocol and `ArucoOrientationProvider.update(frame_bgr, pose, timestamp_s)` must stay compatible with existing positional/keyword calls.
- Packaging & Verification: `dist/FukudaFST-Patch.zip` must remain `< 100 KB`, `dist/FukudaFST/` and `dist/FukudaFST-Full.zip` must contain updated `PANDUAN_PENGGUNA.txt`, and `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest -W error -v` must pass with 0 failures and 0 warnings.

## Review Focus

1. **Mirrored Wrong-ID marker (e.g., ID 5 printed AND front camera mirrored):** Must report `aruco_issue="wrong_id"` with `aruco_detected_id=5` instead of misleadingly telling the user to flip mirror (pinned in Task 1).
2. **`Cerminkan Horizontal` already checked (`mirror=True`) on unmirrored rear camera:** `PreTestChecker` message and `PrepScreen` quick button must advise turning mirror OFF (`"Matikan Cermin Horizontal"`), and clicking the button must uncheck `mirror_checkbox` (pinned in Task 2 and Task 3).
3. **Sticky quick button lifecycle when walking/leaning to click:** Subsequent `not_found` frames must keep the mirror warning pill/banner/button visible, while normal detection (`aruco_visible=True`), `wrong_id`, clicking the button, manual checkbox toggle, camera/rotation/sensor change, or `reset_precheck()` must clear the latch immediately (pinned in Task 3).
4. **Zero flipped-pass execution outside `PRECHECK` and clean `reset()`:** During `CALIBRATING` and `RUNNING`, `VisionWorker` must invoke `update()` without `diagnose_mirror=True`, and `ArucoOrientationProvider.reset()` must reset `last_diagnostic` to `"not_found"` and `last_detected_id` to `None` (pinned in Task 1 and Task 2).
5. **Interaction with `Otomatis (Tahan Diam 3 Detik)` and `Mode Darurat`:** Mirrored or wrong-ID frames must keep `ready=False` and prevent Auto-Start countdown; clicking the 1-click flip button must trigger `camera_config_changed` (resetting any stale countdown via `MainWindow`); checking `Mode Darurat` must enable `Mulai Kalibrasi` while keeping the mirror warning pill/banner/button visible (pinned in Task 3).

---

## File Structure

- `app/models/domain.py` — Add optional `aruco_issue: str | None = None` and `aruco_detected_id: int | None = None` to frozen `PrecheckStatus`.
- `app/sensors/aruco_provider.py` — Expose `last_diagnostic` and `last_detected_id` properties, reset them in `reset()`, and support `diagnose_mirror: bool = False` in `update()` / `_estimate_marker_pose()`.
- `app/core/precheck.py` — Accept `aruco_issue`, `aruco_detected_id`, `expected_aruco_id`, and `mirror_enabled` in `PreTestChecker.evaluate()` and emit specific Indonesian diagnostics.
- `app/workers/vision_worker.py` — Pass `diagnose_mirror=(state == "PRECHECK")` to `ArucoOrientationProvider.update()`, pass current `mirror` flag into `_process_session_step()`, and forward ArUco diagnostic state to `PreTestChecker.evaluate()`.
- `app/ui/screens/prep_screen.py` — Add subtle mirror helper hint + tooltip, sticky `aruco_mirror_banner` + `flip_mirror_button`, mirror/wrong-ID pill rendering, and latch-clearing hooks.
- `scripts/templates/PANDUAN_PENGGUNA.txt` & `README.md` — Document rear-vs-front DroidCam orientation, `Cerminkan Horizontal (Mirror / Flip)` usage, and the new mirrored/wrong-ID precheck warnings.
- Tests: `tests/test_config_and_domain.py`, `tests/test_orientation_providers.py`, `tests/test_camera_and_precheck.py`, `tests/test_audio_and_worker.py`, `tests/test_ui_screens.py`.

---

### Task 1: Domain Contract & 1-Pass `ArucoOrientationProvider` Diagnostics

**Files:**
- Modify: `app/models/domain.py:60-71`
- Modify: `app/sensors/aruco_provider.py:45-164`
- Test: `tests/test_config_and_domain.py`
- Test: `tests/test_orientation_providers.py`

**Interfaces:**
- Consumes: existing `PrecheckStatus` (`app/models/domain.py`), `ArucoOrientationProvider` (`app/sensors/aruco_provider.py`), and `_render_projected_aruco` helper in `tests/test_orientation_providers.py:35-65`.
- Produces:
  - `PrecheckStatus(..., aruco_issue: str | None = None, aruco_detected_id: int | None = None)`
  - `ArucoOrientationProvider.last_diagnostic -> str` (one of `"not_found"`, `"detected"`, `"mirrored"`, `"wrong_id"`)
  - `ArucoOrientationProvider.last_detected_id -> int | None`
  - `ArucoOrientationProvider.update(frame_bgr, pose, timestamp_s, *, diagnose_mirror: bool = False) -> OrientationSample | None`

- [ ] **Step 1: Write failing tests for `PrecheckStatus` defaults and `ArucoOrientationProvider` diagnostics**

Add to `tests/test_config_and_domain.py`:
```python
def test_precheck_status_aruco_diagnostic_fields_default_to_none():
    st_default = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=("msg",),
    )
    assert st_default.aruco_issue is None
    assert st_default.aruco_detected_id is None

    st_diag = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=("msg",),
        aruco_issue="wrong_id",
        aruco_detected_id=5,
    )
    assert st_diag.aruco_issue == "wrong_id"
    assert st_diag.aruco_detected_id == 5
```

Add to `tests/test_orientation_providers.py` (using existing `_render_projected_aruco` and `_pose_with_turn`):
```python
def test_aruco_provider_diagnoses_mirrored_wrong_id_and_skips_flip_when_disabled(monkeypatch):
    provider = ArucoOrientationProvider(marker_size_m=0.14, marker_id=0)
    assert provider.last_diagnostic == "not_found"
    assert provider.last_detected_id is None

    normal_id0 = _render_projected_aruco(marker_id=0, yaw_deg=0.0)
    mirrored_id0 = cv2.flip(normal_id0, 1)
    normal_id5 = _render_projected_aruco(marker_id=5, yaw_deg=0.0)
    mirrored_id5 = cv2.flip(normal_id5, 1)

    # 1. Normal ID 0 -> detected
    sample_ok = provider.update(normal_id0, _pose_with_turn(), 1.0, diagnose_mirror=True)
    assert sample_ok is not None and sample_ok.source == "camera_aruco"
    assert provider.last_diagnostic == "detected"
    assert provider.last_detected_id == 0

    # 2. Mirrored ID 0 with diagnose_mirror=True -> never returns camera_aruco pose, reports "mirrored"
    sample_mir = provider.update(mirrored_id0, None, 2.0, diagnose_mirror=True)
    assert sample_mir is None
    assert provider.last_diagnostic == "mirrored"
    assert provider.last_detected_id == 0

    # 3. Normal wrong ID 5 -> reports "wrong_id" with id=5 (no flipped pass needed)
    sample_wrong = provider.update(normal_id5, None, 3.0, diagnose_mirror=True)
    assert sample_wrong is None
    assert provider.last_diagnostic == "wrong_id"
    assert provider.last_detected_id == 5

    # 4. Review Focus #1: Mirrored wrong ID 5 -> reports "wrong_id" with id=5 (NOT "mirrored")
    sample_mir_wrong = provider.update(mirrored_id5, None, 4.0, diagnose_mirror=True)
    assert sample_mir_wrong is None
    assert provider.last_diagnostic == "wrong_id"
    assert provider.last_detected_id == 5

    # 5. Review Focus #4: diagnose_mirror=False (default, used during CALIBRATING/RUNNING) skips cv2.flip
    flip_calls = []
    orig_flip = cv2.flip
    monkeypatch.setattr(cv2, "flip", lambda *args, **kwargs: (flip_calls.append(1), orig_flip(*args, **kwargs))[1])
    sample_no_diag = provider.update(mirrored_id0, None, 5.0)
    assert sample_no_diag is None
    assert provider.last_diagnostic == "not_found"
    assert provider.last_detected_id is None
    assert flip_calls == []

    # 6. Review Focus #4: reset() clears diagnostic state
    provider.update(normal_id5, None, 6.0, diagnose_mirror=False)
    assert provider.last_diagnostic == "wrong_id"
    provider.reset()
    assert provider.last_diagnostic == "not_found"
    assert provider.last_detected_id is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run --no-sync pytest tests/test_config_and_domain.py tests/test_orientation_providers.py -k "aruco_diagnostic or diagnoses_mirrored" -W error -v`
Expected: FAIL (`TypeError` / `AttributeError` on missing `PrecheckStatus` fields and `last_diagnostic` / `diagnose_mirror`).

- [ ] **Step 3: Implement `PrecheckStatus` fields and `ArucoOrientationProvider` diagnostics**

In `app/models/domain.py:60-71`:
- Add `aruco_issue: str | None = None` and `aruco_detected_id: int | None = None` to `PrecheckStatus` after `messages: tuple[str, ...]`.

In `app/sensors/aruco_provider.py`:
- Initialize `self._last_diagnostic: str = "not_found"` and `self._last_detected_id: int | None = None` in `__init__`; reset both in `reset()`.
- Expose read-only `@property def last_diagnostic(self) -> str` and `@property def last_detected_id(self) -> int | None`.
- Update `update(self, frame_bgr: np.ndarray | None, pose: PoseFrame | None, timestamp_s: float, *, diagnose_mirror: bool = False) -> OrientationSample | None` to pass `diagnose_mirror=diagnose_mirror` into `_estimate_marker_pose`.
- In `_estimate_marker_pose(self, frame_bgr, pose_raw, *, diagnose_mirror: bool = False)`:
  1. Reset `self._last_diagnostic = "not_found"` and `self._last_detected_id = None` at entry.
  2. Run `corners, ids, _ = self._detector.detectMarkers(gray)`.
  3. If `ids is not None`:
     - `flat_ids = ids.reshape(-1)`
     - `matches = np.where(flat_ids == self.marker_id)[0]`
     - If `matches.size > 0`: solve PnP with `SOLVEPNP_IPPE_SQUARE`; if valid candidate found, set `self._last_diagnostic = "detected"`, `self._last_detected_id = self.marker_id`, and return the candidate.
     - Else if `flat_ids.size > 0`: set `self._last_diagnostic = "wrong_id"`, `self._last_detected_id = int(flat_ids[0])`, and return `None`.
  4. Else if `diagnose_mirror`:
     - Run `_, flipped_ids, _ = self._detector.detectMarkers(cv2.flip(gray, 1))`.
     - If `flipped_ids is not None`:
       - `flat_flipped = flipped_ids.reshape(-1)`
       - If `np.any(flat_flipped == self.marker_id)`: set `self._last_diagnostic = "mirrored"`, `self._last_detected_id = self.marker_id`.
       - Else if `flat_flipped.size > 0`: set `self._last_diagnostic = "wrong_id"`, `self._last_detected_id = int(flat_flipped[0])`.
     - Return `None`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run --no-sync pytest tests/test_config_and_domain.py tests/test_orientation_providers.py -W error -v`
Expected: PASS (all tests in both files pass with 0 warnings).

- [ ] **Step 5: Commit**

```powershell
git add app/models/domain.py app/sensors/aruco_provider.py tests/test_config_and_domain.py tests/test_orientation_providers.py
git commit -m "feat(aruco): add 1-pass mirrored and wrong-ID precheck diagnostics"
```

---

### Task 2: `PreTestChecker` Specific Messages & `VisionWorker` PRECHECK Wiring

**Files:**
- Modify: `app/core/precheck.py:40-105`
- Modify: `app/workers/vision_worker.py:260-270, 383-425`
- Test: `tests/test_camera_and_precheck.py`
- Test: `tests/test_audio_and_worker.py`

**Interfaces:**
- Consumes: Task 1's `PrecheckStatus(aruco_issue, aruco_detected_id)`, `ArucoOrientationProvider.last_diagnostic`, `ArucoOrientationProvider.last_detected_id`, and `ArucoOrientationProvider.update(..., diagnose_mirror=...)`.
- Produces:
  - `PreTestChecker.evaluate(frame_bgr, pose, aruco_detected=None, *, aruco_issue=None, aruco_detected_id=None, expected_aruco_id=0, mirror_enabled=False) -> PrecheckStatus`
  - `VisionWorker._process_session_step(frame_bgr, pose, now_s, *, mirror: bool = False) -> None` emitting `PrecheckStatus` with populated `aruco_issue` and `aruco_detected_id` during `PRECHECK` and passing `diagnose_mirror=False` during `CALIBRATING`/`RUNNING`.

- [ ] **Step 1: Write failing tests in `tests/test_camera_and_precheck.py` and `tests/test_audio_and_worker.py`**

Add to `tests/test_camera_and_precheck.py`:
```python
def test_precheck_reports_mirrored_and_wrong_id_aruco_messages():
    frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    pose = _full_body_pose()
    checker = PreTestChecker(require_aruco=True)

    # Mirrored with mirror_enabled=False -> advises enabling mirror / rear camera
    st_mir_off = checker.evaluate(
        frame, pose, aruco_detected=False, aruco_issue="mirrored", aruco_detected_id=0, mirror_enabled=False
    )
    assert st_mir_off.ready is False
    assert st_mir_off.aruco_visible is False
    assert st_mir_off.aruco_issue == "mirrored"
    assert st_mir_off.aruco_detected_id == 0
    assert any("terbalik cermin" in m.lower() and "aktifkan cermin horizontal" in m.lower() for m in st_mir_off.messages)

    # Review Focus #2: Mirrored with mirror_enabled=True -> advises disabling mirror
    st_mir_on = checker.evaluate(
        frame, pose, aruco_detected=False, aruco_issue="mirrored", aruco_detected_id=0, mirror_enabled=True
    )
    assert st_mir_on.ready is False
    assert st_mir_on.aruco_issue == "mirrored"
    assert any("matikan cermin horizontal" in m.lower() for m in st_mir_on.messages)

    # Wrong ID -> reports detected ID vs expected ID 0
    st_wrong = checker.evaluate(
        frame, pose, aruco_detected=False, aruco_issue="wrong_id", aruco_detected_id=5, expected_aruco_id=0
    )
    assert st_wrong.ready is False
    assert st_wrong.aruco_visible is False
    assert st_wrong.aruco_issue == "wrong_id"
    assert st_wrong.aruco_detected_id == 5
    assert any("ID 5" in m and "ID 0" in m and "aruco_marker_14cm.pdf" in m for m in st_wrong.messages)

    # Pose mode (require_aruco=False) ignores aruco_issue and stays ready
    pose_checker = PreTestChecker(require_aruco=False)
    st_pose = pose_checker.evaluate(
        frame, pose, aruco_detected=None, aruco_issue="mirrored", aruco_detected_id=0
    )
    assert st_pose.ready is True
    assert st_pose.aruco_issue is None
    assert st_pose.aruco_detected_id is None
```

Add to `tests/test_audio_and_worker.py` (reusing `_ScriptedCamera`, `_RecordingPoseDetector`, `_standing_pose`):
```python
def test_vision_worker_emits_mirrored_and_wrong_id_precheck_and_skips_mirror_diag_when_running(qtbot, monkeypatch):
    cfg = replace(load_config(), calibration_duration_s=0.10)
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)

    def _frame_with_marker(marker_id: int, flipped: bool = False) -> np.ndarray:
        marker = cv2.aruco.generateImageMarker(aruco_dict, marker_id, 120)
        if flipped:
            marker = cv2.flip(marker, 1)
        frame = np.full((240, 320, 3), 240, dtype=np.uint8)
        frame[60:180, 100:220] = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
        return frame

    cam_mirrored = _ScriptedCamera(frames=[_frame_with_marker(0, flipped=True)], loop_last=True, delay_s=0.01)
    cam_wrong_id = _ScriptedCamera(frames=[_frame_with_marker(5, flipped=False)], loop_last=True, delay_s=0.01)
    cameras = {0: cam_mirrored, 1: cam_wrong_id}
    detector = _RecordingPoseDetector(
        pose_fn=lambda f, ts: _standing_pose(ts / 1000.0, frame_width=f.shape[1], frame_height=f.shape[0])
    )
    worker = VisionWorker(
        config=cfg,
        camera_factory=lambda idx: cameras[idx],
        pose_detector_factory=lambda path: detector,
    )
    prechecks = []
    events = []
    worker.precheck_updated.connect(prechecks.append)
    worker.session_event.connect(events.append)

    # Track diagnose_mirror flag passed to _aruco_provider.update() by state
    observed_diag_flags: list[tuple[str, bool]] = []
    orig_update = worker._aruco_provider.update
    def _spy_update(frame_bgr, pose, timestamp_s, *, diagnose_mirror=False):
        observed_diag_flags.append((worker._engine.state, bool(diagnose_mirror)))
        return orig_update(frame_bgr, pose, timestamp_s, diagnose_mirror=diagnose_mirror)
    monkeypatch.setattr(worker._aruco_provider, "update", _spy_update)

    # 1. Mirrored marker with mirror=False -> aruco_issue == "mirrored", ready == False
    worker.configure(camera_index=0, rotation_deg=0, mirror=False, sensor_mode="camera_aruco")
    worker.begin_precheck(170.0, "camera_aruco", target_steps=50)
    worker.start()
    qtbot.waitUntil(
        lambda: any(p.aruco_issue == "mirrored" and p.ready is False for p in prechecks),
        timeout=4000,
    )

    # 2. Toggling mirror=True fixes mirrored feed -> ready == True, aruco_issue is None
    worker.configure(camera_index=0, rotation_deg=0, mirror=True, sensor_mode="camera_aruco")
    qtbot.waitUntil(
        lambda: len(prechecks) > 0 and prechecks[-1].ready is True and prechecks[-1].aruco_issue is None,
        timeout=4000,
    )

    # 3. Switch to cam1 (ID 5) -> aruco_issue == "wrong_id", aruco_detected_id == 5
    worker.configure(camera_index=1, rotation_deg=0, mirror=False, sensor_mode="camera_aruco")
    qtbot.waitUntil(
        lambda: any(p.aruco_issue == "wrong_id" and p.aruco_detected_id == 5 for p in prechecks),
        timeout=4000,
    )

    # 4. Review Focus #4: Start calibration -> diagnose_mirror MUST be False in CALIBRATING and RUNNING
    worker.configure(camera_index=0, rotation_deg=0, mirror=True, sensor_mode="camera_aruco")
    qtbot.waitUntil(lambda: prechecks[-1].ready is True, timeout=4000)
    worker.start_calibration()
    qtbot.waitUntil(lambda: "calibration_done" in events, timeout=4000)
    qtbot.waitUntil(lambda: any(st == "RUNNING" for st, _ in observed_diag_flags), timeout=4000)

    assert any(st == "PRECHECK" and flag is True for st, flag in observed_diag_flags)
    assert all(flag is False for st, flag in observed_diag_flags if st in ("CALIBRATING", "RUNNING"))

    worker.stop_worker()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_camera_and_precheck.py tests/test_audio_and_worker.py -k "mirrored_and_wrong_id" -W error -v`
Expected: FAIL (`TypeError` for unexpected keyword argument `aruco_issue` on `PreTestChecker.evaluate`).

- [ ] **Step 3: Implement `PreTestChecker.evaluate` messages and `VisionWorker` PRECHECK wiring**

In `app/core/precheck.py:40-105`:
- Extend `evaluate` signature:
  `def evaluate(self, frame_bgr: np.ndarray, pose: PoseFrame | None, aruco_detected: bool | None = None, *, aruco_issue: str | None = None, aruco_detected_id: int | None = None, expected_aruco_id: int = 0, mirror_enabled: bool = False) -> PrecheckStatus`
- When `self.require_aruco` is `True`:
  - If `aruco_detected is True`: `aruco_visible = True`, `aruco_ok = True`, `resolved_issue = None`, `resolved_id = aruco_detected_id`.
  - Else if `aruco_issue == "mirrored"`:
    - `aruco_visible = False`, `aruco_ok = False`, `resolved_issue = "mirrored"`, `resolved_id = aruco_detected_id`.
    - If `mirror_enabled`: append `"Marker ArUco terdeteksi terbalik cermin saat 'Cerminkan Horizontal' aktif. Klik 'Matikan Cermin Horizontal' agar orientasi kembali normal (pastikan kertas cetak tidak terbalik)."`
    - Else: append `"Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). Klik 'Aktifkan Cermin Horizontal Sekarang' atau pakai kamera belakang / matikan Mirror di DroidCam (pastikan kertas cetak tidak terbalik)."`
  - Else if `aruco_issue == "wrong_id"`:
    - `aruco_visible = False`, `aruco_ok = False`, `resolved_issue = "wrong_id"`, `resolved_id = aruco_detected_id`.
    - Append `f"Marker ArUco salah ID (terdeteksi ID {aruco_detected_id}, dibutuhkan ID {expected_aruco_id}). Cetak ulang dari app/assets/aruco_marker_14cm.pdf."` (or fallback text without specific ID if `aruco_detected_id is None`).
  - Else: keep existing `"Marker ArUco belum terdeteksi. Pastikan kartu ArUco menghadap kamera."`, `resolved_issue = None`, `resolved_id = None`.
- When `self.require_aruco` is `False`: `resolved_issue = None`, `resolved_id = None`.
- Pass `aruco_issue=resolved_issue, aruco_detected_id=resolved_id` to `PrecheckStatus(...)`.

In `app/workers/vision_worker.py`:
- At line 268, pass `mirror=mirror` to `self._process_session_step(frame_bgr, pose, step_now_s, mirror=mirror)`.
- Update `_process_session_step(self, frame_bgr: np.ndarray, pose: PoseFrame | None, now_s: float, *, mirror: bool = False) -> None`:
  - If `aruco_mode`: call `orientation = self._aruco_provider.update(frame_bgr, pose, now_s, diagnose_mirror=(state == "PRECHECK"))`.
  - Else: call `orientation = provider.update(frame_bgr, pose, now_s)`.
  - Inside `if state == "PRECHECK":`:
    - Compute `diag = self._aruco_provider.last_diagnostic if aruco_mode else "not_found"`.
    - `aruco_issue = diag if diag in ("mirrored", "wrong_id") else None`.
    - `aruco_detected_id = self._aruco_provider.last_detected_id if aruco_mode else None`.
    - Call `self._prechecker.evaluate(frame_bgr, pose, aruco_detected=aruco_detected, aruco_issue=aruco_issue, aruco_detected_id=aruco_detected_id, expected_aruco_id=self._aruco_provider.marker_id, mirror_enabled=mirror)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_camera_and_precheck.py tests/test_audio_and_worker.py -W error -v`
Expected: PASS (all tests in both files pass with 0 warnings).

- [ ] **Step 5: Commit**

```powershell
git add app/core/precheck.py app/workers/vision_worker.py tests/test_camera_and_precheck.py tests/test_audio_and_worker.py
git commit -m "feat(precheck,worker): wire mirrored and wrong-ID ArUco diagnostics in PRECHECK"
```

---

### Task 3: `PrepScreen` Sticky Mirror Warning, 1-Click Flip Button & Clear Checkbox Guidance

**Files:**
- Modify: `app/ui/screens/prep_screen.py:135-280, 384-451`
- Test: `tests/test_ui_screens.py`

**Interfaces:**
- Consumes: Task 1's `PrecheckStatus.aruco_issue` & `PrecheckStatus.aruco_detected_id`, Task 2's precheck messages, and existing `MainWindow._on_camera_config_changed` (which already calls `self.worker.reset_auto_start_countdown()` and `self.worker.configure(...)`).
- Produces:
  - `PrepScreen.mirror_hint_label` (`QLabel`, `MutedLabel`) + `PrepScreen.mirror_checkbox.toolTip()`
  - `PrepScreen.aruco_mirror_banner` (`QLabel`, `WarningBanner`, hidden by default)
  - `PrepScreen.flip_mirror_button` (`QPushButton`, `role="warning"`, hidden by default)
  - Sticky mirror warning latch cleared on normal detection, `wrong_id`, button click, manual `mirror_checkbox` toggle, camera/rotation/sensor switch, `Refresh Kamera`, or `reset_precheck()`.

- [ ] **Step 1: Write failing UI tests in `tests/test_ui_screens.py`**

Add test covering all `PrepScreen` + `MainWindow` interactions (Review Focus #2, #3, #5):
```python
def test_prep_screen_sticky_mirror_banner_quick_flip_button_and_wrong_id(qtbot, tmp_path: Path):
    cfg = load_config(base_dir=tmp_path)
    db = Database(cfg.db_path)
    db.initialize()
    workers: list[_FakeVisionWorker] = []

    win = MainWindow(
        cfg,
        db,
        start_camera=True,
        worker_factory=lambda c: workers.append(_FakeVisionWorker(c)) or workers[-1],
        camera_lister=lambda: [],
    )
    qtbot.addWidget(win)
    win.participant_screen.nim_input.setText("220801")
    win.participant_screen.name_input.setText("Budi")
    win.participant_screen.height_input.setText("170")
    win.participant_screen.continue_button.click()

    worker = workers[0]
    prep = win.prep_screen
    prep.aruco_radio.setChecked(True)
    assert "kamera depan" in prep.mirror_hint_label.text().lower()
    assert "mirror" in prep.mirror_checkbox.toolTip().lower()

    mirrored_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=(
            "Marker ArUco terdeteksi terbalik cermin (umum pada kamera depan/DroidCam). "
            "Klik 'Aktifkan Cermin Horizontal Sekarang' atau pakai kamera belakang / matikan Mirror di DroidCam (pastikan kertas cetak tidak terbalik).",
        ),
        aruco_issue="mirrored",
        aruco_detected_id=0,
    )
    not_found_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=("Marker ArUco belum terdeteksi. Pastikan kartu ArUco menghadap kamera.",),
    )
    detected_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=True,
        ready=True,
        messages=("Posisi tubuh, jarak, dan pencahayaan siap. Tekan Mulai Kalibrasi.",),
    )
    wrong_id_status = PrecheckStatus(
        full_body_visible=True,
        centered=True,
        scale_ok=True,
        lighting_ok=True,
        aruco_visible=False,
        ready=False,
        messages=("Marker ArUco salah ID (terdeteksi ID 5, dibutuhkan ID 0). Cetak ulang dari app/assets/aruco_marker_14cm.pdf.",),
        aruco_issue="wrong_id",
        aruco_detected_id=5,
    )

    # 1. Mirrored frame with mirror_checkbox=False -> warn pill, sticky banner, button to enable mirror
    worker.precheck_updated.emit(mirrored_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Terbalik (Mirror)"
    assert prep.aruco_status_pill.property("statusVariant") == "warn"
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.isHidden() is False
    assert prep.flip_mirror_button.text() == "Aktifkan Cermin Horizontal Sekarang"
    assert prep.start_calibration_button.isEnabled() is False

    # 2. Review Focus #3: Subsequent not_found frame (user leaning to click) keeps banner & button visible
    worker.precheck_updated.emit(not_found_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Terbalik (Mirror)"
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.isHidden() is False

    # 3. Review Focus #5: Mode Darurat enables Start while keeping mirror warning visible
    prep.override_checkbox.setChecked(True)
    assert prep.start_calibration_button.isEnabled() is True
    assert prep.aruco_mirror_banner.isHidden() is False
    assert prep.flip_mirror_button.isHidden() is False
    prep.override_checkbox.setChecked(False)

    # 4. Clicking quick button toggles mirror=True, clears latch, reconfigures worker & resets countdown
    resets_before = worker.auto_start_reset_calls
    prep.flip_mirror_button.click()
    assert prep.mirror_checkbox.isChecked() is True
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.flip_mirror_button.isHidden() is True
    assert worker.configured_calls[-1][2:] == (True, "camera_aruco")
    assert worker.auto_start_reset_calls > resets_before

    # 5. Review Focus #2: Mirrored while mirror_checkbox=True adapts button text & turns mirror OFF
    worker.precheck_updated.emit(mirrored_status)
    assert prep.flip_mirror_button.text() == "Matikan Cermin Horizontal"
    prep.flip_mirror_button.click()
    assert prep.mirror_checkbox.isChecked() is False
    assert prep.aruco_mirror_banner.isHidden() is True

    # 6. Normal detection clears latched mirror warning
    worker.precheck_updated.emit(mirrored_status)
    worker.precheck_updated.emit(detected_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Terdeteksi"
    assert prep.aruco_status_pill.property("statusVariant") == "ok"
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.flip_mirror_button.isHidden() is True

    # 7. Wrong ID clears mirror latch and shows Salah ID pill
    worker.precheck_updated.emit(mirrored_status)
    worker.precheck_updated.emit(wrong_id_status)
    assert prep.aruco_status_pill.text() == "Marker ArUco: Salah ID (ID 5)"
    assert prep.aruco_status_pill.property("statusVariant") == "warn"
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.flip_mirror_button.isHidden() is True

    # 8. Switching sensor mode, changing rotation, clicking Refresh Kamera, or reset_precheck clears latch
    worker.precheck_updated.emit(mirrored_status)
    prep.pose_radio.setChecked(True)
    assert prep.aruco_mirror_banner.isHidden() is True
    assert prep.aruco_status_pill.text() == "Marker ArUco: Opsional (Mode Pose)"

    prep.aruco_radio.setChecked(True)
    worker.precheck_updated.emit(mirrored_status)
    prep.rotation_combo.setCurrentIndex(1)
    assert prep.aruco_mirror_banner.isHidden() is True

    worker.precheck_updated.emit(mirrored_status)
    prep.refresh_cameras_button.click()
    assert prep.aruco_mirror_banner.isHidden() is True

    worker.precheck_updated.emit(mirrored_status)
    prep.reset_precheck()
    assert prep.aruco_mirror_banner.isHidden() is True
    win.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_ui_screens.py -k test_prep_screen_sticky_mirror_banner_quick_flip_button_and_wrong_id -W error -v`
Expected: FAIL (`AttributeError: 'PrepScreen' object has no attribute 'aruco_mirror_banner'`).

- [ ] **Step 3: Implement `PrepScreen` mirror guidance, sticky banner, and 1-click flip button**

In `app/ui/screens/prep_screen.py`:
- Enhance `self.mirror_checkbox` tooltip with concise Indonesian explanation of front-camera/DroidCam mirroring and Left/Right clinical direction; add `self.mirror_hint_label = QLabel("Centang jika kamera depan/DroidCam terbalik cermin (kamera belakang biasanya tidak perlu).")` (`objectName="MutedLabel"`, `wordWrap=True`) directly beneath `self.mirror_checkbox`.
- Initialize `self._mirror_warning_latched = False` and `self._mirror_warning_message = ""`.
- Create `self.aruco_mirror_banner = QLabel()` (`objectName="WarningBanner"`, `wordWrap=True`, hidden) and `self.flip_mirror_button = QPushButton("Aktifkan Cermin Horizontal Sekarang")` (`role="warning"`, hidden) inside `ctrl_layout` directly after `self.precheck_messages_label`.
- Connect `self.flip_mirror_button.clicked.connect(self._on_flip_mirror_clicked)` where `_on_flip_mirror_clicked()` clears the mirror warning and calls `self.mirror_checkbox.setChecked(not self.mirror_checkbox.isChecked())`.
- Call `self._clear_mirror_warning()` whenever `camera_combo`, `rotation_combo`, `mirror_checkbox`, `pose_radio`/`aruco_radio`, `refresh_cameras_button`, or `reset_precheck()` triggers.
- Update `update_precheck(self, status: PrecheckStatus)` and `_update_aruco_pill_visibility(self, aruco_visible, aruco_issue=None, aruco_detected_id=None)`:
  - In `camera_aruco` mode:
    - If `aruco_visible is True`: clear mirror warning, set pill `"Marker ArUco: Terdeteksi"` (`"ok"`).
    - Else if `aruco_issue == "mirrored"`: set `_mirror_warning_latched = True`, set `_mirror_warning_message` from the mirror message in `status.messages` (with concise Indonesian fallback), show `aruco_mirror_banner`, set `flip_mirror_button` text (`"Matikan Cermin Horizontal"` if `self.mirror_checkbox.isChecked()` else `"Aktifkan Cermin Horizontal Sekarang"`) and show it, set pill `"Marker ArUco: Terbalik (Mirror)"` (`"warn"`).
    - Else if `aruco_issue == "wrong_id"`: clear mirror warning, set pill `f"Marker ArUco: Salah ID (ID {aruco_detected_id})"` if `aruco_detected_id is not None` else `"Marker ArUco: Salah ID"`, variant `"warn"`.
    - Else if `self._mirror_warning_latched`: keep pill `"Marker ArUco: Terbalik (Mirror)"` (`"warn"`) and keep `aruco_mirror_banner` + `flip_mirror_button` visible (updating button label to match current `mirror_checkbox` state).
    - Else: set pill `"Marker ArUco: Belum Terdeteksi"` (`"error"`).

- [ ] **Step 4: Run UI tests to verify they pass**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest tests/test_ui_screens.py -W error -v`
Expected: PASS (all UI screen tests pass with 0 warnings).

- [ ] **Step 5: Commit**

```powershell
git add app/ui/screens/prep_screen.py tests/test_ui_screens.py
git commit -m "feat(ui): add sticky ArUco mirror warning banner and 1-click flip button"
```

---

### Task 4: Offline User Guidance, Portable Bundle Rebuild & Full Verification

**Files:**
- Modify: `scripts/templates/PANDUAN_PENGGUNA.txt:25-56, 73-84`
- Modify: `README.md:94-99`

**Interfaces:**
- Consumes: Task 3's exact UI labels (`Cerminkan Horizontal (Mirror / Flip)`, `Marker ArUco: Terbalik (Mirror)`, `Aktifkan Cermin Horizontal Sekarang` / `Matikan Cermin Horizontal`, `Marker ArUco: Salah ID`).
- Produces: Synchronized docs + freshly rebuilt `dist/FukudaFST/`, `dist/FukudaFST-Full.zip`, and `dist/FukudaFST-Patch.zip` (`< 100 KB`).

- [ ] **Step 1: Update `scripts/templates/PANDUAN_PENGGUNA.txt` and `README.md`**

- In `scripts/templates/PANDUAN_PENGGUNA.txt`:
  - Section 2 (`SETUP KAMERA & LAYAR PERSIAPAN`): note that Android/iPhone DroidCam **Kamera Belakang (Rear Camera)** is recommended (not mirrored, sharper at 2.5–3 m); if using **Kamera Depan (Selfie)** that mirrors the feed, check `Cerminkan Horizontal (Mirror / Flip)` so ArUco is detected and anatomical Left/Right direction is accurate.
  - Section 3 (`CARA CETAK & TEMPEL MARKER ArUco`): mention that if the app shows `Marker ArUco: Terbalik (Mirror)`, click `Aktifkan Cermin Horizontal Sekarang` (or disable Mirror / use rear camera in DroidCam) and verify the printout was not printed mirrored; if it shows `Salah ID`, reprint `app\assets\aruco_marker_14cm.pdf` (ID `0`).
  - Section 5 (`TROUBLESHOOTING CEPAT`): add a concise bullet for `Marker ArUco tidak terdeteksi / Terbalik (Mirror)`.
- In `README.md` (`Langkah-Langkah Menjalankan Aplikasi`): add one concise sentence mentioning rear camera (recommended) vs front camera + `Cerminkan Horizontal (Mirror / Flip)` and the automatic mirror/wrong-ID guidance on Screen `2. Persiapan`.

- [ ] **Step 2: Rebuild portable Windows bundles**

Run: `powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1`
Expected: Exits 0; `dist/FukudaFST-Full.zip` built and `dist/FukudaFST-Patch.zip` `< 100 KB`; `dist/FukudaFST/PANDUAN_PENGGUNA.txt` reflects updated text.

- [ ] **Step 3: Run full repository test suite**

Run: `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest -W error -v`
Expected: ALL tests pass (0 failures, 0 warnings, 0 skipped), including `tests/test_packaging.py`.

- [ ] **Step 4: Commit documentation updates**

```powershell
git add scripts/templates/PANDUAN_PENGGUNA.txt README.md
git commit -m "docs: document ArUco mirror and wrong-ID precheck guidance"
```
