"""Exceptions raised by pyilevia."""

from __future__ import annotations


class IleviaError(Exception):
    """Base class for all pyilevia errors."""


class IleviaConnectionError(IleviaError):
    """The open data API could not be reached."""


class IleviaTimeoutError(IleviaConnectionError):
    """A request to the open data API timed out."""


class IleviaApiError(IleviaError):
    """The open data API answered with an error status.

    GeoServer answers errors with a JSON body whose ``title`` holds the reason
    (for instance a CQL parse error); it is available as ``message``.
    ``retry_after`` is the server's ``Retry-After`` delay in seconds, if any
    (typically with 429 or 503).
    """

    def __init__(self, status: int, message: str = "", *, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {status}: {message}" if message else f"HTTP {status}")
        self.status = status
        self.message = message
        self.retry_after = retry_after


class IleviaResponseError(IleviaError):
    """The API answered successfully but with a body that is not the expected JSON."""


class IleviaQueryError(IleviaError):
    """A query was refused before or after reaching the API (user input to fix)."""


class IleviaQueryTooShortError(IleviaQueryError):
    """A stop search needs at least ``min_length`` letters or digits."""

    def __init__(self, min_length: int) -> None:
        super().__init__(f"Search needs at least {min_length} letters or digits")
        self.min_length = min_length


class IleviaTooManyResultsError(IleviaQueryError):
    """A stop search matched more quays than ``limit``: the query must be refined."""

    def __init__(self, matched: int | None, limit: int) -> None:
        super().__init__(f"Search matched {matched if matched is not None else 'too many'} quays (limit {limit})")
        self.matched = matched
        self.limit = limit
