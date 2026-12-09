"""Job domain exceptions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Violation:
    code: str
    message: str


class JobError(Exception):
    """Base class for expected job workflow failures."""


class SchedulingError(JobError):
    def __init__(self, violations: list[Violation]):
        self.violations = violations
        super().__init__("; ".join(str(v.message) for v in violations))

    @property
    def codes(self) -> set[str]:
        return {violation.code for violation in self.violations}


class WorkflowError(JobError):
    pass
