class DomainError(Exception):
    """Base for errors the API layer maps to HTTP responses."""

    def __init__(self, message: str = "") -> None:
        super().__init__(message)
        self.message = message


class NotFound(DomainError):
    pass


class Conflict(DomainError):
    pass


class InvalidTransition(Conflict):
    pass


class LLMUnavailable(DomainError):
    pass


class LLMBadOutput(DomainError):
    pass


class StorageError(DomainError):
    """Something the app keeps on disk could not be written."""
