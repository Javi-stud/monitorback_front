"""HTTP-level FastAPI TestClient tests for MonitorWatch Central Server."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.db import Database
from main import create_app


def test_http_end_to_end_agent_dashboard_and_frontend(test_settings) -> None:
    db = Database("sqlite:///:memory:")
    app = create_app(settings=test_settings, database=db)

    with TestClient(app) as client:
        # Health probe
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        # Frontend static serving
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "MonitorWatch" in root_resp.text
        assert client.get("/js/app.js").status_code == 200
        assert client.get("/css/styles.css").status_code == 200
        assert client.get("/assets/logo.svg").status_code == 200

        # Unauthorized agent request rejected
        pc_uuid = str(uuid.uuid4())
        bad_reg = client.post(
            "/api/agent/register",
            json={"computer_uuid": pc_uuid, "computer_name": "LAB-PC-HTTP"},
        )
        assert bad_reg.status_code == 401

        headers = {"X-Agent-Key": test_settings.agent_api_key}
        reg = client.post(
            "/api/agent/register",
            headers=headers,
            json={
                "computer_uuid": pc_uuid,
                "computer_name": "LAB-PC-HTTP",
                "ip_address": "192.168.3.150",
                "mac_address": "11-22-33-44-55-66",
                "agent_version": "1.0.0",
            },
        )
        assert reg.status_code == 200
        assert reg.json()["heartbeat_interval_seconds"] == 30

        hb = client.post(
            "/api/agent/heartbeat",
            headers=headers,
            json={"computer_uuid": pc_uuid, "agent_version": "1.0.0"},
        )
        assert hb.status_code == 200
        assert hb.json()["status"] == "ok"

        ev = client.post(
            "/api/agent/events",
            headers=headers,
            json={
                "computer_uuid": pc_uuid,
                "events": [
                    {
                        "event_id": str(uuid.uuid4()),
                        "type": "FILE_DETECTED",
                        "occurred_at": datetime.now(timezone.utc).isoformat(),
                        "computer_username": "student_http",
                        "file_name": "setup.msi",
                        "file_extension": ".msi",
                        "file_size": 51200,
                        "file_path": "C:\\Users\\student_http\\Downloads\\setup.msi",
                    }
                ],
            },
        )
        assert ev.status_code == 200
        assert ev.json()["accepted"] == 1

        summary = client.get("/api/dashboard/summary")
        assert summary.status_code == 200
        assert summary.json()["total_computers"] == 1
        assert summary.json()["file_events_24h"] == 1
        assert summary.json()["top_file_names"] == [{"file_name": "setup.msi", "count": 1}]

        csv_resp = client.get("/api/reports/activity?format=csv")
        assert csv_resp.status_code == 200
        assert "setup.msi" in csv_resp.text
