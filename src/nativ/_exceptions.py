"""Nativ SDK exception hierarchy."""

from __future__ import annotations

from typing import Any, Dict, Optional


_API_KEYS_URL = "https://dashboard.usenativ.com/settings?tab=api-keys"


class NativError(Exception):
    """Base exception for all Nativ SDK errors.

    ``hint`` says what to do next, in words you can show to a person or pass to
    an AI agent. Python 3.11 and newer also print it under the error.
    """

    _hint = ""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        body: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body
        if self.hint and hasattr(self, "add_note"):
            self.add_note(self.hint)

    @property
    def hint(self) -> str:
        """What to do next. Empty when the message already says it."""
        return self._hint if self.status_code is not None else ""


class AuthenticationError(NativError):
    """Invalid or missing API key (HTTP 401)."""

    _hint = (
        "The API key is wrong, expired or revoked. Create a new one at "
        f"{_API_KEYS_URL} and set NATIV_API_KEY to it."
    )


class InsufficientCreditsError(NativError):
    """Not enough credits for the operation (HTTP 402).

    Top up at https://dashboard.usenativ.com
    """

    _hint = (
        "This Nativ workspace has run out of credits. Nothing was generated. "
        "Add credits at https://dashboard.usenativ.com, then try again."
    )


class ValidationError(NativError):
    """Invalid request parameters (HTTP 400 / 422)."""

    _hint = (
        "Nativ did not accept these arguments. Change them before trying again."
    )


class NotFoundError(NativError):
    """Resource not found (HTTP 404)."""

    _hint = (
        "IDs come from the matching list call. Get a current one and try again."
    )


class RateLimitError(NativError):
    """Too many requests (HTTP 429)."""

    _hint = (
        "Too many requests from this workspace. Wait a minute, then try again."
    )


class ServerError(NativError):
    """Nativ API returned a server-side error (HTTP 5xx)."""

    _hint = (
        "Nativ had a temporary problem and returned no result. Try once more. If "
        "it was a paid step, check usage in the dashboard before repeating it."
    )
