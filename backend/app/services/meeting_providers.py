"""Official OAuth & REST integrations for Google Calendar, Google Meet, Microsoft Outlook, Microsoft Teams, and Zoom.

Never fabricates OAuth tokens, availability, or meeting URLs. When credentials are missing,
reports exact required environment variables and fails closed.
"""

import hashlib
import secrets
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import uuid4

import aiohttp
from config import settings
from cryptography.fernet import Fernet, InvalidToken


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    auth_url: str
    token_url: str
    scopes: tuple[str, ...]
    client_id_var: str
    client_secret_var: str
    redirect_uri_var: str
    notes: str


def _ms_tenant() -> str:
    return (settings.MICROSOFT_TENANT_ID or "common").strip() or "common"


def provider_specs() -> dict[str, ProviderSpec]:
    tenant = _ms_tenant()
    return {
        "google_calendar": ProviderSpec(
            id="google_calendar",
            label="Google Calendar",
            auth_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",
            scopes=(
                "https://www.googleapis.com/auth/calendar.events",
                "openid",
                "email",
            ),
            client_id_var="GOOGLE_CLIENT_ID",
            client_secret_var="GOOGLE_CLIENT_SECRET",
            redirect_uri_var="GOOGLE_REDIRECT_URI",
            notes="Creates/updates calendar events via Google Calendar API v3.",
        ),
        "google_meet": ProviderSpec(
            id="google_meet",
            label="Google Meet",
            auth_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",
            scopes=(
                "https://www.googleapis.com/auth/calendar.events",
                "openid",
                "email",
            ),
            client_id_var="GOOGLE_CLIENT_ID",
            client_secret_var="GOOGLE_CLIENT_SECRET",
            redirect_uri_var="GOOGLE_REDIRECT_URI",
            notes="Creates Google Calendar events with official Google Meet conferenceData links.",
        ),
        "outlook": ProviderSpec(
            id="outlook",
            label="Microsoft Outlook",
            auth_url=f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
            token_url=f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
            scopes=("Calendars.ReadWrite", "User.Read", "offline_access"),
            client_id_var="MICROSOFT_CLIENT_ID",
            client_secret_var="MICROSOFT_CLIENT_SECRET",
            redirect_uri_var="MICROSOFT_REDIRECT_URI",
            notes="Creates/updates Outlook calendar events via Microsoft Graph v1.0.",
        ),
        "microsoft_teams": ProviderSpec(
            id="microsoft_teams",
            label="Microsoft Teams",
            auth_url=f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
            token_url=f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
            scopes=(
                "Calendars.ReadWrite",
                "OnlineMeetings.ReadWrite",
                "User.Read",
                "offline_access",
            ),
            client_id_var="MICROSOFT_CLIENT_ID",
            client_secret_var="MICROSOFT_CLIENT_SECRET",
            redirect_uri_var="MICROSOFT_REDIRECT_URI",
            notes="Creates Outlook events with official Microsoft Teams onlineMeeting links.",
        ),
        "zoom": ProviderSpec(
            id="zoom",
            label="Zoom",
            auth_url="https://zoom.us/oauth/authorize",
            token_url="https://zoom.us/oauth/token",
            scopes=("meeting:write:meeting", "user:read:user"),
            client_id_var="ZOOM_CLIENT_ID",
            client_secret_var="ZOOM_CLIENT_SECRET",
            redirect_uri_var="ZOOM_REDIRECT_URI",
            notes="Creates/updates/deletes scheduled Zoom meetings via Zoom REST API v2.",
        ),
    }


def _env_value(name: str) -> str:
    return str(getattr(settings, name, "") or "").strip()


def missing_env_for(provider_id: str) -> list[str]:
    spec = provider_specs()[provider_id]
    missing = [
        var
        for var in (spec.client_id_var, spec.client_secret_var, spec.redirect_uri_var)
        if not _env_value(var)
    ]
    if not _env_value("MEETING_TOKEN_ENCRYPTION_KEY"):
        missing.append("MEETING_TOKEN_ENCRYPTION_KEY")
    return missing


def _fernet() -> Fernet:
    raw = _env_value("MEETING_TOKEN_ENCRYPTION_KEY")
    if not raw:
        raise RuntimeError("MEETING_TOKEN_ENCRYPTION_KEY is not configured.")
    key = raw.encode("utf-8")
    try:
        return Fernet(key)
    except ValueError:
        # Derive a deterministic 32-byte Fernet key only from an explicit non-empty secret.
        digest = hashlib.sha256(key).digest()
        return Fernet(urlsafe_b64encode(digest))


def encrypt_token(token: str) -> str:
    return _fernet().encrypt(token.encode("utf-8")).decode("utf-8")


def decrypt_token(token_encrypted: str) -> str:
    try:
        return _fernet().decrypt(token_encrypted.encode("utf-8")).decode("utf-8")
    except (InvalidToken, RuntimeError) as exc:
        raise RuntimeError("Stored provider token cannot be decrypted.") from exc


def hash_state(raw_state: str) -> str:
    return hashlib.sha256(raw_state.encode("utf-8")).hexdigest()


def build_authorize_url(provider_id: str) -> tuple[str, str]:
    """Return (authorize_url, raw_state) for an official OAuth 2.0 authorization code flow."""
    spec = provider_specs()[provider_id]
    missing = missing_env_for(provider_id)
    if missing:
        raise RuntimeError(f"Missing required configuration: {', '.join(missing)}")

    state = secrets.token_urlsafe(32)
    params = {
        "client_id": _env_value(spec.client_id_var),
        "redirect_uri": _env_value(spec.redirect_uri_var),
        "response_type": "code",
        "scope": " ".join(spec.scopes),
        "state": state,
    }
    if provider_id in ("google_calendar", "google_meet"):
        params["access_type"] = "offline"
        params["prompt"] = "consent"
    return f"{spec.auth_url}?{urlencode(params)}", state


async def exchange_code(provider_id: str, code: str) -> dict:
    """Exchange an OAuth authorization code for real tokens via the official token endpoint."""
    spec = provider_specs()[provider_id]
    missing = missing_env_for(provider_id)
    if missing:
        raise RuntimeError(f"Missing required configuration: {', '.join(missing)}")

    client_id = _env_value(spec.client_id_var)
    client_secret = _env_value(spec.client_secret_var)
    redirect_uri = _env_value(spec.redirect_uri_var)
    timeout = aiohttp.ClientTimeout(total=15)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        }
        headers = {"Accept": "application/json"}
        auth = None
        if provider_id == "zoom":
            auth = aiohttp.BasicAuth(client_id, client_secret)
        else:
            data["client_id"] = client_id
            data["client_secret"] = client_secret

        async with session.post(
            spec.token_url, data=data, headers=headers, auth=auth
        ) as resp:
            payload = await resp.json(content_type=None)
            if resp.status >= 400 or "access_token" not in payload:
                detail = (
                    payload.get("error_description")
                    or payload.get("error")
                    or f"HTTP {resp.status}"
                )
                raise RuntimeError(f"Token exchange failed: {str(detail)[:200]}")

        access_token = payload["access_token"]
        email = None
        try:
            email = await _fetch_account_email(session, provider_id, access_token)
        except Exception:
            email = None

        expires_in = int(payload.get("expires_in") or 3600)
        return {
            "access_token": access_token,
            "refresh_token": payload.get("refresh_token"),
            "expires_at": datetime.now(timezone.utc).replace(tzinfo=None)
            + timedelta(seconds=expires_in),
            "scope": str(payload.get("scope") or " ".join(spec.scopes))[:500],
            "account_email": email,
        }


async def _fetch_account_email(
    session: aiohttp.ClientSession, provider_id: str, access_token: str
) -> str | None:
    headers = {"Authorization": f"Bearer {access_token}"}
    if provider_id in ("google_calendar", "google_meet"):
        url = "https://openidconnect.googleapis.com/v1/userinfo"
        field = "email"
    elif provider_id in ("outlook", "microsoft_teams"):
        url = "https://graph.microsoft.com/v1.0/me?$select=mail,userPrincipalName"
        field = "mail"
    else:
        url = "https://api.zoom.us/v2/users/me"
        field = "email"
    async with session.get(url, headers=headers) as resp:
        if resp.status >= 400:
            return None
        data = await resp.json(content_type=None)
        return data.get(field) or data.get("userPrincipalName") or None


async def sync_create_event(
    provider_id: str,
    access_token: str,
    *,
    title: str,
    starts_at_iso: str,
    ends_at_iso: str,
    description: str | None,
    attendee_emails: list[str],
) -> dict:
    """Create a real calendar/video event via the official provider API.

    Returns ``{"event_id": str, "meeting_url": str | None}``.
    """
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    timeout = aiohttp.ClientTimeout(total=15)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        if provider_id in ("google_calendar", "google_meet"):
            body: dict = {
                "summary": title,
                "description": description or "",
                "start": {"dateTime": starts_at_iso, "timeZone": "UTC"},
                "end": {"dateTime": ends_at_iso, "timeZone": "UTC"},
                "attendees": [{"email": e} for e in attendee_emails if e],
            }
            url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
            if provider_id == "google_meet":
                body["conferenceData"] = {
                    "createRequest": {
                        "requestId": str(uuid4()),
                        "conferenceSolutionKey": {"type": "hangoutsMeet"},
                    }
                }
                url += "?conferenceDataVersion=1"
            async with session.post(url, json=body, headers=headers) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    raise RuntimeError(f"Google API HTTP {resp.status}")
                meet_url = data.get("hangoutLink")
                return {"event_id": str(data["id"]), "meeting_url": meet_url}

        if provider_id in ("outlook", "microsoft_teams"):
            body = {
                "subject": title,
                "body": {"contentType": "Text", "content": description or ""},
                "start": {"dateTime": starts_at_iso.rstrip("Z"), "timeZone": "UTC"},
                "end": {"dateTime": ends_at_iso.rstrip("Z"), "timeZone": "UTC"},
                "attendees": [
                    {"emailAddress": {"address": e}, "type": "required"}
                    for e in attendee_emails
                    if e
                ],
            }
            if provider_id == "microsoft_teams":
                body["isOnlineMeeting"] = True
                body["onlineMeetingProvider"] = "teamsForBusiness"
            async with session.post(
                "https://graph.microsoft.com/v1.0/me/events", json=body, headers=headers
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    raise RuntimeError(f"Microsoft Graph HTTP {resp.status}")
                meet_url = (data.get("onlineMeeting") or {}).get("joinUrl") or data.get(
                    "webLink"
                )
                return {"event_id": str(data["id"]), "meeting_url": meet_url}

        if provider_id == "zoom":
            start_dt = datetime.fromisoformat(starts_at_iso.replace("Z", "+00:00"))
            end_dt = datetime.fromisoformat(ends_at_iso.replace("Z", "+00:00"))
            duration_min = max(15, int((end_dt - start_dt).total_seconds() // 60))
            body = {
                "topic": title,
                "type": 2,
                "start_time": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "duration": duration_min,
                "timezone": "UTC",
                "agenda": (description or "")[:1500],
            }
            async with session.post(
                "https://api.zoom.us/v2/users/me/meetings", json=body, headers=headers
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    raise RuntimeError(f"Zoom API HTTP {resp.status}")
                return {
                    "event_id": str(data["id"]),
                    "meeting_url": data.get("join_url"),
                }

    raise RuntimeError(f"Unsupported provider: {provider_id}")
