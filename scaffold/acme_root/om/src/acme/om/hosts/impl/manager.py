import logging
import secrets
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from uuid import UUID, uuid5

from acme.infra.observability import OUTCOMES
from acme.om.agent_sessions import AgentSessionsManagerInterface
from acme.om.attribution.rules import principal_of
from acme.om.base import OmBase, new_id, utcnow
from acme.om.context import AppContext, Permission, RequestContext, TenantContext
from acme.om.exceptions import (
    CredentialExpired,
    InvalidCredential,
    NotAuthorized,
    NotFound,
    ValidationFailed,
)
from acme.om.hosts.exceptions import VersionBelowFloor, WorkspaceHeldElsewhere
from acme.om.hosts.manager import HostsManagerInterface
from acme.om.hosts.rules import (
    CLIENT_KEY_PREFIX,
    CLIENT_KEY_TTL,
    ENROLLMENT_PREFIX,
    WIRE_FLOOR,
    WireType,
    at_or_above_floor,
    online,
    ports_advertised,
    retired_at,
)
from acme.om.hosts.storage import HostsStorageInterface
from acme.om.hosts.types.credential import (
    EnrollmentToken,
    HostCredential,
    IssuedCredential,
    IssuedEnrollmentToken,
    Rotation,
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
from acme.om.outbox import OutboxRelayInterface
from acme.om.outbox.types.row import OutboxRow, outbox_row, versioned_row
from acme.om.placement import PlacementManagerInterface
from acme.om.placement.kinds import HOST, HOST_PREFIX, ClaimantKinds
from acme.om.placement.types.claimant import Claimant, ClaimantReport, Holding
from acme.om.tenancy import TenancyManagerInterface
from acme.om.tenancy.rules import hash_token
from acme.om.work.types.work_item import WorkItem

log = logging.getLogger(__name__)

POOL_CREATED_KIND = "hosts.pool.created"
TOKEN_ISSUED_KIND = "hosts.enrollment_token.created"
TOKEN_REVOKED_KIND = "hosts.enrollment_token.revoked"
HOST_ENROLLED_KIND = "hosts.host.created"
HOST_REVOKED_KIND = "hosts.host.revoked"
PLACEMENT_KIND = "hosts.session_placement.updated"


class HostsOptions(OmBase):
    # An enrollment token lives a day: long enough to install a few hosts,
    # short enough that one left in a script does not let hosts in for long.
    enrollment_ttl: timedelta = timedelta(days=1)
    # A host credential lives an hour, and the host rotates it at half its
    # life. It rotates once, and is refused past its grace once rotated: a
    # copy taken from a disk lasts until the host or the copy presents a
    # credential the other rotated, which ends the host and both.
    credential_ttl: timedelta = timedelta(hours=1)
    # A rotated credential still works this long, so a call in flight with
    # it lands. It never rotates again.
    rotation_grace: timedelta = timedelta(minutes=1)
    # A host that called within this window is online: three of its beats.
    online_window: timedelta = timedelta(seconds=90)
    # How long a host holds what it claimed before the sweep takes it back.
    claim_lease: timedelta = timedelta(seconds=60)
    max_pools: int = 200
    max_hosts: int = 1000  # the most hosts, or claimants, of one pool read at once
    purge_batch: int = 1000


class Provenance(OmBase):
    """What a host's write records as its provenance: the person who issued
    the token the host enrolled with, under the host's request. A host is no
    person and acts for nobody, so the person who let it in answers for it."""

    org_id: UUID
    user_id: UUID
    request_id: UUID
    app: AppContext
    traceparent: str | None = None


def provenance(rctx: RequestContext, org_id: UUID, user_id: UUID) -> Provenance:
    return Provenance(
        org_id=org_id,
        user_id=user_id,
        request_id=rctx.request_id,
        app=rctx.app,
        traceparent=rctx.traceparent,
    )


def mint(prefix: str) -> tuple[str, str]:
    """A fresh secret under its kind's prefix, and the digest that is kept."""
    secret = prefix + secrets.token_urlsafe(32)
    return secret, hash_token(secret)


def session_pool_id(org_id: UUID, agent_session_id: UUID) -> UUID:
    """The id of a session's pool in the cloud pool: one per session, the same
    whichever process makes it first."""
    return uuid5(org_id, f"cloud-pool:{agent_session_id}")


def local_pool_id(org_id: UUID, agent_session_id: UUID) -> UUID:
    """The id of a session's local pool of one, which its person's clients
    serve it from: one per session, the same whichever call makes it first,
    and never its pool in the cloud pool."""
    return uuid5(org_id, f"local-pool:{agent_session_id}")


LOCAL_REGION = "local"
"""The region of every local pool of one: its person's own machine."""


def _cloud_pool_of(org_id: UUID, held: HostPool | Host) -> UUID | None:
    """The session's pool in the cloud pool, of a pool or a host that serves
    one session; None for a tenant's own."""
    if held.agent_session_id is None:
        return None
    return session_pool_id(org_id, held.agent_session_id)


def _the_tenants(pool: HostPool) -> HostPool:
    """A pool a person places a session on or enrolls a host into: the
    tenant's own, never a session's pool of the platform's cloud."""
    if pool.agent_session_id is not None:
        raise ValidationFailed(
            f"pool {pool.id} is the platform's, for session {pool.agent_session_id} alone"
        )
    return pool


def claimant_of(identity: ClaimantIdentity) -> Claimant:
    """The claimant placement claims for: the identity the credential
    resolved to, its kind, its id, the tenant whose wall it sits in, and the
    pool its enrollment named. A host of a session's local pool is a
    person's own client, which serves the session's tree: its sub-agents
    run where their root runs, and their checks' instances with them."""
    session = identity.agent_session_id
    return Claimant(
        kind=identity.kind,
        id=identity.id,
        org_id=identity.org_id,
        pool_id=identity.pool_id,
        agent_session_id=session,
        serves_tree=session is not None
        and identity.pool_id == local_pool_id(identity.org_id, session),
    )


ClaimantRevoked = Callable[[RequestContext, UUID, UUID], Awaitable[object]]
"""What ends with a claimant once it is revoked: the work that waits on it,
by the request that revoked it, its tenant, and its id."""


class HostsManagerImpl(HostsManagerInterface):
    """`claimants` is the one registry of claimant kinds the root built: the
    kind an enrollment token may name, and the prefix each kind's
    credential carries. `revoked` ends what waits on a claimant either
    revocation ends, by a person or on a reused credential."""

    def __init__(
        self,
        storage: HostsStorageInterface,
        placement: PlacementManagerInterface,
        sessions: AgentSessionsManagerInterface,
        tenancy: TenancyManagerInterface,
        relay: OutboxRelayInterface,
        options: HostsOptions,
        claimants: ClaimantKinds,
        clock: Callable[[], datetime] = utcnow,
        *,
        revoked: ClaimantRevoked,
    ) -> None:
        self._claimants = claimants
        self._revoked = revoked
        self._storage = storage
        self._placement = placement
        self._sessions = sessions
        self._tenancy = tenancy
        self._relay = relay
        self._options = options
        self._clock = clock

    # A tenant's side.

    async def create_pool(self, ctx: TenantContext, pool: HostPool) -> HostPool:
        ctx.require(Permission.MANAGE_MEMBERS)
        _the_tenants(pool)
        now = self._clock()
        created = pool.model_copy(
            update={
                "created_at": now,
                "updated_at": now,
                "created_by": ctx.user_id,
                "updated_by": ctx.user_id,
            }
        )
        rows = (outbox_row(ctx, POOL_CREATED_KIND, created.id, {}),)
        if not await self._storage.create_pool(ctx.org_id, created, rows):
            stored = await self._storage.read_pool(ctx.org_id, created.id)
            if stored is None:
                raise NotFound(f"pool {created.id} not found")
            return stored
        await self._relay.relay_all(ctx.org_id, rows)
        return created

    async def get_pools(self, ctx: TenantContext) -> tuple[HostPool, ...]:
        ctx.require(Permission.READ)
        return tuple(await self._storage.read_pools(ctx.org_id, self._options.max_pools))

    async def get_hosts(self, ctx: TenantContext, pool_id: UUID) -> tuple[HostStatus, ...]:
        ctx.require(Permission.READ)
        await self._pool(ctx, pool_id)
        now = self._clock()
        window = self._options.online_window
        return tuple(
            HostStatus(host=host, online=online(host, now, window))
            for host in await self._storage.read_hosts(ctx.org_id, pool_id, self._options.max_hosts)
        )

    async def get_host(self, ctx: TenantContext, pool_id: UUID, host_id: UUID) -> HostStatus | None:
        ctx.require(Permission.READ)
        host = await self._storage.read_host(ctx.org_id, host_id)
        if host is None or host.pool_id != pool_id:
            return None
        return HostStatus(
            host=host, online=online(host, self._clock(), self._options.online_window)
        )

    async def serves_ports(self, ctx: TenantContext, host_id: UUID) -> bool:
        ctx.require(Permission.READ)
        host = await self._storage.read_host(ctx.org_id, host_id)
        return host is not None and host.revoked_at is None and ports_advertised(host)

    async def get_claimants(
        self, ctx: TenantContext, pool_id: UUID
    ) -> tuple[EnrolledClaimant, ...]:
        ctx.require(Permission.READ)
        await self._pool(ctx, pool_id)
        return tuple(
            await self._storage.read_claimants(ctx.org_id, pool_id, self._options.max_hosts)
        )

    async def issue_enrollment_token(
        self, ctx: TenantContext, pool_id: UUID, kind: str = HOST
    ) -> IssuedEnrollmentToken:
        ctx.require(Permission.MANAGE_MEMBERS)
        if kind not in self._claimants:
            raise ValidationFailed(f"claimant kind {kind} is not registered")
        _the_tenants(await self._pool(ctx, pool_id))
        secret, digest = mint(ENROLLMENT_PREFIX)
        now = self._clock()
        token = EnrollmentToken(
            id=new_id(),
            created_at=now,
            updated_at=now,
            created_by=ctx.user_id,
            updated_by=ctx.user_id,
            pool_id=pool_id,
            kind=kind,
            digest=digest,
            expires_at=now + self._options.enrollment_ttl,
            key_id=principal_of(ctx).key_id,
        )
        rows = (
            outbox_row(ctx, TOKEN_ISSUED_KIND, token.id, {"pool_id": str(pool_id), "kind": kind}),
        )
        await self._storage.create_enrollment_token(ctx.org_id, token, rows)
        await self._relay.relay_all(ctx.org_id, rows)
        return IssuedEnrollmentToken(token=secret, enrollment=token)

    async def revoke_enrollment_token(self, ctx: TenantContext, token_id: UUID) -> EnrollmentToken:
        ctx.require(Permission.MANAGE_MEMBERS)
        rows = (outbox_row(ctx, TOKEN_REVOKED_KIND, token_id, {}),)
        revoked = await self._storage.revoke_enrollment_token(
            ctx.org_id, token_id, self._clock(), ctx.user_id, rows
        )
        if revoked is None:
            raise NotFound(f"enrollment token {token_id} not found")
        await self._relay.relay_all(ctx.org_id, rows)
        return revoked

    async def revoke_host(self, ctx: TenantContext, host_id: UUID) -> Host:
        ctx.require(Permission.MANAGE_MEMBERS)
        if await self._storage.read_host(ctx.org_id, host_id) is None:
            raise NotFound(f"host {host_id} not found")
        await self.revoke_claimant(ctx, host_id)
        revoked = await self._storage.read_host(ctx.org_id, host_id)
        if revoked is None:
            raise NotFound(f"host {host_id} not found")
        return revoked

    async def revoke_claimant(self, ctx: TenantContext, claimant_id: UUID) -> EnrolledClaimant:
        ctx.require(Permission.MANAGE_MEMBERS)
        host = await self._storage.read_host(ctx.org_id, claimant_id)
        if host is not None and host.pool_id == _cloud_pool_of(ctx.org_id, host):
            # Its VM runs on: it would bill with no host to work for.
            raise ValidationFailed(
                f"host {claimant_id} is the platform's, for session {host.agent_session_id} alone: "
                "it ends with its VM, when the session ends"
            )
        rows = (outbox_row(ctx, HOST_REVOKED_KIND, claimant_id, {}),)
        revoked = await self._storage.revoke_claimant(
            ctx.org_id, claimant_id, self._clock(), ctx.user_id, rows
        )
        if revoked is None:
            raise NotFound(f"claimant {claimant_id} not found")
        await self._relay.relay_all(ctx.org_id, rows)
        await self._revoked(ctx, ctx.org_id, claimant_id)
        return revoked

    async def place_session(
        self, ctx: TenantContext, agent_session_id: UUID, pool_id: UUID | None
    ) -> SessionPlacement:
        ctx.require(Permission.WRITE)
        session = await self._sessions.get_agent_session(ctx, agent_session_id)
        if session.root_id != session.id:
            raise ValidationFailed(
                f"session {agent_session_id} is a sub-agent: it runs where its root "
                f"{session.root_id} runs, so place its root"
            )
        if pool_id is not None:
            _the_tenants(await self._pool(ctx, pool_id))
        stored = await self._storage.read_placement(ctx.org_id, agent_session_id)
        return await self._place(ctx, agent_session_id, pool_id, stored)

    async def _place(
        self,
        ctx: TenantContext,
        agent_session_id: UUID,
        pool_id: UUID | None,
        stored: SessionPlacement | None,
    ) -> SessionPlacement:
        """The session's placement written: `pool_id`, or the cloud with
        None, over what `stored` read."""
        now = self._clock()
        if stored is None:
            placed = SessionPlacement(
                id=new_id(),
                created_at=now,
                updated_at=now,
                created_by=ctx.user_id,
                updated_by=ctx.user_id,
                agent_session_id=agent_session_id,
                pool_id=pool_id,
            )
        else:
            placed = stored.model_copy(
                update={
                    "pool_id": pool_id,
                    "updated_at": now,
                    "updated_by": ctx.user_id,
                    "version": stored.version + 1,
                }
            )
        rows = (versioned_row(ctx, PLACEMENT_KIND, agent_session_id, placed.version),)
        expected = 0 if stored is None else stored.version
        await self._storage.write_placement(ctx.org_id, placed, expected, rows)
        await self._relay.relay_all(ctx.org_id, rows)
        return placed

    async def placement_of(self, ctx: TenantContext, agent_session_id: UUID) -> PlacementState:
        ctx.require(Permission.READ)
        session = await self._sessions.get_agent_session(ctx, agent_session_id)
        # A sub-agent runs where its tree's root runs.
        placed = await self._storage.read_placement(ctx.org_id, session.root_id)
        if placed is None:
            return PlacementState(agent_session_id=agent_session_id)
        if placed.pool_id is None:
            return PlacementState(agent_session_id=agent_session_id, version=placed.version)
        pool = await self._storage.read_pool(ctx.org_id, placed.pool_id)
        if pool is None:
            # A pinned session whose pool is gone stays pinned to it: it waits,
            # and never falls back to the cloud.
            raise NotFound(f"pool {placed.pool_id} of session {agent_session_id} not found")
        return PlacementState(
            agent_session_id=agent_session_id,
            pool=pool,
            hosts_online=await self._online(ctx.org_id, pool.id),
            version=placed.version,
        )

    # A person's own client: a local pool of one per session, and the key
    # that lets the person's client serve it.

    async def place_locally(self, ctx: TenantContext, agent_session_id: UUID) -> PlacementState:
        ctx.require(Permission.WRITE)
        session = await self._sessions.get_agent_session(ctx, agent_session_id)
        if session.root_id != session.id:
            raise ValidationFailed(
                f"session {agent_session_id} is a sub-agent: it runs where its root "
                f"{session.root_id} runs"
            )
        stored = await self._storage.read_placement(ctx.org_id, agent_session_id)
        if stored is None:
            now = self._clock()
            pool = HostPool(
                id=local_pool_id(ctx.org_id, agent_session_id),
                created_at=now,
                updated_at=now,
                created_by=ctx.user_id,
                updated_by=ctx.user_id,
                name=f"local-{agent_session_id}",
                region=LOCAL_REGION,
                agent_session_id=agent_session_id,
            )
            rows = (
                outbox_row(
                    ctx, POOL_CREATED_KIND, pool.id, {"agent_session_id": str(agent_session_id)}
                ),
            )
            if await self._storage.create_pool(ctx.org_id, pool, rows):
                await self._relay.relay_all(ctx.org_id, rows)
            await self._place(ctx, agent_session_id, pool.id, None)
        return await self.placement_of(ctx, agent_session_id)

    async def issue_client_key(
        self, ctx: TenantContext, agent_session_id: UUID
    ) -> IssuedEnrollmentToken:
        ctx.require(Permission.WRITE)
        session = await self._sessions.get_agent_session(ctx, agent_session_id)
        elsewhere = await self._served_elsewhere(ctx, session.id, session.root_id)
        if elsewhere is None and session.created_by != ctx.user_id:
            elsewhere = "served by the client of the person who started it"
        if elsewhere is not None:
            raise WorkspaceHeldElsewhere(
                f"session {agent_session_id}'s workspace is {elsewhere}: "
                "this client follows the session and serves nothing"
            )
        secret, digest = mint(CLIENT_KEY_PREFIX)
        now = self._clock()
        pool_id = local_pool_id(ctx.org_id, agent_session_id)
        key = EnrollmentToken(
            id=new_id(),
            created_at=now,
            updated_at=now,
            created_by=ctx.user_id,
            updated_by=ctx.user_id,
            pool_id=pool_id,
            kind=HOST,
            digest=digest,
            expires_at=now + CLIENT_KEY_TTL,
            key_id=principal_of(ctx).key_id,
        )
        rows = (
            outbox_row(ctx, TOKEN_ISSUED_KIND, key.id, {"pool_id": str(pool_id), "kind": HOST}),
        )
        await self._storage.create_enrollment_token(ctx.org_id, key, rows)
        await self._relay.relay_all(ctx.org_id, rows)
        return IssuedEnrollmentToken(token=secret, enrollment=key)

    async def _served_elsewhere(
        self, ctx: TenantContext, agent_session_id: UUID, root_id: UUID
    ) -> str | None:
        """Where the session's workspace is held, when not on its own local
        pool of one: None when it is."""
        if root_id != agent_session_id:
            return f"its root {root_id}'s, where the sub-agent runs"
        placed = await self._storage.read_placement(ctx.org_id, agent_session_id)
        if placed is None or placed.pool_id is None:
            return "of the platform's cloud, where a VM of the cloud pool holds it"
        if placed.pool_id == local_pool_id(ctx.org_id, agent_session_id):
            return None
        pool = await self._storage.read_pool(ctx.org_id, placed.pool_id)
        return f"held by a host of pool {placed.pool_id if pool is None else pool.name}"

    # The cloud pool's side: a pool of one per session, and its VM's host.

    async def session_pool(
        self, ctx: TenantContext, agent_session_id: UUID, region: str
    ) -> HostPool:
        ctx.require(Permission.WRITE)
        now = self._clock()
        pool = HostPool(
            id=session_pool_id(ctx.org_id, agent_session_id),
            created_at=now,
            updated_at=now,
            created_by=ctx.user_id,
            updated_by=ctx.user_id,
            name=f"cloud-{agent_session_id}",
            region=region,
            agent_session_id=agent_session_id,
        )
        rows = (
            outbox_row(
                ctx, POOL_CREATED_KIND, pool.id, {"agent_session_id": str(agent_session_id)}
            ),
        )
        if await self._storage.create_pool(ctx.org_id, pool, rows):
            await self._relay.relay_all(ctx.org_id, rows)
            return pool
        stored = await self._storage.read_pool(ctx.org_id, pool.id)
        if stored is None or stored.agent_session_id != agent_session_id:
            raise NotFound(f"the cloud pool of session {agent_session_id} not found")
        return stored

    async def admit_vm(
        self,
        rctx: RequestContext,
        org_id: UUID,
        pool_id: UUID,
        created_by: UUID,
        enrolled_with: UUID,
        enrollment: Enrollment,
    ) -> IssuedCredential:
        pool = await self._storage.read_pool(org_id, pool_id)
        if pool is None or pool.id != _cloud_pool_of(org_id, pool):
            raise InvalidCredential("a VM enrolls only into its session's cloud pool")
        self._at_or_above_floor(enrollment.exec_version)
        now = self._clock()
        host = Host(
            id=new_id(),
            created_at=now,
            updated_at=now,
            created_by=created_by,
            updated_by=created_by,
            kind=HOST,
            pool_id=pool.id,
            name=enrollment.name,
            enrolled_with=enrolled_with,
            advertisement=enrollment.advertisement,
            exec_version=enrollment.exec_version,
            last_seen_at=now,
            agent_session_id=pool.agent_session_id,
        )
        return await self._admit(rctx, org_id, host)

    async def vm_host(self, rctx: RequestContext, org_id: UUID, host_id: UUID) -> Host | None:
        return await self._storage.read_host(org_id, host_id)

    async def retire_host(
        self, rctx: RequestContext, org_id: UUID, host_id: UUID, by: UUID
    ) -> None:
        await self._retire(rctx, org_id, host_id, by, "vm_let_go")

    async def _retire(
        self, rctx: RequestContext, org_id: UUID, host_id: UUID, by: UUID, reason: str
    ) -> None:
        """Ends the host and every credential it holds, and what waits on
        it; one gone or ended already ends nothing more."""
        rows = (
            outbox_row(
                provenance(rctx, org_id, by), HOST_REVOKED_KIND, host_id, {"reason": reason}
            ),
        )
        now = self._clock()
        revoked = await self._storage.revoke_claimant(org_id, host_id, now, by, rows)
        if revoked is None or revoked.revoked_at != now:
            return  # none such, or revoked already: nothing more ends
        await self._relay.relay_all(org_id, rows)
        await self._revoked(rctx, org_id, host_id)

    async def work_placement(self, ctx: TenantContext, agent_session_id: UUID) -> PlacementState:
        placed = await self.placement_of(ctx, agent_session_id)
        if placed.pool is not None:
            return placed
        pool = await self._storage.read_pool(
            ctx.org_id, session_pool_id(ctx.org_id, agent_session_id)
        )
        if pool is None or pool.agent_session_id != agent_session_id:
            return placed
        return PlacementState(
            agent_session_id=agent_session_id,
            pool=pool,
            hosts_online=await self._online(ctx.org_id, pool.id),
            version=placed.version,
        )

    async def purge_tenant(self, ctx: TenantContext) -> int:
        ctx.require(Permission.WRITE)
        if not await self._tenancy.tenant_expired(ctx):
            return 0
        return await self._storage.purge_tenant(ctx.org_id, self._options.purge_batch)

    # A claimant's side: a host's, and a product's kind's.

    async def enroll(
        self, rctx: RequestContext, token: str, enrollment: Enrollment
    ) -> IssuedCredential:
        if token.startswith(CLIENT_KEY_PREFIX):
            return await self._enroll_client(rctx, token, enrollment)
        org_id, enrollment_token = await self._redeem(rctx, token)
        if enrollment_token.kind != HOST:
            raise InvalidCredential(f"this enrollment token enrolls a {enrollment_token.kind}")
        self._at_or_above_floor(enrollment.exec_version)
        now = self._clock()
        host = Host(
            id=new_id(),
            created_at=now,
            updated_at=now,
            created_by=enrollment_token.created_by,
            updated_by=enrollment_token.created_by,
            kind=HOST,
            pool_id=enrollment_token.pool_id,
            name=enrollment.name,
            enrolled_with=enrollment_token.id,
            advertisement=enrollment.advertisement,
            exec_version=enrollment.exec_version,
            last_seen_at=now,
        )
        return await self._admit(rctx, org_id, host)

    async def _enroll_client(
        self, rctx: RequestContext, token: str, enrollment: Enrollment
    ) -> IssuedCredential:
        """A person's client trades its one-use key for a host's credential
        of its session's local pool of one (`enroll`)."""
        found = await self._storage.read_enrollment_token_by_digest(hash_token(token))
        if found is None:
            raise InvalidCredential("unknown client key")
        org_id, key = found
        now = self._clock()
        if key.revoked_at is not None:
            raise InvalidCredential("a client key is spent at its first trade")
        if key.expires_at <= now:
            raise CredentialExpired("client key expired")
        pool = await self._storage.read_pool(org_id, key.pool_id)
        if (
            pool is None
            or pool.agent_session_id is None
            or pool.id != local_pool_id(org_id, pool.agent_session_id)
        ):
            raise InvalidCredential("a client key enrolls only into its session's local pool")
        placed = await self._storage.read_placement(org_id, pool.agent_session_id)
        if placed is None or placed.pool_id != pool.id:
            raise CredentialExpired("client key's session is no longer served locally")
        try:
            person = await self._tenancy.delegated_context(rctx, org_id, key.created_by, key.key_id)
        except NotAuthorized:
            raise CredentialExpired("client key's person left the tenant") from None
        if not person.has(Permission.WRITE):
            raise CredentialExpired("client key's person no longer writes the tenant's sessions")
        self._at_or_above_floor(enrollment.exec_version)
        host = Host(
            id=new_id(),
            created_at=now,
            updated_at=now,
            created_by=key.created_by,
            updated_by=key.created_by,
            kind=HOST,
            pool_id=pool.id,
            name=enrollment.name,
            enrolled_with=key.id,
            advertisement=enrollment.advertisement,
            exec_version=enrollment.exec_version,
            last_seen_at=now,
            agent_session_id=pool.agent_session_id,
        )
        rows = (
            outbox_row(
                provenance(rctx, org_id, key.created_by),
                TOKEN_REVOKED_KIND,
                key.id,
                {"reason": "spent"},
            ),
        )
        spent = await self._storage.revoke_enrollment_token(org_id, key.id, now, host.id, rows)
        if spent is None or spent.revoked_by != host.id:
            raise InvalidCredential("a client key is spent at its first trade")
        await self._relay.relay_all(org_id, rows)
        issued = await self._admit(rctx, org_id, host)
        # One client serves a local session at a time: the latest.
        for served in await self._storage.read_hosts(org_id, pool.id, self._options.max_hosts):
            if served.id != host.id and served.revoked_at is None:
                await self._retire(rctx, org_id, served.id, key.created_by, "client_replaced")
        log.info(
            "a client of %s enrolled as host %s for session %s",
            key.created_by,
            host.id,
            pool.agent_session_id,
        )
        return issued

    async def end_host(self, rctx: RequestContext, host: HostIdentity) -> None:
        stored = await self._live_host(host)
        await self._retire(rctx, host.org_id, host.id, stored.created_by, "ended_itself")

    async def enroll_claimant(
        self, rctx: RequestContext, token: str, enrollment: ClaimantEnrollment
    ) -> IssuedCredential:
        org_id, enrollment_token = await self._redeem(rctx, token)
        if enrollment_token.kind == HOST:
            raise InvalidCredential("a host enrolls with what it probed")
        now = self._clock()
        claimant = EnrolledClaimant(
            id=new_id(),
            created_at=now,
            updated_at=now,
            created_by=enrollment_token.created_by,
            updated_by=enrollment_token.created_by,
            kind=enrollment_token.kind,
            pool_id=enrollment_token.pool_id,
            name=enrollment.name,
            enrolled_with=enrollment_token.id,
            last_seen_at=now,
        )
        return await self._admit(rctx, org_id, claimant)

    async def authenticate(self, rctx: RequestContext, credential: str) -> HostIdentity:
        if not credential.startswith(HOST_PREFIX):
            raise InvalidCredential("a host calls with its own credential")
        return HostIdentity.model_validate((await self._identify(rctx, credential)).model_dump())

    async def authenticate_claimant(
        self, rctx: RequestContext, credential: str
    ) -> ClaimantIdentity:
        if credential.startswith(HOST_PREFIX):
            raise InvalidCredential("a host claims with the version of exec work it reads")
        return await self._identify(rctx, credential)

    async def rotate(self, rctx: RequestContext, claimant: ClaimantIdentity) -> IssuedCredential:
        stored = await self._live(claimant)
        now = self._clock()
        secret, minted = self._credential(stored, now)
        retire_at = retired_at(claimant.expires_at, now, self._options.rotation_grace)
        rotation = await self._storage.rotate_credential(
            claimant.org_id, claimant.credential_id, now, retire_at, minted
        )
        if rotation is Rotation.REUSED:
            await self._reused(rctx, claimant.org_id, stored, now)
            raise CredentialExpired(
                f"{claimant.kind} credential rotated already; "
                f"the {claimant.kind} and its credentials are revoked"
            )
        if rotation is Rotation.MISSING:
            raise CredentialExpired(f"{claimant.kind} credential expired, rotated, or revoked")
        return self._issued(secret, minted, stored)

    async def heartbeat(self, rctx: RequestContext, host: HostIdentity, report: HostReport) -> Host:
        await self._live_host(host)
        await self._seen(host, report)
        return await self._live_host(host)

    async def claim(
        self, rctx: RequestContext, host: HostIdentity, exec_version: int
    ) -> tuple[TenantContext, WorkItem] | None:
        self._at_or_above_floor(exec_version)
        stored = await self._live_host(host)
        await self._seen(
            host, HostReport(advertisement=stored.advertisement, exec_version=exec_version)
        )
        return await self._placement.claim_for(rctx, claimant_of(host), self._options.claim_lease)

    async def claim_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity
    ) -> tuple[TenantContext, WorkItem] | None:
        self._not_a_host(claimant)
        await self._live(claimant)
        await self._seen(claimant)
        return await self._placement.claim_for(
            rctx, claimant_of(claimant), self._options.claim_lease
        )

    async def held_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity, item_id: UUID, claim_token: UUID
    ) -> WorkItem:
        self._not_a_host(claimant)
        await self._live(claimant)
        return await self._placement.held_for(
            rctx, claimant_of(claimant), claimant.org_id, item_id, claim_token
        )

    async def holding_as(self, rctx: RequestContext, claimant: ClaimantIdentity) -> Holding:
        self._not_a_host(claimant)
        await self._live(claimant)
        return await self._placement.holding_for(claimant_of(claimant), claimant.org_id)

    async def extend_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity, item_id: UUID, claim_token: UUID
    ) -> WorkItem:
        self._not_a_host(claimant)
        await self._live(claimant)
        return await self._placement.extend_for(
            rctx,
            claimant_of(claimant),
            claimant.org_id,
            item_id,
            claim_token,
            self._options.claim_lease,
        )

    async def report_as(
        self, rctx: RequestContext, claimant: ClaimantIdentity, report: ClaimantReport
    ) -> WorkItem:
        self._not_a_host(claimant)
        await self._live(claimant)
        return await self._placement.report_for(
            rctx, claimant_of(claimant), claimant.org_id, report
        )

    # Helpers.

    async def _online(self, org_id: UUID, pool_id: UUID) -> int:
        """How many of the pool's hosts are online now."""
        now = self._clock()
        window = self._options.online_window
        hosts = await self._storage.read_hosts(org_id, pool_id, self._options.max_hosts)
        return sum(1 for host in hosts if online(host, now, window))

    async def _pool(self, ctx: TenantContext, pool_id: UUID) -> HostPool:
        pool = await self._storage.read_pool(ctx.org_id, pool_id)
        if pool is None:
            raise NotFound(f"pool {pool_id} not found")
        return pool

    async def _redeem(self, rctx: RequestContext, token: str) -> tuple[UUID, EnrollmentToken]:
        """The live enrollment token behind `token`, and its tenant. A token
        enrolls only while the person who issued it may still issue one: one
        who left the tenant, or no longer manages its members, lets nothing
        in with a token issued before. A token issued on an API key enrolls
        at a role no higher than the key's, and nothing once the key is
        revoked or expired."""
        if not token.startswith(ENROLLMENT_PREFIX):
            raise InvalidCredential("a claimant enrolls with an enrollment token")
        found = await self._storage.read_enrollment_token_by_digest(hash_token(token))
        if found is None:
            raise InvalidCredential("unknown enrollment token")
        org_id, enrollment_token = found
        if enrollment_token.revoked_at is not None or enrollment_token.expires_at <= self._clock():
            raise CredentialExpired("enrollment token expired or revoked")
        try:
            issuer = await self._tenancy.delegated_context(
                rctx, org_id, enrollment_token.created_by, enrollment_token.key_id
            )
        except NotAuthorized:
            gone = "issuer left the tenant"
            if enrollment_token.key_id is not None:
                gone += ", or the API key it was issued on no longer holds"
            raise CredentialExpired(f"enrollment token's {gone}") from None
        if not issuer.has(Permission.MANAGE_MEMBERS):
            raise CredentialExpired("enrollment token's issuer no longer manages the members")
        return org_id, enrollment_token

    async def _admit(
        self, rctx: RequestContext, org_id: UUID, claimant: EnrolledClaimant | Host
    ) -> IssuedCredential:
        """The claimant and its first credential, under its kind's prefix.
        The person who issued the token answers for the enrollment."""
        secret, credential = self._credential(claimant, claimant.created_at)
        rows: tuple[OutboxRow, ...] = (
            outbox_row(
                provenance(rctx, org_id, claimant.created_by),
                HOST_ENROLLED_KIND,
                claimant.id,
                {
                    "kind": claimant.kind,
                    "pool_id": str(claimant.pool_id),
                    "enrolled_with": str(claimant.enrolled_with),
                },
            ),
        )
        await self._storage.enroll(org_id, claimant, credential, rows)
        await self._relay.relay_all(org_id, rows)
        OUTCOMES.labels(subsystem="hosts", outcome="enrolled").inc()
        return self._issued(secret, credential, claimant)

    async def _identify(self, rctx: RequestContext, credential: str) -> ClaimantIdentity:
        """The claimant behind a credential of any registered kind: its kind
        is its prefix's, and its tenant and its pool are its enrollment's.
        Refuses an unknown credential, an expired one, and a revoked
        claimant's. A rotated credential presented past its grace means two
        VMs hold the claimant's identity: it is refused, and the
        claimant and every credential it holds are revoked."""
        spec = self._claimants.of_credential(credential)
        if spec is None:
            raise InvalidCredential("a claimant calls with its own credential")
        found = await self._storage.read_claimant_by_credential_digest(hash_token(credential))
        if found is None or found[2].kind != spec.name:
            raise InvalidCredential(f"unknown {spec.name} credential")
        org_id, held, claimant = found
        now = self._clock()
        if claimant.revoked_at is not None:
            raise CredentialExpired(f"{claimant.kind} revoked")
        if held.expires_at <= now:
            if held.rotated_at is not None:
                # A rotated credential past its grace: the VM that
                # rotated it holds the next one, so whoever presents this
                # one is a second VM, or the first is.
                await self._reused(rctx, org_id, claimant, now)
                raise CredentialExpired(
                    f"{claimant.kind} credential rotated already; "
                    f"the {claimant.kind} and its credentials are revoked"
                )
            raise CredentialExpired(f"{claimant.kind} credential expired")
        return ClaimantIdentity(
            kind=claimant.kind,
            id=claimant.id,
            org_id=org_id,
            pool_id=claimant.pool_id,
            credential_id=held.id,
            expires_at=held.expires_at,
            agent_session_id=claimant.agent_session_id,
        )

    async def _live(self, claimant: ClaimantIdentity) -> EnrolledClaimant:
        """The claimant behind an identity, refused once it is revoked: a
        call that resolved its credential a moment before the revoke is
        handed nothing after it."""
        stored = await self._storage.read_claimant(claimant.org_id, claimant.id)
        if stored is None or stored.revoked_at is not None or stored.kind != claimant.kind:
            raise CredentialExpired(f"{claimant.kind} revoked")
        return stored

    async def _live_host(self, host: HostIdentity) -> Host:
        """The host behind an identity, with what it advertised, refused as
        `_live` refuses."""
        stored = await self._storage.read_host(host.org_id, host.id)
        if stored is None or stored.revoked_at is not None:
            raise CredentialExpired("host revoked")
        return stored

    async def _reused(
        self, rctx: RequestContext, org_id: UUID, claimant: EnrolledClaimant, at: datetime
    ) -> None:
        """A credential that rotated already, presented to rotate again or
        after its grace: two VMs hold the claimant's identity, the
        claimant and a copy. Neither can be told from the other, so the
        claimant and every credential it holds end, and its owner reads it
        revoked and enrolls it again. The person who let it in answers for
        the revocation, as for every write of the claimant's."""
        rows = (
            outbox_row(
                provenance(rctx, org_id, claimant.created_by),
                HOST_REVOKED_KIND,
                claimant.id,
                {"kind": claimant.kind, "reason": "credential_reused"},
            ),
        )
        await self._storage.revoke_claimant(org_id, claimant.id, at, claimant.created_by, rows)
        await self._relay.relay_all(org_id, rows)
        await self._revoked(rctx, org_id, claimant.id)
        OUTCOMES.labels(subsystem="hosts", outcome="credential_reused").inc()
        log.warning(
            "%s %s: a rotated credential was presented again; revoked", claimant.kind, claimant.id
        )

    async def _seen(self, claimant: ClaimantIdentity, report: HostReport | None = None) -> None:
        if not await self._storage.mark_seen(claimant.org_id, claimant.id, self._clock(), report):
            raise CredentialExpired(f"{claimant.kind} revoked")

    def _credential(
        self, claimant: EnrolledClaimant | Host, now: datetime
    ) -> tuple[str, HostCredential]:
        """A fresh credential of the claimant, under its kind's prefix."""
        spec = self._claimants.get(claimant.kind)
        if spec is None:
            raise InvalidCredential(f"claimant kind {claimant.kind} is not registered")
        secret, digest = mint(spec.prefix)
        credential = HostCredential(
            id=new_id(),
            created_at=now,
            host_id=claimant.id,
            digest=digest,
            expires_at=now + self._options.credential_ttl,
        )
        return secret, credential

    @staticmethod
    def _issued(
        secret: str, credential: HostCredential, claimant: EnrolledClaimant | Host
    ) -> IssuedCredential:
        return IssuedCredential(
            credential=secret,
            credential_id=credential.id,
            kind=claimant.kind,
            claimant_id=claimant.id,
            pool_id=claimant.pool_id,
            expires_at=credential.expires_at,
        )

    @staticmethod
    def _not_a_host(claimant: ClaimantIdentity) -> None:
        """A host claims and answers on its own path, which holds the version
        of `exec` work it reads and the relay's record of what it runs."""
        if claimant.kind == HOST:
            raise InvalidCredential("a host claims with the version of exec work it reads")

    @staticmethod
    def _at_or_above_floor(exec_version: int) -> None:
        if not at_or_above_floor(WireType.EXEC, exec_version):
            OUTCOMES.labels(subsystem="hosts", outcome="below_floor").inc()
            raise VersionBelowFloor(
                f"this host reads exec work at version {exec_version}; "
                f"the platform hands work to version {WIRE_FLOOR[WireType.EXEC]} and later"
            )
