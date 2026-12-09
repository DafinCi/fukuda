"""100% offline MediaPipe PoseLandmarker wrapper and skeleton overlay renderer."""

from pathlib import Path
from typing import Any

import cv2
import mediapipe as mp
from mediapipe.tasks.python.core.base_options import BaseOptions
from mediapipe.tasks.python.vision import (
    PoseLandmarker,
    PoseLandmarkerOptions,
    RunningMode,
)
import numpy as np

from app.core.pose_overlay import draw_pose_overlay
from app.models.domain import Landmark2D, PoseFrame

_LANDMARK_INDEX_MAP: dict[int, str] = {
    0: "nose",
    7: "left_ear",
    8: "right_ear",
    11: "left_shoulder",
    12: "right_shoulder",
    23: "left_hip",
    24: "right_hip",
    25: "left_knee",
    26: "right_knee",
    27: "left_ankle",
    28: "right_ankle",
}


class OfflinePoseDetector:
    """Offline MediaPipe PoseLandmarker in VIDEO mode backed by a local ``.task`` file."""

    def __init__(
        self,
        model_path: Path,
        *,
        min_pose_detection_confidence: float = 0.5,
        min_pose_presence_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
    ) -> None:
        resolved = Path(model_path)
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(
                f"Offline pose_landmarker model file not found: {resolved}"
            )

        options = PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(resolved)),
            running_mode=RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=min_pose_detection_confidence,
            min_pose_presence_confidence=min_pose_presence_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )
        self._landmarker: PoseLandmarker | None = PoseLandmarker.create_from_options(options)
        self._last_timestamp_ms: int | None = None

    def detect(self, frame_bgr: np.ndarray, timestamp_ms: int) -> PoseFrame | None:
        """Run pose estimation on a BGR frame and extract the 11 FST landmarks."""
        if self._landmarker is None or frame_bgr is None or frame_bgr.size == 0:
            return None

        rgb = _to_contiguous_rgb(frame_bgr)
        if rgb is None:
            return None

        ts = max(0, int(timestamp_ms))
        if self._last_timestamp_ms is not None and ts <= self._last_timestamp_ms:
            ts = self._last_timestamp_ms + 1
        self._last_timestamp_ms = ts

        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(mp_image, ts)
        if not result.pose_landmarks:
            return None

        raw_landmarks = result.pose_landmarks[0]
        landmarks = _extract_landmark_map(raw_landmarks)

        raw_world_list = getattr(result, "pose_world_landmarks", None)
        world_landmarks = (
            _extract_landmark_map(raw_world_list[0])
            if raw_world_list
            else None
        )

        height, width = frame_bgr.shape[:2]
        return PoseFrame(
            timestamp_s=ts / 1000.0,
            landmarks=landmarks,
            frame_width=int(width),
            frame_height=int(height),
            world_landmarks=world_landmarks,
        )

    def close(self) -> None:
        """Release underlying MediaPipe resources safely."""
        if self._landmarker is not None:
            self._landmarker.close()
            self._landmarker = None

    def __enter__(self) -> "OfflinePoseDetector":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _extract_landmark_map(raw_landmarks: Any) -> dict[str, Landmark2D]:
    landmarks: dict[str, Landmark2D] = {}
    for idx, name in _LANDMARK_INDEX_MAP.items():
        if idx >= len(raw_landmarks):
            continue
        lm = raw_landmarks[idx]
        landmarks[name] = Landmark2D(
            x=0.0 if lm.x is None else float(lm.x),
            y=0.0 if lm.y is None else float(lm.y),
            z=0.0 if lm.z is None else float(lm.z),
            visibility=0.0 if lm.visibility is None else float(lm.visibility),
        )
    return landmarks


def _to_contiguous_rgb(frame_bgr: np.ndarray) -> np.ndarray | None:
    if frame_bgr.dtype != np.uint8:
        return None
    if frame_bgr.ndim == 3 and frame_bgr.shape[2] == 3:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    elif frame_bgr.ndim == 3 and frame_bgr.shape[2] == 4:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGRA2RGB)
    elif frame_bgr.ndim == 2:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_GRAY2RGB)
    else:
        return None
    return np.ascontiguousarray(rgb)
