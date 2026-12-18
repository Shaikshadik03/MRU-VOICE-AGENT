"""Shared pytest fixtures for backend API and Playwright E2E tests."""

import pathlib
import socket
import threading
import time
from typing import Iterator

from fastapi.testclient import TestClient
import httpx
import pytest
import uvicorn

from backend.config import Settings
from backend.database import SQLiteRepository
from backend.gemini_client import GeminiClient
from backend.main import create_app


@pytest.fixture()
def test_settings(tmp_path: pathlib.Path) -> Settings:
    """Isolated settings backed by temporary SQLite storage."""
    return Settings(
        gemini_api_key="test-secret-gemini-key-12345",
        gemini_model="gemini-4-hydrogen",
        demo_mode=False,
        admin_token="super-secret-admin-token",
        database_backend="sqlite",
        sqlite_path=str(tmp_path / "test_mru.db"),
        max_history_turns=3,
    )


@pytest.fixture()
def make_client(test_settings: Settings):
    """Factory returning a TestClient with an optional mock httpx transport."""

    def _factory(
        *,
        settings_override: Settings | None = None,
        handler=None,
    ) -> TestClient:
        cfg = settings_override or test_settings
        repo = SQLiteRepository(cfg.sqlite_path)
        http_client = (
            httpx.AsyncClient(transport=httpx.MockTransport(handler))
            if handler is not None
            else None
        )
        gemini = GeminiClient(cfg, http_client=http_client)
        app = create_app(settings=cfg, repository=repo, gemini_client=gemini)
        return TestClient(app)

    return _factory


@pytest.fixture()
def live_server(tmp_path: pathlib.Path) -> Iterator[str]:
    """Start a real local uvicorn server in demo mode for Playwright E2E verification."""
    cfg = Settings(
        gemini_api_key="",
        gemini_model="gemini-4-hydrogen",
        demo_mode=True,
        admin_token="e2e-admin-secret",
        database_backend="sqlite",
        sqlite_path=str(tmp_path / "e2e_mru.db"),
        max_history_turns=3,
    )
    repo = SQLiteRepository(cfg.sqlite_path)
    app = create_app(settings=cfg, repository=repo, gemini_client=GeminiClient(cfg))

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            res = httpx.get(f"{base_url}/api/health", timeout=0.5)
            if res.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
