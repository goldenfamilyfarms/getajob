"""Interactive console prompt for unmatched form fields.

Provides two functions:

- :func:`prompt_for_field` — displays a field label with job context and
  collects user input from the console.
- :func:`build_regex_pattern` — converts a field label into a regex pattern
  suitable for storage in ``custom_answers``.
"""

from __future__ import annotations

import re

from autofill_pw.models import FieldDescriptor


def prompt_for_field(field: FieldDescriptor, job_title: str) -> str | None:
    """Display field label with context, collect user input.

    Shows the prompt in the format::

        [{job_title}] ({field_type}) {field_label}:

    and waits for the user to type a response.

    Parameters
    ----------
    field:
        The form field descriptor for the unmatched field.
    job_title:
        The title of the current job being processed.

    Returns
    -------
    str | None
        The user's text response, or ``None`` if they pressed Enter
        without typing anything (skip).
    """
    prompt_text = f"[{job_title}] ({field.field_type}) {field.name}: "
    response = input(prompt_text)
    if response == "":
        return None
    return response


def build_regex_pattern(field_label: str) -> str:
    """Convert a field label into a regex pattern.

    Escapes all regex special characters in the label, then replaces
    whitespace sequences (which become escaped whitespace after
    ``re.escape``) with ``.*`` so the pattern flexibly matches the
    original label regardless of whitespace variations.

    The resulting pattern is suitable for use as a key in the
    ``custom_answers`` dictionary and will match the original label
    when used with ``re.search(..., re.IGNORECASE)``.

    Parameters
    ----------
    field_label:
        The raw label text from the form field.

    Returns
    -------
    str
        A regex pattern string.
    """
    escaped = re.escape(field_label)
    # re.escape escapes whitespace characters (spaces, tabs, etc.) with
    # backslashes in some Python versions, or leaves them as-is in others.
    # We replace any sequence of (possibly escaped) whitespace with '.*'.
    pattern = re.sub(r"(\\\s|\s)+", ".*", escaped)
    return pattern
