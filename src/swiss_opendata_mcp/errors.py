"""Errors that are shown to the assistant as readable tool errors."""

from __future__ import annotations


class OpenDataError(Exception):
    """Base class: the message is meant for the assistant and the user."""


class InputError(OpenDataError, ValueError):
    """Invalid or unsafe input (wrong category, year out of range, injection attempt)."""


class NotFoundError(OpenDataError):
    """A municipality, operator or year without data."""


class UpstreamError(OpenDataError):
    """LINDAS did not answer or answered with an error."""


class LimitError(OpenDataError):
    """A request would exceed the response size limits."""
