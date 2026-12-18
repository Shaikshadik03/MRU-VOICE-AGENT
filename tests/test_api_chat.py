"""Tests for Gemini AI proxy, model validation, error handling, and history bounds."""

import json

import httpx

from backend.config import Settings


def test_chat_success_sends_key_in_header_and_bounds_history(make_client, test_settings):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "MRU offers B.Tech CSE and AI & ML programs."}]
                        },
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    with make_client(handler=handler) as client:
        # max_history_turns=3 -> max 6 prior messages retained in payload
        long_history = [
            {"role": "user" if i % 2 == 0 else "model", "text": f"Turn message {i}"}
            for i in range(12)
        ]
        res = client.post(
            "/api/chat",
            json={
                "session_id": "call-session-1001",
                "message": "What B.Tech branches are offered?",
                "history": long_history,
                "model": "gemini-4-hydrogen",
            },
        )

    assert res.status_code == 200
    data = res.json()
    assert data["reply"] == "MRU offers B.Tech CSE and AI & ML programs."
    assert data["model"] == "gemini-4-hydrogen"
    assert data["demo_mode"] is False

    # API key must be sent in header, never query string, and never leaked back.
    assert "key=" not in captured["url"]
    assert captured["headers"].get("x-goog-api-key") == test_settings.gemini_api_key
    assert test_settings.gemini_api_key not in res.text

    # Grounded KB and bounded history (6 prior + 1 new user message = 7)
    contents = captured["body"]["contents"]
    assert len(contents) == 7
    assert contents[0]["role"] == "user"
    assert contents[-1]["parts"][0]["text"] == "What B.Tech branches are offered?"
    system_text = captured["body"]["system_instruction"]["parts"][0]["text"]
    assert "mallareddyuniversity.ac.in" in system_text


def test_chat_rejects_unsupported_legacy_model(make_client):
    with make_client() as client:
        res = client.post(
            "/api/chat",
            json={
                "session_id": "call-session-1002",
                "message": "Hello",
                "model": "gemini-1.5-flash",
            },
        )
    assert res.status_code == 400
    assert "Unsupported model" in res.json()["detail"]


def test_chat_invalid_upstream_credentials_redacts_secret(make_client, test_settings):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"message": f"API key {test_settings.gemini_api_key} invalid"}},
        )

    with make_client(handler=handler) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "call-session-1003", "message": "Tell me about MBA"},
        )

    assert res.status_code == 502
    assert test_settings.gemini_api_key not in res.text
    assert "credentials were rejected" in res.json()["detail"].lower()


def test_chat_malformed_upstream_candidates_handled_safely(make_client):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": []})

    with make_client(handler=handler) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "call-session-1004", "message": "Tell me about fees"},
        )

    assert res.status_code == 502
    assert "no response candidates" in res.json()["detail"].lower()


def test_chat_safety_block_handled_gracefully(make_client):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]},
        )

    with make_client(handler=handler) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "call-session-1005", "message": "Hello"},
        )

    assert res.status_code == 400
    assert "safety" in res.json()["detail"].lower()


def test_chat_timeout_maps_to_504(make_client):
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with make_client(handler=handler) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "call-session-1006", "message": "Hello"},
        )

    assert res.status_code == 504
    assert "timed out" in res.json()["detail"].lower()


def test_chat_missing_key_without_demo_mode_returns_503(make_client, tmp_path):
    cfg = Settings(
        gemini_api_key="",
        demo_mode=False,
        sqlite_path=str(tmp_path / "nokey.db"),
    )
    with make_client(settings_override=cfg) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "call-session-1007", "message": "Hello"},
        )

    assert res.status_code == 503
    assert "not configured" in res.json()["detail"].lower()


def test_chat_demo_mode_returns_verified_kb_guidance(make_client, tmp_path):
    cfg = Settings(
        gemini_api_key="",
        demo_mode=True,
        sqlite_path=str(tmp_path / "demo.db"),
    )
    with make_client(settings_override=cfg) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "call-session-1008", "message": "What are the B.Tech fees?"},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["demo_mode"] is True
    assert "mallareddyuniversity.ac.in" in body["reply"]
    assert "1,00,000" not in body["reply"]


def test_knowledge_endpoint_excludes_unverified_hardcoded_claims(make_client):
    with make_client() as client:
        res = client.get("/api/knowledge")

    assert res.status_code == 200
    kb = res.json()
    assert kb["official_website"] == "https://www.mallareddyuniversity.ac.in"
    assert "+91-94971-94971" in kb["official_contacts"]["phones"]
    assert "1,00,000" not in res.text
    assert "14 LPA" not in res.text
