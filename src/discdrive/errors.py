"""Application exceptions mapped to HTTP responses by the API layer."""

from __future__ import annotations


class DiscDriveError(Exception):
    status_code = 500

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class BadRequest(DiscDriveError):
    status_code = 400


class Unauthorized(DiscDriveError):
    status_code = 401


class NotFound(DiscDriveError):
    status_code = 404


class Conflict(DiscDriveError):
    status_code = 409


class PayloadTooLarge(DiscDriveError):
    status_code = 413


class QuotaExceeded(PayloadTooLarge):
    pass


class RangeNotSatisfiable(DiscDriveError):
    status_code = 416

    def __init__(self, total: int) -> None:
        super().__init__("Requested range is not satisfiable")
        self.total = total


class DiscordError(DiscDriveError):
    status_code = 502
