from pathlib import Path
import sqlite3

import pytest

from app.data.database import (
    Database,
    ParticipantRepository,
    SessionRepository,
    normalize_nim,
)
from app.models.domain import Participant, TestSummary, TimeseriesPoint


def _sample_summary(
    step_count: int = 50,
    completion_status: str = "completed",
    clinical_flag: str = "Normal",
) -> TestSummary:
    return TestSummary(
        sensor_mode="camera_pose",
        completion_status=completion_status,
        target_steps=50,
        step_count=step_count,
        duration_s=42.5,
        cadence_spm=70.6,
        final_yaw_deg=-14.2,
        max_abs_yaw_deg=18.0,
        rotation_direction="Kiri",
        clinical_flag=clinical_flag,
        mean_tilt_deg=-1.5,
        mean_abs_tilt_deg=2.1,
        max_abs_tilt_deg=5.4,
        sway_range_cm=6.2,
        sway_rms_cm=1.8,
        est_lateral_shift_cm=-3.0,
        est_forward_shift_cm=22.0,
        quality_notes="",
        timeseries=(TimeseriesPoint(t=0.0, yaw=0.0, tilt=0.0, sway_cm=0.0, steps=0),),
    )


def test_nim_normalization_prevents_whitespace_and_case_duplicates(tmp_path: Path):
    db = Database(tmp_path / "nested" / "fukuda.db")
    db.initialize()
    repo = ParticipantRepository(db)
    created = repo.upsert(
        Participant(nim="  fis001 ", full_name="Ani", age=20, gender="P", height_cm=160.0)
    )
    assert created.nim == "FIS001"
    assert created.created_at != ""
    assert created.updated_at != ""

    found = repo.get_by_nim("FIS001")
    assert found is not None
    assert found.nim == "FIS001"
    assert found.full_name == "Ani"

    updated = repo.upsert(
        Participant(nim="fis001", full_name="Ani Updated", age=21, gender="P", height_cm=161.0)
    )
    assert len(repo.list_all()) == 1
    refetched = repo.get_by_nim("FIS001")
    assert refetched is not None
    assert refetched.full_name == "Ani Updated"
    assert refetched.created_at == created.created_at
    assert updated.age == 21
    db.close()


def test_normalize_nim_rejects_empty_and_normalizes_valid():
    assert normalize_nim("  ab-123\t") == "AB-123"
    with pytest.raises(ValueError):
        normalize_nim("   ")
    with pytest.raises(ValueError):
        normalize_nim("")


def test_save_list_filter_and_delete_sessions(tmp_path: Path):
    db = Database(tmp_path / "fukuda.db")
    db.initialize()
    p_repo, s_repo = ParticipantRepository(db), SessionRepository(db)
    p_repo.upsert(
        Participant(nim="220101", full_name="Budi Santoso", age=22, gender="L", height_cm=172.0)
    )
    sid1 = s_repo.save_session(
        "220101",
        _sample_summary(),
        examiner_notes="Stabil",
        tested_at="2026-12-04T10:00:00",
    )
    sid2 = s_repo.save_session(
        " 220101 ",
        _sample_summary(30, "manual_stop", "Tidak Lengkap"),
        examiner_notes="Pusing",
        tested_at="2026-12-05T11:00:00",
    )
    assert p_repo.count_sessions("220101") == 2

    listed = s_repo.list_sessions(query="budi")
    assert len(listed) == 2
    # Newest-first ordering
    assert [rec.id for rec in listed] == [sid2, sid1]

    by_nim = s_repo.list_sessions(query="2201")
    assert len(by_nim) == 2

    by_date = s_repo.list_sessions(date_prefix="2026-12-05")
    assert len(by_date) == 1
    assert by_date[0].id == sid2

    rec = s_repo.get_session(sid2)
    assert rec is not None and rec.summary.completion_status == "manual_stop"
    assert rec.summary.clinical_flag == "Tidak Lengkap"
    assert rec.summary.mean_abs_tilt_deg == 2.1
    assert rec.examiner_notes == "Pusing"
    assert len(rec.summary.timeseries) == 1
    assert rec.summary.timeseries[0] == TimeseriesPoint(t=0.0, yaw=0.0, tilt=0.0, sway_cm=0.0, steps=0)

    assert s_repo.delete_session(sid1) is True
    assert s_repo.delete_session(sid1) is False
    assert s_repo.get_session(sid1) is None
    assert p_repo.count_sessions("220101") == 1
    db.close()


def test_foreign_key_constraint_and_pragmas_enabled(tmp_path: Path):
    db = Database(tmp_path / "fukuda.db")
    db.initialize()
    s_repo = SessionRepository(db)

    with pytest.raises(sqlite3.IntegrityError):
        s_repo.save_session("UNKNOWN", _sample_summary())

    fk_enabled = db.connection.execute("PRAGMA foreign_keys").fetchone()[0]
    journal_mode = db.connection.execute("PRAGMA journal_mode").fetchone()[0]
    assert fk_enabled == 1
    assert str(journal_mode).lower() == "wal"
    db.close()


def test_uninitialized_database_raises_and_like_wildcards_are_escaped(tmp_path: Path):
    db = Database(tmp_path / "fukuda.db")
    repo = ParticipantRepository(db)
    with pytest.raises(RuntimeError):
        repo.list_all()

    db.initialize()
    p_repo, s_repo = ParticipantRepository(db), SessionRepository(db)
    p_repo.upsert(Participant(nim="A%1", full_name="100% Test", age=None, gender=None, height_cm=165.0))
    p_repo.upsert(Participant(nim="B01", full_name="Biasa", age=20, gender="L", height_cm=170.0))
    s_repo.save_session("A%1", _sample_summary(), tested_at="2026-12-04T09:00:00")
    s_repo.save_session("B01", _sample_summary(), tested_at="2026-12-04T09:00:00")

    matches = s_repo.list_sessions(query="%")
    assert len(matches) == 1
    assert matches[0].participant_nim == "A%1"
    assert matches[0].participant_age is None
    assert matches[0].participant_gender is None
    db.close()
