"""Immutable domain models and clinical constants for the FST application."""

from dataclasses import dataclass

CLINICAL_DISCLAIMER_ID: str = (
    "Catatan: Hasil ini merupakan data bantu pengukuran Fukuda Stepping Test, "
    "bukan diagnosis medis mandiri."
)

_SENSOR_MODE_LABELS_ID: dict[str, str] = {
    "camera_pose": "Kamera Pose",
    "camera_aruco": "Kamera + ArUco",
    "imu_6dof": "IMU 6-DOF",
}

_COMPLETION_STATUS_LABELS_ID: dict[str, str] = {
    "completed": "Selesai Penuh",
    "manual_stop": "Dihentikan Manual",
}


def format_sensor_mode_label(sensor_mode: str) -> str:
    """Translate internal sensor_mode identifiers into Indonesian display labels."""
    return _SENSOR_MODE_LABELS_ID.get(sensor_mode, sensor_mode)


def format_completion_status_label(completion_status: str) -> str:
    """Translate internal completion_status identifiers into Indonesian display labels."""
    return _COMPLETION_STATUS_LABELS_ID.get(completion_status, completion_status)


@dataclass(frozen=True)
class Participant:
    """Registered test participant metadata."""

    nim: str
    full_name: str
    age: int | None
    gender: str | None
    height_cm: float
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class Landmark2D:
    """Single normalized 2D/3D body landmark extracted from pose estimation."""

    x: float
    y: float
    z: float
    visibility: float


@dataclass(frozen=True)
class PoseFrame:
    """Extracted pose landmarks for one video frame.

    Expected landmark keys: ``nose``, ``left_ear``, ``right_ear``,
    ``left_shoulder``, ``right_shoulder``, ``left_hip``, ``right_hip``,
    ``left_knee``, ``right_knee``, ``left_ankle``, ``right_ankle``.
    """

    timestamp_s: float
    landmarks: dict[str, Landmark2D]
    frame_width: int
    frame_height: int
    world_landmarks: dict[str, Landmark2D] | None = None


@dataclass(frozen=True)
class OrientationSample:
    """Instantaneous orientation reading from pose or ArUco tracking."""

    timestamp_s: float
    yaw_deg: float
    tilt_deg: float
    confidence: float
    source: str


@dataclass(frozen=True)
class PrecheckStatus:
    """Pre-test readiness check state and Indonesian guidance messages."""

    full_body_visible: bool
    centered: bool
    scale_ok: bool
    lighting_ok: bool
    aruco_visible: bool | None
    ready: bool
    messages: tuple[str, ...]
    aruco_issue: str | None = None
    aruco_detected_id: int | None = None
    mirror_enabled: bool | None = None


@dataclass(frozen=True)
class AutoStartStatus:
    """Hands-free auto-start calibration state emitted to the preparation UI."""

    mode: str
    state: str
    remaining_s: float
    countdown_sec: int | None
    is_still: bool
    step_out_remaining_s: float
    message: str


@dataclass(frozen=True)
class CalibrationBaseline:
    """Anthropometric pixel-to-centimeter scale and neutral posture baseline."""

    participant_height_cm: float
    height_px: float
    torso_px: float
    leg_length_px: float
    thigh_length_px: float
    cm_per_px: float
    baseline_hip_center_x: float
    baseline_yaw_deg: float
    baseline_tilt_deg: float
    sample_count: int
    baseline_pose_yaw_deg: float = 0.0
    baseline_pose_tilt_deg: float = 0.0
    optical_center_x_px: float | None = None
    baseline_distance_cm: float = 300.0


@dataclass(frozen=True)
class LiveMetrics:
    """Real-time session telemetry snapshot emitted to the UI."""

    state: str
    step_count: int
    target_steps: int
    elapsed_s: float
    calibration_remaining_s: float
    yaw_deg: float
    tilt_deg: float
    sway_cm: float
    rotation_direction: str
    fallback_active: bool
    quality_warnings: tuple[str, ...]


@dataclass(frozen=True)
class TimeseriesPoint:
    """Single downsampled timeseries observation recorded during a test."""

    t: float
    yaw: float
    tilt: float
    sway_cm: float
    steps: int


@dataclass(frozen=True)
class TestSummary:
    """Aggregated kinematic and clinical metrics for a completed or stopped test."""

    # Prevent pytest from treating domain classes prefixed with "Test" as test suites.
    __test__ = False

    sensor_mode: str
    completion_status: str
    target_steps: int
    step_count: int
    duration_s: float
    cadence_spm: float
    final_yaw_deg: float
    max_abs_yaw_deg: float
    rotation_direction: str
    clinical_flag: str
    mean_tilt_deg: float
    mean_abs_tilt_deg: float
    max_abs_tilt_deg: float
    sway_range_cm: float
    sway_rms_cm: float
    est_lateral_shift_cm: float
    est_forward_shift_cm: float
    quality_notes: str
    timeseries: tuple[TimeseriesPoint, ...]


@dataclass(frozen=True)
class TestSessionRecord:
    """Persisted test session joining participant snapshot and summary metrics."""

    __test__ = False

    id: int
    participant_nim: str
    participant_name: str
    participant_age: int | None
    participant_gender: str | None
    participant_height_cm: float
    tested_at: str
    summary: TestSummary
    examiner_notes: str


@dataclass(frozen=True)
class UserSettings:
    """Persisted operator camera, sensor, and test preference settings."""

    camera_index: int = 0
    rotation_deg: int = 0
    unmirror_input: bool = False
    preview_mirror: bool = False
    sensor_mode: str = "camera_pose"
    lens_profile: str = "auto"
    auto_start_enabled: bool = False
    target_steps: int = 100
    muted: bool = False
    step_sensitivity: str = "standard"
