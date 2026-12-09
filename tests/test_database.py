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


def test_updating_participant_height_and_age_preserves_historical_session_snapshot_and_migrates_legacy_db(
    tmp_path: Path,
):
    db_path = tmp_path / "fukuda_snap.db"
    db = Database(db_path)
    db.initialize()
    p_repo, s_repo = ParticipantRepository(db), SessionRepository(db)

    p_repo.upsert(Participant(nim="220101", full_name="Ani Lama", age=20, gender="P", height_cm=160.0))
    sid1 = s_repo.save_session("220101", _sample_summary(), tested_at="2026-12-01T09:00:00")

    # Participant grows/updates profile later -> historical session #1 MUST retain (20, 160.0, "Ani Lama")
    p_repo.upsert(Participant(nim="220101", full_name="Ani Baru", age=21, gender="P", height_cm=165.0))
    sid2 = s_repo.save_session("220101", _sample_summary(), tested_at="2026-12-09T09:00:00")

    rec1 = s_repo.get_session(sid1)
    rec2 = s_repo.get_session(sid2)
    assert rec1 is not None and rec2 is not None
    assert (rec1.participant_name, rec1.participant_age, rec1.participant_height_cm) == ("Ani Lama", 20, 160.0)
    assert (rec2.participant_name, rec2.participant_age, rec2.participant_height_cm) == ("Ani Baru", 21, 165.0)

    listed = s_repo.list_sessions(query="Ani Lama")
    assert [r.id for r in listed] == [sid1]
    db.close()

    # Legacy DB without the 4 *_snapshot columns migrates and backfills cleanly on initialize()
    legacy_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        """
        CREATE TABLE participants (
            nim TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            age INTEGER,
            gender TEXT,
            height_cm REAL NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE test_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            participant_nim TEXT NOT NULL REFERENCES participants(nim) ON DELETE CASCADE,
            tested_at TEXT NOT NULL,
            sensor_mode TEXT NOT NULL,
            completion_status TEXT NOT NULL,
            target_steps INTEGER NOT NULL DEFAULT 50,
            step_count INTEGER NOT NULL,
            duration_s REAL NOT NULL,
            cadence_spm REAL NOT NULL,
            final_yaw_deg REAL NOT NULL,
            max_abs_yaw_deg REAL NOT NULL,
            rotation_direction TEXT NOT NULL,
            clinical_flag TEXT NOT NULL,
            mean_tilt_deg REAL NOT NULL,
            mean_abs_tilt_deg REAL NOT NULL,
            max_abs_tilt_deg REAL NOT NULL,
            sway_range_cm REAL NOT NULL,
            sway_rms_cm REAL NOT NULL,
            est_lateral_shift_cm REAL,
            est_forward_shift_cm REAL,
            quality_notes TEXT,
            examiner_notes TEXT,
            timeseries_json TEXT NOT NULL
        );
        INSERT INTO participants VALUES ('OLD1', 'Legacy User', 25, 'L', 170.0, '2026-01-01T00:00:00', '2026-01-01T00:00:00');
        INSERT INTO test_sessions VALUES (
            1, 'OLD1', '2026-01-02T00:00:00', 'camera_pose', 'completed', 50, 50, 35.0, 85.7,
            -8.0, 10.0, 'Kiri', 'Normal', 0.0, 1.0, 2.0, 3.0, 1.0, -1.0, 5.0, '', '', '[]'
        );
        """
    )
    conn.commit()
    conn.close()

    migrated = Database(legacy_path)
    migrated.initialize()
    cols = {
        row["name"]
        for row in migrated.connection.execute("PRAGMA table_info(test_sessions)").fetchall()
    }
    assert {
        "participant_name_snapshot",
        "participant_age_snapshot",
        "participant_gender_snapshot",
        "participant_height_cm_snapshot",
    }.issubset(cols)
    old_rec = SessionRepository(migrated).get_session(1)
    assert old_rec is not None
    assert (old_rec.participant_name, old_rec.participant_age, old_rec.participant_height_cm) == (
        "Legacy User",
        25,
        170.0,
    )
    migrated.close()
