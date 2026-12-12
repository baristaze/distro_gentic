"""The hosts swimlane: a tenant's host pools and the tokens that enroll
claimants into them, a claimant's own credential and its claims, and where
each session runs. A workspace host is the platform's claimant kind; a
product's claimant enrolls and claims through the same path."""

from abc import ABC, abstractmethod
from uuid import UUID

from acme.om.context import RequestContext, TenantContext, transition
from acme.om.hosts.types.credential import (
    EnrollmentToken,
    IssuedCredential,
    IssuedEnrollmentToken,
)
from acme.om.hosts.types.host import (
    ClaimantEnrollment,
    ClaimantIdentity,
    EnrolledClaimant,
    Enrollment,
    Host,
    HostIdentity,
    HostReport,
    HostStatus,
)
from acme.om.hosts.types.placement import PlacementState, SessionPlacement
from acme.om.hosts.types.pool import HostPool
from acme.om.placement.kinds import HOST
from acme.om.placement.types.claimant import ClaimantReport, Holding
from acme.om.work.types.work_item import WorkItem


class HostsManagerInterface(ABC):
    # A tenant's side: its pools, the tokens that let hosts in, and where its
    # sessions run.

    @abstractmethod
    async def create_pool(self, ctx: TenantContext, pool: HostPool) -> HostPool:
        """A pool under the caller's tenant, its provenance stamped from the
        context. A retry under the same id answers the row as stored.
        Requires the members permission, an owner's or an admin's: a pool is
        where VMs join the tenant's work, as a member joins its people."""
        ...

    @abstractmethod
    async def get_pools(self, ctx: TenantContext) -> tuple[HostPool, ...]:
        """The tenant's own pools, in the order they were made: never a
        session's pool of the cloud pool."""
        ...

    @abstractmethod
    async def get_hosts(self, ctx: TenantContext, pool_id: UUID) -> tuple[HostStatus, ...]:
        """The pool's live hosts, each with whether it is online now, the one
        seen last first. NotFound when the tenant holds no such pool."""
        ...

    @abstractmethod
    async def get_host(self, ctx: TenantContext, pool_id: UUID, host_id: UUID) -> HostStatus | None:
        """The host, with whether it is online now, when it is one of the
        pool's, revoked or not: read by its id, so a pool of any size
        answers. None when the tenant holds no such host in that pool."""
        ...

    @abstractmethod
    async def serves_ports(self, ctx: TenantContext, host_id: UUID) -> bool:
        """Whether a viewer's request may be asked of the tenant's host, by
        its id alone, in whichever of its pools: it is not revoked, and it
        advertised that it serves its workspaces' ports. False for a host
        the tenant does not hold. Requires the read permission."""
        ...

    @abstractmethod
    async def get_claimants(
        self, ctx: TenantContext, pool_id: UUID
    ) -> tuple[EnrolledClaimant, ...]:
        """The pool's claimants of every kind, a host among them, revoked
        ones included, each with when it was last seen: what its owner
        revokes one by. NotFound when the tenant holds no such pool."""
        ...

    @abstractmethod
    async def issue_enrollment_token(
        self, ctx: TenantContext, pool_id: UUID, kind: str = HOST
    ) -> IssuedEnrollmentToken:
        """A token that enrolls claimants of `kind`, a registered claimant
        kind and a host unless named, into the pool until it expires or is revoked, in the clear
        once; only its digest is kept. Requires the members permission.
        Issued on an API key, it keeps the key, and enrolls only while the
        key holds. NotFound when the tenant holds no such pool;
        ValidationFailed for a kind this process does not know."""
        ...

    @abstractmethod
    async def revoke_enrollment_token(self, ctx: TenantContext, token_id: UUID) -> EnrollmentToken:
        """Ends the token at once; the hosts it enrolled keep their own
        credentials. Requires the members permission."""
        ...

    @abstractmethod
    async def revoke_host(self, ctx: TenantContext, host_id: UUID) -> Host:
        """Ends the host and every credential it holds at once: its next call
        is refused, and it is handed no more work. Requires the members
        permission. NotFound for a claimant of another kind;
        `ValidationFailed` for the host of a VM of the cloud pool, which
        is the platform's and ends with its VM."""
        ...

    @abstractmethod
    async def revoke_claimant(self, ctx: TenantContext, claimant_id: UUID) -> EnrolledClaimant:
        """Ends the claimant of any kind and every credential it holds at
        once, as `revoke_host` ends a host, and refuses what it refuses.
        Requires the members permission."""
        ...

    @abstractmethod
    async def place_session(
        self, ctx: TenantContext, agent_session_id: UUID, pool_id: UUID | None
    ) -> SessionPlacement:
        """A principal sets where the session runs: one of the tenant's pools,
        or the cloud with None. This is the one way a session's placement
        changes once it started (`place_locally` places one as it starts),
        and it places a tree's root: a sub-agent runs where its
        root runs, and placing one is `ValidationFailed`. Requires the write
        permission. NotFound when the tenant holds no such session or pool."""
        ...

    @abstractmethod
    async def placement_of(self, ctx: TenantContext, agent_session_id: UUID) -> PlacementState:
        """Where the session runs and how many of its pool's hosts are online:
        a pinned session with none online waits, and reads so here. A
        sub-agent reads its root's. NotFound when the tenant holds no such
        session."""
        ...

    # A person's own client: the local pool of one a session whose
    # workspace is local gets, and the one-use key that lets that person's
    # client serve it.

    @abstractmethod
    async def place_locally(self, ctx: TenantContext, agent_session_id: UUID) -> PlacementState:
        """The session's workspace is local: served by its person's own
        client from the machine it runs on. The session is pinned to a pool
        of one of its own, made for it here under an id read off the tenant
        and the session, which the tenant does not list, place another
        session on, or issue a token for. It waits while no client serves
        it, as any pinned session does, and never moves to the cloud unless
        a principal places it there. A session placed already is answered
        as it is. Only a root is placed. Requires the write permission;
        NotFound when the tenant holds no such session."""
        ...

    @abstractmethod
    async def issue_client_key(
        self, ctx: TenantContext, agent_session_id: UUID
    ) -> IssuedEnrollmentToken:
        """A one-use key, in the clear once, that the person's own client
        trades for a host's credential of the session's local pool of one
        (`enroll`). Only the person who started the session, while its
        workspace is local: `WorkspaceHeldElsewhere`, which a client reads
        as "follow", when a VM of the cloud pool, a host of a pool, or no
        host holds the session's workspace, or it is another person's.
        Requires the write permission; NotFound when the tenant holds no
        such session."""
        ...

    # The cloud pool's side: the pool of one each session that runs on a
    # VM of the platform's cloud gets, and its VM's host.

    @abstractmethod
    async def work_placement(self, ctx: TenantContext, agent_session_id: UUID) -> PlacementState:
        """Where the session's work runs, as the relay routes it: the pool a
        principal pinned it to, as `placement_of` reads it, or, for a session
        of the cloud, its pool of one in the cloud pool once it has one, or
        the cloud."""
        ...

    @abstractmethod
    async def session_pool(
        self, ctx: TenantContext, agent_session_id: UUID, region: str
    ) -> HostPool:
        """The session's pool in the cloud pool, made the first time it is
        asked for, under an id read off the tenant and the session, so every
        process asks for the same one. It is the platform's: hidden from the
        tenant's pools, and no session is placed on it, and no token issued
        for it. Requires the write permission the service role holds."""
        ...

    @abstractmethod
    @transition
    async def admit_vm(
        self,
        rctx: RequestContext,
        org_id: UUID,
        pool_id: UUID,
        created_by: UUID,
        enrolled_with: UUID,
        enrollment: Enrollment,
    ) -> IssuedCredential:
        """System-internal: the cloud pool enrolls the host of a VM it
        started for a session, which calls from the request stage as every
        host does, into the session's pool of one, and gives it its first
        credential: its tenant, its pool, and its session are the
        platform's, never the host's to name. A pool that is the tenant's
        own is refused. The
        VM handed its key over once (`enrolled_with`), and the person
        its session's work is for answers for it (`created_by`). Its claims
        are its session's work alone."""
        ...

    @abstractmethod
    @transition
    async def vm_host(self, rctx: RequestContext, org_id: UUID, host_id: UUID) -> Host | None:
        """System-internal: the host of a VM of the cloud pool,
        revoked or not, as the pool's sweep reads it for no principal: when
        it last called, and whether it was ended. None when the tenant holds
        no such host."""
        ...

    @abstractmethod
    @transition
    async def retire_host(
        self, rctx: RequestContext, org_id: UUID, host_id: UUID, by: UUID
    ) -> None:
        """System-internal: the cloud pool ends its VM's host and every
        credential it holds as it lets the VM go, from its sweep and
        its purge as from a run: a disk kept after this holds no credential
        that answers. One gone or ended already ends nothing more."""
        ...

    @abstractmethod
    async def purge_tenant(self, ctx: TenantContext) -> int:
        """The sweep's purge of a tenant deleted past its retention: its
        pools, tokens, hosts, credentials, and placements go; any other
        tenant costs nothing."""
        ...

    # A claimant's side: the transitions its calls make from the request
    # stage. A claimant is no person, so none of them builds a tenant stage
    # of its own.

    @abstractmethod
    @transition
    async def enroll(
        self, rctx: RequestContext, token: str, enrollment: Enrollment
    ) -> IssuedCredential:
        """System-internal: a host enrolls with an enrollment token of the
        host kind, once, and gets a credential of its kind and prefix,
        short-lived, in the clear once. The tenant and the pool are the
        token's, never the host's. Refuses any credential but a live
        enrollment token of the host kind, or a live client key, and a host
        that reads `exec` work below the floor.

        A client key (`issue_client_key`) is spent at its first trade: its
        host serves the key's session alone, on the session's local pool of
        one, while the session is still placed there and its person is
        still the tenant's; the person answers for it. Every host that
        served the session before it ends, so one client serves a local
        session at a time."""
        ...

    @abstractmethod
    @transition
    async def end_host(self, rctx: RequestContext, host: HostIdentity) -> None:
        """System-internal: a host ends itself as it stops, its credentials
        with it, as a revocation does; what waits on it is ended the same
        way. A client serving its person's session ends so as it stops, and
        the session waits on its next workspace call at once."""
        ...

    @abstractmethod
    @transition
    async def enroll_claimant(
        self, rctx: RequestContext, token: str, enrollment: ClaimantEnrollment
    ) -> IssuedCredential:
        """System-internal: a claimant of a product's kind enrolls as a host
        does, and gets a credential under its kind's prefix. The kind, the
        tenant, and the pool are the token's, never the claimant's. Refuses
        any credential but a live enrollment token, one of the host kind,
        which enrolls with what it probed, and one of a kind this process
        does not know."""
        ...

    @abstractmethod
    @transition
    async def authenticate(self, rctx: RequestContext, credential: str) -> HostIdentity:
        """System-internal: the host behind a host credential. Refuses any
        other kind of credential, an expired one, and a revoked host's. A
        rotated credential presented past its grace means two VMs hold
        the host's identity: it is refused, and the host and every
        credential it holds are revoked."""
        ...

    @abstractmethod
    @transition
    async def authenticate_claimant(
        self, rctx: RequestContext, credential: str
    ) -> ClaimantIdentity:
        """System-internal: the claimant of a product's kind behind its
        credential, held as `authenticate` holds a host's: its kind is its
        prefix's, and its tenant and pool its enrollment's. Refuses a host's
        credential, since a host claims with the version of `exec` work it
        reads, and a prefix no registered kind carries."""
        ...

    @abstractmethod
    @transition
    async def rotate(self, rctx: RequestContext, claimant: ClaimantIdentity) -> IssuedCredential:
        """System-internal: the claimant's next credential, a host's or a
        product's, in the clear once. The one it called with ends after a
        short grace, so a call in flight with it lands, and every older one
        ends now. A credential rotates once: a second rotation of it means
        two VMs hold it, so it is refused with CredentialExpired, and
        the claimant and every credential it holds are revoked."""
        ...

    @abstractmethod
    @transition
    async def heartbeat(self, rctx: RequestContext, host: HostIdentity, report: HostReport) -> Host:
        """System-internal: the host is online, and states what it probed
        and the version it reads; the platform keeps what it is told and adds
        nothing to it."""
        ...

    @abstractmethod
    @transition
    async def claim(
        self, rctx: RequestContext, host: HostIdentity, exec_version: int
    ) -> tuple[TenantContext, WorkItem] | None:
        """System-internal: the next item for the host, claimed by
        placement from the lanes of its identity alone: its own and its
        pool's, never one its call names. Refused, before any claim, when the
        version it reads is below the floor. Renews the host as a heartbeat
        does. None when nothing is ready."""
        ...

    @abstractmethod
    @transition
    async def claim_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity
    ) -> tuple[TenantContext, WorkItem] | None:
        """System-internal: the next item for a claimant of a product's
        kind, claimed by placement from the lanes of its identity alone and
        only the kinds registered for its kind (`placement.claim_for`). None
        when nothing is ready."""
        ...

    @abstractmethod
    @transition
    async def held_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity, item_id: UUID, claim_token: UUID
    ) -> WorkItem:
        """System-internal: the item the claimant holds under the claim
        token, in its own tenant (`placement.held_for`)."""
        ...

    @abstractmethod
    @transition
    async def holding_as(self, rctx: RequestContext, claimant: ClaimantIdentity) -> Holding:
        """System-internal: what the claimant takes and holds in its own
        tenant, its lanes and kinds and the items it holds claimed there
        now, which its control stream reads again on a short timer
        (`placement.holding_for`). `CredentialExpired` once it is revoked,
        so the stream ends with it."""
        ...

    @abstractmethod
    @transition
    async def extend_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity, item_id: UUID, claim_token: UUID
    ) -> WorkItem:
        """System-internal: renews the lease on an item the claimant holds,
        by the claim's lease (`placement.extend_for`)."""
        ...

    @abstractmethod
    @transition
    async def report_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity, report: ClaimantReport
    ) -> WorkItem:
        """System-internal: the claimant's answer for an item it holds
        (`placement.report_for`)."""
        ...
