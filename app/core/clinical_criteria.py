"""Medical Fukuda Stepping Test clinical thresholds, 2D displacement, and dual-audience interpretation."""

from dataclasses import dataclass
import math

from app.models.domain import TestSummary

STANDARD_PROTOCOL_STEPS: tuple[int, ...] = (50, 100)

CLINICAL_FLAG_INCOMPLETE = "Tidak Lengkap"
CLINICAL_FLAG_NORMAL = "Normal"
CLINICAL_FLAG_SIGNIFICANT = "Deviasi Signifikan"
CLINICAL_FLAG_DISPLACEMENT = "Perlu Perhatian (Pergeseran)"

DISPLACEMENT_FLAG_INCOMPLETE = "Tidak Lengkap"
DISPLACEMENT_FLAG_NORMAL = "Normal"
DISPLACEMENT_FLAG_ATTENTION = "Perlu Perhatian"

_SHIFT_DEADZONE_CM = 5.0


@dataclass(frozen=True)
class ClinicalThresholds:
    """Protocol-adaptive reference thresholds for FST evaluation."""

    protocol_steps: int
    yaw_threshold_deg: float
    displacement_threshold_cm: float
    neutral_deadzone_deg: float = 5.0


@dataclass(frozen=True)
class ClinicalInterpretation:
    """Derived 2D displacement metrics and dual-audience Indonesian narrative."""

    thresholds: ClinicalThresholds
    total_displacement_cm: float
    yaw_exceeded: bool
    displacement_exceeded: bool
    displacement_flag: str
    clinical_flag: str
    evaluated_flag: str
    lateral_direction: str
    forward_direction: str
    headline: str
    plain_summary: str
    clinical_note: str


def normalize_protocol_steps(target_steps: int) -> int:
    """Map any target step count to the nearest standard FST protocol (50 or 100)."""
    return 100 if int(target_steps) >= 75 else 50


def _validate_positive(val: float, name: str) -> float:
    num = float(val)
    if not math.isfinite(num) or num <= 0.0:
        raise ValueError(f"{name} must be positive and finite, got {val!r}")
    return num


def resolve_clinical_thresholds(
    target_steps: int,
    *,
    yaw_threshold_override_deg: float | None = None,
    displacement_threshold_override_cm: float | None = None,
    neutral_deadzone_deg: float = 5.0,
) -> ClinicalThresholds:
    """Return FST clinical reference thresholds (50 steps: <= 30 deg, < 50 cm; 100 steps: <= 30 deg, < 100 cm)."""
    deadzone = float(neutral_deadzone_deg)
    if not math.isfinite(deadzone) or deadzone < 0.0:
        raise ValueError(
            f"neutral_deadzone_deg must be non-negative and finite, got {neutral_deadzone_deg!r}"
        )

    is_100 = int(target_steps) >= 100
    proto = 100 if is_100 else 50
    yaw_th = (
        _validate_positive(yaw_threshold_override_deg, "threshold_deg")
        if yaw_threshold_override_deg is not None
        else 30.0
    )
    disp_th = (
        _validate_positive(displacement_threshold_override_cm, "displacement_threshold_cm")
        if displacement_threshold_override_cm is not None
        else (100.0 if is_100 else 50.0)
    )
    return ClinicalThresholds(
        protocol_steps=proto,
        yaw_threshold_deg=yaw_th,
        displacement_threshold_cm=disp_th,
        neutral_deadzone_deg=deadzone,
    )


def compute_total_displacement_cm(
    lateral_shift_cm: float,
    forward_shift_cm: float,
) -> float:
    """Compute Euclidean 2D floor displacement radius from lateral and forward shifts."""
    lat = float(lateral_shift_cm)
    fwd = float(forward_shift_cm)
    safe_lat = lat if math.isfinite(lat) else 0.0
    safe_fwd = fwd if math.isfinite(fwd) else 0.0
    return math.hypot(safe_lat, safe_fwd)


def classify_displacement_flag(
    lateral_shift_cm: float,
    forward_shift_cm: float,
    step_count: int,
    target_steps: int,
    *,
    threshold_cm: float | None = None,
) -> str:
    """Classify 2D displacement against protocol radius threshold."""
    th = resolve_clinical_thresholds(
        target_steps,
        displacement_threshold_override_cm=threshold_cm,
    )
    if int(target_steps) <= 0 or int(step_count) < int(target_steps):
        return DISPLACEMENT_FLAG_INCOMPLETE
    total_cm = compute_total_displacement_cm(lateral_shift_cm, forward_shift_cm)
    return (
        DISPLACEMENT_FLAG_ATTENTION
        if total_cm >= th.displacement_threshold_cm
        else DISPLACEMENT_FLAG_NORMAL
    )


def classify_clinical_flag(
    final_yaw_deg: float,
    step_count: int,
    target_steps: int,
    threshold_deg: float | None = None,
    *,
    lateral_shift_cm: float = 0.0,
    forward_shift_cm: float = 0.0,
    displacement_threshold_cm: float | None = None,
) -> str:
    """Classify 4-level FST clinical reference status from completion, yaw, and 2D displacement."""
    th = resolve_clinical_thresholds(
        target_steps,
        yaw_threshold_override_deg=threshold_deg,
        displacement_threshold_override_cm=displacement_threshold_cm,
    )
    if int(target_steps) <= 0 or int(step_count) < int(target_steps):
        return CLINICAL_FLAG_INCOMPLETE

    yaw = float(final_yaw_deg)
    if not math.isfinite(yaw):
        return CLINICAL_FLAG_INCOMPLETE

    if abs(yaw) >= th.yaw_threshold_deg:
        return CLINICAL_FLAG_SIGNIFICANT

    total_cm = compute_total_displacement_cm(lateral_shift_cm, forward_shift_cm)
    if total_cm >= th.displacement_threshold_cm:
        return CLINICAL_FLAG_DISPLACEMENT

    return CLINICAL_FLAG_NORMAL


def _shift_direction(value_cm: float, neg_label: str, pos_label: str) -> str:
    val = float(value_cm)
    if not math.isfinite(val) or abs(val) < _SHIFT_DEADZONE_CM:
        return "Netral"
    return neg_label if val < 0.0 else pos_label


def interpret_test_summary(
    summary: TestSummary,
    *,
    use_stored_flag: bool = False,
) -> ClinicalInterpretation:
    """Generate dual-audience clinical & plain-language interpretation for a TestSummary."""
    th = resolve_clinical_thresholds(summary.target_steps)
    total_cm = compute_total_displacement_cm(
        summary.est_lateral_shift_cm,
        summary.est_forward_shift_cm,
    )
    incomplete = (
        int(summary.target_steps) <= 0
        or int(summary.step_count) < int(summary.target_steps)
        or not math.isfinite(float(summary.final_yaw_deg))
    )
    yaw_exceeded = (not incomplete) and (abs(float(summary.final_yaw_deg)) >= th.yaw_threshold_deg)
    disp_exceeded = (not incomplete) and (total_cm >= th.displacement_threshold_cm)
    disp_flag = classify_displacement_flag(
        summary.est_lateral_shift_cm,
        summary.est_forward_shift_cm,
        summary.step_count,
        summary.target_steps,
    )
    evaluated_flag = classify_clinical_flag(
        summary.final_yaw_deg,
        summary.step_count,
        summary.target_steps,
        lateral_shift_cm=summary.est_lateral_shift_cm,
        forward_shift_cm=summary.est_forward_shift_cm,
    )
    active_flag = summary.clinical_flag if use_stored_flag else evaluated_flag

    lat_dir = _shift_direction(summary.est_lateral_shift_cm, "Kiri", "Kanan")
    fwd_dir = _shift_direction(summary.est_forward_shift_cm, "Mundur", "Maju")

    abs_yaw = abs(float(summary.final_yaw_deg)) if math.isfinite(summary.final_yaw_deg) else 0.0
    rot_dir = summary.rotation_direction or "Netral"
    yaw_txt = f"{abs_yaw:.1f}° ke {rot_dir}" if rot_dir != "Netral" else f"{abs_yaw:.1f}° (Netral)"

    lat_cm = float(summary.est_lateral_shift_cm) if math.isfinite(summary.est_lateral_shift_cm) else 0.0
    fwd_cm = float(summary.est_forward_shift_cm) if math.isfinite(summary.est_forward_shift_cm) else 0.0
    lat_txt = f"{abs(lat_cm):.1f} cm ({lat_dir})"
    fwd_txt = f"{abs(fwd_cm):.1f} cm ({fwd_dir})"

    monocular_caveat = "Catatan teknis: jarak geser maju merupakan estimasi kamera tunggal."
    if incomplete:
        headline = "Tes Belum Lengkap"
        plain = (
            f"Tes berhenti pada {summary.step_count} dari {summary.target_steps} langkah. "
            "Penilaian referensi standar membutuhkan jumlah langkah selesai penuh."
        )
        note = "Ulangi tes hingga target langkah tercapai agar evaluasi klinis valid."
    elif yaw_exceeded and disp_exceeded:
        headline = f"Deviasi Rotasi & Pergeseran Signifikan ({rot_dir})"
        plain = (
            f"Badan berputar {yaw_txt} (batas ≤ {th.yaw_threshold_deg:g}°) dan bergeser "
            f"{total_cm:.1f} cm (batas < {th.displacement_threshold_cm:g} cm; samping {lat_txt}, "
            f"estimasi {fwd_txt})."
        )
        note = (
            f"Putaran konsisten melewati ambang ke sisi {rot_dir} disertai pergeseran luas — "
            f"disarankan evaluasi keseimbangan/vestibular oleh tenaga medis. {monocular_caveat}"
        )
    elif yaw_exceeded:
        headline = f"Deviasi Rotasi Signifikan ke {rot_dir}"
        plain = (
            f"Badan berputar {yaw_txt}, melewati batas {th.yaw_threshold_deg:g}° "
            f"(protokol {th.protocol_steps} langkah), sementara pergeseran posisi {total_cm:.1f} cm "
            f"masih dalam batas (< {th.displacement_threshold_cm:g} cm)."
        )
        note = (
            f"Pada skrining FST, putaran melebihi ambang ke satu sisi sering dikaitkan dengan "
            f"ketidakseimbangan vestibular sisi {rot_dir}; konfirmasi klinis lanjutan disarankan."
        )
    elif disp_exceeded:
        headline = "Perlu Perhatian: Pergeseran Posisi Melebihi Batas"
        plain = (
            f"Putaran badan masih normal ({yaw_txt}, batas ≤ {th.yaw_threshold_deg:g}°), namun posisi "
            f"bergeser {total_cm:.1f} cm (batas < {th.displacement_threshold_cm:g} cm; "
            f"samping {lat_txt}, estimasi {fwd_txt})."
        )
        note = (
            "Dapat berkaitan dengan kontrol stabilitas langkah/postur saat berjalan di tempat. "
            f"{monocular_caveat}"
        )
    else:
        headline = f"Dalam Batas Normal (Protokol {th.protocol_steps} Langkah)"
        plain = (
            f"Putaran badan {yaw_txt} (batas ≤ {th.yaw_threshold_deg:g}°) dan pergeseran posisi "
            f"{total_cm:.1f} cm (batas < {th.displacement_threshold_cm:g} cm) berada dalam rentang normal."
        )
        note = (
            f"Tidak tampak deviasi rotasi maupun pergeseran berlebih pada protokol "
            f"{th.protocol_steps} langkah. {monocular_caveat}"
        )

    if use_stored_flag and summary.clinical_flag != evaluated_flag:
        note = (
            f"{note} Status tersimpan historis: '{summary.clinical_flag}'; evaluasi aturan "
            f"standar terbaru ({th.protocol_steps} langkah): '{evaluated_flag}'."
        )

    return ClinicalInterpretation(
        thresholds=th,
        total_displacement_cm=total_cm,
        yaw_exceeded=yaw_exceeded,
        displacement_exceeded=disp_exceeded,
        displacement_flag=disp_flag,
        clinical_flag=active_flag,
        evaluated_flag=evaluated_flag,
        lateral_direction=lat_dir,
        forward_direction=fwd_dir,
        headline=headline,
        plain_summary=plain,
        clinical_note=note,
    )
