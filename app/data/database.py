"""SQLite database management and repositories for participants and FST sessions."""

from datetime import datetime
import json
from pathlib import Path
import sqlite3

from app.models.domain import (
    Participant,
    TestSessionRecord,
    TestSummary,
    TimeseriesPoint,
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS participants (
    nim TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    age INTEGER,
    gender TEXT,
    height_cm REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS test_sessions (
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
    timeseries_json TEXT NOT NULL,
    participant_name_snapshot TEXT,
    participant_age_snapshot INTEGER,
    participant_gender_snapshot TEXT,
    participant_height_cm_snapshot REAL
);

CREATE INDEX IF NOT EXISTS idx_test_sessions_participant_nim
    ON test_sessions (participant_nim);

CREATE INDEX IF NOT EXISTS idx_test_sessions_tested_at
    ON test_sessions (tested_at DESC, id DESC);
"""

_SESSION_SELECT_SQL = """
SELECT
    s.id,
    s.participant_nim,
    COALESCE(s.participant_name_snapshot, p.full_name) AS participant_name,
    CASE
        WHEN s.participant_name_snapshot IS NOT NULL THEN s.participant_age_snapshot
        ELSE p.age
    END AS participant_age,
    CASE
        WHEN s.participant_name_snapshot IS NOT NULL THEN s.participant_gender_snapshot
        ELSE p.gender
    END AS participant_gender,
    COALESCE(s.participant_height_cm_snapshot, p.height_cm) AS participant_height_cm,
    s.tested_at,
    s.sensor_mode,
    s.completion_status,
    s.target_steps,
    s.step_count,
    s.duration_s,
    s.cadence_spm,
    s.final_yaw_deg,
    s.max_abs_yaw_deg,
    s.rotation_direction,
    s.clinical_flag,
    s.mean_tilt_deg,
    s.mean_abs_tilt_deg,
    s.max_abs_tilt_deg,
    s.sway_range_cm,
    s.sway_rms_cm,
    s.est_lateral_shift_cm,
    s.est_forward_shift_cm,
    s.quality_notes,
    s.examiner_notes,
    s.timeseries_json
FROM test_sessions s
JOIN participants p ON p.nim = s.participant_nim
"""

_SESSION_SUMMARY_SELECT_SQL = """
SELECT
    s.id,
    s.participant_nim,
    COALESCE(s.participant_name_snapshot, p.full_name) AS participant_name,
    CASE
        WHEN s.participant_name_snapshot IS NOT NULL THEN s.participant_age_snapshot
        ELSE p.age
    END AS participant_age,
    CASE
        WHEN s.participant_name_snapshot IS NOT NULL THEN s.participant_gender_snapshot
        ELSE p.gender
    END AS participant_gender,
    COALESCE(s.participant_height_cm_snapshot, p.height_cm) AS participant_height_cm,
    s.tested_at,
    s.sensor_mode,
    s.completion_status,
    s.target_steps,
    s.step_count,
    s.duration_s,
    s.cadence_spm,
    s.final_yaw_deg,
    s.max_abs_yaw_deg,
    s.rotation_direction,
    s.clinical_flag,
    s.mean_tilt_deg,
    s.mean_abs_tilt_deg,
    s.max_abs_tilt_deg,
    s.sway_range_cm,
    s.sway_rms_cm,
    s.est_lateral_shift_cm,
    s.est_forward_shift_cm,
    s.quality_notes,
    s.examiner_notes,
    '' AS timeseries_json
FROM test_sessions s
JOIN participants p ON p.nim = s.participant_nim
"""

_SNAPSHOT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("participant_name_snapshot", "TEXT"),
    ("participant_age_snapshot", "INTEGER"),
    ("participant_gender_snapshot", "TEXT"),
    ("participant_height_cm_snapshot", "REAL"),
)


def normalize_nim(nim: str) -> str:
    """Normalize a participant NIM by trimming whitespace and uppercasing."""
    cleaned = nim.strip().upper()
    if not cleaned:
        raise ValueError("NIM tidak boleh kosong.")
    return cleaned


def _now_iso() -> str:
    """Return local ISO-8601 timestamp with second precision."""
    return datetime.now().isoformat(timespec="seconds")


def _escape_like(value: str) -> str:
    """Escape SQLite LIKE special characters using backslash."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _serialize_timeseries(points: tuple[TimeseriesPoint, ...]) -> str:
    """Serialize timeseries points to compact JSON."""
    payload = [
        {
            "t": pt.t,
            "yaw": pt.yaw,
            "tilt": pt.tilt,
            "sway_cm": pt.sway_cm,
            "steps": pt.steps,
        }
        for pt in points
    ]
    return json.dumps(payload, separators=(",", ":"))


def _deserialize_timeseries(raw: str) -> tuple[TimeseriesPoint, ...]:
    """Deserialize compact JSON array into immutable TimeseriesPoint tuples."""
    items = json.loads(raw) if raw else []
    return tuple(
        TimeseriesPoint(
            t=float(item["t"]),
            yaw=float(item["yaw"]),
            tilt=float(item["tilt"]),
            sway_cm=float(item["sway_cm"]),
            steps=int(item["steps"]),
        )
        for item in items
    )


def _row_to_participant(row: sqlite3.Row) -> Participant:
    """Convert a SQLite row into a Participant domain model."""
    return Participant(
        nim=row["nim"],
        full_name=row["full_name"],
        age=row["age"],
        gender=row["gender"],
        height_cm=float(row["height_cm"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_session_record(row: sqlite3.Row) -> TestSessionRecord:
    """Convert a joined SQLite row into a TestSessionRecord domain model."""
    summary = TestSummary(
        sensor_mode=row["sensor_mode"],
        completion_status=row["completion_status"],
        target_steps=int(row["target_steps"]),
        step_count=int(row["step_count"]),
        duration_s=float(row["duration_s"]),
        cadence_spm=float(row["cadence_spm"]),
        final_yaw_deg=float(row["final_yaw_deg"]),
        max_abs_yaw_deg=float(row["max_abs_yaw_deg"]),
        rotation_direction=row["rotation_direction"],
        clinical_flag=row["clinical_flag"],
        mean_tilt_deg=float(row["mean_tilt_deg"]),
        mean_abs_tilt_deg=float(row["mean_abs_tilt_deg"]),
        max_abs_tilt_deg=float(row["max_abs_tilt_deg"]),
        sway_range_cm=float(row["sway_range_cm"]),
        sway_rms_cm=float(row["sway_rms_cm"]),
        est_lateral_shift_cm=(
            float(row["est_lateral_shift_cm"])
            if row["est_lateral_shift_cm"] is not None
            else 0.0
        ),
        est_forward_shift_cm=(
            float(row["est_forward_shift_cm"])
            if row["est_forward_shift_cm"] is not None
            else 0.0
        ),
        quality_notes=row["quality_notes"] or "",
        timeseries=_deserialize_timeseries(row["timeseries_json"]),
    )
    return TestSessionRecord(
        id=int(row["id"]),
        participant_nim=row["participant_nim"],
        participant_name=row["participant_name"],
        participant_age=row["participant_age"],
        participant_gender=row["participant_gender"],
        participant_height_cm=float(row["participant_height_cm"]),
        tested_at=row["tested_at"],
        summary=summary,
        examiner_notes=row["examiner_notes"] or "",
    )


class Database:
    """Manages SQLite connection lifecycle, PRAGMAs, and schema initialization."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None

    @property
    def connection(self) -> sqlite3.Connection:
        """Return the active SQLite connection or raise if uninitialized."""
        if self._conn is None:
            raise RuntimeError("Database is not initialized. Call initialize() first.")
        return self._conn

    def initialize(self) -> None:
        """Create parent directories, open SQLite connection, and apply DDL."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.executescript(_SCHEMA_SQL)
        self._migrate_session_snapshots(self._conn)
        self._conn.commit()

    def _migrate_session_snapshots(self, conn: sqlite3.Connection) -> None:
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(test_sessions)").fetchall()
        }
        added = False
        for col_name, col_type in _SNAPSHOT_COLUMNS:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE test_sessions ADD COLUMN {col_name} {col_type};")
                added = True
        if added or existing_cols:
            conn.execute(
                """
                UPDATE test_sessions
                SET
                    participant_name_snapshot = (
                        SELECT p.full_name FROM participants p WHERE p.nim = test_sessions.participant_nim
                    ),
                    participant_age_snapshot = (
                        SELECT p.age FROM participants p WHERE p.nim = test_sessions.participant_nim
                    ),
                    participant_gender_snapshot = (
                        SELECT p.gender FROM participants p WHERE p.nim = test_sessions.participant_nim
                    ),
                    participant_height_cm_snapshot = (
                        SELECT p.height_cm FROM participants p WHERE p.nim = test_sessions.participant_nim
                    )
                WHERE participant_name_snapshot IS NULL;
                """
            )

    def close(self) -> None:
        """Close the active SQLite connection if open."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None


class ParticipantRepository:
    """CRUD repository for registered FST participants."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def get_by_nim(self, nim: str) -> Participant | None:
        """Fetch a participant by normalized NIM, or None if not found."""
        norm_nim = normalize_nim(nim)
        row = self._db.connection.execute(
            """
            SELECT nim, full_name, age, gender, height_cm, created_at, updated_at
            FROM participants
            WHERE nim = ?
            """,
            (norm_nim,),
        ).fetchone()
        return _row_to_participant(row) if row is not None else None

    def upsert(self, participant: Participant) -> Participant:
        """Insert or update a participant keyed by normalized NIM."""
        norm_nim = normalize_nim(participant.nim)
        now = _now_iso()
        created_at = participant.created_at or now
        updated_at = now
        conn = self._db.connection
        conn.execute(
            """
            INSERT INTO participants (
                nim, full_name, age, gender, height_cm, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(nim) DO UPDATE SET
                full_name = excluded.full_name,
                age = excluded.age,
                gender = excluded.gender,
                height_cm = excluded.height_cm,
                updated_at = excluded.updated_at
            """,
            (
                norm_nim,
                participant.full_name.strip(),
                participant.age,
                participant.gender,
                float(participant.height_cm),
                created_at,
                updated_at,
            ),
        )
        conn.commit()
        stored = self.get_by_nim(norm_nim)
        assert stored is not None
        return stored

    def count_sessions(self, nim: str) -> int:
        """Return total recorded test sessions for a normalized NIM."""
        norm_nim = normalize_nim(nim)
        row = self._db.connection.execute(
            "SELECT COUNT(*) FROM test_sessions WHERE participant_nim = ?",
            (norm_nim,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def list_all(self) -> list[Participant]:
        """Return all registered participants ordered by name and NIM."""
        rows = self._db.connection.execute(
            """
            SELECT nim, full_name, age, gender, height_cm, created_at, updated_at
            FROM participants
            ORDER BY full_name ASC, nim ASC
            """
        ).fetchall()
        return [_row_to_participant(row) for row in rows]


class SessionRepository:
    """Repository for saving, querying, and deleting FST test sessions."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def save_session(
        self,
        nim: str,
        summary: TestSummary,
        examiner_notes: str = "",
        tested_at: str | None = None,
    ) -> int:
        """Persist a test session for an existing participant and return its row ID."""
        norm_nim = normalize_nim(nim)
        timestamp = tested_at or _now_iso()
        timeseries_json = _serialize_timeseries(summary.timeseries)
        conn = self._db.connection
        p_row = conn.execute(
            "SELECT full_name, age, gender, height_cm FROM participants WHERE nim = ?",
            (norm_nim,),
        ).fetchone()
        snap_name = p_row["full_name"] if p_row is not None else None
        snap_age = p_row["age"] if p_row is not None else None
        snap_gender = p_row["gender"] if p_row is not None else None
        snap_height = float(p_row["height_cm"]) if p_row is not None else None

        cursor = conn.execute(
            """
            INSERT INTO test_sessions (
                participant_nim,
                tested_at,
                sensor_mode,
                completion_status,
                target_steps,
                step_count,
                duration_s,
                cadence_spm,
                final_yaw_deg,
                max_abs_yaw_deg,
                rotation_direction,
                clinical_flag,
                mean_tilt_deg,
                mean_abs_tilt_deg,
                max_abs_tilt_deg,
                sway_range_cm,
                sway_rms_cm,
                est_lateral_shift_cm,
                est_forward_shift_cm,
                quality_notes,
                examiner_notes,
                timeseries_json,
                participant_name_snapshot,
                participant_age_snapshot,
                participant_gender_snapshot,
                participant_height_cm_snapshot
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                norm_nim,
                timestamp,
                summary.sensor_mode,
                summary.completion_status,
                int(summary.target_steps),
                int(summary.step_count),
                float(summary.duration_s),
                float(summary.cadence_spm),
                float(summary.final_yaw_deg),
                float(summary.max_abs_yaw_deg),
                summary.rotation_direction,
                summary.clinical_flag,
                float(summary.mean_tilt_deg),
                float(summary.mean_abs_tilt_deg),
                float(summary.max_abs_tilt_deg),
                float(summary.sway_range_cm),
                float(summary.sway_rms_cm),
                float(summary.est_lateral_shift_cm),
                float(summary.est_forward_shift_cm),
                summary.quality_notes,
                examiner_notes,
                timeseries_json,
                snap_name,
                snap_age,
                snap_gender,
                snap_height,
            ),
        )
        conn.commit()
        assert cursor.lastrowid is not None
        return int(cursor.lastrowid)

    def get_session(self, session_id: int) -> TestSessionRecord | None:
        """Fetch a single test session record by ID, or None if not found."""
        row = self._db.connection.execute(
            f"{_SESSION_SELECT_SQL} WHERE s.id = ?",
            (int(session_id),),
        ).fetchone()
        return _row_to_session_record(row) if row is not None else None

    def list_sessions(
        self,
        query: str = "",
        date_prefix: str = "",
        *,
        include_timeseries: bool = True,
    ) -> list[TestSessionRecord]:
        """List sessions newest-first, optionally skipping heavy timeseries JSON parsing."""
        clauses: list[str] = []
        params: list[str] = []

        cleaned_query = query.strip().lower()
        if cleaned_query:
            pattern = f"%{_escape_like(cleaned_query)}%"
            clauses.append(
                "(LOWER(s.participant_nim) LIKE ? ESCAPE '\\' "
                "OR LOWER(COALESCE(s.participant_name_snapshot, p.full_name)) LIKE ? ESCAPE '\\')"
            )
            params.extend((pattern, pattern))

        cleaned_date = date_prefix.strip()
        if cleaned_date:
            clauses.append("s.tested_at LIKE ? ESCAPE '\\'")
            params.append(f"{_escape_like(cleaned_date)}%")

        where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        select_sql = _SESSION_SELECT_SQL if include_timeseries else _SESSION_SUMMARY_SELECT_SQL
        sql = f"{select_sql}{where_sql} ORDER BY s.tested_at DESC, s.id DESC"
        rows = self._db.connection.execute(sql, params).fetchall()
        return [_row_to_session_record(row) for row in rows]

    def delete_session(self, session_id: int) -> bool:
        """Delete a test session by ID; return True if a row was removed."""
        conn = self._db.connection
        cursor = conn.execute(
            "DELETE FROM test_sessions WHERE id = ?",
            (int(session_id),),
        )
        conn.commit()
        return cursor.rowcount > 0
