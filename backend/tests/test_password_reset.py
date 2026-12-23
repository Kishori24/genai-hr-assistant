import json
import logging
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from app.main import app
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.routes import auth as auth_routes
from app.services import email_service
from config import Settings, settings
from database import get_db
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect


@contextmanager
def _test_session():
    gen = app.dependency_overrides[get_db]()
    db = next(gen)
    try:
        yield db
    finally:
        gen.close()


def _register_and_login(
    client, email="resetuser@example.com", password="initial_password_123"
):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Reset User", "password": password},
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    return reg.json(), login.json()


def _extract_token_from_url(reset_url: str) -> str:
    parsed = urlparse(reset_url)
    assert parsed.query == ""
    params = parse_qs(parsed.fragment)
    assert "reset-password" in params
    return params["reset-password"][0]


@pytest.fixture(autouse=True)
def reset_limiters():
    auth_routes.forgot_ip_limiter.reset()
    auth_routes.forgot_email_limiter.reset()
    auth_routes.reset_ip_limiter.reset()
    yield
    auth_routes.forgot_ip_limiter.reset()
    auth_routes.forgot_email_limiter.reset()
    auth_routes.reset_ip_limiter.reset()


@pytest.fixture
def configured_email(monkeypatch):
    monkeypatch.setattr(
        settings, "FRONTEND_URL", "https://genai-hr-assistant-web.vercel.app"
    )
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "test-key-not-real")
    monkeypatch.setattr(settings, "EMAIL_FROM", "noreply@example.com")
    monkeypatch.setattr(settings, "PASSWORD_RESET_TOKEN_EXPIRE_MINUTES", 30)


def test_forgot_password_unconfigured_returns_503_without_enumeration(
    client, monkeypatch
):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "EMAIL_FROM", "")
    monkeypatch.setattr(settings, "SMTP_USERNAME", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "")

    _register_and_login(client, "known@example.com")

    known_res = client.post(
        "/api/v1/auth/forgot-password", json={"email": "known@example.com"}
    )
    unknown_res = client.post(
        "/api/v1/auth/forgot-password", json={"email": "unknown@example.com"}
    )

    assert known_res.status_code == 503
    assert unknown_res.status_code == 503
    assert known_res.json() == unknown_res.json()
    assert "not configured" in known_res.json()["detail"].lower()

    with _test_session() as db:
        assert db.query(PasswordResetToken).count() == 0


def test_forgot_password_unknown_and_inactive_no_enumeration(client, configured_email):
    _register_and_login(client, "inactive@example.com")
    with _test_session() as db:
        user = db.query(User).filter_by(email="inactive@example.com").first()
        user.is_active = False
        db.commit()

    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        unknown_res = client.post(
            "/api/v1/auth/forgot-password", json={"email": "nobody@example.com"}
        )
        inactive_res = client.post(
            "/api/v1/auth/forgot-password", json={"email": "inactive@example.com"}
        )

    assert unknown_res.status_code == 200
    assert inactive_res.status_code == 200
    assert unknown_res.json() == inactive_res.json()
    assert unknown_res.json()["message"] == auth_routes.GENERIC_FORGOT_PASSWORD_MESSAGE
    send_mock.assert_not_called()

    with _test_session() as db:
        assert db.query(PasswordResetToken).count() == 0


def test_forgot_password_uses_fixed_origin_fragment_hashes_token_and_avoids_logging(
    client, configured_email, caplog
):
    _register_and_login(client, "alice@example.com")
    caplog.set_level(logging.DEBUG)

    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        res = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "  ALICE@Example.COM "},
            headers={
                "Origin": "https://evil.example.com",
                "Referer": "https://evil.example.com/phish",
                "Host": "evil.example.com",
            },
        )

    assert res.status_code == 200
    assert res.json()["message"] == auth_routes.GENERIC_FORGOT_PASSWORD_MESSAGE
    send_mock.assert_called_once()
    to_email, reset_url, expires_minutes = send_mock.call_args.args
    assert to_email == "alice@example.com"
    assert expires_minutes == 30
    assert reset_url.startswith(
        "https://genai-hr-assistant-web.vercel.app/#reset-password="
    )
    assert "evil.example.com" not in reset_url

    raw_token = _extract_token_from_url(reset_url)
    assert raw_token not in caplog.text
    assert reset_url not in caplog.text

    with _test_session() as db:
        row = db.query(PasswordResetToken).one()
        assert row.purpose == "password_reset"
        assert row.token_hash == auth_routes.hash_reset_token(raw_token)
        assert row.token_hash != raw_token
        assert row.used_at is None


def test_reset_password_updates_password_revokes_jwts_and_prevents_replay(
    client, configured_email, caplog
):
    _, login_data = _register_and_login(client, "bob@example.com", "old_password_123")
    old_access = login_data["access_token"]
    old_refresh = login_data["refresh_token"]
    caplog.set_level(logging.DEBUG)

    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        client.post("/api/v1/auth/forgot-password", json={"email": "bob@example.com"})
    raw_token = _extract_token_from_url(send_mock.call_args.args[1])

    reset_res = client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw_token, "new_password": "new_strong_password_456"},
    )
    assert reset_res.status_code == 200
    assert raw_token not in caplog.text

    # Existing access and refresh tokens are revoked via token_version.
    assert (
        client.get(
            "/api/v1/candidates/profile/me",
            headers={"Authorization": f"Bearer {old_access}"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": old_refresh},
        ).status_code
        == 401
    )

    # Old password fails, new password succeeds.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "bob@example.com", "password": "old_password_123"},
        ).status_code
        == 401
    )
    new_login = client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": "new_strong_password_456"},
    )
    assert new_login.status_code == 200

    # Replay is rejected.
    replay = client.post(
        "/api/v1/auth/reset-password",
        json={"token": raw_token, "new_password": "another_password_789"},
    )
    assert replay.status_code == 400


def test_reset_password_expired_and_wrong_purpose_rejected(client, configured_email):
    _register_and_login(client, "expiry@example.com")
    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        client.post(
            "/api/v1/auth/forgot-password", json={"email": "expiry@example.com"}
        )
    expired_token = _extract_token_from_url(send_mock.call_args.args[1])

    with _test_session() as db:
        row = db.query(PasswordResetToken).one()
        row.expires_at = auth_routes._utcnow_naive() - timedelta(minutes=1)
        db.commit()

    res = client.post(
        "/api/v1/auth/reset-password",
        json={"token": expired_token, "new_password": "new_password_123"},
    )
    assert res.status_code == 400

    # Wrong purpose token rejected even if unexpired.
    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        client.post(
            "/api/v1/auth/forgot-password", json={"email": "expiry@example.com"}
        )
    wrong_purpose_token = _extract_token_from_url(send_mock.call_args.args[1])

    with _test_session() as db:
        row = (
            db.query(PasswordResetToken)
            .filter_by(token_hash=auth_routes.hash_reset_token(wrong_purpose_token))
            .one()
        )
        row.purpose = "email_verification"
        db.commit()

    res2 = client.post(
        "/api/v1/auth/reset-password",
        json={"token": wrong_purpose_token, "new_password": "new_password_123"},
    )
    assert res2.status_code == 400


def test_reset_token_invalidated_by_change_password_logout_and_new_request(
    client, configured_email
):
    _, login_data = _register_and_login(
        client, "carol@example.com", "start_password_123"
    )
    access_token = login_data["access_token"]

    # 1. Requesting a new reset token invalidates the first one.
    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        client.post("/api/v1/auth/forgot-password", json={"email": "carol@example.com"})
    first_token = _extract_token_from_url(send_mock.call_args.args[1])

    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        client.post("/api/v1/auth/forgot-password", json={"email": "carol@example.com"})
    second_token = _extract_token_from_url(send_mock.call_args.args[1])

    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": first_token, "new_password": "changed_pass_123"},
        ).status_code
        == 400
    )

    # 2. Password change invalidates the outstanding second token.
    change = client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {access_token}"},
        json={
            "old_password": "start_password_123",
            "new_password": "manual_change_123",
        },
    )
    assert change.status_code == 200
    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": second_token, "new_password": "after_change_123"},
        ).status_code
        == 400
    )

    # 3. Logout bumps token_version and invalidates a newly issued token.
    new_login = client.post(
        "/api/v1/auth/login",
        json={"email": "carol@example.com", "password": "manual_change_123"},
    ).json()
    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        client.post("/api/v1/auth/forgot-password", json={"email": "carol@example.com"})
    third_token = _extract_token_from_url(send_mock.call_args.args[1])

    assert (
        client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {new_login['access_token']}"},
        ).status_code
        == 200
    )

    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": third_token, "new_password": "after_logout_123"},
        ).status_code
        == 400
    )


def test_reset_password_invalid_passwords_do_not_consume_token(
    client, configured_email
):
    _register_and_login(client, "pw@example.com")
    with patch.object(auth_routes, "send_password_reset_email") as send_mock:
        client.post("/api/v1/auth/forgot-password", json={"email": "pw@example.com"})
    raw_token = _extract_token_from_url(send_mock.call_args.args[1])

    # Too short
    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_token, "new_password": "short"},
        ).status_code
        == 422
    )

    # Over 72 UTF-8 bytes
    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_token, "new_password": "é" * 37},
        ).status_code
        == 422
    )

    # Token is still valid after rejected password attempts.
    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": raw_token, "new_password": "valid_new_password_123"},
        ).status_code
        == 200
    )


def test_reset_password_atomic_concurrent_replay(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(
        settings, "FRONTEND_URL", "https://genai-hr-assistant-web.vercel.app"
    )
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "test-key-not-real")
    monkeypatch.setattr(settings, "EMAIL_FROM", "noreply@example.com")
    monkeypatch.setattr(settings, "PASSWORD_RESET_TOKEN_EXPIRE_MINUTES", 30)

    db_file = tmp_path / "race.db"
    race_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    RaceSession = sessionmaker(autocommit=False, autoflush=False, bind=race_engine)
    from database import Base

    Base.metadata.create_all(bind=race_engine)

    def override_race_db():
        db = RaceSession()
        try:
            yield db
        finally:
            db.close()

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_race_db
    try:
        race_client = TestClient(app)
        _register_and_login(race_client, "race@example.com")
        with patch.object(auth_routes, "send_password_reset_email") as send_mock:
            race_client.post(
                "/api/v1/auth/forgot-password", json={"email": "race@example.com"}
            )
        raw_token = _extract_token_from_url(send_mock.call_args.args[1])

        def attempt(pw: str) -> int:
            return race_client.post(
                "/api/v1/auth/reset-password",
                json={"token": raw_token, "new_password": pw},
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(
                pool.map(attempt, ["concurrent_pass_111", "concurrent_pass_222"])
            )

        assert results == [200, 400]
    finally:
        if previous_override is not None:
            app.dependency_overrides[get_db] = previous_override
        else:
            app.dependency_overrides.pop(get_db, None)
        race_engine.dispose()


def test_change_password_stale_version_cannot_overwrite_reset(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(
        settings, "FRONTEND_URL", "https://genai-hr-assistant-web.vercel.app"
    )
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "test-key-not-real")
    monkeypatch.setattr(settings, "EMAIL_FROM", "noreply@example.com")
    monkeypatch.setattr(settings, "PASSWORD_RESET_TOKEN_EXPIRE_MINUTES", 30)

    db_file = tmp_path / "change_vs_reset.db"
    race_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    RaceSession = sessionmaker(autocommit=False, autoflush=False, bind=race_engine)
    from database import Base

    Base.metadata.create_all(bind=race_engine)

    def override_race_db():
        db = RaceSession()
        try:
            yield db
        finally:
            db.close()

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_race_db
    try:
        race_client = TestClient(app)
        _, login_data = _register_and_login(
            race_client, "stalechange@example.com", "initial_password_123"
        )
        old_access = login_data["access_token"]

        with patch.object(auth_routes, "send_password_reset_email") as send_mock:
            race_client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "stalechange@example.com"},
            )
        raw_token = _extract_token_from_url(send_mock.call_args.args[1])

        real_hash_password = auth_routes.hash_password
        interleaved = {"reset_status": None, "fresh_reset_token": None}

        def hash_with_interleaved_reset(password: str) -> str:
            if password == "stale_change_password_456":

                def run_reset():
                    with TestClient(app) as reset_client:
                        res = reset_client.post(
                            "/api/v1/auth/reset-password",
                            json={
                                "token": raw_token,
                                "new_password": "winning_reset_password_789",
                            },
                        )
                        interleaved["reset_status"] = res.status_code
                        with patch.object(
                            auth_routes, "send_password_reset_email"
                        ) as mock2:
                            reset_client.post(
                                "/api/v1/auth/forgot-password",
                                json={"email": "stalechange@example.com"},
                            )
                        interleaved["fresh_reset_token"] = _extract_token_from_url(
                            mock2.call_args.args[1]
                        )

                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(run_reset).result()
            return real_hash_password(password)

        with patch.object(
            auth_routes, "hash_password", side_effect=hash_with_interleaved_reset
        ):
            change_res = race_client.post(
                "/api/v1/auth/change-password",
                headers={"Authorization": f"Bearer {old_access}"},
                json={
                    "old_password": "initial_password_123",
                    "new_password": "stale_change_password_456",
                },
            )

        assert interleaved["reset_status"] == 200
        assert change_res.status_code == 401
        assert change_res.headers.get("www-authenticate") == "Bearer"

        # Reset password wins; neither old nor stale change password works.
        assert (
            race_client.post(
                "/api/v1/auth/login",
                json={
                    "email": "stalechange@example.com",
                    "password": "winning_reset_password_789",
                },
            ).status_code
            == 200
        )
        assert (
            race_client.post(
                "/api/v1/auth/login",
                json={
                    "email": "stalechange@example.com",
                    "password": "stale_change_password_456",
                },
            ).status_code
            == 401
        )
        assert (
            race_client.post(
                "/api/v1/auth/login",
                json={
                    "email": "stalechange@example.com",
                    "password": "initial_password_123",
                },
            ).status_code
            == 401
        )

        with RaceSession() as db:
            user = db.query(User).filter_by(email="stalechange@example.com").one()
            assert user.token_version == 1
            fresh_row = (
                db.query(PasswordResetToken)
                .filter_by(
                    token_hash=auth_routes.hash_reset_token(
                        interleaved["fresh_reset_token"]
                    )
                )
                .one()
            )
            assert fresh_row.used_at is None
    finally:
        if previous_override is not None:
            app.dependency_overrides[get_db] = previous_override
        else:
            app.dependency_overrides.pop(get_db, None)
        race_engine.dispose()


def test_forgot_and_reset_rate_limiting(client, configured_email):
    with patch.object(auth_routes, "send_password_reset_email"):
        for _ in range(3):
            assert (
                client.post(
                    "/api/v1/auth/forgot-password",
                    json={"email": "throttle@example.com"},
                ).status_code
                == 200
            )
        limited = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "throttle@example.com"},
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers

    for _ in range(20):
        assert (
            client.post(
                "/api/v1/auth/reset-password",
                json={"token": "x" * 32, "new_password": "valid_password_123"},
            ).status_code
            == 400
        )
    reset_limited = client.post(
        "/api/v1/auth/reset-password",
        json={"token": "x" * 32, "new_password": "valid_password_123"},
    )
    assert reset_limited.status_code == 429
    assert "Retry-After" in reset_limited.headers


def test_email_delivery_failure_returns_generic_200_without_token_log(
    client, configured_email, caplog
):
    _register_and_login(client, "failmail@example.com")
    caplog.set_level(logging.INFO)

    with patch.object(
        auth_routes,
        "send_password_reset_email",
        side_effect=RuntimeError("smtp secret error"),
    ):
        res = client.post(
            "/api/v1/auth/forgot-password", json={"email": "failmail@example.com"}
        )

    assert res.status_code == 200
    assert res.json()["message"] == auth_routes.GENERIC_FORGOT_PASSWORD_MESSAGE
    assert "reset-password=" not in caplog.text
    assert "smtp secret error" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_delete_account_cleans_up_reset_tokens(client, configured_email):
    _, login_data = _register_and_login(client, "delme@example.com", "delete_pass_123")
    with patch.object(auth_routes, "send_password_reset_email"):
        client.post("/api/v1/auth/forgot-password", json={"email": "delme@example.com"})

    res = client.post(
        "/api/v1/workspace/delete-account",
        headers={"Authorization": f"Bearer {login_data['access_token']}"},
        json={"password": "delete_pass_123"},
    )
    assert res.status_code == 204
    with _test_session() as db:
        assert db.query(PasswordResetToken).count() == 0


def test_email_service_smtp_starttls_ssl_and_resend(monkeypatch):
    # SMTP STARTTLS (port 587)
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(settings, "SMTP_SERVER", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "user@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "app-password")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "noreply@example.com")
    monkeypatch.setattr(settings, "SMTP_USE_TLS", True)

    with patch("app.services.email_service.smtplib.SMTP") as smtp_cls:
        smtp_inst = MagicMock()
        smtp_cls.return_value.__enter__.return_value = smtp_inst
        email_service.send_password_reset_email(
            "to@example.com",
            "https://genai-hr-assistant-web.vercel.app/#reset-password=abc",
            30,
        )
        smtp_inst.starttls.assert_called_once()
        smtp_inst.login.assert_called_once_with("user@example.com", "app-password")
        smtp_inst.send_message.assert_called_once()

    # SMTP SSL (port 465)
    monkeypatch.setattr(settings, "SMTP_PORT", 465)
    with patch("app.services.email_service.smtplib.SMTP_SSL") as smtp_ssl_cls:
        smtp_inst = MagicMock()
        smtp_ssl_cls.return_value.__enter__.return_value = smtp_inst
        email_service.send_password_reset_email(
            "to@example.com",
            "https://genai-hr-assistant-web.vercel.app/#reset-password=abc",
            30,
        )
        smtp_inst.login.assert_called_once()
        smtp_inst.send_message.assert_called_once()

    # Resend HTTPS provider
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test_key")
    monkeypatch.setattr(settings, "EMAIL_FROM", "Orgix <noreply@example.com>")

    fake_resp = MagicMock()
    fake_resp.status = 200
    fake_resp.__enter__.return_value = fake_resp
    with patch(
        "app.services.email_service.urllib.request.urlopen", return_value=fake_resp
    ) as urlopen_mock:
        email_service.send_password_reset_email(
            "to@example.com",
            "https://genai-hr-assistant-web.vercel.app/#reset-password=xyz",
            30,
        )
        req = urlopen_mock.call_args.args[0]
        assert req.full_url == "https://api.resend.com/emails"
        assert req.get_header("Authorization") == "Bearer re_test_key"
        body = json.loads(req.data.decode("utf-8"))
        assert body["to"] == ["to@example.com"]
        assert "#reset-password=xyz" in body["text"]


def test_config_validation_for_password_reset_settings():
    with pytest.raises(ValidationError):
        Settings(FRONTEND_URL="https://genai-hr-assistant-web.vercel.app/some-path")

    with pytest.raises(ValidationError):
        Settings(EMAIL_PROVIDER="invalid")

    with pytest.raises(ValidationError):
        Settings(PASSWORD_RESET_TOKEN_EXPIRE_MINUTES=1)

    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            DATABASE_URL="postgresql://user:pass@host:5432/db",
            JWT_SECRET_KEY="x" * 40,
            DEBUG=False,
            CORS_ORIGINS=["https://genai-hr-assistant-web.vercel.app"],
            FRONTEND_URL="http://genai-hr-assistant-web.vercel.app",
        )

    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            DATABASE_URL="postgresql://user:pass@host:5432/db",
            JWT_SECRET_KEY="x" * 40,
            DEBUG=False,
            CORS_ORIGINS=["https://genai-hr-assistant-web.vercel.app"],
            FRONTEND_URL="https://genai-hr-assistant-web.vercel.app",
            SMTP_USE_TLS=False,
        )


def test_alembic_upgrade_and_downgrade_sqlite(tmp_path):
    db_file = tmp_path / "alembic_smoke.db"
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = create_engine(env["DATABASE_URL"])
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"users", "candidates", "interviews", "password_reset_tokens"} <= tables
    finally:
        engine.dispose()

    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "fe6ca4440f88"],
        cwd=backend_dir,
        env=env,
        check=True,
    )
    engine = create_engine(env["DATABASE_URL"])
    try:
        tables = set(inspect(engine).get_table_names())
        assert "password_reset_tokens" not in tables
        assert {"users", "candidates", "interviews"} <= tables
    finally:
        engine.dispose()
