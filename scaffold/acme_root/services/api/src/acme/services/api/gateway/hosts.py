"""The gateway's transitions for a claimant, a client of the gateway that is
no person: a workspace host, or a claimant of a product's kind. A claimant
enrolls with its tenant's enrollment token, and every later call carries
its own credential, whose prefix names its kind and which no other
transition accepts. Its identity comes from that credential alone, so
nothing a claimant sends names its kind, its tenant, its pool, or a
lane."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request

from acme.om.hosts.types.host import ClaimantIdentity, HostIdentity
from acme.services.api.gateway.admission import lane_name_of
from acme.services.api.gateway.auth import Rctx, bearer_of
from acme.services.api.gateway.ratelimit import count, failures_counted
from acme.services.api.gateway.resolve import container_of


async def enrollment_token(authorization: Annotated[str | None, Header()] = None) -> str:
    """The enrollment token a claimant presents once, as its bearer. The
    hosts manager checks it; the route's budget is counted per address, as a
    sign-in's is, since no credential of the claimant's exists yet."""
    return bearer_of(authorization)


EnrollmentBearer = Annotated[str, Depends(enrollment_token)]


async def current_host(
    request: Request,
    rctx: Rctx,
    authorization: Annotated[str | None, Header()] = None,
) -> HostIdentity:
    """The host behind its own credential. The lookup counts its failures
    against the client address, and the credential spends its own budget,
    under its tenant: the one of the lane admission counted the call in, so
    its output's writes never spend the beats and renewals that keep what it
    holds (ADR 0106)."""
    hosts = container_of(request).managers.hosts
    credential = bearer_of(authorization)
    async with failures_counted(request):
        host = await hosts.authenticate(rctx, credential)
    route = lane_name_of(request.scope)
    await count(request, route, host.org_id, f"cred:{host.credential_id}")
    return host


Host = Annotated[HostIdentity, Depends(current_host)]


async def relaying_host(
    request: Request,
    rctx: Rctx,
    authorization: Annotated[str | None, Header()] = None,
) -> HostIdentity:
    """The host behind its own credential, for its calls that carry a
    viewer's request to a workspace's port: the lookup counts its failures
    against the client address, as every host's does, and the calls spend
    no budget of the host's, since each answers a request the gateway
    admitted from a viewer, and a page's many requests would spend the
    budget its claims and beats keep."""
    hosts = container_of(request).managers.hosts
    credential = bearer_of(authorization)
    async with failures_counted(request):
        return await hosts.authenticate(rctx, credential)


RelayingHost = Annotated[HostIdentity, Depends(relaying_host)]


async def current_claimant(
    request: Request,
    rctx: Rctx,
    authorization: Annotated[str | None, Header()] = None,
) -> ClaimantIdentity:
    """The claimant of a product's kind behind its own credential, held as a
    host's is: the lookup counts its failures against the client address,
    and the credential spends its own budget, under its tenant."""
    hosts = container_of(request).managers.hosts
    credential = bearer_of(authorization)
    async with failures_counted(request):
        claimant = await hosts.authenticate_claimant(rctx, credential)
    route = lane_name_of(request.scope)
    await count(request, route, claimant.org_id, f"cred:{claimant.credential_id}")
    return claimant


Claimant = Annotated[ClaimantIdentity, Depends(current_claimant)]


async def claim_token(claim_token: Annotated[UUID, Header()]) -> UUID:
    """The claim token a claimant's claim was handed, which its read of the
    item it holds carries as the `Claim-Token` header, since a read has no
    body. An item held under any other token reads as not found."""
    return claim_token


ClaimToken = Annotated[UUID, Depends(claim_token)]
