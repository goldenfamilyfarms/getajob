"""Unit tests for automation_platform.core.safety."""

from __future__ import annotations

import os

import pytest
from cryptography.fernet import Fernet

from automation_platform.core.safety import (
    SafetyController,
    SafetyError,
    _ENCRYPTION_KEY_ENV,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def fernet_key() -> str:
    """A stable Fernet key for deterministic tests."""
    return Fernet.generate_key().decode("ascii")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the encryption key env var so tests are isolated."""
    monkeypatch.delenv(_ENCRYPTION_KEY_ENV, raising=False)


@pytest.fixture()
def controller(fernet_key: str) -> SafetyController:
    """A SafetyController with bypass and an explicit key."""
    return SafetyController(
        confirm_bypass=True,
        encryption_key=fernet_key,
    )


# ---------------------------------------------------------------------------
# Encryption round-trip
# ---------------------------------------------------------------------------


class TestEncryption:
    def test_round_trip_simple(self, controller: SafetyController) -> None:
        plaintext = "veteran_status=yes"
        encrypted = controller.encrypt_sensitive(plaintext)
        assert encrypted != plaintext
        assert controller.decrypt_sensitive(encrypted) == plaintext

    def test_round_trip_empty_string(self, controller: SafetyController) -> None:
        encrypted = controller.encrypt_sensitive("")
        assert controller.decrypt_sensitive(encrypted) == ""

    def test_round_trip_unicode(self, controller: SafetyController) -> None:
        plaintext = "disability: héllo wörld 日本語"
        encrypted = controller.encrypt_sensitive(plaintext)
        assert controller.decrypt_sensitive(encrypted) == plaintext

    def test_decrypt_with_wrong_key_raises(self, controller: SafetyController) -> None:
        encrypted = controller.encrypt_sensitive("secret")
        other = SafetyController(
            confirm_bypass=True,
            encryption_key=Fernet.generate_key().decode("ascii"),
        )
        with pytest.raises(SafetyError, match="Failed to decrypt"):
            other.decrypt_sensitive(encrypted)

    def test_decrypt_garbage_raises(self, controller: SafetyController) -> None:
        with pytest.raises(SafetyError, match="Failed to decrypt"):
            controller.decrypt_sensitive("not-a-valid-token")

    def test_encrypted_output_is_different_each_call(
        self, controller: SafetyController
    ) -> None:
        """Fernet includes a timestamp, so two encryptions of the same
        plaintext produce different ciphertexts."""
        a = controller.encrypt_sensitive("same")
        b = controller.encrypt_sensitive("same")
        assert a != b
        # Both decrypt to the same value
        assert controller.decrypt_sensitive(a) == "same"
        assert controller.decrypt_sensitive(b) == "same"


# ---------------------------------------------------------------------------
# Key resolution
# ---------------------------------------------------------------------------


class TestKeyResolution:
    def test_explicit_key_used(self, fernet_key: str) -> None:
        ctrl = SafetyController(encryption_key=fernet_key, confirm_bypass=True)
        encrypted = ctrl.encrypt_sensitive("test")
        assert ctrl.decrypt_sensitive(encrypted) == "test"

    def test_env_var_key_used(
        self, fernet_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(_ENCRYPTION_KEY_ENV, fernet_key)
        ctrl = SafetyController(confirm_bypass=True)
        encrypted = ctrl.encrypt_sensitive("from-env")
        assert ctrl.decrypt_sensitive(encrypted) == "from-env"

    def test_auto_generated_key_warns(self) -> None:
        with pytest.warns(UserWarning, match="ephemeral key"):
            ctrl = SafetyController(confirm_bypass=True)
        # Still functional
        encrypted = ctrl.encrypt_sensitive("auto")
        assert ctrl.decrypt_sensitive(encrypted) == "auto"

    def test_invalid_key_raises(self) -> None:
        with pytest.raises(SafetyError, match="Invalid encryption key"):
            SafetyController(encryption_key="not-a-valid-fernet-key")


# ---------------------------------------------------------------------------
# Confirmation logic
# ---------------------------------------------------------------------------


class TestConfirmAction:
    def test_bypass_returns_true(self, controller: SafetyController) -> None:
        result = controller.confirm_action(
            "Submit application",
            {"company": "Acme", "role": "Engineer"},
        )
        assert result is True

    def test_user_confirms_yes(
        self, fernet_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("builtins.input", lambda _: "y")
        ctrl = SafetyController(encryption_key=fernet_key)
        assert ctrl.confirm_action("Test", {}) is True

    def test_user_confirms_YES_case_insensitive(
        self, fernet_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("builtins.input", lambda _: "YES")
        ctrl = SafetyController(encryption_key=fernet_key)
        assert ctrl.confirm_action("Test", {}) is True

    def test_user_rejects(
        self, fernet_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("builtins.input", lambda _: "n")
        ctrl = SafetyController(encryption_key=fernet_key)
        assert ctrl.confirm_action("Test", {}) is False

    def test_empty_input_rejects(
        self, fernet_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("builtins.input", lambda _: "")
        ctrl = SafetyController(encryption_key=fernet_key)
        assert ctrl.confirm_action("Test", {}) is False

    def test_eof_rejects(
        self, fernet_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def raise_eof(_: str) -> str:
            raise EOFError

        monkeypatch.setattr("builtins.input", raise_eof)
        ctrl = SafetyController(encryption_key=fernet_key)
        assert ctrl.confirm_action("Test", {}) is False

    def test_keyboard_interrupt_rejects(
        self, fernet_key: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def raise_interrupt(_: str) -> str:
            raise KeyboardInterrupt

        monkeypatch.setattr("builtins.input", raise_interrupt)
        ctrl = SafetyController(encryption_key=fernet_key)
        assert ctrl.confirm_action("Test", {}) is False


# ---------------------------------------------------------------------------
# Dry-run mode
# ---------------------------------------------------------------------------


class TestDryRun:
    def test_default_is_not_dry_run(self, controller: SafetyController) -> None:
        assert controller.is_dry_run() is False

    def test_dry_run_enabled(self, fernet_key: str) -> None:
        ctrl = SafetyController(
            dry_run=True, confirm_bypass=True, encryption_key=fernet_key
        )
        assert ctrl.is_dry_run() is True

    def test_dry_run_disabled(self, fernet_key: str) -> None:
        ctrl = SafetyController(
            dry_run=False, confirm_bypass=True, encryption_key=fernet_key
        )
        assert ctrl.is_dry_run() is False
