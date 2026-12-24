import html
import json
import logging
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Optional
from urllib.parse import quote, urlparse

from config import settings

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"
EMAIL_TIMEOUT_SECONDS = 15


def _has_header_injection(value: str) -> bool:
    return "\r" in value or "\n" in value


def _normalized_frontend_origin() -> str:
    origin = settings.FRONTEND_URL.strip().rstrip("/")
    parsed = urlparse(origin)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("FRONTEND_URL must be a valid origin URL")
    return origin


def build_password_reset_url(raw_token: str) -> str:
    """Build a reset link targeting the fixed configured frontend origin via URL fragment."""
    origin = _normalized_frontend_origin()
    return f"{origin}/#reset-password={quote(raw_token, safe='')}"


def _smtp_sender() -> str:
    return (
        settings.EMAIL_FROM.strip()
        or settings.SMTP_FROM_EMAIL.strip()
        or settings.SMTP_USERNAME.strip()
        or settings.ADMIN_EMAIL.strip()
    )


def _resend_sender() -> str:
    return settings.EMAIL_FROM.strip() or settings.SMTP_FROM_EMAIL.strip()


def _resend_configured() -> bool:
    return bool(settings.RESEND_API_KEY.strip() and _resend_sender())


def _smtp_configured() -> bool:
    return bool(
        settings.SMTP_SERVER.strip()
        and settings.SMTP_PORT > 0
        and settings.SMTP_USERNAME.strip()
        and settings.SMTP_PASSWORD
        and _smtp_sender()
    )


def resolve_email_provider() -> Optional[str]:
    """Return 'resend', 'smtp', or None when no email delivery provider is configured."""
    configured = settings.EMAIL_PROVIDER.strip().lower()
    if configured == "resend":
        return "resend" if _resend_configured() else None
    if configured == "smtp":
        return "smtp" if _smtp_configured() else None
    if _resend_configured():
        return "resend"
    if _smtp_configured():
        return "smtp"
    return None


def is_email_configured() -> bool:
    return resolve_email_provider() is not None


def _build_reset_content(reset_url: str, expires_minutes: int) -> tuple[str, str, str]:
    subject = "Reset your Veymant password"
    text_body = (
        "We received a request to reset your Veymant password.\n\n"
        f"Open this link to choose a new password (expires in {expires_minutes} minutes):\n"
        f"{reset_url}\n\n"
        "This link can only be used once. If you did not request a password reset, "
        "you can safely ignore this email."
    )
    escaped_url = html.escape(reset_url, quote=True)
    html_body = (
        "<p>We received a request to reset your Veymant password.</p>"
        f'<p><a href="{escaped_url}">Reset your password</a> '
        f"(this single-use link expires in {expires_minutes} minutes).</p>"
        "<p>If you did not request a password reset, you can safely ignore this email.</p>"
    )
    return subject, text_body, html_body


def _send_via_resend(
    to_email: str, subject: str, text_body: str, html_body: str
) -> None:
    sender = _resend_sender()
    if _has_header_injection(sender) or _has_header_injection(to_email):
        raise ValueError("Invalid email address")

    payload = json.dumps(
        {
            "from": sender,
            "to": [to_email],
            "subject": subject,
            "text": text_body,
            "html": html_body,
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        RESEND_API_URL,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {settings.RESEND_API_KEY.strip()}",
            "Content-Type": "application/json",
            "User-Agent": "Veymant-Backend/1.0",
        },
    )
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(
            request, timeout=EMAIL_TIMEOUT_SECONDS, context=context
        ) as response:
            status_code = getattr(response, "status", 200)
            if not (200 <= status_code < 300):
                raise RuntimeError(f"Email provider returned HTTP {status_code}")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Email provider returned HTTP {exc.code}") from None


def _send_via_smtp(to_email: str, subject: str, text_body: str, html_body: str) -> None:
    sender = _smtp_sender()
    if _has_header_injection(sender) or _has_header_injection(to_email):
        raise ValueError("Invalid email address")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to_email
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")

    host = settings.SMTP_SERVER.strip()
    port = settings.SMTP_PORT
    tls_context = ssl.create_default_context()

    if port == 465:
        with smtplib.SMTP_SSL(
            host, port, timeout=EMAIL_TIMEOUT_SECONDS, context=tls_context
        ) as smtp:
            smtp.ehlo()
            smtp.login(settings.SMTP_USERNAME.strip(), settings.SMTP_PASSWORD)
            smtp.send_message(message)
        return

    with smtplib.SMTP(host, port, timeout=EMAIL_TIMEOUT_SECONDS) as smtp:
        smtp.ehlo()
        if not settings.SMTP_USE_TLS:
            if settings.ENVIRONMENT.lower() == "production":
                raise RuntimeError("SMTP TLS is required in production")
        else:
            smtp.starttls(context=tls_context)
            smtp.ehlo()
        smtp.login(settings.SMTP_USERNAME.strip(), settings.SMTP_PASSWORD)
        smtp.send_message(message)


def send_password_reset_email(
    to_email: str, reset_url: str, expires_minutes: int
) -> None:
    """Deliver a password reset email via the configured provider.

    Never logs the reset token, full reset URL, recipient, or credentials.
    """
    provider = resolve_email_provider()
    if provider is None:
        raise RuntimeError("Password reset email provider is not configured")

    subject, text_body, html_body = _build_reset_content(reset_url, expires_minutes)
    if provider == "resend":
        _send_via_resend(to_email, subject, text_body, html_body)
    else:
        _send_via_smtp(to_email, subject, text_body, html_body)
