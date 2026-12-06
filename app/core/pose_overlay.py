"""Lightweight OpenCV skeleton overlay renderer (no MediaPipe import overhead)."""

import math

import cv2
import numpy as np

from app.models.domain import PoseFrame

_POSE_CONNECTIONS: tuple[tuple[str, str], ...] = (
    ("left_ear", "nose"),
    ("right_ear", "nose"),
    ("left_shoulder", "right_shoulder"),
    ("left_shoulder", "left_hip"),
    ("right_shoulder", "right_hip"),
    ("left_hip", "right_hip"),
    ("left_hip", "left_knee"),
    ("right_hip", "right_knee"),
    ("left_knee", "left_ankle"),
    ("right_knee", "right_ankle"),
)


def draw_pose_overlay(
    frame_bgr: np.ndarray,
    pose: PoseFrame | None,
    min_visibility: float = 0.2,
) -> np.ndarray:
    """Return a copy of ``frame_bgr`` annotated with the detected skeleton."""
    if frame_bgr is None or frame_bgr.size == 0:
        raise ValueError("frame_bgr must be a non-empty image array")

    canvas = frame_bgr.copy()
    if pose is None or not pose.landmarks:
        return canvas

    height, width = canvas.shape[:2]
    pixel_points: dict[str, tuple[int, int, float]] = {}
    for name, lm in pose.landmarks.items():
        if not (math.isfinite(lm.x) and math.isfinite(lm.y) and math.isfinite(lm.visibility)):
            continue
        px = int(round(lm.x * width))
        py = int(round(lm.y * height))
        pixel_points[name] = (px, py, lm.visibility)

    for start_key, end_key in _POSE_CONNECTIONS:
        p1 = pixel_points.get(start_key)
        p2 = pixel_points.get(end_key)
        if p1 is None or p2 is None:
            continue
        if p1[2] < min_visibility or p2[2] < min_visibility:
            continue
        cv2.line(canvas, (p1[0], p1[1]), (p2[0], p2[1]), (60, 220, 120), 2, cv2.LINE_AA)

    for px, py, vis in pixel_points.values():
        if vis < min_visibility:
            continue
        cv2.circle(canvas, (px, py), 4, (0, 215, 255), -1, cv2.LINE_AA)

    return canvas
