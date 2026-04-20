"""Unit tests for autofill_pw.site_classifier.classify_page.

Tests cover:
- Direct apply classification with standard application form fields
- Sign-in required classification with login signals
- Account creation classification with registration signals
- Unknown classification when no patterns match
- Confidence levels (high, medium, low)
- Conflicting signals handling
- Nested snapshot tree traversal
- Edge cases (empty snapshot, no interactive elements)
"""

from __future__ import annotations

import pytest

from autofill_pw.site_classifier import (
    ClassificationResult,
    PageClassification,
    classify_page,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _node(
    role: str = "textbox",
    name: str = "",
    ref: str = "e1",
    children: list | None = None,
) -> dict:
    """Build a minimal accessibility snapshot node."""
    node: dict = {"role": role, "name": name, "ref": ref}
    if children is not None:
        node["children"] = children
    return node


def _snapshot(*children: dict) -> dict:
    """Wrap child nodes in a root snapshot node."""
    return _node(role="document", name="", ref="root", children=list(children))


# ---------------------------------------------------------------------------
# Direct Apply classification
# ---------------------------------------------------------------------------

class TestDirectApply:
    """Tests for direct_apply classification."""

    def test_standard_application_form(self):
        """A form with first name, last name, email, phone → direct_apply."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email Address", ref="e3"),
            _node(role="textbox", name="Phone Number", ref="e4"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "high"
        assert result.external_url == ""
        assert len(result.signals) >= 3

    def test_form_with_resume_upload(self):
        """A form with email, resume, upload fields → direct_apply."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email", ref="e3"),
            _node(role="file", name="Upload Resume", ref="e4"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "high"

    def test_minimal_direct_apply_medium_confidence(self):
        """Only two application signals → direct_apply with medium confidence."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Email", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "medium"

    def test_single_signal_direct_apply(self):
        """A single application field → direct_apply with medium confidence."""
        snap = _snapshot(
            _node(role="textbox", name="Phone Number", ref="e1"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "medium"

    def test_case_insensitive_labels(self):
        """Labels are matched case-insensitively."""
        snap = _snapshot(
            _node(role="textbox", name="FIRST NAME", ref="e1"),
            _node(role="textbox", name="LAST NAME", ref="e2"),
            _node(role="textbox", name="EMAIL ADDRESS", ref="e3"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY


# ---------------------------------------------------------------------------
# Sign-In Required classification
# ---------------------------------------------------------------------------

class TestSignInRequired:
    """Tests for sign_in_required classification."""

    def test_sign_in_text_with_email_password(self):
        """Sign in heading + email + password fields → sign_in_required."""
        snap = _snapshot(
            _node(role="heading", name="Sign In", ref="h1"),
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.SIGN_IN_REQUIRED
        assert result.confidence == "high"
        assert result.external_url == ""

    def test_log_in_text_with_email_password(self):
        """Log in heading + email + password → sign_in_required."""
        snap = _snapshot(
            _node(role="heading", name="Log In to Your Account", ref="h1"),
            _node(role="textbox", name="Email Address", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.SIGN_IN_REQUIRED

    def test_email_password_without_sign_in_text(self):
        """Email + password fields without explicit sign-in text → sign_in_required (medium)."""
        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.SIGN_IN_REQUIRED
        assert result.confidence == "medium"

    def test_sign_in_button_only(self):
        """A sign-in button without email/password fields → sign_in_required."""
        snap = _snapshot(
            _node(role="button", name="Sign In", ref="b1"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.SIGN_IN_REQUIRED
        assert result.confidence == "medium"

    def test_email_password_with_verify_is_not_sign_in(self):
        """Email + password + verify password → account_creation, not sign_in."""
        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
            _node(role="textbox", name="Verify Password", ref="e3"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.ACCOUNT_CREATION_REQUIRED


# ---------------------------------------------------------------------------
# Account Creation Required classification
# ---------------------------------------------------------------------------

class TestAccountCreationRequired:
    """Tests for account_creation_required classification."""

    def test_create_account_text(self):
        """'Create Account' heading → account_creation_required."""
        snap = _snapshot(
            _node(role="heading", name="Create Account", ref="h1"),
            _node(role="textbox", name="Username", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.ACCOUNT_CREATION_REQUIRED
        assert result.external_url == ""

    def test_register_text(self):
        """'Register' button → account_creation_required."""
        snap = _snapshot(
            _node(role="button", name="Register", ref="b1"),
            _node(role="textbox", name="Username", ref="e1"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.ACCOUNT_CREATION_REQUIRED

    def test_sign_up_text(self):
        """'Sign Up' link → account_creation_required."""
        snap = _snapshot(
            _node(role="link", name="Sign Up for Free", ref="l1"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.ACCOUNT_CREATION_REQUIRED

    def test_verify_password_field(self):
        """A 'Verify Password' field → account_creation_required."""
        snap = _snapshot(
            _node(role="textbox", name="Password", ref="e1"),
            _node(role="textbox", name="Verify Password", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.ACCOUNT_CREATION_REQUIRED

    def test_high_confidence_multiple_signals(self):
        """Multiple account creation signals → high confidence."""
        snap = _snapshot(
            _node(role="heading", name="Create Account", ref="h1"),
            _node(role="textbox", name="Password", ref="e1"),
            _node(role="textbox", name="Verify Password", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.ACCOUNT_CREATION_REQUIRED
        assert result.confidence == "high"


# ---------------------------------------------------------------------------
# Unknown classification
# ---------------------------------------------------------------------------

class TestUnknown:
    """Tests for unknown classification."""

    def test_empty_snapshot(self):
        """An empty snapshot → unknown."""
        snap = _snapshot()
        result = classify_page(snap)
        assert result.classification == PageClassification.UNKNOWN
        assert result.confidence == "low"
        assert result.signals == []

    def test_no_interactive_elements(self):
        """Only non-interactive elements → unknown."""
        snap = _snapshot(
            _node(role="heading", name="Welcome", ref="h1"),
            _node(role="paragraph", name="Some text here", ref="p1"),
            _node(role="link", name="Click here", ref="l1"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.UNKNOWN

    def test_unrecognised_form_fields(self):
        """Interactive fields with non-matching labels → unknown."""
        snap = _snapshot(
            _node(role="textbox", name="Coupon Code", ref="e1"),
            _node(role="textbox", name="Quantity", ref="e2"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.UNKNOWN

    def test_snapshot_with_no_children(self):
        """A root node without children → unknown."""
        snap = {"role": "document", "name": "", "ref": "root"}
        result = classify_page(snap)
        assert result.classification == PageClassification.UNKNOWN


# ---------------------------------------------------------------------------
# Confidence levels
# ---------------------------------------------------------------------------

class TestConfidenceLevels:
    """Tests for confidence level assignment."""

    def test_high_confidence_direct_apply(self):
        """3+ direct apply signals → high confidence."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email", ref="e3"),
        )
        result = classify_page(snap)
        assert result.confidence == "high"

    def test_medium_confidence_direct_apply(self):
        """Fewer than 3 direct apply signals → medium confidence."""
        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Phone", ref="e2"),
        )
        result = classify_page(snap)
        assert result.confidence == "medium"

    def test_high_confidence_sign_in(self):
        """2+ sign-in signals → high confidence."""
        snap = _snapshot(
            _node(role="heading", name="Sign In", ref="h1"),
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        result = classify_page(snap)
        assert result.confidence == "high"

    def test_low_confidence_conflicting_signals(self):
        """Conflicting signals → low confidence."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email", ref="e3"),
            _node(role="heading", name="Sign In", ref="h1"),
            _node(role="textbox", name="Password", ref="e4"),
        )
        result = classify_page(snap)
        assert result.confidence == "low"


# ---------------------------------------------------------------------------
# Conflicting signals
# ---------------------------------------------------------------------------

class TestConflictingSignals:
    """Tests for pages with mixed/conflicting signals."""

    def test_direct_apply_with_sign_in_signals(self):
        """Application fields + sign-in signals → direct_apply with low confidence."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email", ref="e3"),
            _node(role="heading", name="Sign In", ref="h1"),
            _node(role="textbox", name="Password", ref="e4"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "low"

    def test_direct_apply_with_account_creation_signals(self):
        """Application fields + account creation signals → direct_apply with low confidence."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Email", ref="e2"),
            _node(role="heading", name="Create Account", ref="h1"),
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "low"


# ---------------------------------------------------------------------------
# Nested tree traversal
# ---------------------------------------------------------------------------

class TestNestedTree:
    """Tests for classify_page traversing nested snapshot trees."""

    def test_deeply_nested_form_fields(self):
        """Fields nested in groups are still detected."""
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="group",
                    name="Personal Info",
                    ref="g1",
                    children=[
                        _node(role="textbox", name="First Name", ref="e1"),
                        _node(
                            role="group",
                            name="Contact",
                            ref="g2",
                            children=[
                                _node(role="textbox", name="Email", ref="e2"),
                                _node(role="textbox", name="Phone", ref="e3"),
                            ],
                        ),
                    ],
                ),
            ],
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "high"

    def test_sign_in_nested_in_form(self):
        """Sign-in fields nested in a form group are detected."""
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="form",
                    name="Login Form",
                    ref="f1",
                    children=[
                        _node(role="heading", name="Sign In", ref="h1"),
                        _node(role="textbox", name="Email", ref="e1"),
                        _node(role="textbox", name="Password", ref="e2"),
                    ],
                ),
            ],
        )
        result = classify_page(snap)
        assert result.classification == PageClassification.SIGN_IN_REQUIRED


# ---------------------------------------------------------------------------
# Return type validation
# ---------------------------------------------------------------------------

class TestReturnType:
    """Tests that classify_page always returns a valid ClassificationResult."""

    def test_returns_classification_result(self):
        snap = _snapshot()
        result = classify_page(snap)
        assert isinstance(result, ClassificationResult)

    def test_classification_is_enum_member(self):
        snap = _snapshot()
        result = classify_page(snap)
        assert isinstance(result.classification, PageClassification)

    def test_confidence_is_valid_string(self):
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
        )
        result = classify_page(snap)
        assert result.confidence in ("high", "medium", "low")

    def test_signals_is_list(self):
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
        )
        result = classify_page(snap)
        assert isinstance(result.signals, list)
        assert all(isinstance(s, str) for s in result.signals)

    def test_external_url_is_empty_string(self):
        """classify_page always sets external_url to empty string."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
        )
        result = classify_page(snap)
        assert result.external_url == ""


# ---------------------------------------------------------------------------
# Import helper detection functions
# ---------------------------------------------------------------------------

from autofill_pw.site_classifier import (
    detect_captcha,
    detect_cookie_banner,
    detect_intermediate_page,
)


# ---------------------------------------------------------------------------
# detect_cookie_banner tests
# ---------------------------------------------------------------------------

class TestDetectCookieBanner:
    """Tests for detect_cookie_banner helper."""

    def test_accept_all_button(self):
        """A button named 'Accept All' is detected as a cookie banner dismiss."""
        snap = _snapshot(
            _node(role="button", name="Accept All", ref="b1"),
        )
        assert detect_cookie_banner(snap) == "b1"

    def test_accept_cookies_button(self):
        """A button named 'Accept Cookies' is detected."""
        snap = _snapshot(
            _node(role="button", name="Accept Cookies", ref="b2"),
        )
        assert detect_cookie_banner(snap) == "b2"

    def test_got_it_button(self):
        """A button named 'Got it' is detected."""
        snap = _snapshot(
            _node(role="button", name="Got it", ref="b3"),
        )
        assert detect_cookie_banner(snap) == "b3"

    def test_i_agree_link(self):
        """A link named 'I Agree' is detected."""
        snap = _snapshot(
            _node(role="link", name="I Agree", ref="l1"),
        )
        assert detect_cookie_banner(snap) == "l1"

    def test_dismiss_button(self):
        """A button named 'Dismiss' is detected."""
        snap = _snapshot(
            _node(role="button", name="Dismiss", ref="b4"),
        )
        assert detect_cookie_banner(snap) == "b4"

    def test_ok_button(self):
        """A button named 'OK' is detected."""
        snap = _snapshot(
            _node(role="button", name="OK", ref="b5"),
        )
        assert detect_cookie_banner(snap) == "b5"

    def test_accept_button(self):
        """A plain 'Accept' button is detected."""
        snap = _snapshot(
            _node(role="button", name="Accept", ref="b6"),
        )
        assert detect_cookie_banner(snap) == "b6"

    def test_no_cookie_banner(self):
        """No cookie banner elements → returns None."""
        snap = _snapshot(
            _node(role="button", name="Submit Application", ref="b1"),
            _node(role="textbox", name="First Name", ref="e1"),
        )
        assert detect_cookie_banner(snap) is None

    def test_case_insensitive(self):
        """Cookie banner detection is case-insensitive."""
        snap = _snapshot(
            _node(role="button", name="ACCEPT ALL", ref="b1"),
        )
        assert detect_cookie_banner(snap) == "b1"

    def test_nested_cookie_banner(self):
        """Cookie banner button nested in a dialog is detected."""
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="dialog",
                    name="Cookie Consent",
                    ref="d1",
                    children=[
                        _node(role="button", name="Accept All", ref="b1"),
                    ],
                ),
            ],
        )
        assert detect_cookie_banner(snap) == "b1"

    def test_empty_snapshot(self):
        """Empty snapshot → returns None."""
        snap = _snapshot()
        assert detect_cookie_banner(snap) is None

    def test_non_button_role_ignored(self):
        """A heading named 'Accept All' is not a cookie dismiss button."""
        snap = _snapshot(
            _node(role="heading", name="Accept All", ref="h1"),
        )
        assert detect_cookie_banner(snap) is None


# ---------------------------------------------------------------------------
# detect_captcha tests
# ---------------------------------------------------------------------------

class TestDetectCaptcha:
    """Tests for detect_captcha helper."""

    def test_captcha_text(self):
        """A node with 'captcha' in its name → True."""
        snap = _snapshot(
            _node(role="group", name="Complete the CAPTCHA", ref="g1"),
        )
        assert detect_captcha(snap) is True

    def test_turnstile_text(self):
        """A node with 'turnstile' in its name → True."""
        snap = _snapshot(
            _node(role="group", name="Cloudflare Turnstile", ref="g1"),
        )
        assert detect_captcha(snap) is True

    def test_challenge_text(self):
        """A node with 'challenge' in its name → True."""
        snap = _snapshot(
            _node(role="heading", name="Security Challenge", ref="h1"),
        )
        assert detect_captcha(snap) is True

    def test_verify_human_text(self):
        """A node with 'verify you are human' → True."""
        snap = _snapshot(
            _node(role="paragraph", name="Please verify you are human", ref="p1"),
        )
        assert detect_captcha(snap) is True

    def test_not_a_robot_text(self):
        """A node with 'I'm not a robot' → True."""
        snap = _snapshot(
            _node(role="checkbox", name="I'm not a robot", ref="c1"),
        )
        assert detect_captcha(snap) is True

    def test_no_captcha(self):
        """No CAPTCHA elements → False."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="button", name="Submit", ref="b1"),
        )
        assert detect_captcha(snap) is False

    def test_empty_snapshot(self):
        """Empty snapshot → False."""
        snap = _snapshot()
        assert detect_captcha(snap) is False

    def test_nested_captcha(self):
        """CAPTCHA element nested deep in the tree → True."""
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="group",
                    name="",
                    ref="g1",
                    children=[
                        _node(role="group", name="Turnstile Widget", ref="g2"),
                    ],
                ),
            ],
        )
        assert detect_captcha(snap) is True


# ---------------------------------------------------------------------------
# detect_intermediate_page tests
# ---------------------------------------------------------------------------

class TestDetectIntermediatePage:
    """Tests for detect_intermediate_page helper."""

    def test_apply_now_button_no_form_fields(self):
        """An 'Apply Now' button with no form fields → returns ref."""
        snap = _snapshot(
            _node(role="heading", name="Software Engineer", ref="h1"),
            _node(role="button", name="Apply Now", ref="b1"),
        )
        assert detect_intermediate_page(snap) == "b1"

    def test_apply_link_no_form_fields(self):
        """An 'Apply' link with no form fields → returns ref."""
        snap = _snapshot(
            _node(role="heading", name="Job Details", ref="h1"),
            _node(role="link", name="Apply", ref="l1"),
        )
        assert detect_intermediate_page(snap) == "l1"

    def test_apply_for_this_job_button(self):
        """An 'Apply for this job' button → returns ref."""
        snap = _snapshot(
            _node(role="button", name="Apply for this job", ref="b1"),
        )
        assert detect_intermediate_page(snap) == "b1"

    def test_apply_button_with_form_fields_returns_none(self):
        """An 'Apply Now' button WITH form fields → returns None (not intermediate)."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="button", name="Apply Now", ref="b1"),
        )
        assert detect_intermediate_page(snap) is None

    def test_easy_apply_excluded(self):
        """An 'Easy Apply' button is excluded."""
        snap = _snapshot(
            _node(role="button", name="Easy Apply", ref="b1"),
        )
        assert detect_intermediate_page(snap) is None

    def test_sign_in_button_excluded(self):
        """A 'Sign In' button is excluded."""
        snap = _snapshot(
            _node(role="button", name="Sign In", ref="b1"),
        )
        assert detect_intermediate_page(snap) is None

    def test_create_account_excluded(self):
        """A 'Create Account' button is excluded."""
        snap = _snapshot(
            _node(role="button", name="Create Account", ref="b1"),
        )
        assert detect_intermediate_page(snap) is None

    def test_no_apply_button(self):
        """No apply-type buttons → returns None."""
        snap = _snapshot(
            _node(role="heading", name="Job Details", ref="h1"),
            _node(role="paragraph", name="Description text", ref="p1"),
        )
        assert detect_intermediate_page(snap) is None

    def test_empty_snapshot(self):
        """Empty snapshot → returns None."""
        snap = _snapshot()
        assert detect_intermediate_page(snap) is None

    def test_case_insensitive(self):
        """Detection is case-insensitive."""
        snap = _snapshot(
            _node(role="button", name="APPLY NOW", ref="b1"),
        )
        assert detect_intermediate_page(snap) == "b1"

    def test_nested_apply_button(self):
        """Apply button nested in a container is detected."""
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="group",
                    name="Job Actions",
                    ref="g1",
                    children=[
                        _node(role="button", name="Apply Now", ref="b1"),
                    ],
                ),
            ],
        )
        assert detect_intermediate_page(snap) == "b1"

    def test_combobox_counts_as_form_field(self):
        """A combobox is an interactive form field — page is not intermediate."""
        snap = _snapshot(
            _node(role="combobox", name="Country", ref="c1"),
            _node(role="button", name="Apply Now", ref="b1"),
        )
        assert detect_intermediate_page(snap) is None


# ---------------------------------------------------------------------------
# Import LearnedNavAction and serialization functions
# ---------------------------------------------------------------------------

import json
from pathlib import Path

from autofill_pw.site_classifier import (
    LearnedNavAction,
    load_learned_actions,
    replay_learned_actions,
    save_learned_actions,
)


# ---------------------------------------------------------------------------
# LearnedNavAction dataclass tests
# ---------------------------------------------------------------------------

class TestLearnedNavAction:
    """Tests for the LearnedNavAction dataclass."""

    def test_fields(self):
        """LearnedNavAction stores all four fields."""
        action = LearnedNavAction(
            url_pattern=r"careers\.example\.com",
            element_role="button",
            element_name="Apply Now",
            action="click",
        )
        assert action.url_pattern == r"careers\.example\.com"
        assert action.element_role == "button"
        assert action.element_name == "Apply Now"
        assert action.action == "click"

    def test_dismiss_action(self):
        """LearnedNavAction supports 'dismiss' action."""
        action = LearnedNavAction(
            url_pattern=r"example\.com",
            element_role="link",
            element_name="Close",
            action="dismiss",
        )
        assert action.action == "dismiss"


# ---------------------------------------------------------------------------
# load_learned_actions tests
# ---------------------------------------------------------------------------

class TestLoadLearnedActions:
    """Tests for load_learned_actions."""

    def test_load_valid_file(self, tmp_path: Path):
        """Load a valid JSON file with actions."""
        data = {
            "actions": [
                {
                    "url_pattern": r"careers\.familydollar\.com",
                    "element_role": "button",
                    "element_name": "Apply Now",
                    "action": "click",
                },
                {
                    "url_pattern": r"jobs\.example\.com",
                    "element_role": "link",
                    "element_name": "Dismiss",
                    "action": "dismiss",
                },
            ]
        }
        path = tmp_path / "learned_actions.json"
        path.write_text(json.dumps(data), encoding="utf-8")

        actions = load_learned_actions(path)
        assert len(actions) == 2
        assert actions[0].url_pattern == r"careers\.familydollar\.com"
        assert actions[0].element_role == "button"
        assert actions[0].element_name == "Apply Now"
        assert actions[0].action == "click"
        assert actions[1].url_pattern == r"jobs\.example\.com"

    def test_load_empty_actions(self, tmp_path: Path):
        """Load a file with an empty actions list."""
        path = tmp_path / "learned_actions.json"
        path.write_text(json.dumps({"actions": []}), encoding="utf-8")

        actions = load_learned_actions(path)
        assert actions == []

    def test_load_nonexistent_file(self, tmp_path: Path):
        """Return empty list when file does not exist."""
        path = tmp_path / "nonexistent.json"
        actions = load_learned_actions(path)
        assert actions == []

    def test_load_corrupt_json(self, tmp_path: Path):
        """Return empty list when file contains invalid JSON."""
        path = tmp_path / "corrupt.json"
        path.write_text("not valid json {{{", encoding="utf-8")

        actions = load_learned_actions(path)
        assert actions == []

    def test_load_missing_keys(self, tmp_path: Path):
        """Return empty list when action entries are missing required keys."""
        data = {
            "actions": [
                {"url_pattern": "example.com"}  # missing other keys
            ]
        }
        path = tmp_path / "bad_keys.json"
        path.write_text(json.dumps(data), encoding="utf-8")

        actions = load_learned_actions(path)
        assert actions == []


# ---------------------------------------------------------------------------
# save_learned_actions tests
# ---------------------------------------------------------------------------

class TestSaveLearnedActions:
    """Tests for save_learned_actions."""

    def test_save_and_read_back(self, tmp_path: Path):
        """Save actions and verify the JSON structure."""
        actions = [
            LearnedNavAction(
                url_pattern=r"careers\.example\.com",
                element_role="button",
                element_name="Apply Now",
                action="click",
            ),
        ]
        path = tmp_path / "output.json"
        save_learned_actions(actions, path)

        data = json.loads(path.read_text(encoding="utf-8"))
        assert "actions" in data
        assert len(data["actions"]) == 1
        assert data["actions"][0]["url_pattern"] == r"careers\.example\.com"
        assert data["actions"][0]["element_role"] == "button"
        assert data["actions"][0]["element_name"] == "Apply Now"
        assert data["actions"][0]["action"] == "click"

    def test_save_empty_list(self, tmp_path: Path):
        """Save an empty list produces valid JSON with empty actions array."""
        path = tmp_path / "empty.json"
        save_learned_actions([], path)

        data = json.loads(path.read_text(encoding="utf-8"))
        assert data == {"actions": []}

    def test_creates_parent_directories(self, tmp_path: Path):
        """Save creates parent directories if they don't exist."""
        path = tmp_path / "nested" / "deep" / "learned_actions.json"
        actions = [
            LearnedNavAction(
                url_pattern="example",
                element_role="button",
                element_name="OK",
                action="click",
            ),
        ]
        save_learned_actions(actions, path)
        assert path.exists()

    def test_round_trip(self, tmp_path: Path):
        """Save then load produces equivalent actions."""
        original = [
            LearnedNavAction(
                url_pattern=r"careers\.familydollar\.com",
                element_role="button",
                element_name="Apply Now",
                action="click",
            ),
            LearnedNavAction(
                url_pattern=r"jobs\.acme\.com/apply",
                element_role="link",
                element_name="Close Banner",
                action="dismiss",
            ),
        ]
        path = tmp_path / "roundtrip.json"
        save_learned_actions(original, path)
        loaded = load_learned_actions(path)

        assert len(loaded) == len(original)
        for orig, load in zip(original, loaded):
            assert orig.url_pattern == load.url_pattern
            assert orig.element_role == load.element_role
            assert orig.element_name == load.element_name
            assert orig.action == load.action


# ---------------------------------------------------------------------------
# replay_learned_actions tests
# ---------------------------------------------------------------------------

class _FakeBrowser:
    """Minimal fake browser for replay_learned_actions tests."""

    def __init__(self, snapshot_data: dict):
        self._snapshot = snapshot_data
        self.clicked_refs: list[str] = []

    def navigate(self, url: str) -> None:
        pass

    def click(self, ref: str) -> None:
        self.clicked_refs.append(ref)

    def type(self, ref: str, text: str) -> None:
        pass

    def snapshot(self) -> dict:
        return self._snapshot

    def select_option(self, ref: str, value: str) -> None:
        pass

    def triple_click(self, ref: str) -> None:
        pass


class TestReplayLearnedActions:
    """Tests for replay_learned_actions."""

    def test_matching_action_is_replayed(self):
        """An action whose url_pattern matches the URL is replayed."""
        snap = _snapshot(
            _node(role="button", name="Apply Now", ref="b1"),
        )
        browser = _FakeBrowser(snap)
        actions = [
            LearnedNavAction(
                url_pattern=r"careers\.example\.com",
                element_role="button",
                element_name="Apply Now",
                action="click",
            ),
        ]
        result = replay_learned_actions(
            "https://careers.example.com/jobs/123",
            actions,
            browser=browser,
        )
        assert result is True
        assert browser.clicked_refs == ["b1"]

    def test_non_matching_pattern_not_replayed(self):
        """An action whose url_pattern does not match is skipped."""
        snap = _snapshot(
            _node(role="button", name="Apply Now", ref="b1"),
        )
        browser = _FakeBrowser(snap)
        actions = [
            LearnedNavAction(
                url_pattern=r"other\.site\.com",
                element_role="button",
                element_name="Apply Now",
                action="click",
            ),
        ]
        result = replay_learned_actions(
            "https://careers.example.com/jobs/123",
            actions,
            browser=browser,
        )
        assert result is False
        assert browser.clicked_refs == []

    def test_element_not_found_skipped(self):
        """If the element is not in the snapshot, the action is skipped."""
        snap = _snapshot(
            _node(role="button", name="Submit", ref="b1"),
        )
        browser = _FakeBrowser(snap)
        actions = [
            LearnedNavAction(
                url_pattern=r"example\.com",
                element_role="button",
                element_name="Apply Now",
                action="click",
            ),
        ]
        result = replay_learned_actions(
            "https://example.com/apply",
            actions,
            browser=browser,
        )
        assert result is False
        assert browser.clicked_refs == []

    def test_multiple_matching_actions(self):
        """Multiple matching actions are all replayed."""
        snap = _snapshot(
            _node(role="button", name="Accept Cookies", ref="b1"),
            _node(role="button", name="Apply Now", ref="b2"),
        )
        browser = _FakeBrowser(snap)
        actions = [
            LearnedNavAction(
                url_pattern=r"example\.com",
                element_role="button",
                element_name="Accept Cookies",
                action="dismiss",
            ),
            LearnedNavAction(
                url_pattern=r"example\.com",
                element_role="button",
                element_name="Apply Now",
                action="click",
            ),
        ]
        result = replay_learned_actions(
            "https://example.com/apply",
            actions,
            browser=browser,
        )
        assert result is True
        assert browser.clicked_refs == ["b1", "b2"]

    def test_empty_actions_list(self):
        """Empty actions list returns False."""
        snap = _snapshot()
        browser = _FakeBrowser(snap)
        result = replay_learned_actions(
            "https://example.com",
            [],
            browser=browser,
        )
        assert result is False

    def test_invalid_regex_pattern_skipped(self):
        """An action with an invalid regex pattern is skipped gracefully."""
        snap = _snapshot(
            _node(role="button", name="Apply Now", ref="b1"),
        )
        browser = _FakeBrowser(snap)
        actions = [
            LearnedNavAction(
                url_pattern=r"[invalid(regex",
                element_role="button",
                element_name="Apply Now",
                action="click",
            ),
        ]
        result = replay_learned_actions(
            "https://example.com",
            actions,
            browser=browser,
        )
        assert result is False
        assert browser.clicked_refs == []

    def test_case_insensitive_element_matching(self):
        """Element role and name matching is case-insensitive."""
        snap = _snapshot(
            _node(role="button", name="apply now", ref="b1"),
        )
        browser = _FakeBrowser(snap)
        actions = [
            LearnedNavAction(
                url_pattern=r"example\.com",
                element_role="Button",
                element_name="Apply Now",
                action="click",
            ),
        ]
        result = replay_learned_actions(
            "https://example.com/apply",
            actions,
            browser=browser,
        )
        assert result is True
        assert browser.clicked_refs == ["b1"]



# ---------------------------------------------------------------------------
# Import classify_external_page
# ---------------------------------------------------------------------------

from autofill_pw.site_classifier import classify_external_page


# ---------------------------------------------------------------------------
# Fake browser for classify_external_page tests
# ---------------------------------------------------------------------------

class _SequentialFakeBrowser:
    """Fake browser that returns a sequence of snapshots.

    Each call to ``snapshot()`` returns the next snapshot in the sequence.
    If the sequence is exhausted, the last snapshot is returned repeatedly.

    Tracks all ``navigate`` and ``click`` calls for assertions.
    """

    def __init__(self, snapshots: list[dict]):
        assert snapshots, "Must provide at least one snapshot"
        self._snapshots = list(snapshots)
        self._snapshot_idx = 0
        self.navigated_urls: list[str] = []
        self.clicked_refs: list[str] = []

    def navigate(self, url: str) -> None:
        self.navigated_urls.append(url)

    def click(self, ref: str) -> None:
        self.clicked_refs.append(ref)

    def type(self, ref: str, text: str) -> None:
        pass

    def snapshot(self) -> dict:
        idx = min(self._snapshot_idx, len(self._snapshots) - 1)
        snap = self._snapshots[idx]
        self._snapshot_idx += 1
        return snap

    def select_option(self, ref: str, value: str) -> None:
        pass

    def triple_click(self, ref: str) -> None:
        pass


# ---------------------------------------------------------------------------
# classify_external_page tests
# ---------------------------------------------------------------------------

class TestClassifyExternalPage:
    """Tests for the classify_external_page orchestration function."""

    def test_direct_apply_page(self):
        """A page with application form fields is classified as direct_apply."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email", ref="e3"),
            _node(role="textbox", name="Phone", ref="e4"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://careers.example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.external_url == "https://careers.example.com/apply"
        assert result.confidence == "high"
        assert browser.navigated_urls == ["https://careers.example.com/apply"]

    def test_sign_in_required_page(self):
        """A page with sign-in form is classified as sign_in_required."""
        snap = _snapshot(
            _node(role="heading", name="Sign In", ref="h1"),
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://ats.example.com/login",
            browser=browser,
        )
        assert result.classification == PageClassification.SIGN_IN_REQUIRED
        assert result.external_url == "https://ats.example.com/login"

    def test_captcha_detected(self):
        """A page with CAPTCHA is classified as unknown with CAPTCHA signal."""
        snap = _snapshot(
            _node(role="group", name="Complete the CAPTCHA", ref="g1"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://protected.example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.UNKNOWN
        assert result.external_url == "https://protected.example.com/apply"
        assert result.confidence == "low"
        assert "CAPTCHA detected" in result.signals

    def test_cookie_banner_dismissed(self):
        """Cookie banner is dismissed before classification."""
        # First snapshot: cookie banner present
        snap_with_cookie = _snapshot(
            _node(role="button", name="Accept All", ref="cookie1"),
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Phone", ref="e3"),
        )
        # Second snapshot: after cookie dismissed, form visible
        snap_form = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Phone", ref="e3"),
        )
        browser = _SequentialFakeBrowser([snap_with_cookie, snap_form])
        result = classify_external_page(
            "https://careers.example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.DIRECT_APPLY
        assert "cookie1" in browser.clicked_refs

    def test_intermediate_page_followed(self):
        """Intermediate page is clicked through to reach the form."""
        # First snapshot: intermediate page with Apply Now button, no form fields
        snap_intermediate = _snapshot(
            _node(role="heading", name="Software Engineer", ref="h1"),
            _node(role="button", name="Apply Now", ref="apply1"),
        )
        # Second snapshot: actual application form
        snap_form = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email", ref="e3"),
        )
        browser = _SequentialFakeBrowser([snap_intermediate, snap_form])
        result = classify_external_page(
            "https://careers.example.com/job/123",
            browser=browser,
        )
        assert result.classification == PageClassification.DIRECT_APPLY
        assert "apply1" in browser.clicked_refs
        assert result.external_url == "https://careers.example.com/job/123"

    def test_cookie_then_intermediate_then_form(self):
        """Cookie banner → intermediate page → form: full chain."""
        # Snapshot 1: cookie banner (no form fields, has cookie button)
        snap_cookie = _snapshot(
            _node(role="button", name="Accept All", ref="cookie1"),
        )
        # Snapshot 2: after cookie dismissed, intermediate page
        snap_intermediate = _snapshot(
            _node(role="heading", name="Job Details", ref="h1"),
            _node(role="button", name="Apply Now", ref="apply1"),
        )
        # Snapshot 3: actual form
        snap_form = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Phone", ref="e3"),
        )
        browser = _SequentialFakeBrowser([snap_cookie, snap_intermediate, snap_form])
        result = classify_external_page(
            "https://careers.example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.DIRECT_APPLY
        assert "cookie1" in browser.clicked_refs
        assert "apply1" in browser.clicked_refs

    def test_max_redirects_limit(self):
        """Stops following intermediate pages after max_redirects."""
        # All snapshots are intermediate pages — should stop after max_redirects
        snap_intermediate = _snapshot(
            _node(role="heading", name="Job Details", ref="h1"),
            _node(role="button", name="Apply Now", ref="apply1"),
        )
        # After max_redirects, classify whatever is on screen
        snap_unknown = _snapshot(
            _node(role="heading", name="Something Else", ref="h2"),
        )
        # 3 intermediate snapshots + 1 final
        browser = _SequentialFakeBrowser(
            [snap_intermediate, snap_intermediate, snap_intermediate, snap_unknown],
        )
        result = classify_external_page(
            "https://careers.example.com/apply",
            browser=browser,
            max_redirects=3,
        )
        # Should have clicked through 3 intermediate pages
        assert browser.clicked_refs.count("apply1") == 3
        # Final classification is unknown (the snap_unknown page)
        assert result.classification == PageClassification.UNKNOWN

    def test_captcha_after_cookie_dismiss(self):
        """CAPTCHA detected after dismissing cookie banner."""
        snap_cookie = _snapshot(
            _node(role="button", name="Accept All", ref="cookie1"),
        )
        snap_captcha = _snapshot(
            _node(role="group", name="Cloudflare Turnstile", ref="g1"),
        )
        browser = _SequentialFakeBrowser([snap_cookie, snap_captcha])
        result = classify_external_page(
            "https://protected.example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.UNKNOWN
        assert "CAPTCHA detected" in result.signals
        assert "cookie1" in browser.clicked_refs

    def test_learned_actions_replayed(self, tmp_path: Path):
        """Learned actions are loaded and replayed before classification."""
        # Set up learned actions file
        data = {
            "actions": [
                {
                    "url_pattern": r"careers\.example\.com",
                    "element_role": "button",
                    "element_name": "Continue",
                    "action": "click",
                },
            ],
        }
        actions_path = tmp_path / "learned_actions.json"
        actions_path.write_text(json.dumps(data), encoding="utf-8")

        # First snapshot (for replay): has the Continue button
        snap_replay = _snapshot(
            _node(role="button", name="Continue", ref="cont1"),
        )
        # Second snapshot (after replay): actual form
        snap_form = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Phone", ref="e3"),
        )
        browser = _SequentialFakeBrowser([snap_replay, snap_form])
        result = classify_external_page(
            "https://careers.example.com/apply",
            browser=browser,
            learned_actions_path=actions_path,
        )
        assert result.classification == PageClassification.DIRECT_APPLY
        assert "cont1" in browser.clicked_refs

    def test_learned_actions_path_none(self):
        """No learned actions path → no replay, just classify."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Phone", ref="e2"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://careers.example.com/apply",
            browser=browser,
            learned_actions_path=None,
        )
        assert result.classification == PageClassification.DIRECT_APPLY

    def test_learned_actions_file_missing(self, tmp_path: Path):
        """Missing learned actions file → no replay, just classify."""
        missing_path = tmp_path / "nonexistent.json"
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Phone", ref="e2"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://careers.example.com/apply",
            browser=browser,
            learned_actions_path=missing_path,
        )
        assert result.classification == PageClassification.DIRECT_APPLY

    def test_unknown_page_no_signals(self):
        """A page with no recognizable signals is classified as unknown."""
        snap = _snapshot(
            _node(role="heading", name="Welcome", ref="h1"),
            _node(role="paragraph", name="Some content", ref="p1"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://example.com/page",
            browser=browser,
        )
        assert result.classification == PageClassification.UNKNOWN
        assert result.external_url == "https://example.com/page"

    def test_external_url_set_on_result(self):
        """The external_url is always set on the returned result."""
        snap = _snapshot()
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://example.com/apply",
            browser=browser,
        )
        assert result.external_url == "https://example.com/apply"


# ---------------------------------------------------------------------------
# Import attempt_sign_in
# ---------------------------------------------------------------------------

from autofill_pw.site_classifier import attempt_sign_in


# ---------------------------------------------------------------------------
# Fake browser for attempt_sign_in tests
# ---------------------------------------------------------------------------

class _SignInFakeBrowser:
    """Fake browser that tracks type/click calls and returns a post-sign-in snapshot."""

    def __init__(self, post_snapshot: dict):
        self._post_snapshot = post_snapshot
        self.typed: list[tuple[str, str]] = []  # (ref, text)
        self.clicked_refs: list[str] = []

    def navigate(self, url: str) -> None:
        pass

    def click(self, ref: str) -> None:
        self.clicked_refs.append(ref)

    def type(self, ref: str, text: str) -> None:
        self.typed.append((ref, text))

    def snapshot(self) -> dict:
        return self._post_snapshot

    def select_option(self, ref: str, value: str) -> None:
        pass

    def triple_click(self, ref: str) -> None:
        pass


# ---------------------------------------------------------------------------
# attempt_sign_in tests
# ---------------------------------------------------------------------------

class TestAttemptSignIn:
    """Tests for the attempt_sign_in function."""

    def test_successful_sign_in_with_submit_button(self):
        """Email + password fields + submit button → fills and clicks, returns snapshot."""
        snap = _snapshot(
            _node(role="heading", name="Sign In", ref="h1"),
            _node(role="textbox", name="Email Address", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
            _node(role="button", name="Sign In", ref="b1"),
        )
        post_snap = _snapshot(
            _node(role="heading", name="Dashboard", ref="h2"),
        )
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="secret123",
        )

        assert result is not None
        assert result == post_snap
        assert ("e1", "user@example.com") in browser.typed
        assert ("e2", "secret123") in browser.typed
        assert "b1" in browser.clicked_refs

    def test_successful_sign_in_without_submit_button(self):
        """Email + password fields but no submit button → fills fields, returns snapshot."""
        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        post_snap = _snapshot(
            _node(role="heading", name="Welcome", ref="h1"),
        )
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is not None
        assert result == post_snap
        assert len(browser.typed) == 2
        assert browser.clicked_refs == []

    def test_missing_email_field_returns_none(self):
        """No email/username field → returns None without typing."""
        snap = _snapshot(
            _node(role="textbox", name="Password", ref="e1"),
            _node(role="button", name="Sign In", ref="b1"),
        )
        browser = _SignInFakeBrowser(_snapshot())

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is None
        assert browser.typed == []
        assert browser.clicked_refs == []

    def test_missing_password_field_returns_none(self):
        """No password field → returns None without typing."""
        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="button", name="Sign In", ref="b1"),
        )
        browser = _SignInFakeBrowser(_snapshot())

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is None
        assert browser.typed == []

    def test_username_field_detected(self):
        """A textbox named 'Username' is detected as the email/user field."""
        snap = _snapshot(
            _node(role="textbox", name="Username", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        post_snap = _snapshot()
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="myuser",
            gate_password="pass",
        )

        assert result is not None
        assert ("e1", "myuser") in browser.typed
        assert ("e2", "pass") in browser.typed

    def test_user_id_field_detected(self):
        """A textbox named 'User ID' is detected (contains 'user')."""
        snap = _snapshot(
            _node(role="textbox", name="User ID", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )
        post_snap = _snapshot()
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="myuser",
            gate_password="pass",
        )

        assert result is not None
        assert ("e1", "myuser") in browser.typed

    def test_log_in_submit_button_detected(self):
        """A 'Log In' button is detected as the submit button."""
        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
            _node(role="button", name="Log In", ref="b1"),
        )
        post_snap = _snapshot()
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is not None
        assert "b1" in browser.clicked_refs

    def test_submit_button_detected(self):
        """A 'Submit' button is detected as the submit button."""
        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
            _node(role="button", name="Submit", ref="b1"),
        )
        post_snap = _snapshot()
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is not None
        assert "b1" in browser.clicked_refs

    def test_case_insensitive_field_detection(self):
        """Field detection is case-insensitive."""
        snap = _snapshot(
            _node(role="textbox", name="EMAIL ADDRESS", ref="e1"),
            _node(role="textbox", name="PASSWORD", ref="e2"),
            _node(role="button", name="SIGN IN", ref="b1"),
        )
        post_snap = _snapshot()
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is not None
        assert ("e1", "user@example.com") in browser.typed
        assert ("e2", "pass") in browser.typed
        assert "b1" in browser.clicked_refs

    def test_nested_fields_detected(self):
        """Fields nested in a form group are detected."""
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="form",
                    name="Login",
                    ref="f1",
                    children=[
                        _node(role="textbox", name="Email", ref="e1"),
                        _node(role="textbox", name="Password", ref="e2"),
                        _node(role="button", name="Sign In", ref="b1"),
                    ],
                ),
            ],
        )
        post_snap = _snapshot()
        browser = _SignInFakeBrowser(post_snap)

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is not None
        assert ("e1", "user@example.com") in browser.typed
        assert ("e2", "pass") in browser.typed
        assert "b1" in browser.clicked_refs

    def test_empty_snapshot_returns_none(self):
        """An empty snapshot with no fields → returns None."""
        snap = _snapshot()
        browser = _SignInFakeBrowser(_snapshot())

        result = attempt_sign_in(
            snap,
            browser=browser,
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is None

    def test_browser_exception_returns_none(self):
        """If the browser raises an exception, returns None."""

        class _ExplodingBrowser:
            def navigate(self, url: str) -> None:
                pass

            def click(self, ref: str) -> None:
                raise RuntimeError("Browser crashed")

            def type(self, ref: str, text: str) -> None:
                raise RuntimeError("Browser crashed")

            def snapshot(self) -> dict:
                return {}

            def select_option(self, ref: str, value: str) -> None:
                pass

            def triple_click(self, ref: str) -> None:
                pass

        snap = _snapshot(
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
        )

        result = attempt_sign_in(
            snap,
            browser=_ExplodingBrowser(),
            gate_email="user@example.com",
            gate_password="pass",
        )

        assert result is None


# ---------------------------------------------------------------------------
# Import _classify_by_url for direct testing
# ---------------------------------------------------------------------------

from autofill_pw.site_classifier import _classify_by_url


# ---------------------------------------------------------------------------
# Task 8.1: detect_captcha keyword coverage tests
# ---------------------------------------------------------------------------

class TestDetectCaptchaKeywordCoverage:
    """Verify detect_captcha searches for ALL required CAPTCHA keywords.

    Requirements: 10.3
    """

    def test_im_not_a_robot_without_apostrophe(self):
        """A node with 'im not a robot' (no apostrophe) → True."""
        snap = _snapshot(
            _node(role="paragraph", name="im not a robot", ref="p1"),
        )
        assert detect_captcha(snap) is True

    def test_all_captcha_keywords_detected(self):
        """Each individual CAPTCHA keyword is detected when present alone."""
        keywords_and_names = [
            ("captcha", "Please complete the captcha"),
            ("turnstile", "Cloudflare Turnstile verification"),
            ("challenge", "Security challenge required"),
            ("verify you are human", "Please verify you are human"),
            ("i'm not a robot", "I'm not a robot"),
            ("im not a robot", "im not a robot check"),
        ]
        for _kw, name in keywords_and_names:
            snap = _snapshot(
                _node(role="group", name=name, ref="g1"),
            )
            assert detect_captcha(snap) is True, (
                f"detect_captcha should return True for keyword in '{name}'"
            )

    def test_case_insensitive_captcha_detection(self):
        """CAPTCHA keywords are matched case-insensitively."""
        snap = _snapshot(
            _node(role="heading", name="COMPLETE THE CAPTCHA", ref="h1"),
        )
        assert detect_captcha(snap) is True

    def test_no_captcha_keywords_returns_false(self):
        """A snapshot with no CAPTCHA keywords → False."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="button", name="Submit Application", ref="b1"),
        )
        assert detect_captcha(snap) is False


# ---------------------------------------------------------------------------
# Task 8.1: _classify_by_url Greenhouse handling tests
# ---------------------------------------------------------------------------

class TestClassifyByUrlGreenhouse:
    """Verify _classify_by_url returns DIRECT_APPLY with high confidence for greenhouse.io URLs.

    Requirements: 4.1
    """

    def test_greenhouse_io_returns_direct_apply(self):
        """A greenhouse.io URL → DIRECT_APPLY with high confidence."""
        result = _classify_by_url("https://job-boards.greenhouse.io/company/jobs/123")
        assert result is not None
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "high"

    def test_greenhouse_io_includes_iframe_signal(self):
        """Greenhouse classification includes the iframe selector signal."""
        result = _classify_by_url("https://job-boards.greenhouse.io/company/jobs/456")
        assert result is not None
        assert any("grnhse_iframe" in s for s in result.signals)

    def test_greenhouse_io_sets_external_url(self):
        """Greenhouse classification sets external_url to the input URL."""
        url = "https://boards.greenhouse.io/mycompany/jobs/789"
        result = _classify_by_url(url)
        assert result is not None
        assert result.external_url == url

    def test_greenhouse_io_case_insensitive(self):
        """Greenhouse domain matching is case-insensitive."""
        result = _classify_by_url("https://boards.GREENHOUSE.IO/company/jobs/123")
        assert result is not None
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "high"

    def test_non_greenhouse_url_returns_none(self):
        """A non-ATS URL → None (no URL-based classification)."""
        result = _classify_by_url("https://careers.example.com/apply")
        assert result is None

    def test_workday_url_not_greenhouse(self):
        """A Workday URL is not classified as Greenhouse."""
        result = _classify_by_url("https://company.myworkdayjobs.com/en-US/careers")
        assert result is not None
        assert result.classification != PageClassification.DIRECT_APPLY


# ---------------------------------------------------------------------------
# Task 8.1: classify_external_page CAPTCHA signal tests
# ---------------------------------------------------------------------------

class TestClassifyExternalPageCaptchaSignal:
    """Verify classify_external_page returns UNKNOWN with 'CAPTCHA detected' signal.

    Requirements: 10.1, 10.2
    """

    def test_captcha_returns_unknown_with_signal(self):
        """CAPTCHA on page → UNKNOWN classification with 'CAPTCHA detected' signal."""
        snap = _snapshot(
            _node(role="group", name="Verify you are human", ref="g1"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.UNKNOWN
        assert result.confidence == "low"
        assert "CAPTCHA detected" in result.signals
        assert result.external_url == "https://example.com/apply"

    def test_turnstile_captcha_returns_unknown(self):
        """Turnstile CAPTCHA → UNKNOWN with 'CAPTCHA detected' signal."""
        snap = _snapshot(
            _node(role="group", name="Cloudflare Turnstile", ref="g1"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.UNKNOWN
        assert "CAPTCHA detected" in result.signals

    def test_im_not_a_robot_captcha_returns_unknown(self):
        """'I'm not a robot' checkbox → UNKNOWN with 'CAPTCHA detected' signal."""
        snap = _snapshot(
            _node(role="checkbox", name="I'm not a robot", ref="c1"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://example.com/apply",
            browser=browser,
        )
        assert result.classification == PageClassification.UNKNOWN
        assert "CAPTCHA detected" in result.signals

    def test_greenhouse_url_with_captcha_on_snapshot(self):
        """Greenhouse URL but CAPTCHA in snapshot → URL classification takes precedence
        (URL-based classification happens before snapshot CAPTCHA check)."""
        # For Greenhouse URLs, _classify_by_url returns immediately with DIRECT_APPLY.
        # The snapshot is still taken to refine, but CAPTCHA check happens in the
        # non-URL-based path. Greenhouse URL classification takes precedence.
        snap = _snapshot(
            _node(role="group", name="Complete the CAPTCHA", ref="g1"),
        )
        browser = _SequentialFakeBrowser([snap])
        result = classify_external_page(
            "https://boards.greenhouse.io/company/jobs/123",
            browser=browser,
        )
        # URL-based classification returns DIRECT_APPLY for greenhouse.io
        # The snapshot refinement doesn't override to UNKNOWN for CAPTCHA
        # because the refinement only overrides for sign_in/account_creation
        assert result.classification == PageClassification.DIRECT_APPLY
        assert result.confidence == "high"
