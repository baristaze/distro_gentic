"""The exec relay swimlane: a tool call into a customer's wall as keyed `exec`
work. The runner's exec relay transport sends each operation of a call and waits
for it; the host that holds the session's workspace claims it under a
lease, reads it, streams its output, and pushes how it ended, which is
stored under the call's key; a host's control stream stops it at once. A
file or an output an item moves rides in the item or its result within
`INLINE_BYTES`, sealed under the session's key; one past that crosses as
an object in the store, sealed under a key of its own, by URLs signed for
that object alone, and leaves the store once its item settles and what it
held was taken."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from acme.infra.agent_workspaces import IsolationSpec
from acme.om.agent_workspaces.types.snapshot import HostSnapshot
from acme.om.context import RequestContext, TenantContext, stageless, transition
from acme.om.exec_relay.types.exec import (
    AgentWorkspaceBinding,
    ExecCall,
    ExecControl,
    ExecDetail,
    ExecItem,
    ExecProgress,
    IssuedObjectUpload,
    ObjectKind,
    PrepareAnswer,
    SentPart,
    SnapshotAnswer,
    StopKind,
)
from acme.om.hosts.types.host import HostIdentity
from acme.om.retention.crossing import Crossing
from acme.om.work.types.work_item import WorkItem


class ExecRelayManagerInterface(ABC):
    # Where a session's workspace is.

    @abstractmethod
    async def bind_workspace(
        self, ctx: TenantContext, agent_session_id: UUID, host_id: UUID, location: str
    ) -> AgentWorkspaceBinding:
        """System-internal: the host that prepared the session's workspace
        holds it from now on, at `location` on the host, and every item of
        the session goes to that host. Refused (`ValidationFailed`) unless
        the session is pinned to the host's pool and the host is not
        revoked. Requires the write permission."""
        ...

    @abstractmethod
    async def binding_of(
        self, ctx: TenantContext, agent_session_id: UUID
    ) -> AgentWorkspaceBinding | None:
        """The host that holds the session's workspace; None when none does."""
        ...

    @abstractmethod
    async def hold(self, ctx: TenantContext, agent_session_id: UUID, until: datetime) -> bool:
        """System-internal: holds the session's instance past its kind's grace
        until `until`, for a viewer's handle to the port its kind declares,
        or later when a hold reaches later already. Whether a host holds the
        session's workspace to be held. Requires the read permission, as the
        handle it is minted beside does."""
        ...

    @abstractmethod
    async def ask_prepare(
        self, ctx: TenantContext, agent_session_id: UUID, spec: IsolationSpec
    ) -> bool:
        """System-internal: asks a host of the session's pool to prepare its
        workspace to `spec`, as `workspace` work on the pool's lane, which any
        host of the pool may claim; nothing when a prepare asked of this
        pool before still waits for a host or runs. One that waits on a pool
        the session left is ended. Whether it asked now. `ValidationFailed`
        for a session of the cloud."""
        ...

    @abstractmethod
    async def ask_instance(
        self, ctx: TenantContext, agent_session_id: UUID, instance_id: UUID, spec: IsolationSpec
    ) -> None:
        """System-internal: asks a host of the session's pool to make a new
        instance under `instance_id` to `spec`, for one run, as `workspace`
        work on the pool's lane, which any host of the pool may claim. The
        instance carries the session: its pool routes it, and its agent project is
        what the host's owner holds its work to. The host's answer binds the
        instance, as a prepare's binds a session. `ValidationFailed` for a
        session of the cloud."""
        ...

    @abstractmethod
    async def ask_purge(self, ctx: TenantContext, instance_id: UUID, spec: IsolationSpec) -> bool:
        """System-internal: asks the host that holds the instance to destroy
        it and its files, as `workspace` work on that host's lane; when no
        host holds it yet, the prepare that waits for one is ended, so none
        makes it. Whether a host was asked."""
        ...

    @abstractmethod
    async def holder(
        self, ctx: TenantContext, agent_session_id: UUID
    ) -> AgentWorkspaceBinding | None:
        """The binding of the session's workspace while the host that holds
        it is a live host of the session's pool and online now: the only
        host a release, or the snapshot before it, can reach. None
        otherwise."""
        ...

    @abstractmethod
    async def ask_release(
        self, ctx: TenantContext, agent_session_id: UUID, spec: IsolationSpec
    ) -> bool:
        """System-internal: asks the host that holds the session's
        workspace to let its instance go and keep its files, as `workspace`
        work on that host's lane. Nothing when no host holds it, or when a
        release asked of it before still waits or runs. Whether it asked
        now. The caller has kept the workspace's work first."""
        ...

    @abstractmethod
    async def ask_restore(
        self,
        ctx: TenantContext,
        agent_session_id: UUID,
        spec: IsolationSpec,
        snapshot: HostSnapshot,
    ) -> UUID:
        """System-internal: asks for the session's workspace started from
        `snapshot`, which a host's store keeps inside the session's wall,
        replaced whole: by the host that holds the workspace, on its lane,
        while it is not revoked, online or not; else by any host of the
        session's pool whose store reaches it. A restore of the same
        snapshot that waits or runs is answered; one that ended never is, so
        each run that asks restores anew. Any other prepare that waits is
        ended. The work's id. `ValidationFailed` for a session of the
        cloud."""
        ...

    @abstractmethod
    async def ask_snapshot(
        self,
        ctx: TenantContext,
        agent_session_id: UUID,
        spec: IsolationSpec,
        snapshot_id: UUID,
        *,
        kept_for: UUID | None = None,
    ) -> UUID | None:
        """System-internal: asks the host that holds the session's
        workspace, live and online, to keep a snapshot of it in its own
        store under `snapshot_id`, as `workspace` work on that host's lane:
        the session's own, or, with `kept_for`, a fork's copy kept as that
        child's. The work's id; None when no live host holds the
        workspace."""
        ...

    @abstractmethod
    async def ask_erase(self, ctx: TenantContext, agent_session_id: UUID, host_id: UUID) -> None:
        """System-internal: asks the host whose store keeps snapshots of the
        session to let every one go, as `workspace` work on that host's
        lane."""
        ...

    @abstractmethod
    async def prepare_refusal(self, ctx: TenantContext, agent_session_id: UUID) -> str | None:
        """Why a host refused the session's latest prepare, as its work keeps
        it while it waits or once it failed: a base the host failed to
        build. None when it was not refused so, or there is none."""
        ...

    @abstractmethod
    @stageless
    async def erase_purged(self, org_id: UUID, agent_session_id: UUID, host_id: UUID) -> None:
        """System-internal: a session's purge asks the host whose store keeps
        snapshots of it to let every one go, as `workspace` work on that
        host's lane; for no principal."""
        ...

    @abstractmethod
    async def workspace_work(self, ctx: TenantContext, item_id: UUID) -> WorkItem:
        """The `workspace` work under `item_id` as the queue holds it: whether
        it waits, runs, is done, or failed, and why. `NotFound` for none."""
        ...

    @abstractmethod
    @transition
    async def snapshotted(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, answer: SnapshotAnswer
    ) -> None:
        """System-internal: a host answers a snapshot it claimed. One it kept
        is recorded where it lives: the host, its pool, the reference its
        store knows it by, and the digest and the size the host declared,
        never its bytes; then its row is done. One it refused fails its row
        for good with the reason. `ItemNotHeld` for a snapshot the host does
        not hold under a live claim."""
        ...

    @abstractmethod
    @transition
    async def prepared(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, answer: PrepareAnswer
    ) -> AgentWorkspaceBinding | None:
        """System-internal: a host answers a prepare it claimed. A
        workspace it made binds the session to it at the answer's location,
        unless a live host of the pool holds the session's workspace
        already, and the binding is answered; a refusal hands the work back
        to the pool's lane after a wait, for a host that can give it, and
        None is answered. A base the host failed to build spends an attempt
        and keeps its reason with the work, which waits longer each time. A
        restore binds the workspace to the host that made it, whatever
        another holds. One answered as lost fails for good, with the reason,
        and no host is asked again, unless it waits on the pool's lane and
        another live host of the pool kept its snapshot: then it is handed
        back, for that host or one that shares its store.
        `ItemNotHeld` for a prepare the host does not hold under a live
        claim."""
        ...

    @abstractmethod
    @transition
    async def released(self, rctx: RequestContext, host: HostIdentity, item_id: UUID) -> None:
        """System-internal: a host answers a release, a purge, or an erase
        it claimed, once what it names is gone: its row completes. `ItemNotHeld` for one
        the host does not hold under a live claim."""
        ...

    # The runner's side: its exec relay transport, which runs below any context,
    # so each call mints the service context of the session's tenant.

    @abstractmethod
    @transition
    async def send(
        self,
        rctx: RequestContext,
        org_id: UUID,
        call: ExecCall,
        occurrence: int,
        content: bytes | None = None,
    ) -> ExecItem:
        """System-internal: the item of one operation of a call, made and
        put on the queue of the host that holds the session's workspace, or
        met when the same call sent it before (`rules.exec_id`). One met is
        answered as it stands, so a resumed run attaches to the first
        execution or reads its result; only a repeatable one whose last run
        was stopped or lost is put on the queue again. A write's `content`
        is sealed under a key of its own and put in the store, and the item
        names the object; a read's item names the object its host uploads,
        whose upload starts here. `StaleExec` for a command whose epoch is
        below the session's; `NoWorkspaceHost` when no live host of the
        session's pool holds the workspace, one revoked included;
        `ContentNotKept` when the session keeps no content at rest;
        `ValidationFailed` for a write with no content, or content for any
        other operation."""
        ...

    @abstractmethod
    @transition
    async def take(self, rctx: RequestContext, org_id: UUID, item_id: UUID) -> bytes:
        """System-internal: the file a done read's host sent: from its
        result, where it matched its size and its digest as it landed, or
        read from the store, opened, and checked against the size and the
        digest the host declared, then removed from the store.
        `ObjectRefused` for an object that does not open to them; `NotFound`
        once it was taken, or when the session's content is gone."""
        ...

    @abstractmethod
    @transition
    async def watch(
        self,
        rctx: RequestContext,
        org_id: UUID,
        item_id: UUID,
        after_seq: int,
        wait: timedelta = timedelta(0),
    ) -> ExecProgress:
        """System-internal: the item's state, the parts of its output after
        `after_seq` the shared cache still holds, opened, and how it ended
        once it has, with all it printed: its output object, read from the
        store and opened once it matches what its host declared.

        With `wait`, a read that finds no new part of an item still running
        waits up to that long for a part or its result to land, in
        whichever process its host pushed it, and reads again at once when
        one does. The wake names the item alone and wakes no other reader.
        It is best effort: a read that waited it out answers what it found,
        and its caller reads again on its own."""
        ...

    @abstractmethod
    @transition
    async def stop(
        self, rctx: RequestContext, org_id: UUID, item_id: UUID, kind: StopKind, epoch: int | None
    ) -> ExecItem:
        """System-internal: ends the item at once. One no host holds yet
        never runs, and its queue row ends with it; one a host holds is
        stopped over its control stream. `StaleExec` from a run below the
        item's epoch, whose stop would end another run's command."""
        ...

    @abstractmethod
    @transition
    async def running(
        self, rctx: RequestContext, org_id: UUID, agent_session_id: UUID
    ) -> list[ExecItem]:
        """System-internal: the session's items a host runs now, oldest
        first, at most the options' page."""
        ...

    @abstractmethod
    @transition
    async def interrupt_running(
        self, rctx: RequestContext, org_id: UUID, agent_session_id: UUID, below: int | None
    ) -> list[ExecItem]:
        """System-internal: every item a host runs for the session now, or,
        with `below`, those of a run below that writer epoch alone, each
        answered `interrupted` as a principal's stop, its host told over its
        control stream to end it and push nothing. What it answered."""
        ...

    @abstractmethod
    @transition
    async def outcome_of(
        self, rctx: RequestContext, org_id: UUID, agent_session_id: UUID, key: UUID, epoch: int
    ) -> ExecItem | None:
        """System-internal: the command the call under `key` sent, for a
        run that recovers it, or None. It admits `epoch` first, as a command
        does: a command of a lost run that no host took yet never runs.
        `StaleExec` for an epoch below the session's."""
        ...

    # A host's side: the transitions its calls make from the request stage.

    @abstractmethod
    async def start(self, ctx: TenantContext, row: WorkItem) -> bool:
        """System-internal: a host's claim took the item's queue row.
        Whether the host is handed it: never a row the item no longer runs
        under, an unsafe item a claim took before, an item settled already,
        or a command whose epoch is below the session's; each such row is
        settled here, so it is never claimed again."""
        ...

    @abstractmethod
    @transition
    async def detail(self, rctx: RequestContext, host: HostIdentity, item_id: UUID) -> ExecDetail:
        """System-internal: what the host that holds the item runs, opened,
        and for a write its file, or a URL signed for a GET of its object
        alone, good for the options' `object_ttl`; and the bytes its host
        may send in the result, which the runner that sent it reads there.
        `ItemNotHeld` for any other host, and once the item is settled."""
        ...

    @abstractmethod
    @transition
    async def issue_upload(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, kind: ObjectKind, size: int
    ) -> IssuedObjectUpload:
        """System-internal: for an item the host holds, the parts of its
        object of `kind` sealing `size` bytes that the store does not hold
        yet, each by a URL signed for its number and its length, good for
        the options' `object_ttl`; asked again, only those still missing, so
        an upload cut off resumes. The upload starts at the first ask, and
        is kept with the item. An item's `output` is what it printed or
        listed, and a read's `file` the file it read. `ValidationFailed` for
        an item that uploads no such object, or a size past its bound (a
        read's, what it asked); `ItemNotHeld` as `detail` says."""
        ...

    @abstractmethod
    @transition
    async def push_parts(
        self, rctx: RequestContext, host: HostIdentity, item_id: UUID, parts: Sequence[SentPart]
    ) -> None:
        """System-internal: the parts of the item's output one flush window
        gathered, in their order, each verified against the hash it crossed
        with before anything reads it, then sealed once and kept on the
        shared cache as the live output of the item's run. A push sent again
        lands once. `CrossingRefused` for bytes that are not the ones
        declared; `ItemNotHeld` as `detail` says."""
        ...

    @abstractmethod
    @transition
    async def push_result(
        self,
        rctx: RequestContext,
        host: HostIdentity,
        item_id: UUID,
        crossing: Crossing,
        data: bytes,
    ) -> ExecItem:
        """System-internal: how the item ended, verified against the hash
        it crossed with before anything reads it, stored under the call's
        key, and its queue row completed. The first settlement wins: a
        result for an item its lease, a stop, or the sweep settled already,
        or one another claim holds now, is `ItemNotHeld`, and lands nothing.
        A renewal of the same claim that lands meanwhile settles nothing,
        so the result still lands. The result carries its output or a
        read's file within `INLINE_BYTES`, or names the object its host
        uploaded, whose upload it completes: an output not whole is not
        kept, and a read whose file is not is kept as refused. Inline bytes
        past the bound, off their size or their digest, or for an item
        whose runner reads none, are `ValidationFailed`, and land nothing.
        A write's file leaves the store."""
        ...

    @abstractmethod
    @transition
    async def extend(self, rctx: RequestContext, host: HostIdentity, item_id: UUID) -> datetime:
        """System-internal: renews the host's lease on the item and answers
        when it ends now. An upload of the same claim that lands meanwhile
        costs it nothing. `ItemNotHeld`, or `LeaseLost` when the queue row
        is no longer the host's."""
        ...

    @abstractmethod
    @transition
    async def controls(
        self, rctx: RequestContext, host: HostIdentity, after: UUID | None
    ) -> list[ExecControl]:
        """System-internal: the host's control messages after `after`, or
        those of the last window when it names none: what a host that
        reconnects is told again."""
        ...

    # The sweep.

    @abstractmethod
    @transition
    async def settle_expired(self, rctx: RequestContext) -> int:
        """System-internal: across tenants, each running item whose lease
        ended. An unsafe one completes `interrupted`, outcome unknown, and is
        never requeued; a repeatable one waits for its row to come back to
        its host's lane. Either way the host that held it is told its lease
        is revoked. Returns how many it settled."""
        ...

    @abstractmethod
    @stageless
    async def bindings(self, after: UUID | None) -> list[tuple[UUID, AgentWorkspaceBinding]]:
        """System-internal: across tenants, for the sweep, the bindings in id
        order after the one `after` names, each with its tenant, at most the
        options' sweep batch."""
        ...

    @abstractmethod
    @transition
    async def end_host(self, rctx: RequestContext, org_id: UUID, host_id: UUID) -> int:
        """System-internal: the work that waits on a host its tenant
        revoked. Every item on its lane, queued or held, ends, since no claim
        would take it and a hold of its is refused, and each command among
        them that had not ended is settled `interrupted`, as stopped by the
        revocation. Returns how many it settled."""
        ...

    @abstractmethod
    @stageless
    async def purge_agent_session(self, org_id: UUID, agent_session_id: UUID) -> None:
        """System-internal: what the exec relay keeps of a session the sweep
        purges: its items with their queue rows, their output, the objects
        they moved, its controls, and its binding."""
        ...

    @abstractmethod
    async def purge_tenant(self, ctx: TenantContext) -> int:
        """The sweep's purge of a tenant deleted past its retention; any
        other tenant costs nothing."""
        ...
