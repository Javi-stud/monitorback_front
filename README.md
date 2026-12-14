# MonitorWatch Central Server (Backend, MySQL & Admin Dashboard)

Centralized FastAPI backend, MySQL 8.0 schema, and browser-based administrator dashboard for the **MonitorWatch** (`LabMonitorAgent`) Windows laboratory monitoring agents.

## Project Structure

```text
├── backend/
│   ├── app/
│   │   ├── routers/          # /api/health, /api/agent/*, /api/* dashboard & report routes
│   │   ├── auth.py           # X-Agent-Key and optional X-Admin-Key verification
│   │   ├── config.py         # Environment-based configuration
│   │   ├── db.py             # MySQL (PyMySQL) + SQLite test adapter
│   │   ├── deps.py           # FastAPI dependencies
│   │   ├── repositories.py   # SQL data access & dashboard queries
│   │   ├── schemas.py        # Pydantic v2 models aligned with LabMonitorAgent
│   │   └── services.py       # Registration, heartbeat, and idempotent event projection
│   ├── tests/                # Automated pytest test suite
│   ├── Dockerfile
│   ├── main.py               # FastAPI server + static frontend hosting
│   └── requirements.txt
├── frontend/
│   ├── assets/logo.svg
│   ├── css/styles.css
│   ├── js/                   # Modular vanilla ES6 dashboard UI
│   └── index.html
├── database/
│   └── schema.sql            # MySQL 8.0 InnoDB schema (utf8mb4_0900_ai_ci)
├── docker-compose.yml
├── .env.example
└── .env
```

## Quick Start with Docker (Recommended for Central Server)

1. Review `.env` and set a strong `AGENT_API_KEY` and MySQL passwords.
2. Start MySQL and the MonitorWatch server:

## do this:
1. Copy-Item .env.example .env
2. python -c "import secrets; print(secrets.token_hex(32))"
```bash
docker compose up -d --build
```

3. Open the Administrator Dashboard in a browser:
   - `http://<SERVER_IP>:8005`
   - Health check: `http://<SERVER_IP>:8005/api/health`
   - Interactive OpenAPI docs: `http://<SERVER_IP>:8005/docs`

## Connecting the Windows Agent (`CLUMS-AGENT`)

In `C:\ProgramData\MonitorWatch\Agent\appsettings.json` (or `appsettings.Development.json` when running locally):

```json
{
  "Backend": {
    "BaseUrl": "http://192.168.3.32:8005",
    "AgentApiKey": "dev-monitorwatch-agent-key"
  }
}
```

Ensure `AgentApiKey` matches `AGENT_API_KEY` in `.env`.

### Supported Agent Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Backend & database availability probe |
| `POST /api/agent/register` | Registers/updates PC metadata and returns `AgentConfig` (`heartbeat_interval_seconds`, `disconnection_timeout_seconds`, `latest_agent_version`, `computer_id`, `commands`) |
| `POST /api/agent/heartbeat` | Updates computer `ONLINE` state and `last_heartbeat_at` |
| `POST /api/agent/events` | Ingests batches of `STUDENT_LOGIN`, `STUDENT_LOGOUT`, `SOFTWARE_INSTALLED`, `SOFTWARE_UNINSTALLED`, `FILE_DETECTED`, `SYSTEM_SHUTDOWN`, and `SYSTEM_RESTART` events with `event_id` deduplication |

## Running the Frontend (Administrator Dashboard)

The frontend is a vanilla HTML/CSS/ES6 application located in `frontend/`—it does **not** require Node.js or a separate build step, and it is served directly by the FastAPI backend (`backend/main.py`). *(Do not open `frontend/index.html` via `file://`; it uses ES modules and relative `/api/*` requests.)*

### Option 1: Run Locally with SQLite (No Docker or MySQL Required)

1. Open PowerShell and navigate to the `backend` folder:

```powershell
cd backend
```

2. *(First time only)* Install Python dependencies if not already installed:

```powershell
pip install -r requirements.txt
```

3. Set `DATABASE_URL` to a local SQLite database and start the server:

```powershell
$env:DATABASE_URL="sqlite:///./monitorwatch_dev.db"
python main.py
```

4. Open the Administrator Dashboard in your browser:
   - `http://localhost:8005`
   - *(Optional)* If `ADMIN_API_KEY` is set in `.env`, enter that key in the unlock prompt when the dashboard loads.

### Option 2: Run with Docker & MySQL

1. From the project root, start the containers:

```bash
docker compose up -d --build
```

2. Open `http://localhost:8005` (or `http://<SERVER_IP>:8005` from another LAN computer).

## Local Development & Automated Tests

Run backend tests (uses isolated in-memory SQLite by default):

```powershell
cd backend
python -m pytest -v
```

## Running the Frontend (Administrator Dashboard)

    The frontend is a vanilla HTML/CSS/ES6 application located in `frontend/`—it does **not** require Node.js or a separate build step, and it is served directly by
    the FastAPI backend (`backend/main.py`). *(Do not open `frontend/index.html` via `file://`; it uses ES modules and relative `/api/*` requests.)*

    ### Option 1: Run Locally with SQLite (No Docker or MySQL Required)

    1. Open PowerShell and navigate to the `backend` folder:
       cd backend

    2. *(First time only)* Install Python dependencies if not already installed:
       pip install -r requirements.txt

    3. Set `DATABASE_URL` to a local SQLite database and start the server:
       $env:DATABASE_URL="sqlite:///./monitorwatch_dev.db"
       python main.py

    4. Open the Administrator Dashboard in your browser:
       - `http://localhost:8005`
       - *(Optional)* If `ADMIN_API_KEY` is set in `.env`, enter that key in the unlock prompt when the dashboard loads.

    ### Option 2: Run with Docker & MySQL

    1. From the project root, start the containers:
       docker compose up -d --build

    2. Open `http://localhost:8005` (or `http://<SERVER_IP>:8005` from another LAN computer).