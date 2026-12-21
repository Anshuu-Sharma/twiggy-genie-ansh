import httpx
from fastapi.testclient import TestClient

import store
from server import app


def test_voice_auth_limits_and_transcript(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(store, "DB", str(tmp_path / "voice.sqlite"))
    store.init()
    client = TestClient(app)
    assert client.post("/api/voice/transcribe", content=b"x").status_code == 401
    t = client.post("/api/eval/token", json={}).json()["token"]
    headers = {"Authorization": "Bearer " + t, "Content-Type": "audio/wav"}
    assert (
        client.post("/api/voice/transcribe", headers=headers, content=b"").status_code
        == 400
    )
    assert (
        client.post(
            "/api/voice/transcribe",
            headers=headers | {"Content-Type": "text/plain"},
            content=b"x",
        ).status_code
        == 415
    )
    assert (
        client.post(
            "/api/voice/transcribe",
            headers=headers,
            content=b"x" * (2 * 1024 * 1024 + 1),
        ).status_code
        == 413
    )
    monkeypatch.setenv("GENIE_MODEL", "off")
    assert (
        client.post("/api/voice/transcribe", headers=headers, content=b"x").status_code
        == 503
    )
    monkeypatch.setenv("GENIE_MODEL", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "test-fixture")

    async def mock_post(self, url, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"candidates": [{"content": {"parts": [{"text": "order paneer"}]}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    assert client.post(
        "/api/voice/transcribe", headers=headers, content=b"x"
    ).json() == {"transcript": "order paneer"}
    assert client.get("/api/cart", headers=headers).json()["total"] == 0

    attempts = []

    async def busy_then_ready(self, url, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            return httpx.Response(503, request=httpx.Request("POST", url))
        return await mock_post(self, url, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", busy_then_ready)
    assert (
        client.post("/api/voice/transcribe", headers=headers, content=b"x").json()[
            "transcript"
        ]
        == "order paneer"
    )
    assert len(attempts) == 2
