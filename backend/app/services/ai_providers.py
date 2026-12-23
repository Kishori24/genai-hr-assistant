"""Backend-owned provider selection. Never accept provider configuration from chat."""

import httpx
from openai import AsyncOpenAI

COMPATIBLE = {
    "groq": "GROQ_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "enterprise": "ENTERPRISE_AI_KEY",
    "local": "LOCAL_AI_TOKEN",
}
LOCAL_URL = "http://127.0.0.1:18081/v1"


async def _isolate_headers(request):
    # SDK defaults can inherit cloud organization and project IDs from the host.
    for name in ("OpenAI-Organization", "OpenAI-Project", "OpenAI-Beta"):
        request.headers.pop(name, None)


def compatible_client(config):
    provider = config.LLM_PROVIDER.lower()
    key = (
        getattr(config, COMPATIBLE[provider], None) if provider in COMPATIBLE else None
    )
    if not key:
        return None
    if provider == "openai":
        return AsyncOpenAI(api_key=key, max_retries=0, timeout=45)
    endpoint = {
        "groq": "https://api.groq.com/openai/v1",
        "local": LOCAL_URL,
        "enterprise": config.ENTERPRISE_AI_URL,
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    }[provider]
    client = httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        event_hooks={"request": [_isolate_headers]},
    )
    return AsyncOpenAI(
        api_key=key,
        base_url=endpoint,
        http_client=client,
        timeout=90 if provider == "local" else 45,
        max_retries=0,
    )
