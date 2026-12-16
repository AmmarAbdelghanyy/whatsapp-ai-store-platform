"""Errors that services raise.

Services don't know about HTTP. They raise one of these categories, and the API layer
turns each category into a status code (see app/api/errors.py). Every error has a short
machine-readable `code` for the dashboard and a human-readable message.
"""


class AppError(Exception):
    code = "error"
    message = "Something went wrong."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class AuthenticationError(AppError):
    """The caller is not logged in, or their login is no longer valid."""

    code = "not_authenticated"
    message = "Log in to continue."


class PermissionDeniedError(AppError):
    """The caller is logged in but may not do this."""

    code = "permission_denied"
    message = "You can't do this."


class NotFoundError(AppError):
    code = "not_found"
    message = "Not found."


class ConflictError(AppError):
    """The request clashes with existing data, e.g. an email that is already registered."""

    code = "conflict"
    message = "This conflicts with existing data."
