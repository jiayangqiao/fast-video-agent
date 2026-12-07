"""Public runtime errors and state names; HTTP views use UTC ISO 8601 timestamps."""

from enum import StrEnum


class RuntimeValidationError(ValueError):
    pass


class RuntimeNotFound(LookupError):
    pass


class RuntimeBusy(RuntimeError):
    pass


class SubmissionUncertain(RuntimeError):
    """Submission might have reached a provider; an automatic resubmit is unsafe."""


class TaskStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    SLEEP = "sleep"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL = frozenset({"completed", "failed", "cancelled"})
ASYNC_TERMINAL = frozenset({"completed", "failed", "timeout", "unknown"})
