# ArUco Mirror & Wrong-ID Pre-Test Diagnostics — Design Spec

**Date:** 2026-12-05
**Status:** Approved (Approach A selected during `/grill-me` discussion)
**Scope:** Small, focused UX & diagnostic enhancement for Screen `2. Persiapan` (`Kamera + ArUco`) and offline user guidance.

---

## 1. Intent & Why

Real-world testing with Android DroidCam revealed that front-camera / selfie-mirror streams produce a horizontally mirrored ArUco marker while stamping the `using droidcam.app` watermark upright. Because OpenCV `DICT_4X4_50` is not reflection-invariant—and because accepting a mirrored feed would silently invert clinical Left/Right (`yaw`) rotation direction in Fukuda Stepping Test—the detector correctly rejected the marker, but the application only displayed a generic message: *"Marker ArUco belum terdeteksi. Pastikan kartu ArUco menghadap kamera."*

Operators (especially physiotherapists or solo testers using laptop webcams or DroidCam front cameras) had no way to know the marker was visible but mirrored, nor a quick, safe way to fix it without losing clinical Left/Right correctness.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- Detect horizontally mirrored `DICT_4X4_50` ID `0` markers during `PRECHECK` in `Kamera + ArUco` mode without adding any overhead during `CALIBRATING` or `RUNNING`.
- Detect wrong-ID `DICT_4X4_50` markers (ID ≠ `0`) at zero extra CPU cost from the already-executed `detectMarkers` pass.
- Surface an unmistakable amber warning pill, context-aware Indonesian guidance, and a **sticky 1-click quick action button** on `PrepScreen` that toggles `Cerminkan Horizontal (Mirror / Flip)` and stays visible even if the user leans/walks toward the laptop to click it.
- Clarify the `Cerminkan Horizontal (Mirror / Flip)` hint/tooltip in `PrepScreen` and DroidCam rear-vs-front camera guidance in `scripts/templates/PANDUAN_PENGGUNA.txt` and `README.md` without adding visual clutter over the video canvas.

### Non-Goals
- No automatic/silent flipping of `mirror_checkbox` (too risky if the physical printout itself was printed mirrored).
- No extra overlays/text drawn onto the live video preview canvas.
- No cross-restart persistence of camera/mirror settings.
- No mirror inference in `Kamera Pose (Tanpa Marker)` mode (MediaPipe Pose alone cannot prove horizontal reflection).

### Anti-Goals (Failure Conditions)
- **Never** accept a mirrored ArUco marker as valid orientation (`ready` must remain `False`, Auto-Start must not count down or trigger, and `ArucoOrientationProvider.update()` must never return a mirrored pose).
- **Never** run an extra `cv2.flip` + `detectMarkers` pass during `CALIBRATING` or `RUNNING`.
- **Never** let the 1-click flip button vanish mid-click when the user leans forward out of camera view to reach the mouse.
- **Never** break existing `PrecheckStatus` callers/tests or exceed the `< 100 KB` `FukudaFST-Patch.zip` limit.

---

## 3. Global Constraints

- **Platform & Runtime:** Windows desktop, Python `3.12`, PySide6 `6.12+`, OpenCV `cv2.aruco` (`DICT_4X4_50`, target `marker_id = 0`, 14 cm printout at `app/assets/aruco_marker_14cm.pdf`), 100% offline.
- **Language:** All user-facing UI labels, status pills, banners, buttons, tooltips, and documentation must be in clear, natural Bahasa Indonesia.
- **Backwards Compatibility:** `PrecheckStatus` new fields must be optional with default `None`; `OrientationProvider` protocol and `ArucoOrientationProvider.update(frame_bgr, pose, timestamp_s)` signature must remain backwards-compatible for existing callers.
- **Packaging:** `dist/FukudaFST-Patch.zip` must remain `< 100 KB` (code-only `.py`), and full bundle `dist/FukudaFST/` + `dist/FukudaFST-Full.zip` must include updated `PANDUAN_PENGGUNA.txt`.
- **Verification:** Full test suite `$env:QT_QPA_PLATFORM="offscreen"; uv run --no-sync pytest -W error -v` must pass with 0 failures and 0 warnings.

---

## 4. Approaches Considered

1. **Approach A *(Selected)* — Integrated 1-Pass Diagnostics in `ArucoOrientationProvider` + Optional Fields on `PrecheckStatus`:**
   - `ArucoOrientationProvider` records `last_diagnostic` (`"not_found" | "detected" | "mirrored" | "wrong_id"`) and `last_detected_id` (`int | None`) directly from its existing `detectMarkers(gray)` call, and runs one `cv2.flip(gray, 1)` diagnostic pass **only** when `diagnose_mirror=True` (passed by `VisionWorker` strictly during `PRECHECK` when normal detection misses).
   - `PrecheckStatus` gains optional fields `aruco_issue: str | None = None` and `aruco_detected_id: int | None = None`.
   - `PreTestChecker` builds context-aware Indonesian messages (accounting for current `mirror_enabled` state and detected ID); `PrepScreen` latches the amber mirror banner + 1-click toggle button until fixed or context changes.
   - *Trade-off:* Lightly touches 5 core modules, zero duplicate OpenCV detection calls, single source of truth for `DICT_4X4_50` and `marker_id`, zero runtime cost during active tests.

2. **Approach B *(Rejected)* — Standalone Diagnostic Detector Inside `PreTestChecker`:**
   - Leaves `ArucoOrientationProvider` untouched and instantiates a second `cv2.aruco.ArucoDetector` in `PreTestChecker.evaluate()`.
   - *Trade-off:* Doubles `detectMarkers` calls on every missed `PRECHECK` frame and duplicates dictionary/marker-ID configuration across two modules.

---

## 5. Decided Behavior Details

- **Diagnostic priority (in `ArucoOrientationProvider`, `diagnose_mirror=True`):**
  1. Target `marker_id` (`0`) found in normal frame & PnP succeeds → `last_diagnostic = "detected"`, `last_detected_id = 0` (returns `OrientationSample`).
  2. Any non-target `DICT_4X4_50` ID found in normal frame → `last_diagnostic = "wrong_id"`, `last_detected_id = int(flat_ids[0])` (returns fallback / `None`, skips flipped pass).
  3. No ID in normal frame & `diagnose_mirror=True` → inspect `cv2.flip(gray, 1)`:
     - Target `marker_id` (`0`) found → `last_diagnostic = "mirrored"`, `last_detected_id = 0`.
     - Else if non-target ID found → `last_diagnostic = "wrong_id"`, `last_detected_id = int(flat_flipped[0])`.
     - Else → `last_diagnostic = "not_found"`, `last_detected_id = None`.
     - Always falls back (never returns mirrored pose).
- **Sticky Quick Action Button in `PrepScreen`:**
  - When `aruco_issue == "mirrored"` in `camera_aruco` mode:
    - Pill text: `"Marker ArUco: Terbalik (Mirror)"` (`warn`).
    - Show `aruco_mirror_banner` (`WarningBanner`) and `flip_mirror_button` (`role="warning"`).
    - Button text adapts to current `mirror_checkbox` state:
      - If unchecked (`False`): `"Aktifkan Cermin Horizontal Sekarang"`
      - If checked (`True`): `"Matikan Cermin Horizontal"`
    - Latch remains active across subsequent `not_found` frames while the user leans/walks to click the button.
  - Latch clears automatically on:
    - Clicking `flip_mirror_button` (toggles `mirror_checkbox`, triggering `camera_config_changed` → `VisionWorker.configure` + auto-start countdown reset),
    - Manually toggling `mirror_checkbox`,
    - Receiving `aruco_visible is True` or `aruco_issue == "wrong_id"`,
    - Changing camera, rotation, sensor mode, clicking `Refresh Kamera`, or `reset_precheck()`.
- **Wrong-ID Display in `PrepScreen`:**
  - Pill text: `"Marker ArUco: Salah ID (ID <N>)"` (`warn`) when `aruco_detected_id` is an `int`, else `"Marker ArUco: Salah ID"`.
  - Clears any latched mirror banner/button so the user is not prompted to flip mirror for a wrong-ID printout.
- **Mode Darurat (`override_checkbox`) Interaction:**
  - `Mulai Kalibrasi` remains clickable when `override_checkbox` is checked (and Auto-Start remains disabled), while the mirror/wrong-ID pill, message, banner, and 1-click button remain visible.
- **Checkbox Guidance & Docs:**
  - Subtle muted helper label + tooltip on `mirror_checkbox` in `PrepScreen`.
  - Updated DroidCam Android/iPhone rear-vs-front camera & mirror notes in `scripts/templates/PANDUAN_PENGGUNA.txt` and `README.md`.
