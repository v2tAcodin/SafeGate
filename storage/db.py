"""SQLite storage and reporting for safety violations.

Provides thread-safe persistence, filtering, statistical aggregation for Chart.js,
and retention cleanup.
"""

import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class ViolationDatabase:
    """Thread-safe SQLite storage for violation logs and statistical reporting."""

    def __init__(self, db_path: str = "storage/safety_violations.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        """Create a connection with WAL mode and row factory."""
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        """Initialize the database schema and indexes."""
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS violations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        camera_id TEXT NOT NULL,
                        violation_type TEXT NOT NULL,
                        confidence REAL NOT NULL,
                        image_path TEXT NOT NULL
                    );
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_violations_timestamp ON violations(timestamp);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_violations_type ON violations(violation_type);")
                conn.commit()

    def insert_violation(
        self,
        camera_id: str,
        violation_type: str,
        confidence: float,
        image_path: str,
        timestamp: Optional[str] = None,
    ) -> int:
        """Insert a new violation record and return its row id."""
        if timestamp is None:
            # ISO format: YYYY-MM-DDTHH:MM:SS.ffffff
            timestamp = datetime.now().isoformat()

        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO violations (timestamp, camera_id, violation_type, confidence, image_path)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (timestamp, camera_id, violation_type, round(float(confidence), 4), image_path),
                )
                conn.commit()
                return cursor.lastrowid

    def get_violations(
        self,
        limit: int = 50,
        offset: int = 0,
        violation_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve filtered violations ordered by newest first."""
        query = "SELECT id, timestamp, camera_id, violation_type, confidence, image_path FROM violations WHERE 1=1"
        params: List[Any] = []

        if violation_type and violation_type != "all":
            query += " AND violation_type = ?"
            params.append(violation_type)

        if start_date:
            query += " AND timestamp >= ?"
            params.append(start_date)

        if end_date:
            # If date only, append end of day
            if len(end_date) == 10:
                end_date = f"{end_date}T23:59:59.999999"
            query += " AND timestamp <= ?"
            params.append(end_date)

        query += " ORDER BY id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(query, params)
                rows = cursor.fetchall()
                return [dict(row) for row in rows]

    def count_violations(
        self,
        violation_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> int:
        """Count total violations matching filters."""
        query = "SELECT COUNT(*) as total FROM violations WHERE 1=1"
        params: List[Any] = []

        if violation_type and violation_type != "all":
            query += " AND violation_type = ?"
            params.append(violation_type)

        if start_date:
            query += " AND timestamp >= ?"
            params.append(start_date)

        if end_date:
            if len(end_date) == 10:
                end_date = f"{end_date}T23:59:59.999999"
            query += " AND timestamp <= ?"
            params.append(end_date)

        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(query, params)
                row = cursor.fetchone()
                return row["total"] if row else 0

    def get_distinct_types(self) -> List[str]:
        """Get list of all distinct violation types recorded."""
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT DISTINCT violation_type FROM violations ORDER BY violation_type ASC")
                rows = cursor.fetchall()
                return [row["violation_type"] for row in rows]

    def get_stats_by_hour(self, target_date: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return counts grouped by hour (00..23) for a given date (default today)."""
        if not target_date:
            target_date = datetime.now().strftime("%Y-%m-%d")

        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                # Extract HH from ISO timestamp: substr(timestamp, 12, 2)
                cursor.execute(
                    """
                    SELECT strftime('%H', timestamp) as hour, COUNT(*) as count
                    FROM violations
                    WHERE date(timestamp) = date(?)
                    GROUP BY hour
                    ORDER BY hour ASC
                    """,
                    (target_date,),
                )
                rows = {r["hour"]: r["count"] for r in cursor.fetchall()}

        # Ensure all 24 hours (00 to 23) are present
        result = []
        for h in range(24):
            hour_str = f"{h:02d}"
            result.append({"hour": hour_str, "count": rows.get(hour_str, 0)})
        return result

    def get_stats_by_day(self, days: int = 7) -> List[Dict[str, Any]]:
        """Return counts grouped by date for the last N days."""
        now = datetime.now()
        dates = [(now - timedelta(days=d)).strftime("%Y-%m-%d") for d in range(days - 1, -1, -1)]

        start_date = (now - timedelta(days=days)).strftime("%Y-%m-%d")

        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT date(timestamp) as day, COUNT(*) as count
                    FROM violations
                    WHERE date(timestamp) >= date(?)
                    GROUP BY day
                    ORDER BY day ASC
                    """,
                    (start_date,),
                )
                rows = {r["day"]: r["count"] for r in cursor.fetchall()}

        return [{"date": d, "count": rows.get(d, 0)} for d in dates]

    def get_stats_by_type(self) -> List[Dict[str, Any]]:
        """Return overall distribution of violations by type."""
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT violation_type, COUNT(*) as count
                    FROM violations
                    GROUP BY violation_type
                    ORDER BY count DESC
                    """
                )
                return [dict(r) for r in cursor.fetchall()]

    def cleanup_old_records(self, retention_days: int) -> Tuple[int, List[str]]:
        """Delete records older than retention_days and return count and removed image paths."""
        if retention_days <= 0:
            return 0, []

        cutoff_date = (datetime.now() - timedelta(days=retention_days)).isoformat()
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT image_path FROM violations WHERE timestamp < ?", (cutoff_date,))
                rows = cursor.fetchall()
                paths_to_remove = [r["image_path"] for r in rows if r["image_path"]]

                cursor.execute("DELETE FROM violations WHERE timestamp < ?", (cutoff_date,))
                deleted_count = cursor.rowcount
                conn.commit()

        # Delete image files from disk safely
        deleted_files = []
        for p in paths_to_remove:
            try:
                fp = Path(p)
                if fp.exists() and fp.is_file():
                    fp.unlink()
                    deleted_files.append(p)
            except Exception as e:
                print(f"[Storage] Warning: Failed to delete expired evidence file {p}: {e}")

        return deleted_count, deleted_files


# Global singleton instance
_GLOBAL_DB: Optional[ViolationDatabase] = None
_DB_LOCK = threading.Lock()


def get_db(db_path: Optional[str] = None) -> ViolationDatabase:
    """Retrieve global ViolationDatabase instance."""
    global _GLOBAL_DB
    if _GLOBAL_DB is None:
        with _DB_LOCK:
            if _GLOBAL_DB is None:
                path = db_path or "storage/safety_violations.db"
                _GLOBAL_DB = ViolationDatabase(path)
    return _GLOBAL_DB

