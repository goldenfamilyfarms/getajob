"""Safety and supervision controls: confirmation prompts, dry-run, encryption.

Provides the ``SafetyController`` class used by workflows to:

* Require user confirmation before irreversible actions (submit, publish, send).
* Encrypt / decrypt sensitive personal data at rest (veteran status, disability
  status, gate passwords) using Fernet symmetric encryption.
* Query the current dry-run mode so workflows can skip side-effects.

The encryption key is resolved in this order:

1. Explicit ``encryption_key`` passed to the constructor.
2. ``AUTOPLATFORM_ENCRYPTION_KEY`` environment variable.
3. Auto-generated ephemeral key (development only — a warning is emitted).

Validates: Requirements 39.1, 39.3, 39.4, 39.5, 39.6
"""

from __future__ import annotations

import logging
import os
import sys
import warnings
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Env-var name for the encryption key
# ---------------------------------------------------------------------------
_ENCRYPTION_KEY_ENV = "AUTOPLATFORM_ENCRYPTION_KEY"


# ---------------------------------------------------------------------------
# SafetyController
# ---------------------------------------------------------------------------


class SafetyController:
    """User confirmation, dry-run mode, and Fernet encryption utilities.

    Parameters
    ----------
    dry_run:
        When ``True``, ``is_dry_run()`` returns ``True`` and workflows should
        skip irreversible side-effects.
    confirm_bypass:
        When ``True``, ``confirm_action()`` always returns ``True`` without
        prompting stdin.  Intended for automated tests.
    encryption_key:
        A URL-safe base64-encoded 32-byte Fernet key.  When omitted the key
        is resolved from the ``AUTOPLATFORM_ENCRYPTION_KEY`` env var, or
        auto-generated with a development warning.
    """

    def __init__(
        self,
        *,
        dry_run: bool = False,
        confirm_bypass: bool = False,
        encryption_key: str | None = None,
    ) -> None:
        self._dry_run = dry_run
        self._confirm_bypass = confirm_bypass
        self._fernet = self._init_fernet(encryption_key)

    # -- public API ---------------------------------------------------------

    def confirm_action(self, description: str, details: dict[str, Any]) -> bool:
        """Prompt the user for confirmation before an irreversible action.

        Displays *description* and *details* on stdout, then reads a yes/no
        answer from stdin.

        Returns ``True`` when the user confirms (``y`` or ``yes``,
        case-insensitive) or when ``confirm_bypass`` is enabled.
        Returns ``False`` otherwise.
        """
        if self._confirm_bypass:
            logger.debug("confirm_bypass active — auto-confirming: %s", description)
            return True

        # Build a human-readable prompt
        print(f"\n{'=' * 60}")
        print(f"CONFIRMATION REQUIRED: {description}")
        print(f"{'=' * 60}")
        for key, value in details.items():
            print(f"  {key}: {value}")
        print(f"{'=' * 60}")

        try:
            answer = input("Proceed? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            # Non-interactive or user aborted — treat as rejection.
            print()
            return False

        confirmed = answer in ("y", "yes")
        logger.info(
            "User %s action: %s",
            "confirmed" if confirmed else "rejected",
            description,
        )
        return confirmed

    def encrypt_sensitive(self, value: str) -> str:
        """Encrypt *value* using Fernet and return the ciphertext as a string.

        The returned string is URL-safe base64 and can be stored directly in
        the database or config files.
        """
        return self._fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt_sensitive(self, encrypted: str) -> str:
        """Decrypt a Fernet-encrypted string back to plaintext.

        Raises ``SafetyError`` when the token is invalid or the key does not
        match.
        """
        try:
            return self._fernet.decrypt(encrypted.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise SafetyError(
                "Failed to decrypt sensitive data. "
                "The encryption key may have changed or the data is corrupt."
            ) from exc

    def is_dry_run(self) -> bool:
        """Return ``True`` when the controller is in dry-run mode."""
        return self._dry_run

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _init_fernet(explicit_key: str | None) -> Fernet:
        """Resolve or generate a Fernet key and return a ``Fernet`` instance."""
        key: str | None = explicit_key

        if key is None:
            key = os.environ.get(_ENCRYPTION_KEY_ENV, "").strip() or None

        if key is None:
            key = Fernet.generate_key().decode("ascii")
            warnings.warn(
                "No encryption key provided — an ephemeral key was generated. "
                f"Set the '{_ENCRYPTION_KEY_ENV}' environment variable for "
                "persistent encryption across runs.",
                UserWarning,
                stacklevel=3,
            )
            logger.warning(
                "Auto-generated ephemeral encryption key. "
                "Set %s for production use.",
                _ENCRYPTION_KEY_ENV,
            )

        try:
            return Fernet(key.encode("ascii") if isinstance(key, str) else key)
        except (ValueError, Exception) as exc:
            raise SafetyError(
                f"Invalid encryption key. Ensure '{_ENCRYPTION_KEY_ENV}' "
                "contains a valid URL-safe base64-encoded 32-byte Fernet key."
            ) from exc


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class SafetyError(Exception):
    """Raised when a safety operation fails (decryption, invalid key, etc.)."""
