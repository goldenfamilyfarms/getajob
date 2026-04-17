"""Unit tests for automation_platform.core.email.

Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5
"""

from __future__ import annotations

import smtplib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from automation_platform.core.email import EmailService
from automation_platform.core.retry import WorkflowStatus


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def smtp_config() -> MagicMock:
    """A mock PlatformConfig with valid SMTP fields."""
    cfg = MagicMock()
    cfg.smtp_host = "smtp.example.com"
    cfg.smtp_port = 587
    cfg.smtp_user = "sender@example.com"
    cfg.smtp_password = "s3cret"
    return cfg


@pytest.fixture()
def service(smtp_config: MagicMock) -> EmailService:
    """EmailService with mocked config."""
    return EmailService(config=smtp_config)


@pytest.fixture()
def attachment_file(tmp_path: Path) -> Path:
    """A temporary file to use as an attachment."""
    f = tmp_path / "report.pdf"
    f.write_bytes(b"%PDF-1.4 fake content")
    return f


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestConstruction:
    def test_accepts_config(self, smtp_config: MagicMock) -> None:
        svc = EmailService(config=smtp_config)
        assert svc._host == "smtp.example.com"
        assert svc._port == 587
        assert svc._user == "sender@example.com"

    def test_default_config_when_none(self) -> None:
        """When no config is passed, PlatformConfig() defaults are used."""
        with patch(
            "automation_platform.core.email.PlatformConfig"
        ) as mock_cls:
            mock_cls.return_value = MagicMock(
                smtp_host="",
                smtp_port=587,
                smtp_user="",
                smtp_password="",
            )
            svc = EmailService()
            assert svc._host == ""


# ---------------------------------------------------------------------------
# Successful send — Req 7.1, 7.3
# ---------------------------------------------------------------------------


class TestSendSuccess:
    """Req 7.1 — send via SMTP; Req 7.3 — plain text and HTML."""

    def test_plain_text_send_returns_success(
        self, service: EmailService
    ) -> None:
        with patch.object(service, "_smtp_send") as mock_send:
            result = service.send(
                to=["user@example.com"],
                subject="Hello",
                body="Plain text body",
            )
        assert result == WorkflowStatus.SUCCESS
        mock_send.assert_called_once()

    def test_html_send_returns_success(self, service: EmailService) -> None:
        with patch.object(service, "_smtp_send") as mock_send:
            result = service.send(
                to=["user@example.com"],
                subject="HTML Test",
                body="Fallback text",
                html_body="<h1>Hello</h1>",
            )
        assert result == WorkflowStatus.SUCCESS
        mock_send.assert_called_once()

    def test_multiple_recipients(self, service: EmailService) -> None:
        with patch.object(service, "_smtp_send") as mock_send:
            result = service.send(
                to=["a@b.com", "c@d.com"],
                subject="Multi",
                body="Body",
            )
        assert result == WorkflowStatus.SUCCESS
        # Verify both recipients are in the To header
        call_args = mock_send.call_args
        msg = call_args[0][1]
        assert "a@b.com" in msg["To"]
        assert "c@d.com" in msg["To"]


# ---------------------------------------------------------------------------
# Attachments — Req 7.2
# ---------------------------------------------------------------------------


class TestAttachments:
    """Req 7.2 — file attachment support."""

    def test_send_with_attachment_returns_success(
        self, service: EmailService, attachment_file: Path
    ) -> None:
        with patch.object(service, "_smtp_send") as mock_send:
            result = service.send(
                to=["user@example.com"],
                subject="With Attachment",
                body="See attached.",
                attachments=[attachment_file],
            )
        assert result == WorkflowStatus.SUCCESS
        mock_send.assert_called_once()

    def test_attachment_included_in_message(
        self, service: EmailService, attachment_file: Path
    ) -> None:
        with patch.object(service, "_smtp_send") as mock_send:
            service.send(
                to=["user@example.com"],
                subject="Attach",
                body="Body",
                attachments=[attachment_file],
            )
        msg = mock_send.call_args[0][1]
        # The message should have the attachment filename in its payload.
        payload_str = msg.as_string()
        assert attachment_file.name in payload_str

    def test_multiple_attachments(
        self, service: EmailService, tmp_path: Path
    ) -> None:
        files = []
        for name in ("a.txt", "b.csv"):
            f = tmp_path / name
            f.write_text("content")
            files.append(f)

        with patch.object(service, "_smtp_send") as mock_send:
            result = service.send(
                to=["user@example.com"],
                subject="Multi Attach",
                body="Body",
                attachments=files,
            )
        assert result == WorkflowStatus.SUCCESS
        msg = mock_send.call_args[0][1]
        payload_str = msg.as_string()
        assert "a.txt" in payload_str
        assert "b.csv" in payload_str


# ---------------------------------------------------------------------------
# RETRYABLE_FAILURE on connection errors — Req 7.4
# ---------------------------------------------------------------------------


class TestRetryableFailure:
    """Req 7.4 — RETRYABLE_FAILURE on SMTP connection errors."""

    @pytest.mark.parametrize(
        "exc_cls",
        [
            smtplib.SMTPConnectError,
            smtplib.SMTPServerDisconnected,
            ConnectionRefusedError,
            ConnectionResetError,
            OSError,
        ],
    )
    def test_connection_errors_return_retryable(
        self, service: EmailService, exc_cls: type
    ) -> None:
        if exc_cls == smtplib.SMTPConnectError:
            exc = exc_cls(421, "Service not available")
        else:
            exc = exc_cls("connection failed")

        with patch.object(service, "_smtp_send", side_effect=exc):
            result = service.send(
                to=["user@example.com"],
                subject="Retry Me",
                body="Body",
            )
        assert result == WorkflowStatus.RETRYABLE_FAILURE


# ---------------------------------------------------------------------------
# FAILED on non-connection errors
# ---------------------------------------------------------------------------


class TestFailed:
    """Non-connection SMTP errors and invalid config return FAILED."""

    def test_smtp_auth_error_returns_failed(
        self, service: EmailService
    ) -> None:
        with patch.object(
            service,
            "_smtp_send",
            side_effect=smtplib.SMTPAuthenticationError(535, b"Bad credentials"),
        ):
            result = service.send(
                to=["user@example.com"],
                subject="Auth Fail",
                body="Body",
            )
        assert result == WorkflowStatus.FAILED

    def test_smtp_recipients_refused_returns_failed(
        self, service: EmailService
    ) -> None:
        with patch.object(
            service,
            "_smtp_send",
            side_effect=smtplib.SMTPRecipientsRefused({"a@b.com": (550, b"No")}),
        ):
            result = service.send(
                to=["a@b.com"],
                subject="Refused",
                body="Body",
            )
        assert result == WorkflowStatus.FAILED

    def test_unexpected_exception_returns_failed(
        self, service: EmailService
    ) -> None:
        with patch.object(
            service, "_smtp_send", side_effect=RuntimeError("boom")
        ):
            result = service.send(
                to=["user@example.com"],
                subject="Boom",
                body="Body",
            )
        assert result == WorkflowStatus.FAILED

    def test_missing_host_returns_failed(self) -> None:
        cfg = MagicMock(
            smtp_host="", smtp_port=587, smtp_user="u@x.com", smtp_password="p"
        )
        svc = EmailService(config=cfg)
        result = svc.send(to=["a@b.com"], subject="No Host", body="Body")
        assert result == WorkflowStatus.FAILED

    def test_missing_user_returns_failed(self) -> None:
        cfg = MagicMock(
            smtp_host="smtp.x.com", smtp_port=587, smtp_user="", smtp_password="p"
        )
        svc = EmailService(config=cfg)
        result = svc.send(to=["a@b.com"], subject="No User", body="Body")
        assert result == WorkflowStatus.FAILED


# ---------------------------------------------------------------------------
# Logging — Req 7.5
# ---------------------------------------------------------------------------


class TestLogging:
    """Req 7.5 — log each send attempt with recipient, subject, attachment count, outcome."""

    def test_success_logged(
        self, service: EmailService, caplog: pytest.LogCaptureFixture
    ) -> None:
        with patch.object(service, "_smtp_send"):
            with caplog.at_level("INFO", logger="automation_platform.core.email"):
                service.send(
                    to=["user@example.com"],
                    subject="Log Test",
                    body="Body",
                )
        assert any("SUCCESS" in r.message for r in caplog.records)
        assert any("user@example.com" in r.message for r in caplog.records)
        assert any("Log Test" in r.message for r in caplog.records)
        assert any("attachments=0" in r.message for r in caplog.records)

    def test_retryable_failure_logged(
        self, service: EmailService, caplog: pytest.LogCaptureFixture
    ) -> None:
        with patch.object(
            service,
            "_smtp_send",
            side_effect=ConnectionRefusedError("refused"),
        ):
            with caplog.at_level("WARNING", logger="automation_platform.core.email"):
                service.send(
                    to=["user@example.com"],
                    subject="Retry Log",
                    body="Body",
                )
        assert any("RETRYABLE_FAILURE" in r.message for r in caplog.records)
        assert any("user@example.com" in r.message for r in caplog.records)

    def test_failed_logged(
        self, service: EmailService, caplog: pytest.LogCaptureFixture
    ) -> None:
        with patch.object(
            service,
            "_smtp_send",
            side_effect=smtplib.SMTPAuthenticationError(535, b"Bad"),
        ):
            with caplog.at_level("ERROR", logger="automation_platform.core.email"):
                service.send(
                    to=["user@example.com"],
                    subject="Fail Log",
                    body="Body",
                )
        assert any("FAILED" in r.message for r in caplog.records)

    def test_attachment_count_logged(
        self, service: EmailService, attachment_file: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        with patch.object(service, "_smtp_send"):
            with caplog.at_level("INFO", logger="automation_platform.core.email"):
                service.send(
                    to=["user@example.com"],
                    subject="Attach Log",
                    body="Body",
                    attachments=[attachment_file],
                )
        assert any("attachments=1" in r.message for r in caplog.records)

    def test_invalid_config_logged(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        cfg = MagicMock(
            smtp_host="", smtp_port=587, smtp_user="", smtp_password=""
        )
        svc = EmailService(config=cfg)
        with caplog.at_level("ERROR", logger="automation_platform.core.email"):
            svc.send(to=["a@b.com"], subject="Bad Config", body="Body")
        assert any("SMTP not configured" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Message structure
# ---------------------------------------------------------------------------


class TestMessageStructure:
    """Verify MIME message assembly."""

    def test_plain_text_only_message(self, service: EmailService) -> None:
        with patch.object(service, "_smtp_send") as mock_send:
            service.send(
                to=["user@example.com"],
                subject="Plain",
                body="Hello world",
            )
        msg = mock_send.call_args[0][1]
        assert msg["Subject"] == "Plain"
        assert msg["From"] == "sender@example.com"
        assert "user@example.com" in msg["To"]
        # The text part should decode to our body content.
        text_parts = [
            p for p in msg.walk() if p.get_content_type() == "text/plain"
        ]
        assert len(text_parts) == 1
        assert text_parts[0].get_payload(decode=True).decode() == "Hello world"

    def test_html_message_has_alternative_part(
        self, service: EmailService
    ) -> None:
        with patch.object(service, "_smtp_send") as mock_send:
            service.send(
                to=["user@example.com"],
                subject="HTML",
                body="Fallback",
                html_body="<p>Rich</p>",
            )
        msg = mock_send.call_args[0][1]
        # Should contain multipart/alternative
        content_types = [p.get_content_type() for p in msg.walk()]
        assert "multipart/alternative" in content_types
        # Both plain and HTML parts present
        plain_parts = [
            p for p in msg.walk() if p.get_content_type() == "text/plain"
        ]
        html_parts = [
            p for p in msg.walk() if p.get_content_type() == "text/html"
        ]
        assert len(plain_parts) == 1
        assert plain_parts[0].get_payload(decode=True).decode() == "Fallback"
        assert len(html_parts) == 1
        assert html_parts[0].get_payload(decode=True).decode() == "<p>Rich</p>"
