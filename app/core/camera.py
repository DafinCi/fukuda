"""Camera enumeration, stream capture, and orientation normalization helpers."""

from dataclasses import dataclass
import os
import sys
from typing import Any

import cv2
import numpy as np

_ROTATION_CODES: dict[int, int] = {
    90: cv2.ROTATE_90_CLOCKWISE,
    180: cv2.ROTATE_180,
    270: cv2.ROTATE_90_COUNTERCLOCKWISE,
}


@dataclass(frozen=True)
class CameraDevice:
    """Discovered video capture device descriptor."""

    index: int
    name: str
    backend: str = ""


def format_camera_label(index: int, raw_name: str) -> str:
    """Format a user-facing numbered camera label from a device name."""
    cleaned = str(raw_name or "").strip()
    if not cleaned:
        cleaned = f"Kamera {int(index)}"
    return f"{int(index)} · {cleaned}"


def _query_qt_video_inputs() -> list[Any]:
    """Passively query OS video capture devices via Qt Multimedia without opening streams."""
    try:
        from PySide6.QtMultimedia import QMediaDevices

        return list(QMediaDevices.videoInputs())
    except Exception:
        return []


def _enumerate_qt_cameras(max_index: int) -> list[CameraDevice]:
    """Build ``CameraDevice`` entries from passive Qt device metadata."""
    if max_index <= 0:
        return []
    raw_inputs = _query_qt_video_inputs()
    if not raw_inputs:
        return []

    backend = "MSMF" if sys.platform == "win32" else ""
    devices: list[CameraDevice] = []
    for index, device in enumerate(raw_inputs[:max_index]):
        try:
            description = str(device.description() or "").strip()
        except Exception:
            description = ""
        devices.append(
            CameraDevice(
                index=index,
                name=format_camera_label(index, description),
                backend=backend,
            )
        )
    return devices


def transform_frame(
    frame_bgr: np.ndarray,
    rotation_deg: int = 0,
    mirror: bool = False,
) -> np.ndarray:
    """Apply upright rotation (0/90/180/270 deg) and optional horizontal un-mirror."""
    if frame_bgr is None or frame_bgr.size == 0:
        raise ValueError("frame_bgr must be a non-empty image array")
    if rotation_deg not in (0, 90, 180, 270):
        raise ValueError(
            f"Unsupported rotation_deg={rotation_deg!r}; expected one of 0, 90, 180, 270"
        )

    out = frame_bgr
    if rotation_deg != 0:
        out = cv2.rotate(out, _ROTATION_CODES[rotation_deg])
    if mirror:
        out = cv2.flip(out, 1)
    if out is frame_bgr:
        return frame_bgr.copy()
    return out


def _configure_hd_capture(cap: Any) -> None:
    """Request MJPG 1280x720 HD stream on live capture without breaking legacy mocks."""
    if not hasattr(cap, "set"):
        return
    try:
        cap.set(cv2.CAP_PROP_FOURCC, float(cv2.VideoWriter_fourcc(*"MJPG")))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280.0)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720.0)
    except Exception:
        pass


def _is_corrupt_green_frame(frame: np.ndarray | None) -> bool:
    """Detect all-zero YUV / broken virtual-camera green frames (e.g. DroidCam MJPG/DSHOW)."""
    if frame is None or frame.size == 0 or frame.ndim != 3 or frame.shape[2] < 3:
        return False
    step_y = max(1, frame.shape[0] // 60)
    step_x = max(1, frame.shape[1] // 80)
    sample = frame[::step_y, ::step_x, :3]
    mean_b = float(sample[:, :, 0].mean())
    mean_g = float(sample[:, :, 1].mean())
    mean_r = float(sample[:, :, 2].mean())
    if (
        mean_g >= 60.0
        and mean_b <= 20.0
        and mean_r <= 20.0
        and mean_g >= max(mean_b, mean_r) + 50.0
    ):
        max_std = max(
            float(sample[:, :, 0].std()),
            float(sample[:, :, 1].std()),
            float(sample[:, :, 2].std()),
        )
        if max_std <= 18.0:
            return True
    pure_green_ratio = float(
        np.mean((sample[:, :, 0] <= 5) & (sample[:, :, 2] <= 5) & (sample[:, :, 1] >= 80))
    )
    return pure_green_ratio >= 0.92


def _probe_stream_healthy(cap: Any, max_reads: int = 3) -> tuple[bool, np.ndarray | None]:
    """Read up to ``max_reads`` warmup frames to verify capture delivers usable BGR pixels."""
    if not hasattr(cap, "read"):
        return True, None
    for _ in range(max(1, int(max_reads))):
        try:
            ok, frame = cap.read()
        except Exception:
            continue
        if not ok or frame is None or frame.size == 0:
            continue
        if frame.ndim == 3 and frame.shape[2] == 2:
            continue
        if not _is_corrupt_green_frame(frame):
            return True, frame
    return False, None


def _open_backend(index: int, api: int | None) -> cv2.VideoCapture | None:
    """Open a VideoCapture handle for a specific backend, releasing immediately on failure."""
    cap = cv2.VideoCapture(index, api) if api is not None else cv2.VideoCapture(index)
    if cap is not None and cap.isOpened():
        return cap
    if cap is not None:
        cap.release()
    return None


def _open_capture(index: int) -> cv2.VideoCapture | None:
    """Open a camera handle, trying DirectShow first on Windows with default fallback."""
    if sys.platform == "win32":
        dshow_cap = _open_backend(index, cv2.CAP_DSHOW)
        if dshow_cap is not None:
            return dshow_cap
    return _open_backend(index, None)


def list_cameras(max_index: int = 6) -> list[CameraDevice]:
    """Discover available video devices passively via Qt, falling back to OpenCV probing."""
    if max_index < 0:
        raise ValueError(f"max_index must be non-negative, got {max_index!r}")
    if max_index == 0:
        return []

    qt_devices = _enumerate_qt_cameras(max_index)
    if qt_devices:
        return qt_devices

    devices: list[CameraDevice] = []
    for index in range(max_index):
        cap = _open_capture(index)
        if cap is None:
            continue
        try:
            backend = ""
            try:
                backend = str(cap.getBackendName() or "").strip().upper()
            except Exception:
                backend = ""
            label = f"Camera {index} ({backend})" if backend else f"Camera {index}"
            devices.append(CameraDevice(index=index, name=label, backend=backend))
        finally:
            cap.release()
    return devices


class CameraStream:
    """Managed OpenCV VideoCapture wrapper with Windows MSMF/DirectShow fallback."""

    def __init__(self, index: int = 0, preferred_backend: str = "") -> None:
        if index < 0:
            raise ValueError(f"Camera index must be non-negative, got {index!r}")
        self.index = int(index)
        self.preferred_backend = str(preferred_backend or "").strip().upper()
        self._cap: cv2.VideoCapture | None = None
        self._prefetched_frame: np.ndarray | None = None

    def open(self) -> bool:
        """Open camera stream, aligning backend with enumeration and falling back safely."""
        self.release()
        if sys.platform == "win32":
            if self.preferred_backend == "MSMF":
                os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
                msmf_api = getattr(cv2, "CAP_MSMF", None)
                attempts: list[tuple[int | None, bool]] = [
                    (msmf_api, True),
                    (msmf_api, False),
                    (cv2.CAP_DSHOW, False),
                ]
            else:
                attempts = [
                    (cv2.CAP_DSHOW, True),
                    (cv2.CAP_DSHOW, False),
                    (None, False),
                ]
        else:
            attempts = [
                (None, True),
                (None, False),
            ]

        failed_apis: set[int | None] = set()
        last_opened_api: int | None = None
        any_opened = False

        for idx_pos, (api, configure_hd) in enumerate(attempts):
            if api in failed_apis:
                continue
            cap = _open_backend(self.index, api)
            if cap is None:
                failed_apis.add(api)
                continue
            any_opened = True
            last_opened_api = api
            if configure_hd:
                _configure_hd_capture(cap)
            healthy, frame = _probe_stream_healthy(cap)
            if healthy:
                self._cap = cap
                self._prefetched_frame = frame
                return True
            is_last_attempt = idx_pos == len(attempts) - 1
            if is_last_attempt:
                self._cap = cap
                return True
            cap.release()

        if any_opened:
            self._cap = _open_backend(self.index, last_opened_api)
            return self._cap is not None
        return False

    def read(self) -> tuple[bool, np.ndarray | None]:
        """Read one BGR frame from the active camera stream."""
        if self._cap is None or not self._cap.isOpened():
            return False, None
        if self._prefetched_frame is not None:
            frame = self._prefetched_frame
            self._prefetched_frame = None
            return True, frame
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return False, None
        return True, frame

    def release(self) -> None:
        """Release any open OpenCV capture handle."""
        self._prefetched_frame = None
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self) -> "CameraStream":
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()
