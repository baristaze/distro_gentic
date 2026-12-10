"""A validation session: one check of a delivery run with no agent at all,
on a fresh executor. It is work on the same queue an agent's work takes,
and its run is the same execution record an agent's validation writes. The
session holds which of its agent project's checks it runs, at which commit and
from which protected source, the session whose work it validates, if one,
the API key its starter started it on, if one, and, once the run is
recorded, which record it is. A session of a session's work runs its check
where that session's own validation runs: on a new instance of the base it
pinned, on its side of its tenant's wall. A check that
cannot run here, for good, refuses the session, which then holds why, and
so does work that fails on its last attempt. Its verdict is read from the
evidence its run kept (`ValidationVerdict`)."""

from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Self
from uuid import UUID

from pydantic import Field, model_validator

from acme.om.base import Identifiable, OmBase, Trackable
from acme.om.evidence.types.record import ExecutionRecord

CHECK = r"^[a-z][a-z0-9_.-]{0,99}$"
"""A check's name, as its agent project's policy declares it."""
COMMIT = r"^([0-9a-f]{40}|[0-9a-f]{64})$"
"""A commit's full id: a check runs at a commit, never at a name that moves."""
REFUSAL_MAX = 500
"""The most of a refusal's reason a session keeps."""


class ValidationStatus(StrEnum):
    QUEUED = "queued"  # its work waits on the queue, or runs on the executor
    FINISHED = "finished"  # its run is recorded
    REFUSED = "refused"  # its check cannot run here, or its work spent its attempts: no run


class ValidationStart(OmBase):
    """A check of an agent project's policy to run at `head`, the delivered commit,
    with the checks, fixtures, and runner taken from `base`, where the work
    started. `work_of` names the session that delivered `head`, when one
    did: the check takes that session's pin. A start that names none, a
    member's or a CI job's, runs the check on the executor's own image, in
    the cloud. `id` is the caller's, so a start asked again answers the
    session it made."""

    id: UUID
    agent_project_id: UUID
    check_name: str = Field(pattern=CHECK)
    head: str = Field(pattern=COMMIT)
    base: str = Field(pattern=COMMIT)
    work_of: UUID | None = None


class ValidationSession(Identifiable, Trackable):
    MANAGER_OWNED_FIELDS: ClassVar[tuple[str, ...]] = (
        "key_id",
        "status",
        "run_id",
        "finished_at",
        "refusal",
        "version",
    )

    agent_project_id: UUID
    check_name: str = Field(pattern=CHECK)
    head: str = Field(pattern=COMMIT)
    base: str = Field(pattern=COMMIT)
    # The session whose work it validates, if one: its check runs on that
    # session's pin, its base and its side of the wall, and is refused,
    # never run elsewhere, once that session is no longer the agent project's.
    work_of: UUID | None = None
    # The API key its starter spoke through, if one: its run acts on the
    # starter's authority no higher than the key's role, and only while the
    # key holds.
    key_id: UUID | None = None
    status: ValidationStatus = ValidationStatus.QUEUED
    # The execution record of its run, once the run is recorded: a rated
    # check's last trial, whose validation holds the whole batch.
    run_id: UUID | None = None
    finished_at: datetime | None = None
    # Why its check cannot run, once the session is refused: the agent project's
    # policy no longer declares it, no executor here offers what it needs, or
    # the class of the error its work failed with on its last attempt.
    refusal: str | None = Field(default=None, max_length=REFUSAL_MAX)
    # Every write after the create is a compare-and-set on it.
    version: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _a_finished_session_names_its_run(self) -> Self:
        finished = self.status is ValidationStatus.FINISHED
        if finished != (self.run_id is not None) or finished != (self.finished_at is not None):
            raise ValueError("a finished session names its run and when, and only a finished one")
        if (self.status is ValidationStatus.REFUSED) != (self.refusal is not None):
            raise ValueError("a refused session says why, and only a refused one")
        return self


class ValidationVerdict(OmBase):
    """A validation session with its verdict, once its run is recorded.
    `passed` is null while it waits. The run passes when it passed, at
    least one of its cases did, and what served it meets the strictest
    grade the agent project's policy asks of the check, a twin when no
    requirement names it: a run on a double, or with a dependency that was
    not there, never passes. A rated check passes only as its requirements
    judge its trials together, and `record` is its last trial. `reason`
    says why it did not pass. A refused session never passes: `reason` is
    its refusal, and `record` is null."""

    session: ValidationSession
    passed: bool | None = None
    reason: str | None = None
    record: ExecutionRecord | None = None
