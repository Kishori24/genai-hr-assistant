import secrets

import pytest
from app.routes.workspace import _tool_event
from app.services.ai_providers import LOCAL_URL, compatible_client
from config import Settings
from pydantic import ValidationError


def test_no_production_local_or_untrusted_provider():
    for env in ("staging", "production"):
        with pytest.raises(ValidationError, match="development launcher"):
            Settings(
                _env_file=None,
                LLM_PROVIDER="local",
                ENVIRONMENT=env,
                LOCAL_AI_TOKEN=secrets.token_hex(),
            )
    for url in (
        "http://example.test",
        "https://localhost:1234",
        "https://user:pwd@example.test",
    ):
        with pytest.raises(ValidationError, match="enterprise HTTPS"):
            Settings(_env_file=None, LLM_PROVIDER="enterprise", ENTERPRISE_AI_URL=url)


async def test_provider_isolation(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.invalid")
    token = secrets.token_urlsafe(40)
    config = Settings(
        _env_file=None,
        LLM_PROVIDER="local",
        LOCAL_AI_TOKEN=token,
        ENVIRONMENT="development",
        OPENAI_API_KEY=secrets.token_hex(),
    )
    async with compatible_client(config) as client:
        assert str(client.base_url).rstrip("/") == LOCAL_URL
        assert client.api_key == token
    config.LLM_PROVIDER = "gemini"
    config.GEMINI_API_KEY = ""
    assert compatible_client(config) is None


@pytest.mark.parametrize(
    "name,args",
    [
        ("shell", "{}"),
        ("read_file", "{}"),
        ("invite", "{}"),
        ("operations_brief", '{"org_id":"other"}'),
        ("company_policy", '{"url":"http://example.test"}'),
        ("leave_overview", "[]"),
    ],
)
def test_no_model_control_over_scope_or_side_effects(name, args):
    with pytest.raises(ValueError):
        _tool_event(name, args)
