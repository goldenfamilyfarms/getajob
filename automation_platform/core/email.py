"""SMTP email delivery with attachment support.

Provides :class:`EmailService` for sending plain-text and HTML emails with
optional file attachments.  SMTP credentials are resolved from environment
variables via :class:`PlatformConfig` (``AUTOPLATFORM_SMTP_*``).

On SMTP connection errors the service returns
:attr:`WorkflowStatus.RETRYABLE_FAILURE` so that callers (or the
:class:`RetryHandler`) can retry.  Non-connection errors (bad config,
encoding issues, etc.) return :attr:`WorkflowStatus.FAILED`.

Every send attempt is logged with recipient list, subject, attachment count,
and outcome.

Validates: Requirements 7.1–7.5
"""

from __future__ import annotations

import logging
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from automation_platform.core.config import PlatformConfig
from automation_platform.core.retry import WorkflowStatus

logger = logging.getLogger(__name__)


class EmailService:
    """SMTP email delivery with attachment support.

    Parameters
    ----------
    config:
        A :class:`PlatformConfig` instance whose ``smtp_host``,
        ``smtp_port``, ``smtp_user``, and ``smtp_password`` fields
        supply the SMTP connection details.  These are resolved
        exclusively from environment variables (``AUTOPLATFORM_SMTP_*``).
    """

    def __init__(self, config: PlatformConfig | None = None) -> None:
        if config is None:
            config = PlatformConfig()
        self._host: str = config.smtp_host
        self._port: int = config.smtp_port
        self._user: str = config.smtp_user
        self._password: str = config.smtp_password

    # ------------------------------------------------------------------
    # Public API — Req 7.1, 7.2, 7.3, 7.4, 7.5
    # ------------------------------------------------------------------

    def send(
        self,
        to: list[str],
        subject: str,
        body: str,
        html_body: str | None = None,
        attachments: list[Path] | None = None,
    ) -> WorkflowStatus:
        """Send an email via SMTP.

        Parameters
        ----------
        to:
            Recipient email addresses.
        subject:
            Email subject line.
        body:
            Plain-text body.
        html_body:
            Optional HTML body.  When provided the message is sent as
            ``multipart/alternative`` so that clients can pick the
            preferred rendering.
        attachments:
            Optional list of file paths to attach.

        Returns
        -------
        WorkflowStatus
            ``SUCCESS`` on successful delivery, ``RETRYABLE_FAILURE`` on
            SMTP connection errors, ``FAILED`` on all other errors.
        """
        attachment_count = len(attachments) if attachments else 0

        # --- Validate minimal config ---
        if not self._host or not self._user:
            logger.error(
                "Email send failed — SMTP not configured "
                "(host=%r, user=%r) | to=%s, subject=%r, attachments=%d",
                self._host,
                self._user,
                to,
                subject,
                attachment_count,
            )
            return WorkflowStatus.FAILED

        # --- Build MIME message ---
        msg = self._build_message(to, subject, body, html_body, attachments)

        # --- Send via SMTP ---
        try:
            self._smtp_send(to, msg)
        except (
            smtplib.SMTPConnectError,
            smtplib.SMTPServerDisconnected,
        ) as exc:
            # Connection-level SMTP errors → retryable.
            logger.warning(
                "Email send RETRYABLE_FAILURE — connection error: %s "
                "| to=%s, subject=%r, attachments=%d",
                exc,
                to,
                subject,
                attachment_count,
            )
            return WorkflowStatus.RETRYABLE_FAILURE
        except smtplib.SMTPException as exc:
            # All other SMTP errors (auth, recipients refused, etc.) → failed.
            logger.error(
                "Email send FAILED — SMTP error: %s "
                "| to=%s, subject=%r, attachments=%d",
                exc,
                to,
                subject,
                attachment_count,
            )
            return WorkflowStatus.FAILED
        except (
            ConnectionRefusedError,
            ConnectionResetError,
            OSError,
        ) as exc:
            # Socket-level connection errors → retryable.
            logger.warning(
                "Email send RETRYABLE_FAILURE — connection error: %s "
                "| to=%s, subject=%r, attachments=%d",
                exc,
                to,
                subject,
                attachment_count,
            )
            return WorkflowStatus.RETRYABLE_FAILURE
        except Exception as exc:
            logger.error(
                "Email send FAILED — unexpected error: %s "
                "| to=%s, subject=%r, attachments=%d",
                exc,
                to,
                subject,
                attachment_count,
            )
            return WorkflowStatus.FAILED

        logger.info(
            "Email send SUCCESS | to=%s, subject=%r, attachments=%d",
            to,
            subject,
            attachment_count,
        )
        return WorkflowStatus.SUCCESS

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_message(
        self,
        to: list[str],
        subject: str,
        body: str,
        html_body: str | None,
        attachments: list[Path] | None,
    ) -> MIMEMultipart:
        """Assemble a MIME message with optional HTML and attachments."""
        msg = MIMEMultipart("mixed")
        msg["From"] = self._user
        msg["To"] = ", ".join(to)
        msg["Subject"] = subject

        # Text / HTML alternative part
        if html_body:
            alt = MIMEMultipart("alternative")
            alt.attach(MIMEText(body, "plain", "utf-8"))
            alt.attach(MIMEText(html_body, "html", "utf-8"))
            msg.attach(alt)
        else:
            msg.attach(MIMEText(body, "plain", "utf-8"))

        # File attachments — Req 7.2
        for file_path in attachments or []:
            part = MIMEApplication(
                Path(file_path).read_bytes(),
                Name=Path(file_path).name,
            )
            part["Content-Disposition"] = (
                f'attachment; filename="{Path(file_path).name}"'
            )
            msg.attach(part)

        return msg

    def _smtp_send(self, to: list[str], msg: MIMEMultipart) -> None:
        """Open an SMTP connection and send *msg*.

        Uses STARTTLS on the configured port.  Extracted as a method to
        simplify mocking in tests.
        """
        with smtplib.SMTP(self._host, self._port) as server:
            server.starttls()
            server.login(self._user, self._password)
            server.send_message(msg)
