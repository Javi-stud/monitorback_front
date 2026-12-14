"""FastAPI entrypoint for MonitorWatch Central Server."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.db import Database
from app.routers import agent, dashboard, health


def create_app(
    settings: Settings | None = None,
    database: Database | None = None,
) -> FastAPI:
    """Build and configure the MonitorWatch FastAPI application."""
    resolved_settings = settings or get_settings()
    resolved_db = database or Database(resolved_settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.database.initialize()
        yield
        app.state.database.close()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="1.0.0",
        description="Centralized laboratory monitoring server for MonitorWatch agents.",
        lifespan=lifespan,
    )
    app.state.database = resolved_db
    app.dependency_overrides[get_settings] = lambda: resolved_settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(agent.router)
    app.include_router(dashboard.router)

    frontend_dir: Path = resolved_settings.frontend_dir
    if frontend_dir.is_dir():
        for subdir in ("css", "js", "assets"):
            target = frontend_dir / subdir
            if target.is_dir():
                app.mount(f"/{subdir}", StaticFiles(directory=str(target)), name=subdir)

        index_file = frontend_dir / "index.html"
        if index_file.is_file():
            @app.get("/", include_in_schema=False)
            def serve_dashboard() -> FileResponse:
                return FileResponse(str(index_file))

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run("main:app", host=cfg.host, port=cfg.port, reload=False)
