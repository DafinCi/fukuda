"""Camera enumeration, stream capture, and orientation normalization helpers."""

from dataclasses import dataclass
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


def _open_capture(index: int) -> cv2.VideoCapture | None:
    """Open a camera handle, trying DirectShow first on Windows with default fallback."""
    if sys.platform == "win32":
        dshow_cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if dshow_cap is not None and dshow_cap.isOpened():
            return dshow_cap
        if dshow_cap is not None:
            dshow_cap.release()

    default_cap = cv2.VideoCapture(index)
    if default_cap is not None and default_cap.isOpened():
        return default_cap
    if default_cap is not None:
        default_cap.release()
    return None


def list_cameras(max_index: int = 6) -> list[CameraDevice]:
    """Probe camera indices ``0..max_index-1`` without leaking open device handles."""
    if max_index < 0:
        raise ValueError(f"max_index must be non-negative, got {max_index!r}")

    devices: list[CameraDevice] = []
    for index in range(max_index):
        cap = _open_capture(index)
        if cap is None:
            continue
        try:
            backend = ""
            try:
                backend = str(cap.getBackendName() or "").strip()
            except Exception:
                backend = ""
            label = f"Camera {index} ({backend})" if backend else f"Camera {index}"
            devices.append(CameraDevice(index=index, name=label))
        finally:
            cap.release()
    return devices


class CameraStream:
    """Managed OpenCV VideoCapture wrapper with Windows DirectShow fallback."""

    def __init__(self, index: int = 0) -> None:
        if index < 0:
            raise ValueError(f"Camera index must be non-negative, got {index!r}")
        self.index = int(index)
        self._cap: cv2.VideoCapture | None = None

    def open(self) -> bool:
        """Open the configured camera stream, returning True on success."""
        self.release()
        self._cap = _open_capture(self.index)
        if self._cap is not None:
            _configure_hd_capture(self._cap)
        return self._cap is not None

    def read(self) -> tuple[bool, np.ndarray | None]:
        """Read one BGR frame from the active camera stream."""
        if self._cap is None or not self._cap.isOpened():
            return False, None
        ok, frame = self._cap.read()
        if not ok or frame is None:
            return False, None
        return True, frame

    def release(self) -> None:
        """Release any open OpenCV capture handle."""
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self) -> "CameraStream":
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()
