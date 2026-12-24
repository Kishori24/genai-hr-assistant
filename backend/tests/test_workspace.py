import asyncio
import json

import pytest
from app.main import app
from app.routes import workspace as workspace_routes
from app.routes.workspace import ChatLimiter
from fastapi import HTTPException
from fastapi.testclient import TestClient

client = TestClient(app)


def _auth_headers(email: str = "chat-user@example.com") -> dict[str, str]:
    client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Chat User",
            "password": "password123",
        },
    )
    token = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "password123",
        },
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_chat_limiter_enforces_rate_and_concurrency_and_cleans_up(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(workspace_routes.time, "monotonic", lambda: now[0])

    limiter = ChatLimiter(
        max_requests=2,
        window_seconds=10.0,
        max_concurrent=1,
        max_tracked_users=2,
        cleanup_interval_seconds=1.0,
    )

    limiter.acquire("u1")
    with pytest.raises(HTTPException) as exc:
        limiter.acquire("u1")
    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "2"

    limiter.release("u1")
    limiter.acquire("u1")
    limiter.release("u1")
    with pytest.raises(HTTPException) as exc:
        limiter.acquire("u1")
    assert exc.value.status_code == 429

    # Distinct user still allowed up to max_tracked_users.
    limiter.acquire("u2")
    with pytest.raises(HTTPException) as exc:
        limiter.acquire("u3")
    assert exc.value.status_code == 503

    # After u2 finishes and window expires, stale entries are pruned.
    limiter.release("u2")
    now[0] += 11.0
    limiter.acquire("u3")
    assert set(limiter._users.keys()) == {"u3"}
    limiter.release("u3")
    now[0] += 11.0
    with limiter._lock:
        limiter._cleanup(now[0], force=True)
    assert limiter._users == {}


def test_chat_stream_releases_slot_on_success_and_error(monkeypatch):
    limiter = ChatLimiter(max_requests=5, window_seconds=60.0, max_concurrent=1)
    monkeypatch.setattr(workspace_routes, "chat_limiter", limiter)

    class _FakePart:
        def __init__(self, text: str):
            class _Delta:
                def __init__(self, content: str):
                    self.content = content

            class _Choice:
                def __init__(self, content: str):
                    self.delta = _Delta(content)

            self.choices = [_Choice(text)]

    class _FakeStream:
        def __init__(self, fail: bool = False):
            self.fail = fail

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def __aiter__(self):
            self._emitted = False
            return self

        async def __anext__(self):
            if self.fail:
                raise RuntimeError("boom")
            if self._emitted:
                raise StopAsyncIteration
            self._emitted = True
            return _FakePart("Hello")

    should_fail = [False]

    class _FakeCompletions:
        async def create(self, **kwargs):
            return _FakeStream(fail=should_fail[0])

    class _FakeChat:
        completions = _FakeCompletions()

    class _FakeOpenAI:
        chat = _FakeChat()

    monkeypatch.setattr(workspace_routes.llm_service, "provider", "openai")
    monkeypatch.setattr(workspace_routes.llm_service, "openai_client", _FakeOpenAI())

    headers = _auth_headers()
    payload = {"messages": [{"role": "user", "content": "Hi"}]}

    ok = client.post("/api/v1/workspace/chat", headers=headers, json=payload)
    assert ok.status_code == 200
    events = [json.loads(line) for line in ok.text.splitlines() if line.strip()]
    assert events == [{"text": "Hello"}, {"done": True}]
    assert all(state.active == 0 for state in limiter._users.values())

    should_fail[0] = True
    err = client.post("/api/v1/workspace/chat", headers=headers, json=payload)
    assert err.status_code == 200
    events = [json.loads(line) for line in err.text.splitlines() if line.strip()]
    assert "error" in events[-1]
    assert all(state.active == 0 for state in limiter._users.values())


def test_chat_guarded_response_releases_on_cancel_before_iteration():
    limiter = ChatLimiter(max_requests=5, window_seconds=60.0, max_concurrent=1)
    limiter.acquire("u-cancel")
    released = False
    started_generator = False

    def release_once():
        nonlocal released
        if not released:
            released = True
            limiter.release("u-cancel")

    async def never_iterated():
        nonlocal started_generator
        started_generator = True
        yield "never"

    response = workspace_routes._GuardedStreamingResponse(
        never_iterated(), on_close=release_once
    )

    async def run():
        disconnect = asyncio.Event()

        async def fake_send(_message):
            disconnect.set()
            raise asyncio.CancelledError()

        async def fake_receive():
            await disconnect.wait()
            return {"type": "http.disconnect"}

        await asyncio.wait_for(
            response({"type": "http"}, fake_receive, fake_send),
            timeout=2.0,
        )

    asyncio.run(run())
    assert released is True
    assert started_generator is False
    assert all(state.active == 0 for state in limiter._users.values())


def test_read_tool_contract():
    tools = workspace_routes._read_tools()
    assert {t["function"]["name"] for t in tools} == {
        "operations_brief",
        "company_policy",
        "leave_overview",
    }
    for t in tools:
        name = t["function"]["name"]
        for raw in ("{}", "", "null"):
            assert workspace_routes._tool_event(name, raw) == {"tool": name}
        with pytest.raises(ValueError):
            workspace_routes._tool_event(name, '{"organization_id":"other"}')
    with pytest.raises(ValueError):
        workspace_routes._tool_event("approve_leave", "{}")
