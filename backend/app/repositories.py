"""Data access repository for MonitorWatch Server."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .db import DBConnection, format_iso_utc, parse_utc_datetime, utc_now


def _like_pattern(term: str) -> str:
    escaped = (
        term.strip()
        .replace("!", "!!")
        .replace("%", "!%")
        .replace("_", "!_")
    )
    return f"%{escaped}%"


def _build_where(conditions: list[str]) -> str:
    return f"WHERE {' AND '.join(conditions)}" if conditions else ""


def _compute_effective_status(
    raw_status: str,
    last_heartbeat_at: datetime | str | None,
    timeout_seconds: int,
    now: datetime,
) -> str:
    if raw_status != "ONLINE":
        return "OFFLINE"
    hb = parse_utc_datetime(last_heartbeat_at)
    if hb is None:
        return "OFFLINE"
    if (now - hb).total_seconds() > timeout_seconds:
        return "OFFLINE"
    return "ONLINE"


class MonitoringRepository:
    """Encapsulates SQL queries for computers, events, software, files, and sessions."""

    def __init__(self, db: DBConnection, disconnection_timeout_seconds: int) -> None:
        self.db = db
        self.disconnection_timeout_seconds = disconnection_timeout_seconds

    # ------------------------------------------------------------------
    # Computers & Agent Lifecycle
    # ------------------------------------------------------------------

    def upsert_computer_registration(
        self,
        *,
        computer_uuid: str,
        computer_name: str,
        ip_address: str,
        mac_address: str,
        agent_version: str,
        now: datetime,
    ) -> int:
        existing = self.db.fetchone(
            "SELECT id FROM computers WHERE computer_uuid = ?",
            (computer_uuid,),
        )
        if existing:
            computer_id = int(existing["id"])
            self.db.execute(
                """
                UPDATE computers
                SET computer_name = ?,
                    ip_address = ?,
                    mac_address = ?,
                    agent_version = ?,
                    status = 'ONLINE',
                    last_seen_at = ?,
                    last_heartbeat_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    computer_name,
                    ip_address,
                    mac_address,
                    agent_version,
                    now,
                    now,
                    now,
                    computer_id,
                ),
            ).close()
            return computer_id

        return self.db.insert_and_get_id(
            """
            INSERT INTO computers (
                computer_uuid, computer_name, ip_address, mac_address,
                agent_version, active_username, status,
                registered_at, last_seen_at, last_heartbeat_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, NULL, 'ONLINE', ?, ?, ?, ?)
            """,
            (
                computer_uuid,
                computer_name,
                ip_address,
                mac_address,
                agent_version,
                now,
                now,
                now,
                now,
            ),
        )

    def get_computer_by_uuid(self, computer_uuid: str) -> dict[str, Any] | None:
        return self.db.fetchone(
            "SELECT * FROM computers WHERE computer_uuid = ?",
            (computer_uuid,),
        )

    def get_computer_by_id(self, computer_id: int) -> dict[str, Any] | None:
        return self.db.fetchone(
            "SELECT * FROM computers WHERE id = ?",
            (computer_id,),
        )

    def record_heartbeat(
        self, *, computer_id: int, agent_version: str, now: datetime
    ) -> None:
        self.db.execute(
            """
            UPDATE computers
            SET agent_version = ?,
                status = 'ONLINE',
                last_seen_at = ?,
                last_heartbeat_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (agent_version, now, now, now, computer_id),
        ).close()

    def get_pending_commands(self, computer_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            """
            SELECT id, command_type AS type
            FROM agent_commands
            WHERE computer_id = ? AND status = 'PENDING'
            ORDER BY id ASC
            """,
            (computer_id,),
        )
        return [{"id": int(r["id"]), "type": r["type"]} for r in rows]

    # ------------------------------------------------------------------
    # Event Ingestion & Projections
    # ------------------------------------------------------------------

    def event_exists(self, event_uuid: str) -> bool:
        row = self.db.fetchone(
            "SELECT id FROM monitoring_events WHERE event_uuid = ?",
            (event_uuid,),
        )
        return row is not None

    def insert_monitoring_event(
        self,
        *,
        event_uuid: str,
        computer_id: int,
        event_type: str,
        occurred_at: datetime,
        received_at: datetime,
        computer_username: str | None,
        software_name: str | None,
        software_version: str | None,
        software_install_date: datetime | None,
        file_name: str | None,
        file_extension: str | None,
        file_size: int | None,
        file_path: str | None,
    ) -> int:
        return self.db.insert_and_get_id(
            """
            INSERT INTO monitoring_events (
                event_uuid, computer_id, event_type, occurred_at, received_at,
                computer_username, software_name, software_version, software_install_date,
                file_name, file_extension, file_size, file_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_uuid,
                computer_id,
                event_type,
                occurred_at,
                received_at,
                computer_username,
                software_name,
                software_version,
                software_install_date,
                file_name,
                file_extension,
                file_size,
                file_path,
            ),
        )

    def upsert_software_installed(
        self,
        *,
        computer_id: int,
        software_name: str,
        software_version: str,
        installed_by_username: str | None,
        install_date: datetime | None,
        occurred_at: datetime,
    ) -> None:
        existing = self.db.fetchone(
            """
            SELECT id FROM installed_software
            WHERE computer_id = ? AND software_name = ?
            """,
            (computer_id, software_name),
        )
        if existing:
            self.db.execute(
                """
                UPDATE installed_software
                SET software_version = ?,
                    installed_by_username = COALESCE(?, installed_by_username),
                    install_date = COALESCE(?, install_date),
                    last_detected_at = ?,
                    is_installed = 1,
                    uninstalled_at = NULL
                WHERE id = ?
                """,
                (
                    software_version,
                    installed_by_username,
                    install_date,
                    occurred_at,
                    int(existing["id"]),
                ),
            ).close()
            return

        self.db.insert_and_get_id(
            """
            INSERT INTO installed_software (
                computer_id, software_name, software_version, installed_by_username,
                install_date, first_detected_at, last_detected_at, is_installed, uninstalled_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, NULL)
            """,
            (
                computer_id,
                software_name,
                software_version,
                installed_by_username,
                install_date,
                occurred_at,
                occurred_at,
            ),
        )

    def mark_software_uninstalled(
        self,
        *,
        computer_id: int,
        software_name: str,
        software_version: str,
        installed_by_username: str | None,
        occurred_at: datetime,
    ) -> None:
        existing = self.db.fetchone(
            """
            SELECT id FROM installed_software
            WHERE computer_id = ? AND software_name = ?
            """,
            (computer_id, software_name),
        )
        if existing:
            self.db.execute(
                """
                UPDATE installed_software
                SET is_installed = 0,
                    uninstalled_at = ?,
                    last_detected_at = ?
                WHERE id = ?
                """,
                (occurred_at, occurred_at, int(existing["id"])),
            ).close()
            return

        # Record historical uninstall even if the initial install predated agent baseline.
        self.db.insert_and_get_id(
            """
            INSERT INTO installed_software (
                computer_id, software_name, software_version, installed_by_username,
                install_date, first_detected_at, last_detected_at, is_installed, uninstalled_at
            ) VALUES (?, ?, ?, ?, NULL, ?, ?, 0, ?)
            """,
            (
                computer_id,
                software_name,
                software_version,
                installed_by_username,
                occurred_at,
                occurred_at,
                occurred_at,
            ),
        )

    def insert_file_activity(
        self,
        *,
        event_uuid: str,
        computer_id: int,
        computer_username: str | None,
        file_name: str,
        file_extension: str,
        file_size: int,
        file_path: str,
        detected_at: datetime,
    ) -> None:
        existing = self.db.fetchone(
            "SELECT id FROM file_activities WHERE event_uuid = ?",
            (event_uuid,),
        )
        if existing:
            return
        self.db.insert_and_get_id(
            """
            INSERT INTO file_activities (
                event_uuid, computer_id, computer_username, file_name,
                file_extension, file_size, file_path, detected_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_uuid,
                computer_id,
                computer_username,
                file_name,
                file_extension,
                file_size,
                file_path,
                detected_at,
            ),
        )

    def open_user_session(
        self,
        *,
        computer_id: int,
        username: str,
        login_event_uuid: str,
        logged_in_at: datetime,
        now: datetime,
    ) -> None:
        # Close any stale active sessions on this computer before opening a new one.
        self.db.execute(
            """
            UPDATE user_sessions
            SET is_active = 0,
                logged_out_at = COALESCE(logged_out_at, ?),
                end_reason = COALESCE(end_reason, 'SUPERSEDED')
            WHERE computer_id = ? AND is_active = 1
            """,
            (logged_in_at, computer_id),
        ).close()

        self.db.insert_and_get_id(
            """
            INSERT INTO user_sessions (
                computer_id, username, login_event_uuid, logout_event_uuid,
                logged_in_at, logged_out_at, end_reason, is_active
            ) VALUES (?, ?, ?, NULL, ?, NULL, NULL, 1)
            """,
            (computer_id, username, login_event_uuid, logged_in_at),
        )

        self.db.execute(
            """
            UPDATE computers
            SET active_username = ?,
                last_seen_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (username, now, now, computer_id),
        ).close()

    def close_user_sessions(
        self,
        *,
        computer_id: int,
        logout_event_uuid: str,
        logged_out_at: datetime,
        end_reason: str,
        mark_computer_offline: bool,
        now: datetime,
        username: str | None = None,
    ) -> None:
        if username:
            self.db.execute(
                """
                UPDATE user_sessions
                SET is_active = 0,
                    logout_event_uuid = ?,
                    logged_out_at = ?,
                    end_reason = ?
                WHERE computer_id = ? AND is_active = 1 AND username = ?
                """,
                (logout_event_uuid, logged_out_at, end_reason, computer_id, username),
            ).close()
        else:
            self.db.execute(
                """
                UPDATE user_sessions
                SET is_active = 0,
                    logout_event_uuid = ?,
                    logged_out_at = ?,
                    end_reason = ?
                WHERE computer_id = ? AND is_active = 1
                """,
                (logout_event_uuid, logged_out_at, end_reason, computer_id),
            ).close()

        if mark_computer_offline:
            self.db.execute(
                """
                UPDATE computers
                SET active_username = NULL,
                    status = 'OFFLINE',
                    last_seen_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, now, computer_id),
            ).close()
        else:
            self.db.execute(
                """
                UPDATE computers
                SET active_username = NULL,
                    last_seen_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, now, computer_id),
            ).close()

    def touch_computer_last_seen(self, *, computer_id: int, now: datetime) -> None:
        self.db.execute(
            "UPDATE computers SET last_seen_at = ?, updated_at = ? WHERE id = ?",
            (now, now, computer_id),
        ).close()

    # ------------------------------------------------------------------
    # Dashboard Queries
    # ------------------------------------------------------------------

    def _serialize_computer_row(self, row: dict[str, Any], now: datetime) -> dict[str, Any]:
        effective_status = _compute_effective_status(
            row["status"],
            row["last_heartbeat_at"],
            self.disconnection_timeout_seconds,
            now,
        )
        return {
            "id": int(row["id"]),
            "computer_uuid": row["computer_uuid"],
            "computer_name": row["computer_name"],
            "ip_address": row["ip_address"],
            "mac_address": row["mac_address"],
            "agent_version": row["agent_version"],
            "active_username": row["active_username"] if effective_status == "ONLINE" else None,
            "status": effective_status,
            "raw_status": row["status"],
            "registered_at": format_iso_utc(row["registered_at"]) or "",
            "last_seen_at": format_iso_utc(row["last_seen_at"]) or "",
            "last_heartbeat_at": format_iso_utc(row["last_heartbeat_at"]),
            "installed_software_count": int(row.get("installed_software_count") or 0),
            "file_event_count": int(row.get("file_event_count") or 0),
            "total_event_count": int(row.get("total_event_count") or 0),
        }

    def list_computers(
        self,
        *,
        search: str | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        now = utc_now()
        conditions: list[str] = []
        params: list[Any] = []

        if search and search.strip():
            pat = _like_pattern(search)
            conditions.append(
                "(c.computer_name LIKE ? ESCAPE '!' OR c.ip_address LIKE ? ESCAPE '!' "
                "OR c.mac_address LIKE ? ESCAPE '!' OR c.computer_uuid LIKE ? ESCAPE '!' "
                "OR COALESCE(c.active_username, '') LIKE ? ESCAPE '!')"
            )
            params.extend([pat, pat, pat, pat, pat])

        where_sql = _build_where(conditions)
        rows = self.db.fetchall(
            f"""
            SELECT c.*,
                (SELECT COUNT(*) FROM installed_software s WHERE s.computer_id = c.id AND s.is_installed = 1) AS installed_software_count,
                (SELECT COUNT(*) FROM file_activities f WHERE f.computer_id = c.id) AS file_event_count,
                (SELECT COUNT(*) FROM monitoring_events e WHERE e.computer_id = c.id) AS total_event_count
            FROM computers c
            {where_sql}
            ORDER BY c.computer_name ASC, c.id ASC
            """,
            params,
        )

        serialized = [self._serialize_computer_row(r, now) for r in rows]
        if status and status.upper() in ("ONLINE", "OFFLINE"):
            target = status.upper()
            serialized = [c for c in serialized if c["status"] == target]

        total = len(serialized)
        return serialized[offset : offset + limit], total

    def get_computer_detail(self, computer_id: int) -> dict[str, Any] | None:
        now = utc_now()
        row = self.db.fetchone(
            """
            SELECT c.*,
                (SELECT COUNT(*) FROM installed_software s WHERE s.computer_id = c.id AND s.is_installed = 1) AS installed_software_count,
                (SELECT COUNT(*) FROM file_activities f WHERE f.computer_id = c.id) AS file_event_count,
                (SELECT COUNT(*) FROM monitoring_events e WHERE e.computer_id = c.id) AS total_event_count
            FROM computers c
            WHERE c.id = ?
            """,
            (computer_id,),
        )
        if not row:
            return None

        computer = self._serialize_computer_row(row, now)
        software, _ = self.list_software(computer_id=computer_id, status="all", limit=100, offset=0)
        files, _ = self.list_files(computer_id=computer_id, limit=50, offset=0)
        events, _ = self.list_events(computer_id=computer_id, limit=50, offset=0)
        sessions, _ = self.list_sessions(computer_id=computer_id, limit=30, offset=0)
        return {
            "computer": computer,
            "installed_software": software,
            "recent_files": files,
            "recent_events": events,
            "recent_sessions": sessions,
        }

    def list_software(
        self,
        *,
        search: str | None = None,
        computer_id: int | None = None,
        status: str = "all",
        username: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions: list[str] = []
        params: list[Any] = []

        if status == "installed":
            conditions.append("e.event_type = 'SOFTWARE_INSTALLED'")
        elif status == "uninstalled":
            conditions.append("e.event_type = 'SOFTWARE_UNINSTALLED'")
        else:
            conditions.append("e.event_type IN ('SOFTWARE_INSTALLED', 'SOFTWARE_UNINSTALLED')")

        if computer_id is not None:
            conditions.append("e.computer_id = ?")
            params.append(computer_id)

        if username and username.strip():
            conditions.append("COALESCE(e.computer_username, '') LIKE ? ESCAPE '!'")
            params.append(_like_pattern(username))

        if search and search.strip():
            pat = _like_pattern(search)
            conditions.append(
                "(COALESCE(e.software_name, '') LIKE ? ESCAPE '!' OR COALESCE(e.software_version, '') LIKE ? ESCAPE '!' "
                "OR c.computer_name LIKE ? ESCAPE '!' OR COALESCE(e.computer_username, '') LIKE ? ESCAPE '!')"
            )
            params.extend([pat, pat, pat, pat])

        where_sql = _build_where(conditions)
        count_row = self.db.fetchone(
            f"""
            SELECT COUNT(*) AS cnt
            FROM monitoring_events e
            JOIN computers c ON c.id = e.computer_id
            {where_sql}
            """,
            params,
        )
        total = int(count_row["cnt"]) if count_row else 0

        rows = self.db.fetchall(
            f"""
            SELECT e.*, c.computer_uuid, c.computer_name
            FROM monitoring_events e
            JOIN computers c ON c.id = e.computer_id
            {where_sql}
            ORDER BY e.occurred_at DESC, e.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )

        items = [
            {
                "id": int(r["id"]),
                "computer_id": int(r["computer_id"]),
                "computer_uuid": r["computer_uuid"],
                "computer_name": r["computer_name"],
                "software_name": r["software_name"] or "",
                "software_version": r["software_version"] or "",
                "installed_by_username": r["computer_username"],
                "install_date": format_iso_utc(r["software_install_date"]),
                "first_detected_at": format_iso_utc(r["occurred_at"]) or "",
                "last_detected_at": format_iso_utc(r["occurred_at"]) or "",
                "is_installed": r["event_type"] == "SOFTWARE_INSTALLED",
                "event_type": r["event_type"],
                "uninstalled_at": (
                    format_iso_utc(r["occurred_at"])
                    if r["event_type"] == "SOFTWARE_UNINSTALLED"
                    else None
                ),
            }
            for r in rows
        ]
        return items, total

    def list_files(
        self,
        *,
        search: str | None = None,
        computer_id: int | None = None,
        extension: str | None = None,
        username: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions: list[str] = []
        params: list[Any] = []

        if computer_id is not None:
            conditions.append("f.computer_id = ?")
            params.append(computer_id)
        if extension and extension.strip():
            ext = extension.strip().lower()
            if not ext.startswith("."):
                ext = f".{ext}"
            conditions.append("f.file_extension = ?")
            params.append(ext)
        if username and username.strip():
            conditions.append("COALESCE(f.computer_username, '') LIKE ? ESCAPE '!'")
            params.append(_like_pattern(username))
        if date_from is not None:
            conditions.append("f.detected_at >= ?")
            params.append(date_from)
        if date_to is not None:
            conditions.append("f.detected_at <= ?")
            params.append(date_to)
        if search and search.strip():
            pat = _like_pattern(search)
            conditions.append(
                "(f.file_name LIKE ? ESCAPE '!' OR f.file_path LIKE ? ESCAPE '!' "
                "OR c.computer_name LIKE ? ESCAPE '!' OR COALESCE(f.computer_username, '') LIKE ? ESCAPE '!')"
            )
            params.extend([pat, pat, pat, pat])

        where_sql = _build_where(conditions)
        count_row = self.db.fetchone(
            f"""
            SELECT COUNT(*) AS cnt
            FROM file_activities f
            JOIN computers c ON c.id = f.computer_id
            {where_sql}
            """,
            params,
        )
        total = int(count_row["cnt"]) if count_row else 0

        rows = self.db.fetchall(
            f"""
            SELECT f.*, c.computer_uuid, c.computer_name
            FROM file_activities f
            JOIN computers c ON c.id = f.computer_id
            {where_sql}
            ORDER BY f.detected_at DESC, f.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )

        items = [
            {
                "id": int(r["id"]),
                "event_uuid": r["event_uuid"],
                "computer_id": int(r["computer_id"]),
                "computer_uuid": r["computer_uuid"],
                "computer_name": r["computer_name"],
                "computer_username": r["computer_username"],
                "file_name": r["file_name"],
                "file_extension": r["file_extension"],
                "file_size": int(r["file_size"]),
                "file_path": r["file_path"],
                "detected_at": format_iso_utc(r["detected_at"]) or "",
            }
            for r in rows
        ]
        return items, total

    def list_events(
        self,
        *,
        search: str | None = None,
        computer_id: int | None = None,
        event_type: str | None = None,
        username: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        conditions: list[str] = []
        params: list[Any] = []

        if computer_id is not None:
            conditions.append("e.computer_id = ?")
            params.append(computer_id)
        if event_type and event_type.strip():
            conditions.append("e.event_type = ?")
            params.append(event_type.strip().upper())
        if username and username.strip():
            conditions.append("COALESCE(e.computer_username, '') LIKE ? ESCAPE '!'")
            params.append(_like_pattern(username))
        if date_from is not None:
            conditions.append("e.occurred_at >= ?")
            params.append(date_from)
        if date_to is not None:
            conditions.append("e.occurred_at <= ?")
            params.append(date_to)
        if search and search.strip():
            pat = _like_pattern(search)
            conditions.append(
                "(e.event_type LIKE ? ESCAPE '!' OR c.computer_name LIKE ? ESCAPE '!' "
                "OR COALESCE(e.computer_username, '') LIKE ? ESCAPE '!' "
                "OR COALESCE(e.software_name, '') LIKE ? ESCAPE '!' "
                "OR COALESCE(e.file_name, '') LIKE ? ESCAPE '!' "
                "OR COALESCE(e.file_path, '') LIKE ? ESCAPE '!')"
            )
            params.extend([pat, pat, pat, pat, pat, pat])

        where_sql = _build_where(conditions)
        count_row = self.db.fetchone(
            f"""
            SELECT COUNT(*) AS cnt
            FROM monitoring_events e
            JOIN computers c ON c.id = e.computer_id
            {where_sql}
            """,
            params,
        )
        total = int(count_row["cnt"]) if count_row else 0

        rows = self.db.fetchall(
            f"""
            SELECT e.*, c.computer_uuid, c.computer_name
            FROM monitoring_events e
            JOIN computers c ON c.id = e.computer_id
            {where_sql}
            ORDER BY e.occurred_at DESC, e.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )

        items = [self._serialize_event_row(r) for r in rows]
        return items, total

    @staticmethod
    def _serialize_event_row(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": int(r["id"]),
            "event_uuid": r["event_uuid"],
            "computer_id": int(r["computer_id"]),
            "computer_uuid": r["computer_uuid"],
            "computer_name": r["computer_name"],
            "event_type": r["event_type"],
            "occurred_at": format_iso_utc(r["occurred_at"]) or "",
            "received_at": format_iso_utc(r["received_at"]) or "",
            "computer_username": r["computer_username"],
            "software_name": r["software_name"],
            "software_version": r["software_version"],
            "software_install_date": format_iso_utc(r["software_install_date"]),
            "file_name": r["file_name"],
            "file_extension": r["file_extension"],
            "file_size": int(r["file_size"]) if r["file_size"] is not None else None,
            "file_path": r["file_path"],
        }

    def list_sessions(
        self,
        *,
        search: str | None = None,
        computer_id: int | None = None,
        active_only: bool = False,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        now = utc_now()
        conditions: list[str] = []
        params: list[Any] = []

        if computer_id is not None:
            conditions.append("us.computer_id = ?")
            params.append(computer_id)
        if active_only:
            conditions.append("us.is_active = 1")
        if date_from is not None:
            conditions.append("us.logged_in_at >= ?")
            params.append(date_from)
        if date_to is not None:
            conditions.append("us.logged_in_at <= ?")
            params.append(date_to)
        if search and search.strip():
            pat = _like_pattern(search)
            conditions.append("(us.username LIKE ? ESCAPE '!' OR c.computer_name LIKE ? ESCAPE '!')")
            params.extend([pat, pat])

        where_sql = _build_where(conditions)
        count_row = self.db.fetchone(
            f"""
            SELECT COUNT(*) AS cnt
            FROM user_sessions us
            JOIN computers c ON c.id = us.computer_id
            {where_sql}
            """,
            params,
        )
        total = int(count_row["cnt"]) if count_row else 0

        rows = self.db.fetchall(
            f"""
            SELECT us.*, c.computer_uuid, c.computer_name
            FROM user_sessions us
            JOIN computers c ON c.id = us.computer_id
            {where_sql}
            ORDER BY us.logged_in_at DESC, us.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )

        items: list[dict[str, Any]] = []
        for r in rows:
            logged_in = parse_utc_datetime(r["logged_in_at"])
            logged_out = parse_utc_datetime(r["logged_out_at"])
            duration: int | None = None
            if logged_in is not None:
                end_dt = logged_out if logged_out is not None else now
                duration = max(0, int((end_dt - logged_in).total_seconds()))

            items.append(
                {
                    "id": int(r["id"]),
                    "computer_id": int(r["computer_id"]),
                    "computer_uuid": r["computer_uuid"],
                    "computer_name": r["computer_name"],
                    "username": r["username"],
                    "logged_in_at": format_iso_utc(r["logged_in_at"]) or "",
                    "logged_out_at": format_iso_utc(r["logged_out_at"]),
                    "end_reason": r["end_reason"],
                    "is_active": bool(r["is_active"]),
                    "duration_seconds": duration,
                }
            )
        return items, total

    def get_dashboard_summary(self) -> dict[str, Any]:
        now = utc_now()
        cutoff_24h = now - timedelta(hours=24)

        computers, total_computers = self.list_computers(limit=500, offset=0)
        online_computers = sum(1 for c in computers if c["status"] == "ONLINE")
        offline_computers = total_computers - online_computers
        active_sessions = sum(1 for c in computers if c["active_username"])

        sw_installed_row = self.db.fetchone(
            "SELECT COUNT(*) AS cnt FROM installed_software WHERE is_installed = 1"
        )
        sw_events_row = self.db.fetchone(
            """
            SELECT COUNT(*) AS cnt FROM monitoring_events
            WHERE event_type IN ('SOFTWARE_INSTALLED', 'SOFTWARE_UNINSTALLED')
              AND occurred_at >= ?
            """,
            (cutoff_24h,),
        )
        file_events_row = self.db.fetchone(
            "SELECT COUNT(*) AS cnt FROM file_activities WHERE detected_at >= ?",
            (cutoff_24h,),
        )
        total_events_row = self.db.fetchone(
            "SELECT COUNT(*) AS cnt FROM monitoring_events"
        )

        breakdown_rows = self.db.fetchall(
            """
            SELECT event_type, COUNT(*) AS cnt
            FROM monitoring_events
            GROUP BY event_type
            ORDER BY cnt DESC
            """
        )
        ext_rows = self.db.fetchall(
            """
            SELECT COALESCE(NULLIF(file_extension, ''), '(none)') AS extension, COUNT(*) AS cnt
            FROM file_activities
            GROUP BY extension
            ORDER BY cnt DESC
            LIMIT 6
            """
        )
        file_name_rows = self.db.fetchall(
            """
            SELECT COALESCE(NULLIF(file_name, ''), '(unknown)') AS name, COUNT(*) AS cnt
            FROM file_activities
            GROUP BY name
            ORDER BY cnt DESC, name ASC
            LIMIT 6
            """
        )

        recent_events, _ = self.list_events(limit=15, offset=0)

        return {
            "total_computers": total_computers,
            "online_computers": online_computers,
            "offline_computers": offline_computers,
            "active_sessions": active_sessions,
            "installed_software_total": int(sw_installed_row["cnt"]) if sw_installed_row else 0,
            "software_events_24h": int(sw_events_row["cnt"]) if sw_events_row else 0,
            "file_events_24h": int(file_events_row["cnt"]) if file_events_row else 0,
            "total_events": int(total_events_row["cnt"]) if total_events_row else 0,
            "disconnection_timeout_seconds": self.disconnection_timeout_seconds,
            "event_breakdown": {r["event_type"]: int(r["cnt"]) for r in breakdown_rows},
            "top_file_extensions": [
                {"extension": r["extension"], "count": int(r["cnt"])} for r in ext_rows
            ],
            "top_file_names": [
                {"file_name": r["name"], "count": int(r["cnt"])} for r in file_name_rows
            ],
            "computers": computers,
            "recent_events": recent_events,
        }

    def build_activity_report(
        self,
        *,
        computer_id: int | None = None,
        event_type: str | None = None,
        username: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 1000,
    ) -> dict[str, Any]:
        events, total = self.list_events(
            computer_id=computer_id,
            event_type=event_type,
            username=username,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=0,
        )

        by_type: dict[str, int] = {}
        by_comp_map: dict[int, dict[str, Any]] = {}
        for ev in events:
            et = ev["event_type"]
            by_type[et] = by_type.get(et, 0) + 1

            cid = ev["computer_id"]
            if cid not in by_comp_map:
                by_comp_map[cid] = {
                    "computer_id": cid,
                    "computer_name": ev["computer_name"],
                    "computer_uuid": ev["computer_uuid"],
                    "event_count": 0,
                }
            by_comp_map[cid]["event_count"] += 1

        by_computer = sorted(
            by_comp_map.values(),
            key=lambda x: (-x["event_count"], x["computer_name"]),
        )

        return {
            "generated_at": format_iso_utc(utc_now()) or "",
            "filters": {
                "computer_id": computer_id,
                "event_type": event_type,
                "username": username,
                "date_from": format_iso_utc(date_from),
                "date_to": format_iso_utc(date_to),
            },
            "total_events": total,
            "by_event_type": by_type,
            "by_computer": by_computer,
            "events": events,
        }
