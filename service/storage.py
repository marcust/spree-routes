"""SQLite metadata store, private quarantine/sanitized file storage, and rate limiter."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import secrets
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from parser import ParsedRoute

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    original_format TEXT NOT NULL,
    km REAL NOT NULL,
    bbox_south REAL NOT NULL,
    bbox_west REAL NOT NULL,
    bbox_north REAL NOT NULL,
    bbox_east REAL NOT NULL,
    point_count INTEGER NOT NULL,
    submitted_at TEXT NOT NULL,
    contact_email TEXT NOT NULL,
    suggested_name TEXT NOT NULL,
    consent INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'pending',
    decided_at TEXT,
    decision_note TEXT,
    published_route_id TEXT,
    submitter_ip_hash TEXT NOT NULL,
    workout_json TEXT,
    workout_text TEXT,
    original_filename TEXT
);

CREATE INDEX IF NOT EXISTS idx_submissions_sha256_status
    ON submissions (sha256, status);
CREATE INDEX IF NOT EXISTS idx_submissions_status
    ON submissions (status, submitted_at);

CREATE TABLE IF NOT EXISTS rate_limits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key_type TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rate_limits_lookup
    ON rate_limits (key_type, key_hash, created_at);
"""


class DuplicateSubmissionError(RuntimeError):
    """Raised when an identical file is already pending review."""


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_key(value: str) -> str:
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()


def db_path(data_dir: Path) -> Path:
    return data_dir / "submissions.db"


def quarantine_dir(data_dir: Path) -> Path:
    return data_dir / "quarantine"


def sanitized_dir(data_dir: Path) -> Path:
    return data_dir / "sanitized"


def connect_db(data_dir: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path(data_dir)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    quarantine_dir(data_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
    sanitized_dir(data_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
    with connect_db(data_dir) as conn:
        conn.executescript(SCHEMA_SQL)
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(submissions)").fetchall()}
        if "workout_json" not in cols:
            conn.execute("ALTER TABLE submissions ADD COLUMN workout_json TEXT")
        if "workout_text" not in cols:
            conn.execute("ALTER TABLE submissions ADD COLUMN workout_text TEXT")
        if "original_filename" not in cols:
            conn.execute("ALTER TABLE submissions ADD COLUMN original_filename TEXT")
        conn.commit()
    target_db = db_path(data_dir)
    if target_db.exists():
        try:
            os.chmod(target_db, 0o600)
        except OSError:
            pass


def _atomic_write_private(path: Path, content: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def check_rate_limit(
    conn: sqlite3.Connection,
    key_type: str,
    raw_key: str,
    limit: int,
    window_sec: int,
) -> tuple[bool, int]:
    now = int(time.time())
    cutoff = now - window_sec
    prune_cutoff = now - (48 * 3600)
    conn.execute("DELETE FROM rate_limits WHERE created_at < ?", (prune_cutoff,))
    khash = hash_key(raw_key)
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt, MIN(created_at) AS oldest
        FROM rate_limits
        WHERE key_type = ? AND key_hash = ? AND created_at >= ?
        """,
        (key_type, khash, cutoff),
    ).fetchone()
    count = int(row["cnt"]) if row else 0
    if count >= limit:
        oldest = int(row["oldest"]) if row and row["oldest"] is not None else now
        retry_after = max(1, (oldest + window_sec) - now)
        return False, retry_after
    return True, 0


def record_rate_limit(conn: sqlite3.Connection, key_type: str, raw_key: str) -> None:
    now = int(time.time())
    conn.execute(
        "INSERT INTO rate_limits (key_type, key_hash, created_at) VALUES (?, ?, ?)",
        (key_type, hash_key(raw_key), now),
    )


def save_submission(
    data_dir: Path,
    raw_bytes: bytes,
    parsed: ParsedRoute,
    suggested_name: str,
    contact_email: str,
    client_ip: str,
    original_filename: str | None = None,
) -> dict[str, Any]:
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ip_hash = hash_key(client_ip)
    submitted_at = utc_now_iso()
    date_prefix = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    sub_id = f"{date_prefix}-{secrets.token_hex(4)}"

    q_path = quarantine_dir(data_dir) / f"{sub_id}.{parsed.format}"
    s_path = sanitized_dir(data_dir) / f"{sub_id}.gpx"

    with connect_db(data_dir) as conn:
        existing = conn.execute(
            "SELECT id FROM submissions WHERE sha256 = ? AND status = 'pending' LIMIT 1",
            (sha256,),
        ).fetchone()
        if existing:
            raise DuplicateSubmissionError("This exact route file is already pending review.")

        _atomic_write_private(q_path, raw_bytes)
        try:
            _atomic_write_private(s_path, parsed.sanitized_gpx.encode("utf-8"))
            conn.execute(
                """
                INSERT INTO submissions (
                    id, sha256, original_format, km,
                    bbox_south, bbox_west, bbox_north, bbox_east,
                    point_count, submitted_at, contact_email, suggested_name,
                    consent, status, submitter_ip_hash, workout_json, workout_text,
                    original_filename
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'pending', ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    sha256,
                    parsed.format,
                    parsed.km,
                    parsed.bbox[0],
                    parsed.bbox[1],
                    parsed.bbox[2],
                    parsed.bbox[3],
                    parsed.point_count,
                    submitted_at,
                    contact_email.strip(),
                    suggested_name.strip(),
                    ip_hash,
                    parsed.workout_json,
                    parsed.workout_text,
                    original_filename,
                ),
            )
            conn.commit()
        except Exception:
            for p in (q_path, s_path):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    workout_steps = 0
    if parsed.workout_json:
        try:
            workout_steps = int(json.loads(parsed.workout_json).get("step_count") or 0)
        except Exception:
            workout_steps = 0

    return {
        "id": sub_id,
        "format": parsed.format,
        "km": parsed.km,
        "bbox": list(parsed.bbox),
        "point_count": parsed.point_count,
        "submitted_at": submitted_at,
        "suggested_name": suggested_name.strip(),
        "status": "pending",
        "has_workout": bool(parsed.workout_json),
        "workout_steps": workout_steps,
        "workout_text": parsed.workout_text,
    }


def list_pending_submissions(data_dir: Path) -> list[dict[str, Any]]:
    with connect_db(data_dir) as conn:
        rows = conn.execute(
            """
            SELECT id, suggested_name, original_filename, original_format, km, submitted_at, status
            FROM submissions
            WHERE status = 'pending'
            ORDER BY submitted_at ASC
            """
        ).fetchall()
    return [
        {
            "id": row["id"],
            "suggested_name": row["suggested_name"],
            "original_filename": row["original_filename"] or f"{row['id']}.{row['original_format']}",
            "distance_km": round(float(row["km"]), 2),
            "created_at": row["submitted_at"],
            "status": row["status"],
        }
        for row in rows
    ]
