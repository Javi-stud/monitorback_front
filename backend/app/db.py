"""Database abstraction supporting MySQL 8.0 (PyMySQL) and SQLite (tests/local)."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence
from urllib.parse import unquote, urlparse

try:
    import pymysql
    from pymysql.cursors import DictCursor
except ImportError:  # pragma: no cover - optional when running SQLite tests locally
    pymysql = None  # type: ignore[assignment]
    DictCursor = None  # type: ignore[assignment]


_SQLITE_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS computers (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      computer_uuid TEXT NOT NULL UNIQUE,
      computer_name TEXT NOT NULL,
      ip_address TEXT NOT NULL DEFAULT '',
      mac_address TEXT NOT NULL DEFAULT '',
      agent_version TEXT NOT NULL DEFAULT '',
      active_username TEXT NULL,
      status TEXT NOT NULL DEFAULT 'OFFLINE',
      registered_at TEXT NOT NULL,
      last_seen_at TEXT NOT NULL,
      last_heartbeat_at TEXT NULL,
      updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_computers_status_heartbeat ON computers (status, last_heartbeat_at)",
    "CREATE INDEX IF NOT EXISTS idx_computers_name ON computers (computer_name)",
    """
    CREATE TABLE IF NOT EXISTS monitoring_events (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      event_uuid TEXT NOT NULL UNIQUE,
      computer_id INTEGER NOT NULL,
      event_type TEXT NOT NULL,
      occurred_at TEXT NOT NULL,
      received_at TEXT NOT NULL,
      computer_username TEXT NULL,
      software_name TEXT NULL,
      software_version TEXT NULL,
      software_install_date TEXT NULL,
      file_name TEXT NULL,
      file_extension TEXT NULL,
      file_size INTEGER NULL,
      file_path TEXT NULL,
      FOREIGN KEY (computer_id) REFERENCES computers (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_events_occurred ON monitoring_events (occurred_at DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_events_type_occurred ON monitoring_events (event_type, occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_events_computer_occurred ON monitoring_events (computer_id, occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_events_user_occurred ON monitoring_events (computer_username, occurred_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS installed_software (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      computer_id INTEGER NOT NULL,
      software_name TEXT NOT NULL,
      software_version TEXT NOT NULL DEFAULT '',
      installed_by_username TEXT NULL,
      install_date TEXT NULL,
      first_detected_at TEXT NOT NULL,
      last_detected_at TEXT NOT NULL,
      is_installed INTEGER NOT NULL DEFAULT 1,
      uninstalled_at TEXT NULL,
      UNIQUE (computer_id, software_name),
      FOREIGN KEY (computer_id) REFERENCES computers (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_software_installed_detected ON installed_software (is_installed, last_detected_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_software_name ON installed_software (software_name)",
    """
    CREATE TABLE IF NOT EXISTS file_activities (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      event_uuid TEXT NOT NULL UNIQUE,
      computer_id INTEGER NOT NULL,
      computer_username TEXT NULL,
      file_name TEXT NOT NULL,
      file_extension TEXT NOT NULL DEFAULT '',
      file_size INTEGER NOT NULL DEFAULT 0,
      file_path TEXT NOT NULL,
      detected_at TEXT NOT NULL,
      FOREIGN KEY (computer_id) REFERENCES computers (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_file_detected ON file_activities (detected_at DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_file_computer_detected ON file_activities (computer_id, detected_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_file_ext_detected ON file_activities (file_extension, detected_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_file_user_detected ON file_activities (computer_username, detected_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS user_sessions (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      computer_id INTEGER NOT NULL,
      username TEXT NOT NULL,
      login_event_uuid TEXT NOT NULL UNIQUE,
      logout_event_uuid TEXT NULL,
      logged_in_at TEXT NOT NULL,
      logged_out_at TEXT NULL,
      end_reason TEXT NULL,
      is_active INTEGER NOT NULL DEFAULT 1,
      FOREIGN KEY (computer_id) REFERENCES computers (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_sessions_active ON user_sessions (is_active, logged_in_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_computer_login ON user_sessions (computer_id, logged_in_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_user_login ON user_sessions (username, logged_in_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS agent_commands (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      computer_id INTEGER NOT NULL,
      command_type TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'PENDING',
      created_at TEXT NOT NULL,
      acknowledged_at TEXT NULL,
      FOREIGN KEY (computer_id) REFERENCES computers (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_commands_computer_status ON agent_commands (computer_id, status, id)",
)

_MYSQL_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS computers (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      computer_uuid CHAR(36) NOT NULL,
      computer_name VARCHAR(128) NOT NULL,
      ip_address VARCHAR(64) NOT NULL DEFAULT '',
      mac_address VARCHAR(64) NOT NULL DEFAULT '',
      agent_version VARCHAR(32) NOT NULL DEFAULT '',
      active_username VARCHAR(128) NULL,
      status VARCHAR(24) NOT NULL DEFAULT 'OFFLINE',
      registered_at DATETIME(6) NOT NULL,
      last_seen_at DATETIME(6) NOT NULL,
      last_heartbeat_at DATETIME(6) NULL,
      updated_at DATETIME(6) NOT NULL,
      PRIMARY KEY (id),
      UNIQUE KEY uq_computers_uuid (computer_uuid),
      KEY idx_computers_status_heartbeat (status, last_heartbeat_at),
      KEY idx_computers_name (computer_name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS monitoring_events (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      event_uuid CHAR(36) NOT NULL,
      computer_id BIGINT UNSIGNED NOT NULL,
      event_type VARCHAR(48) NOT NULL,
      occurred_at DATETIME(6) NOT NULL,
      received_at DATETIME(6) NOT NULL,
      computer_username VARCHAR(128) NULL,
      software_name VARCHAR(255) NULL,
      software_version VARCHAR(128) NULL,
      software_install_date DATETIME(6) NULL,
      file_name VARCHAR(255) NULL,
      file_extension VARCHAR(32) NULL,
      file_size BIGINT UNSIGNED NULL,
      file_path VARCHAR(1024) NULL,
      PRIMARY KEY (id),
      UNIQUE KEY uq_monitoring_events_uuid (event_uuid),
      KEY idx_events_occurred (occurred_at DESC, id DESC),
      KEY idx_events_type_occurred (event_type, occurred_at DESC),
      KEY idx_events_computer_occurred (computer_id, occurred_at DESC),
      KEY idx_events_user_occurred (computer_username, occurred_at DESC),
      CONSTRAINT fk_events_computer
        FOREIGN KEY (computer_id) REFERENCES computers (id)
        ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS installed_software (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      computer_id BIGINT UNSIGNED NOT NULL,
      software_name VARCHAR(255) NOT NULL,
      software_version VARCHAR(128) NOT NULL DEFAULT '',
      installed_by_username VARCHAR(128) NULL,
      install_date DATETIME(6) NULL,
      first_detected_at DATETIME(6) NOT NULL,
      last_detected_at DATETIME(6) NOT NULL,
      is_installed TINYINT(1) NOT NULL DEFAULT 1,
      uninstalled_at DATETIME(6) NULL,
      PRIMARY KEY (id),
      UNIQUE KEY uq_installed_software_comp_name (computer_id, software_name),
      KEY idx_software_installed_detected (is_installed, last_detected_at DESC),
      KEY idx_software_name (software_name),
      CONSTRAINT fk_software_computer
        FOREIGN KEY (computer_id) REFERENCES computers (id)
        ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS file_activities (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      event_uuid CHAR(36) NOT NULL,
      computer_id BIGINT UNSIGNED NOT NULL,
      computer_username VARCHAR(128) NULL,
      file_name VARCHAR(255) NOT NULL,
      file_extension VARCHAR(32) NOT NULL DEFAULT '',
      file_size BIGINT UNSIGNED NOT NULL DEFAULT 0,
      file_path VARCHAR(1024) NOT NULL,
      detected_at DATETIME(6) NOT NULL,
      PRIMARY KEY (id),
      UNIQUE KEY uq_file_activities_event_uuid (event_uuid),
      KEY idx_file_detected (detected_at DESC, id DESC),
      KEY idx_file_computer_detected (computer_id, detected_at DESC),
      KEY idx_file_ext_detected (file_extension, detected_at DESC),
      KEY idx_file_user_detected (computer_username, detected_at DESC),
      CONSTRAINT fk_files_computer
        FOREIGN KEY (computer_id) REFERENCES computers (id)
        ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS user_sessions (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      computer_id BIGINT UNSIGNED NOT NULL,
      username VARCHAR(128) NOT NULL,
      login_event_uuid CHAR(36) NOT NULL,
      logout_event_uuid CHAR(36) NULL,
      logged_in_at DATETIME(6) NOT NULL,
      logged_out_at DATETIME(6) NULL,
      end_reason VARCHAR(32) NULL,
      is_active TINYINT(1) NOT NULL DEFAULT 1,
      PRIMARY KEY (id),
      UNIQUE KEY uq_user_sessions_login_uuid (login_event_uuid),
      KEY idx_sessions_active (is_active, logged_in_at DESC),
      KEY idx_sessions_computer_login (computer_id, logged_in_at DESC),
      KEY idx_sessions_user_login (username, logged_in_at DESC),
      CONSTRAINT fk_sessions_computer
        FOREIGN KEY (computer_id) REFERENCES computers (id)
        ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_commands (
      id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
      computer_id BIGINT UNSIGNED NOT NULL,
      command_type VARCHAR(64) NOT NULL,
      status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
      created_at DATETIME(6) NOT NULL,
      acknowledged_at DATETIME(6) NULL,
      PRIMARY KEY (id),
      KEY idx_commands_computer_status (computer_id, status, id),
      CONSTRAINT fk_commands_computer
        FOREIGN KEY (computer_id) REFERENCES computers (id)
        ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
    """,
)


def utc_now() -> datetime:
    """Return current UTC datetime (naive UTC for consistent storage)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_utc_datetime(value: datetime | str | None) -> datetime | None:
    """Parse an ISO-8601 string or datetime into naive UTC datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def format_iso_utc(value: datetime | str | None) -> str | None:
    """Format a naive-UTC datetime or stored string as ISO-8601 Z string."""
    if value is None:
        return None
    dt = parse_utc_datetime(value)
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


class DBConnection:
    """Thin uniform cursor wrapper around MySQL and SQLite connections."""

    def __init__(self, conn: Any, dialect: str) -> None:
        self._conn = conn
        self.dialect = dialect

    def _sql(self, query: str) -> str:
        return query.replace("?", "%s") if self.dialect == "mysql" else query

    def _params(self, params: Sequence[Any]) -> tuple[Any, ...]:
        if self.dialect == "sqlite":
            return tuple(
                v.strftime("%Y-%m-%d %H:%M:%S.%f") if isinstance(v, datetime) else v
                for v in params
            )
        return tuple(
            v.replace(tzinfo=None) if isinstance(v, datetime) and v.tzinfo is not None else v
            for v in params
        )

    def execute(self, query: str, params: Sequence[Any] = ()) -> Any:
        cursor = self._conn.cursor()
        cursor.execute(self._sql(query), self._params(params))
        return cursor

    def fetchone(self, query: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        cursor = self.execute(query, params)
        try:
            row = cursor.fetchone()
            if row is None:
                return None
            return dict(row)
        finally:
            cursor.close()

    def fetchall(self, query: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        cursor = self.execute(query, params)
        try:
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
        finally:
            cursor.close()

    def insert_and_get_id(self, query: str, params: Sequence[Any] = ()) -> int:
        cursor = self.execute(query, params)
        try:
            return int(cursor.lastrowid)
        finally:
            cursor.close()


class Database:
    """Manages connections and schema initialization for MySQL or SQLite."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self._lock = threading.RLock()
        self._sqlite_shared_conn: sqlite3.Connection | None = None

        if database_url.startswith("sqlite"):
            self.dialect = "sqlite"
            self._sqlite_path = self._parse_sqlite_path(database_url)
        elif database_url.startswith("mysql"):
            if pymysql is None:
                raise RuntimeError(
                    "PyMySQL is required for MySQL connections. Install requirements.txt."
                )
            self.dialect = "mysql"
            self._mysql_params = self._parse_mysql_url(database_url)
        else:
            raise ValueError(f"Unsupported database URL scheme: {database_url}")

    @staticmethod
    def _parse_sqlite_path(url: str) -> str:
        # Handle sqlite:///:memory: and sqlite:///path/to/file.db
        if url in ("sqlite:///:memory:", "sqlite://"):
            return ":memory:"
        if url.startswith("sqlite:///"):
            path_str = url[len("sqlite:///"):]
            if path_str != ":memory:":
                Path(path_str).parent.mkdir(parents=True, exist_ok=True)
            return path_str
        raise ValueError(f"Invalid SQLite URL: {url}")

    @staticmethod
    def _parse_mysql_url(url: str) -> dict[str, Any]:
        normalized = url.replace("mysql+pymysql://", "mysql://", 1)
        parsed = urlparse(normalized)
        return {
            "host": parsed.hostname or "127.0.0.1",
            "port": parsed.port or 3306,
            "user": unquote(parsed.username or "root"),
            "password": unquote(parsed.password or ""),
            "database": (parsed.path or "/monitorwatch").lstrip("/"),
            "charset": "utf8mb4",
            "cursorclass": DictCursor,
            "autocommit": False,
            "connect_timeout": 10,
        }

    def _open_sqlite(self) -> sqlite3.Connection:
        if self._sqlite_path == ":memory:":
            if self._sqlite_shared_conn is None:
                conn = sqlite3.connect(":memory:", check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys = ON")
                self._sqlite_shared_conn = conn
            return self._sqlite_shared_conn

        conn = sqlite3.connect(self._sqlite_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def initialize(self) -> None:
        """Create required tables and indexes if they do not exist."""
        with self.connection() as db:
            statements = (
                _SQLITE_SCHEMA_STATEMENTS
                if self.dialect == "sqlite"
                else _MYSQL_SCHEMA_STATEMENTS
            )
            for stmt in statements:
                cur = db.execute(stmt)
                cur.close()

    @contextmanager
    def connection(self) -> Iterator[DBConnection]:
        """Provide a transactional DBConnection."""
        if self.dialect == "sqlite":
            with self._lock:
                raw_conn = self._open_sqlite()
                db_conn = DBConnection(raw_conn, "sqlite")
                try:
                    yield db_conn
                    raw_conn.commit()
                except Exception:
                    raw_conn.rollback()
                    raise
                finally:
                    if self._sqlite_path != ":memory:":
                        raw_conn.close()
            return

        assert pymysql is not None
        raw_conn = pymysql.connect(**self._mysql_params)
        db_conn = DBConnection(raw_conn, "mysql")
        try:
            yield db_conn
            raw_conn.commit()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            raw_conn.close()

    def ping(self) -> bool:
        """Verify database connectivity."""
        try:
            with self.connection() as db:
                db.fetchone("SELECT 1 AS ok")
            return True
        except Exception:
            return False

    def close(self) -> None:
        """Close any held connection (used for in-memory SQLite teardown)."""
        with self._lock:
            if self._sqlite_shared_conn is not None:
                self._sqlite_shared_conn.close()
                self._sqlite_shared_conn = None
