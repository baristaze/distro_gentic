"""The exec relay service: what a host's calls do with the `exec` items it
holds, and its control stream, in views."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import UUID

from acme.om.context import RequestContext
from acme.om.hosts.types.host import HostIdentity
from acme.om.work.types.work_item import WorkItem
from acme.services.api.types.exec_relay import (
    ControlView,
    ExecDetailView,
    ExecLeaseView,
    IssuedObjectUploadView,
    PartRequest,
    PartsRequest,
    PreparedView,
    PrepareRequest,
    ResultRequest,
    SnapshotRequest,
    UploadRequest,
)


class ExecRelayServiceInterface(ABC):
    @abstractmethod
    async def detail(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID
    ) -> ExecDetailView: ...

    @abstractmethod
    async def claimed(
        self, rctx: RequestContext, host: HostIdentity, row: WorkItem
    ) -> dict[str, Any] | None:
        """The detail of the `exec` row a claim just handed `host`, as
        `detail` answers it, for the claim to carry; None when it cannot be
        read now."""
        ...

    @abstractmethod
    async def push_parts(
        self,
        rctx: RequestContext,
        host: HostIdentity,
        item_id: UUID,
        body: PartsRequest | PartRequest,
    ) -> None:
        """A window's parts as one push, or one part alone as a push of one."""
        ...

    @abstractmethod
    async def push_result(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: ResultRequest
    ) -> None: ...

    @abstractmethod
    async def issue_upload(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: UploadRequest
    ) -> IssuedObjectUploadView: ...

    @abstractmethod
    async def prepared(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: PrepareRequest
    ) -> PreparedView: ...

    @abstractmethod
    async def released(self, rctx: RequestContext, host: HostIdentity, item_id: UUID) -> None: ...

    @abstractmethod
    async def snapshotted(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, body: SnapshotRequest
    ) -> None: ...

    @abstractmethod
    async def extend(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID
    ) -> ExecLeaseView: ...

    @abstractmethod
    def control(
        self, rctx: RequestContext, host: HostIdentity, after: UUID | None
    ) -> AsyncIterator[ControlView]:
        """The host's control stream, from inside its wall: a wake when work
        reaches its lanes, each control message for an item it holds as it
        is made, and a ping while nothing happens. It ends after its span,
        or when the credential it opened with ends; the host opens the next
        with the credential it holds then, so a rotated or a revoked one is
        met at that open, never inside a stream."""
        ...

    @property
    @abstractmethod
    def keepalive(self) -> timedelta:
        """How long a call a host holds open carries nothing before it
        carries a keepalive: the control stream's ping, and each of a
        relay's two calls, well within the deployment's idle timeout."""
        ...
