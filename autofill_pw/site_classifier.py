"""Site classifier for external job application pages.

Classifies external application landing pages into categories by analysing
Playwright MCP accessibility snapshots.  Categories are:

- **Direct Apply** — the form loads immediately with standard application
  fields (first name, last name, email, phone, resume upload).
- **Sign-In Required** — the page presents a login form before the
  application is accessible.
- **Account Creation Required** — the page requires creating a new account
  before the application is accessible.
- **Unknown** — the page does not match any recognised pattern.

Public API
----------
- :class:`PageClassification` — enum of page categories
- :class:`ClassificationResult` — structured classification output
- :class:`ClassifierBrowserOps` — protocol for browser operations
- :func:`classify_page` — analyse a snapshot and return classification
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)


class PageClassification(str, Enum):
    """Category assigned to an external application page."""

    DIRECT_APPLY = "direct_apply"
    SIGN_IN_REQUIRED = "sign_in_required"
    ACCOUNT_CREATION_REQUIRED = "account_creation_required"
    UNKNOWN = "unknown"


@dataclass
class ClassificationResult:
    """Result of classifying an external application page."""

    classification: PageClassification
    external_url: str
    confidence: str  # "high", "medium", "low"
    signals: list[str] = field(default_factory=list)  # Human-readable reasons


class ClassifierBrowserOps(Protocol):
    """Browser operations needed by the classifier."""

    def navigate(self, url: str) -> None: ...
    def click(self, ref: str) -> None: ...
    def type(self, ref: str, text: str) -> None: ...
    def snapshot(self) -> dict: ...
    def select_option(self, ref: str, value: str) -> None: ...
    def triple_click(self, ref: str) -> None: ...


# ── Signal keyword constants ──────────────────────────────────────────────

# Roles considered interactive form elements in accessibility snapshots.
_INTERACTIVE_ROLES: set[str] = {
    "textbox",
    "combobox",
    "listbox",
    "checkbox",
    "radio",
    "file",
    "fileinput",
}

# Domain patterns for known ATS platforms.
WORKDAY_DOMAIN_PATTERN = r"\.myworkdayjobs\.com"
GREENHOUSE_IFRAME_ID = "grnhse_iframe"

# Direct-apply form field label keywords that are *unambiguously*
# application-specific (case-insensitive).  "email" is intentionally
# excluded because it appears on both application and sign-in pages.
_DIRECT_APPLY_KEYWORDS: list[str] = [
    "first name",
    "last name",
    "phone",
    "resume",
    "upload",
    "preferred name",
    "location (city)",
    "compensation",
    "how did you hear",
]

# "email" is an ambiguous signal — it appears on application forms,
# sign-in forms, and account creation forms.  It only counts toward
# direct-apply when other application-specific fields are present.
_AMBIGUOUS_KEYWORDS: list[str] = [
    "email",
]

# Sign-in page label/text keywords (case-insensitive).
_SIGN_IN_KEYWORDS: list[str] = [
    "sign in",
    "log in",
]

# Account creation page label/text keywords (case-insensitive).
_ACCOUNT_CREATION_KEYWORDS: list[str] = [
    "create account",
    "create an account",
    "register",
    "sign up",
    "verify password",
    "verify new password",
    "password requirements",
]


# ── Snapshot tree helpers ─────────────────────────────────────────────────

def _collect_interactive_labels(node: dict) -> list[str]:
    """Walk the accessibility tree and return lowered labels of interactive elements."""
    labels: list[str] = []
    role = node.get("role", "").lower()
    name = node.get("name", "")

    if role in _INTERACTIVE_ROLES and name:
        labels.append(name.lower())

    for child in node.get("children", []):
        if isinstance(child, dict):
            labels.extend(_collect_interactive_labels(child))

    return labels


def _collect_all_text(node: dict) -> list[str]:
    """Walk the accessibility tree and return lowered name/text of all nodes."""
    texts: list[str] = []
    name = node.get("name", "")
    if name:
        texts.append(name.lower())

    for child in node.get("children", []):
        if isinstance(child, dict):
            texts.extend(_collect_all_text(child))

    return texts


def _has_keyword_match(keyword: str, texts: list[str]) -> bool:
    """Return True if *keyword* appears in any of the *texts*."""
    return any(keyword in t for t in texts)


# ── Classification logic ──────────────────────────────────────────────────

def classify_page(snapshot: dict) -> ClassificationResult:
    """Analyse an accessibility snapshot and return the page classification.

    The function walks the accessibility tree to find interactive elements
    (textbox, combobox, checkbox, etc.) and checks their labels against
    known signal patterns for direct-apply forms, sign-in pages, and
    account-creation pages.

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    ClassificationResult
        The classification, confidence level, and human-readable signals.
        ``external_url`` is always ``""`` — the caller sets it.
    """
    interactive_labels = _collect_interactive_labels(snapshot)
    all_texts = _collect_all_text(snapshot)

    # --- Detect signal groups ---

    # Application-specific signals (unambiguous)
    direct_apply_signals: list[str] = []
    for kw in _DIRECT_APPLY_KEYWORDS:
        if _has_keyword_match(kw, interactive_labels):
            direct_apply_signals.append(f"form field: {kw}")

    # Ambiguous signals (email) — tracked separately
    ambiguous_signals: list[str] = []
    for kw in _AMBIGUOUS_KEYWORDS:
        if _has_keyword_match(kw, interactive_labels):
            ambiguous_signals.append(f"form field: {kw}")

    # Sign-in signals from text (buttons, headings, links)
    sign_in_signals: list[str] = []
    for kw in _SIGN_IN_KEYWORDS:
        if _has_keyword_match(kw, all_texts):
            sign_in_signals.append(f"text: {kw}")

    # Sign-in pattern: email + password fields (without verify password)
    has_password_field = _has_keyword_match("password", interactive_labels)
    has_verify_password = _has_keyword_match("verify password", interactive_labels)

    if ambiguous_signals and has_password_field and not has_verify_password:
        sign_in_signals.append("fields: email + password (no verify)")

    # Account creation signals
    account_creation_signals: list[str] = []
    for kw in _ACCOUNT_CREATION_KEYWORDS:
        if kw == "verify password":
            # Check interactive labels for verify password field
            if _has_keyword_match(kw, interactive_labels):
                account_creation_signals.append(f"form field: {kw}")
        else:
            # Check all text for account creation keywords
            if _has_keyword_match(kw, all_texts):
                account_creation_signals.append(f"text: {kw}")

    has_direct = len(direct_apply_signals) > 0
    has_sign_in = len(sign_in_signals) > 0
    has_account = len(account_creation_signals) > 0

    # Ambiguous signals only count toward direct-apply when there are
    # already unambiguous application-specific signals present.
    if has_direct and ambiguous_signals:
        direct_apply_signals.extend(ambiguous_signals)

    # --- Determine classification ---

    # Direct apply: application-specific fields present, no sign-in/account signals
    if has_direct and not has_sign_in and not has_account:
        confidence = "high" if len(direct_apply_signals) >= 3 else "medium"
        return ClassificationResult(
            classification=PageClassification.DIRECT_APPLY,
            external_url="",
            confidence=confidence,
            signals=direct_apply_signals,
        )

    # Account creation: account signals present, no application-specific fields
    # (Check account creation before sign-in because verify password
    #  is a stronger signal that distinguishes creation from sign-in.)
    if has_account and not has_direct:
        confidence = "high" if len(account_creation_signals) >= 2 else "medium"
        return ClassificationResult(
            classification=PageClassification.ACCOUNT_CREATION_REQUIRED,
            external_url="",
            confidence=confidence,
            signals=account_creation_signals,
        )

    # Sign-in required: sign-in signals present, no application-specific fields
    if has_sign_in and not has_direct:
        confidence = "high" if len(sign_in_signals) >= 2 else "medium"
        return ClassificationResult(
            classification=PageClassification.SIGN_IN_REQUIRED,
            external_url="",
            confidence=confidence,
            signals=sign_in_signals,
        )

    # Conflicting signals — both application and auth signals present
    if has_direct and (has_sign_in or has_account):
        all_signals = direct_apply_signals + sign_in_signals + account_creation_signals
        return ClassificationResult(
            classification=PageClassification.DIRECT_APPLY,
            external_url="",
            confidence="low",
            signals=all_signals,
        )

    # No patterns matched
    logger.info("No classification signals found in snapshot")
    return ClassificationResult(
        classification=PageClassification.UNKNOWN,
        external_url="",
        confidence="low",
        signals=[],
    )


# ── Cookie banner keywords ────────────────────────────────────────────────

# Button names commonly used to dismiss cookie consent banners.
_COOKIE_DISMISS_KEYWORDS: list[str] = [
    "accept all",
    "accept cookies",
    "accept",
    "dismiss",
    "got it",
    "i agree",
    "ok",
]

# Roles that can represent a dismissible cookie consent button.
_COOKIE_BUTTON_ROLES: set[str] = {"button", "link"}


# ── CAPTCHA / Turnstile keywords ─────────────────────────────────────────

_CAPTCHA_KEYWORDS: list[str] = [
    "captcha",
    "turnstile",
    "challenge",
    "verify you are human",
    "i'm not a robot",
    "im not a robot",
]


# ── Intermediate page keywords ────────────────────────────────────────────

# Button/link names that indicate an intermediate "Apply Now" page.
_INTERMEDIATE_APPLY_KEYWORDS: list[str] = [
    "apply now",
    "apply for this job",
    "apply",
]

# Names to *exclude* — these are NOT intermediate apply buttons.
_INTERMEDIATE_EXCLUDE_KEYWORDS: list[str] = [
    "easy apply",
    "sign in",
    "log in",
    "sign up",
    "create account",
    "register",
]


# ── Helper detection functions ────────────────────────────────────────────

def _find_button_by_keywords(
    node: dict,
    keywords: list[str],
    roles: set[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> str | None:
    """Walk the tree and return the *ref* of the first matching button/link.

    Parameters
    ----------
    node : dict
        Root of the accessibility sub-tree to search.
    keywords : list[str]
        Lowered keywords to match against the node name.
    roles : set[str] | None
        Acceptable roles.  Defaults to ``{"button", "link"}``.
    exclude_keywords : list[str] | None
        If the node name contains any of these, skip it.

    Returns
    -------
    str | None
        The ``ref`` of the first matching node, or ``None``.
    """
    if roles is None:
        roles = {"button", "link"}
    if exclude_keywords is None:
        exclude_keywords = []

    role = node.get("role", "").lower()
    name = node.get("name", "").lower()
    ref = node.get("ref", "")

    if role in roles and name:
        # Check exclusions first
        excluded = any(ex in name for ex in exclude_keywords)
        if not excluded:
            for kw in keywords:
                if kw in name:
                    return ref

    for child in node.get("children", []):
        if isinstance(child, dict):
            result = _find_button_by_keywords(
                child, keywords, roles=roles, exclude_keywords=exclude_keywords,
            )
            if result is not None:
                return result

    return None


def detect_cookie_banner(snapshot: dict) -> str | None:
    """Find a cookie consent dismiss button ref.

    Walks the accessibility tree looking for buttons or links whose name
    matches common cookie-consent dismiss patterns (e.g. "Accept All",
    "Got it", "I agree").

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    str | None
        The ``ref`` of the dismiss button, or ``None`` if no cookie
        banner is detected.
    """
    return _find_button_by_keywords(
        snapshot,
        _COOKIE_DISMISS_KEYWORDS,
        roles=_COOKIE_BUTTON_ROLES,
    )


def detect_captcha(snapshot: dict) -> bool:
    """Return True if a CAPTCHA / Turnstile challenge is detected.

    Searches all node names and roles in the accessibility tree for
    keywords associated with CAPTCHA challenges.

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    bool
        ``True`` if a CAPTCHA indicator is found, ``False`` otherwise.
    """
    all_texts = _collect_all_text(snapshot)
    return any(
        kw in text for text in all_texts for kw in _CAPTCHA_KEYWORDS
    )


def detect_intermediate_page(snapshot: dict) -> str | None:
    """Find an "Apply Now" button on an intermediate page.

    An intermediate page is one that has an apply-type button but does
    **not** contain form fields (textbox, combobox, file input, etc.).
    If form fields are present the page is likely the actual application
    form, not an intermediate redirect page.

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    str | None
        The ``ref`` of the "Apply Now" button, or ``None`` if the page
        is not an intermediate page.
    """
    # If the page has interactive form fields, it's not an intermediate page.
    interactive_labels = _collect_interactive_labels(snapshot)
    if interactive_labels:
        return None

    return _find_button_by_keywords(
        snapshot,
        _INTERMEDIATE_APPLY_KEYWORDS,
        roles={"button", "link"},
        exclude_keywords=_INTERMEDIATE_EXCLUDE_KEYWORDS,
    )


# ── Learned navigation actions ────────────────────────────────────────────


@dataclass
class LearnedNavAction:
    """A recorded navigation action for replay on similar pages."""

    url_pattern: str  # Regex pattern matching the page URL
    element_role: str  # Accessibility role of the clicked element
    element_name: str  # Name/label of the clicked element
    action: str  # "click" or "dismiss"


def load_learned_actions(path: Path) -> list[LearnedNavAction]:
    """Load learned navigation actions from a JSON file.

    The JSON file is expected to have the structure::

        {
          "actions": [
            {
              "url_pattern": "careers\\\\.example\\\\.com",
              "element_role": "button",
              "element_name": "Apply Now",
              "action": "click"
            }
          ]
        }

    Parameters
    ----------
    path : Path
        Path to the ``learned_actions.json`` file.

    Returns
    -------
    list[LearnedNavAction]
        The loaded actions.  Returns an empty list if the file does not
        exist or cannot be parsed.
    """
    if not path.exists():
        logger.info("Learned actions file not found: %s", path)
        return []

    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        entries = data.get("actions", [])
        actions: list[LearnedNavAction] = []
        for entry in entries:
            actions.append(
                LearnedNavAction(
                    url_pattern=entry["url_pattern"],
                    element_role=entry["element_role"],
                    element_name=entry["element_name"],
                    action=entry["action"],
                )
            )
        return actions
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        logger.warning("Failed to load learned actions from %s: %s", path, exc)
        return []


def save_learned_actions(actions: list[LearnedNavAction], path: Path) -> None:
    """Persist learned navigation actions to a JSON file.

    Creates parent directories if they do not exist.

    Parameters
    ----------
    actions : list[LearnedNavAction]
        The actions to persist.
    path : Path
        Destination file path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "actions": [
            {
                "url_pattern": a.url_pattern,
                "element_role": a.element_role,
                "element_name": a.element_name,
                "action": a.action,
            }
            for a in actions
        ]
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def replay_learned_actions(
    url: str,
    actions: list[LearnedNavAction],
    *,
    browser: ClassifierBrowserOps,
) -> bool:
    """Replay matching learned actions for the given URL.

    For each action whose ``url_pattern`` regex matches *url*, the
    function takes a snapshot, searches for an element matching the
    action's ``element_role`` and ``element_name``, and clicks it.

    Parameters
    ----------
    url : str
        The current page URL to match against action patterns.
    actions : list[LearnedNavAction]
        The learned actions to consider.
    browser : ClassifierBrowserOps
        Browser adapter for taking snapshots and clicking elements.

    Returns
    -------
    bool
        ``True`` if at least one action was replayed, ``False`` otherwise.
    """
    any_replayed = False

    for act in actions:
        try:
            if not re.search(act.url_pattern, url):
                continue
        except re.error:
            logger.warning("Invalid regex in learned action: %s", act.url_pattern)
            continue

        snapshot = browser.snapshot()
        ref = _find_element_by_role_and_name(
            snapshot, act.element_role, act.element_name,
        )
        if ref is None:
            logger.info(
                "Learned action element not found: role=%s name=%s",
                act.element_role,
                act.element_name,
            )
            continue

        logger.info(
            "Replaying learned action: %s on %s (ref=%s)",
            act.action,
            act.element_name,
            ref,
        )
        browser.click(ref)
        any_replayed = True

    return any_replayed


def _find_element_by_role_and_name(
    node: dict,
    role: str,
    name: str,
) -> str | None:
    """Walk the accessibility tree and return the ref of the first element
    matching the given role and name (case-insensitive).

    Parameters
    ----------
    node : dict
        Root of the accessibility sub-tree.
    role : str
        The accessibility role to match.
    name : str
        The element name/label to match.

    Returns
    -------
    str | None
        The ``ref`` of the matching element, or ``None``.
    """
    node_role = node.get("role", "").lower()
    node_name = node.get("name", "").lower()
    ref = node.get("ref", "")

    if node_role == role.lower() and node_name == name.lower() and ref:
        return ref

    for child in node.get("children", []):
        if isinstance(child, dict):
            result = _find_element_by_role_and_name(child, role, name)
            if result is not None:
                return result

    return None


# ── External page classification orchestration ────────────────────────────

_WAIT_AFTER_CLICK_SECONDS = 2.0


def classify_external_page(
    external_url: str,
    *,
    browser: ClassifierBrowserOps,
    learned_actions_path: Path | None = None,
    max_redirects: int = 3,
) -> ClassificationResult:
    """Full classification: navigate → dismiss banners → follow intermediates → classify.

    Orchestrates the complete classification workflow for an external
    application page:

    1. Navigate to *external_url*.
    2. If *learned_actions_path* is provided, load and replay matching
       learned actions.
    3. Apply URL-based heuristics for known ATS platforms (Workday,
       Greenhouse, ApplicantPro).
    4. Take a snapshot and enter a loop (up to *max_redirects* iterations):
       a. Check for CAPTCHA — if found, return ``UNKNOWN``.
       b. Check for cookie banner — if found, dismiss it and re-snapshot.
       c. Check for intermediate page — if found, click through and
          re-snapshot.
    5. Classify the final page and set ``external_url`` on the result.

    Parameters
    ----------
    external_url : str
        The URL to navigate to and classify.
    browser : ClassifierBrowserOps
        Browser adapter for navigation, clicking, and snapshots.
    learned_actions_path : Path | None
        Optional path to a ``learned_actions.json`` file.  If provided
        and the file exists, matching actions are replayed after
        navigation.
    max_redirects : int
        Maximum number of intermediate page redirects to follow before
        classifying the current page.  Defaults to 3.

    Returns
    -------
    ClassificationResult
        The classification of the final page, with ``external_url`` set.
    """
    # Step 1: Navigate to the external URL.
    logger.info("Classifying external page: %s", external_url)
    browser.navigate(external_url)

    # Step 2: Replay learned actions if available.
    if learned_actions_path is not None:
        actions = load_learned_actions(learned_actions_path)
        if actions:
            replayed = replay_learned_actions(
                external_url, actions, browser=browser,
            )
            if replayed:
                logger.info("Replayed learned actions for %s", external_url)

    # Step 3: URL-based ATS platform detection.
    url_classification = _classify_by_url(external_url)
    if url_classification is not None:
        logger.info(
            "URL-based classification for %s: %s",
            external_url,
            url_classification.classification.value,
        )
        # Still take a snapshot to refine — Workday create-account pages
        # should override the URL-based guess.
        snapshot = browser.snapshot()
        refined = classify_page(snapshot)
        # If the snapshot-based classification is more specific (e.g.
        # account creation on a Workday page), prefer it.
        if (
            url_classification.classification == PageClassification.DIRECT_APPLY
            and refined.classification in (
                PageClassification.SIGN_IN_REQUIRED,
                PageClassification.ACCOUNT_CREATION_REQUIRED,
            )
        ):
            refined.external_url = external_url
            refined.signals = url_classification.signals + refined.signals
            return refined
        # Otherwise use the URL-based classification with snapshot signals.
        url_classification.signals.extend(refined.signals)
        return url_classification

    # Step 4: Take initial snapshot.
    snapshot = browser.snapshot()

    # Step 5: Loop — handle CAPTCHA, cookie banners, and intermediate pages.
    for _redirect_idx in range(max_redirects):
        # 5a: Check for CAPTCHA.
        if detect_captcha(snapshot):
            logger.warning("CAPTCHA detected on %s", external_url)
            result = ClassificationResult(
                classification=PageClassification.UNKNOWN,
                external_url=external_url,
                confidence="low",
                signals=["CAPTCHA detected"],
            )
            return result

        # 5b: Check for cookie banner.
        cookie_ref = detect_cookie_banner(snapshot)
        if cookie_ref is not None:
            logger.info("Dismissing cookie banner (ref=%s)", cookie_ref)
            browser.click(cookie_ref)
            snapshot = browser.snapshot()
            # After dismissing the cookie banner, re-check for CAPTCHA
            # and intermediate pages in the next iteration.
            continue

        # 5c: Check for intermediate page.
        intermediate_ref = detect_intermediate_page(snapshot)
        if intermediate_ref is not None:
            logger.info(
                "Following intermediate page (ref=%s)", intermediate_ref,
            )
            browser.click(intermediate_ref)
            snapshot = browser.snapshot()
            continue

        # No CAPTCHA, no cookie banner, no intermediate page — break.
        break

    # Step 6: Classify the final page.
    result = classify_page(snapshot)
    result.external_url = external_url
    return result


def _classify_by_url(url: str) -> ClassificationResult | None:
    """Classify a page based on its URL pattern for known ATS platforms.

    Returns a ``ClassificationResult`` if the URL matches a known ATS
    domain, or ``None`` if no match is found.
    """
    # Workday: *.myworkdayjobs.com — requires account, multi-step.
    if re.search(WORKDAY_DOMAIN_PATTERN, url, re.IGNORECASE):
        # Check if this is a create-account URL.
        if "createAccount" in url or "create-account" in url:
            return ClassificationResult(
                classification=PageClassification.ACCOUNT_CREATION_REQUIRED,
                external_url=url,
                confidence="high",
                signals=["URL: Workday domain", "URL: create account path"],
            )
        return ClassificationResult(
            classification=PageClassification.SIGN_IN_REQUIRED,
            external_url=url,
            confidence="high",
            signals=["URL: Workday domain (account required)"],
        )

    # Greenhouse: job-boards.greenhouse.io — direct apply via iframe.
    if re.search(r"greenhouse\.io", url, re.IGNORECASE):
        return ClassificationResult(
            classification=PageClassification.DIRECT_APPLY,
            external_url=url,
            confidence="high",
            signals=[f"URL: Greenhouse domain (iframe: #{GREENHOUSE_IFRAME_ID})"],
        )

    # ApplicantPro: *.applicantpro.com — direct apply, standard forms.
    if re.search(r"\.applicantpro\.com", url, re.IGNORECASE):
        return ClassificationResult(
            classification=PageClassification.DIRECT_APPLY,
            external_url=url,
            confidence="high",
            signals=["URL: ApplicantPro domain (standard form)"],
        )

    return None


# ── Sign-in field keywords ────────────────────────────────────────────────

# Textbox name keywords that identify an email / username field on a sign-in
# page (case-insensitive substring match).
_SIGN_IN_EMAIL_KEYWORDS: list[str] = [
    "email",
    "username",
    "user",
]

# Textbox name keywords that identify a password field (case-insensitive).
_SIGN_IN_PASSWORD_KEYWORDS: list[str] = [
    "password",
]

# Button / link name keywords that identify a sign-in submit action.
_SIGN_IN_SUBMIT_KEYWORDS: list[str] = [
    "sign in",
    "log in",
    "submit",
]


# ── Sign-in helpers ───────────────────────────────────────────────────────

def _find_textbox_by_keywords(
    node: dict,
    keywords: list[str],
) -> str | None:
    """Walk the tree and return the *ref* of the first textbox whose name
    contains any of the given keywords (case-insensitive).

    Parameters
    ----------
    node : dict
        Root of the accessibility sub-tree.
    keywords : list[str]
        Lowered keywords to match against the node name.

    Returns
    -------
    str | None
        The ``ref`` of the first matching textbox, or ``None``.
    """
    role = node.get("role", "").lower()
    name = node.get("name", "").lower()
    ref = node.get("ref", "")

    if role == "textbox" and name and ref:
        for kw in keywords:
            if kw in name:
                return ref

    for child in node.get("children", []):
        if isinstance(child, dict):
            result = _find_textbox_by_keywords(child, keywords)
            if result is not None:
                return result

    return None


# ── attempt_sign_in ───────────────────────────────────────────────────────

def attempt_sign_in(
    snapshot: dict,
    *,
    browser: ClassifierBrowserOps,
    gate_email: str,
    gate_password: str,
) -> dict | None:
    """Attempt to fill a sign-in form with credentials.

    Searches the accessibility *snapshot* for an email/username textbox
    and a password textbox.  If both are found, fills them with the
    provided credentials, looks for a submit / sign-in button, clicks it
    if present, and returns a fresh snapshot.

    Parameters
    ----------
    snapshot : dict
        The current accessibility tree (expected to contain a sign-in
        form).
    browser : ClassifierBrowserOps
        Browser adapter for typing, clicking, and taking snapshots.
    gate_email : str
        The email address or username to enter.
    gate_password : str
        The password to enter.

    Returns
    -------
    dict | None
        A new accessibility snapshot taken after the sign-in attempt, or
        ``None`` if the email or password field could not be found or an
        error occurred.
    """
    try:
        # 1. Locate the email / username field.
        email_ref = _find_textbox_by_keywords(snapshot, _SIGN_IN_EMAIL_KEYWORDS)
        if email_ref is None:
            logger.info("Sign-in email/username field not found in snapshot")
            return None

        # 2. Locate the password field.
        password_ref = _find_textbox_by_keywords(snapshot, _SIGN_IN_PASSWORD_KEYWORDS)
        if password_ref is None:
            logger.info("Sign-in password field not found in snapshot")
            return None

        # 3. Fill the fields.
        logger.info("Filling sign-in form: email ref=%s, password ref=%s", email_ref, password_ref)
        browser.type(email_ref, gate_email)
        browser.type(password_ref, gate_password)

        # 4. Look for a submit / sign-in button and click it.
        submit_ref = _find_button_by_keywords(
            snapshot,
            _SIGN_IN_SUBMIT_KEYWORDS,
            roles={"button", "link"},
        )
        if submit_ref is not None:
            logger.info("Clicking sign-in submit button (ref=%s)", submit_ref)
            browser.click(submit_ref)

        # 5. Take a new snapshot and return it.
        return browser.snapshot()

    except Exception:
        logger.exception("Error during sign-in attempt")
        return None
