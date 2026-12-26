"""Unit tests for medical FST clinical criteria, 2D displacement, and narrative interpretation."""

import math

import pytest

from app.core.clinical_criteria import (
    CLINICAL_FLAG_DISPLACEMENT,
    CLINICAL_FLAG_INCOMPLETE,
    CLINICAL_FLAG_NORMAL,
    CLINICAL_FLAG_SIGNIFICANT,
    DISPLACEMENT_FLAG_ATTENTION,
    DISPLACEMENT_FLAG_INCOMPLETE,
    DISPLACEMENT_FLAG_NORMAL,
    classify_clinical_flag,
    classify_displacement_flag,
    compute_total_displacement_cm,
    interpret_test_summary,
    normalize_protocol_steps,
    resolve_clinical_thresholds,
)
from app.models.domain import TestSummary


def _make_summary(
    *,
    target_steps: int = 50,
    step_count: int = 50,
    final_yaw_deg: float = 0.0,
    rotation_direction: str = "Netral",
    clinical_flag: str = CLINICAL_FLAG_NORMAL,
    est_lateral_shift_cm: float = 0.0,
    est_forward_shift_cm: float = 0.0,
) -> TestSummary:
    return TestSummary(
        sensor_mode="camera_pose",
        completion_status="completed" if step_count >= target_steps else "manual_stop",
        target_steps=target_steps,
        step_count=step_count,
        duration_s=35.0,
        cadence_spm=85.7,
        final_yaw_deg=final_yaw_deg,
        max_abs_yaw_deg=abs(final_yaw_deg),
        rotation_direction=rotation_direction,
        clinical_flag=clinical_flag,
        mean_tilt_deg=0.5,
        mean_abs_tilt_deg=1.0,
        max_abs_tilt_deg=2.5,
        sway_range_cm=4.0,
        sway_rms_cm=1.1,
        est_lateral_shift_cm=est_lateral_shift_cm,
        est_forward_shift_cm=est_forward_shift_cm,
        quality_notes="",
        timeseries=(),
    )


def test_protocol_normalization_and_thresholds():
    assert normalize_protocol_steps(10) == 50
    assert normalize_protocol_steps(50) == 50
    assert normalize_protocol_steps(74) == 50
    assert normalize_protocol_steps(75) == 100
    assert normalize_protocol_steps(100) == 100
    assert normalize_protocol_steps(200) == 100

    th50 = resolve_clinical_thresholds(50)
    assert th50.protocol_steps == 50
    assert th50.yaw_threshold_deg == 30.0
    assert th50.displacement_threshold_cm == 50.0

    th100 = resolve_clinical_thresholds(100)
    assert th100.protocol_steps == 100
    assert th100.yaw_threshold_deg == 30.0
    assert th100.displacement_threshold_cm == 100.0

    with pytest.raises(ValueError):
        resolve_clinical_thresholds(50, yaw_threshold_override_deg=0.0)
    with pytest.raises(ValueError):
        resolve_clinical_thresholds(50, displacement_threshold_override_cm=-5.0)


def test_total_displacement_and_4_level_classification():
    assert compute_total_displacement_cm(30.0, 40.0) == pytest.approx(50.0)
    assert compute_total_displacement_cm(float("nan"), 12.0) == pytest.approx(12.0)
    assert compute_total_displacement_cm(8.0, float("inf")) == pytest.approx(8.0)

    # 50-step protocol (30 deg, 50 cm)
    assert (
        classify_clinical_flag(10.0, 49, 50, lateral_shift_cm=60.0, forward_shift_cm=0.0)
        == CLINICAL_FLAG_INCOMPLETE
    )
    assert (
        classify_clinical_flag(29.9, 50, 50, lateral_shift_cm=30.0, forward_shift_cm=39.9)
        == CLINICAL_FLAG_NORMAL
    )
    assert (
        classify_clinical_flag(10.0, 50, 50, lateral_shift_cm=30.0, forward_shift_cm=40.0)
        == CLINICAL_FLAG_DISPLACEMENT
    )
    assert (
        classify_clinical_flag(30.0, 50, 50, lateral_shift_cm=5.0, forward_shift_cm=5.0)
        == CLINICAL_FLAG_SIGNIFICANT
    )
    assert (
        classify_clinical_flag(-35.0, 50, 50, lateral_shift_cm=40.0, forward_shift_cm=40.0)
        == CLINICAL_FLAG_SIGNIFICANT
    )

    # 100-step protocol (50 right + 50 left, yaw <= 30 deg & displacement < 100 cm)
    assert (
        classify_clinical_flag(29.9, 100, 100, lateral_shift_cm=60.0, forward_shift_cm=60.0)
        == CLINICAL_FLAG_NORMAL
    )
    assert (
        classify_clinical_flag(20.0, 100, 100, lateral_shift_cm=60.0, forward_shift_cm=80.0)
        == CLINICAL_FLAG_DISPLACEMENT
    )
    assert (
        classify_clinical_flag(-30.0, 100, 100, lateral_shift_cm=0.0, forward_shift_cm=0.0)
        == CLINICAL_FLAG_SIGNIFICANT
    )

    assert classify_displacement_flag(30.0, 40.0, 50, 50) == DISPLACEMENT_FLAG_ATTENTION
    assert classify_displacement_flag(20.0, 20.0, 50, 50) == DISPLACEMENT_FLAG_NORMAL
    assert classify_displacement_flag(80.0, 80.0, 40, 50) == DISPLACEMENT_FLAG_INCOMPLETE


def test_interpret_test_summary_covers_all_5_narratives_and_historical_flag():
    inc = interpret_test_summary(_make_summary(step_count=30, target_steps=50))
    assert inc.evaluated_flag == CLINICAL_FLAG_INCOMPLETE
    assert "Belum Lengkap" in inc.headline

    norm = interpret_test_summary(
        _make_summary(final_yaw_deg=12.0, rotation_direction="Kanan", est_lateral_shift_cm=10.0)
    )
    assert norm.evaluated_flag == CLINICAL_FLAG_NORMAL
    assert "Normal" in norm.headline
    assert "30°" in norm.plain_summary

    disp = interpret_test_summary(
        _make_summary(
            final_yaw_deg=8.0,
            rotation_direction="Kanan",
            est_lateral_shift_cm=30.0,
            est_forward_shift_cm=40.0,
        )
    )
    assert disp.evaluated_flag == CLINICAL_FLAG_DISPLACEMENT
    assert disp.displacement_flag == DISPLACEMENT_FLAG_ATTENTION
    assert disp.total_displacement_cm == pytest.approx(50.0)
    assert "Pergeseran" in disp.headline
    assert "kamera tunggal" in disp.clinical_note.lower()

    rot_only = interpret_test_summary(
        _make_summary(
            final_yaw_deg=-36.0,
            rotation_direction="Kiri",
            est_lateral_shift_cm=-10.0,
            est_forward_shift_cm=15.0,
        )
    )
    assert rot_only.evaluated_flag == CLINICAL_FLAG_SIGNIFICANT
    assert rot_only.yaw_exceeded is True and rot_only.displacement_exceeded is False
    assert "Kiri" in rot_only.headline
    assert "vestibular" in rot_only.clinical_note.lower()

    both = interpret_test_summary(
        _make_summary(
            target_steps=100,
            step_count=100,
            final_yaw_deg=35.0,
            rotation_direction="Kanan",
            est_lateral_shift_cm=60.0,
            est_forward_shift_cm=80.0,
        )
    )
    assert both.evaluated_flag == CLINICAL_FLAG_SIGNIFICANT
    assert both.yaw_exceeded is True and both.displacement_exceeded is True
    assert "Rotasi & Pergeseran" in both.headline
    assert "30°" in both.plain_summary and "100 cm" in both.plain_summary

    # Historical stored flag preservation with transparent evaluation note
    legacy = _make_summary(
        final_yaw_deg=10.0,
        rotation_direction="Kanan",
        clinical_flag=CLINICAL_FLAG_NORMAL,
        est_lateral_shift_cm=60.0,
    )
    hist = interpret_test_summary(legacy, use_stored_flag=True)
    assert hist.clinical_flag == CLINICAL_FLAG_NORMAL
    assert hist.evaluated_flag == CLINICAL_FLAG_DISPLACEMENT
    assert "Status tersimpan historis" in hist.clinical_note
