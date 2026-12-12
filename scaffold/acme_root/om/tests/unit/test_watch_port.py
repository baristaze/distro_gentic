"""A workspace's port, below the gateway: a port's handle is signed for
that purpose alone, so it never reads a stream and a live read's handle
never reaches a port; a session's origin is one label, its id, directly
under the origin the deployment sets for ports, and nothing else is; a
product declares a port only for a kind of its own that runs in a
workspace, and only one a server can take; and a relay's frames cross
between two of the gateway's processes in order, only to the host its ask
names, and end when the relay does."""

import asyncio
from datetime import timedelta
from uuid import UUID

import pytest

from acme.infra.agent_workspaces import EgressMode, EgressPolicy, IsolationMode, IsolationSpec
from acme.infra.port_relay import RelayBroken
from acme.infra.streams.memory import StreamsMemoryImpl
from acme.infra.topics.memory import TopicsMemoryImpl
from acme.om.agents.types.kind import AgentKind, DoneRule, TreeLimits
from acme.om.attribution.types.authority import AuthorityMode
from acme.om.base import new_id, utcnow
from acme.om.platform_root import ProductKinds
from acme.om.watch.impl.relay import LEG_FRAMES, PortRelayImpl
from acme.om.watch.relay import Side
from acme.om.watch.rules import (
    port_url,
    session_of,
    signed,
    verified,
    verified_item,
    verified_port,
)
from acme.om.watch.types.live import Grant, ItemGrant
from acme.om.watch.types.port import PortGrant, RelayAsk, RelayMode

KEY = b"a-live-read-key-for-tests-only-32+"
SOON = utcnow() + timedelta(minutes=10)


def kind(name: str, mode: IsolationMode = IsolationMode.HOST) -> AgentKind:
    return AgentKind(
        name=name,
        version=1,
        done_rule=DoneRule.ANSWER,
        authority=AuthorityMode.DELEGATED,
        tree=TreeLimits(height=1, count=0),
        isolation=IsolationSpec(mode=mode, egress=EgressPolicy(mode=EgressMode.NONE)),
    )


def test_a_ports_handle_and_a_live_reads_never_stand_in_for_each_other() -> None:
    agent_session_id, viewer_id = new_id(), new_id()
    port = signed(
        KEY,
        PortGrant(
            org_id=new_id(),
            agent_session_id=agent_session_id,
            port=5173,
            viewer_id=viewer_id,
            expires_at=SOON,
        ),
    )
    live = signed(
        KEY, Grant(agent_session_id=agent_session_id, viewer_id=viewer_id, expires_at=SOON)
    )
    item = signed(
        KEY, ItemGrant(item_id=agent_session_id, kind="exec", viewer_id=viewer_id, expires_at=SOON)
    )

    grant = verified_port(KEY, port)
    assert grant is not None and (grant.agent_session_id, grant.port) == (agent_session_id, 5173)
    assert verified(KEY, port) is None and verified_item(KEY, port) is None
    assert verified_port(KEY, live) is None and verified_port(KEY, item) is None
    assert verified_port(b"another-key-of-the-same-length-32+", port) is None
    assert verified_port(KEY, port[:-2] + ("A" if port[-2] != "A" else "B") + port[-1]) is None


def test_a_sessions_origin_is_its_id_directly_under_the_ports_origin() -> None:
    agent_session_id = new_id()
    under = "ports.example.test"
    assert session_of(f"{agent_session_id}.{under}", under) == agent_session_id
    assert session_of(f"{agent_session_id}.PORTS.example.test", under) == agent_session_id
    for host in (
        under,  # the ports' own origin
        "api.example.test",
        f"{agent_session_id}.api.example.test",
        f"x.{agent_session_id}.{under}",  # one label, never more
        f"{agent_session_id.hex}.{under}",  # the id as the platform writes it
        f"not-a-session.{under}",
    ):
        assert session_of(host, under) is None, host
    url = port_url("https://ports.example.test", agent_session_id, "h.s")
    assert url == f"https://{agent_session_id}.ports.example.test/?acme_port_handle=h.s"


def test_a_product_declares_a_port_only_a_server_takes_for_a_kind_of_its_own_in_a_workspace() -> (
    None
):
    kinds = ProductKinds(agents=(kind("preview"), kind("plain")), ports={"preview": 5173})
    assert (kinds.port("preview"), kinds.port("plain"), kinds.port("unknown")) == (5173, None, None)
    for ports, why in (
        ({"preview": 0}, "which no server takes"),
        ({"preview": 65536}, "which no server takes"),
        ({"preview": True}, "which no server takes"),
        ({"stranger": 5173}, "no agent kind of the product's"),
    ):
        with pytest.raises(ValueError, match=why):
            ProductKinds(agents=(kind("preview"),), ports=ports)
    with pytest.raises(ValueError, match="runs in no workspace"):
        ProductKinds(agents=(kind("bare", IsolationMode.NONE),), ports={"bare": 5173})


def ask(relay_id: UUID) -> RelayAsk:
    return RelayAsk(
        relay_id=relay_id,
        agent_session_id=new_id(),
        port=5173,
        mode=RelayMode.HTTP,
        expires_at=SOON,
    )


def relay_of(streams: StreamsMemoryImpl, topics: TopicsMemoryImpl) -> PortRelayImpl:
    return PortRelayImpl(streams, topics, open=1000, idle=timedelta(minutes=10))


async def test_a_relays_frames_cross_between_processes_in_order_to_its_host_alone() -> None:
    streams, topics = StreamsMemoryImpl(), TopicsMemoryImpl()
    viewers, hosts = relay_of(streams, topics), relay_of(streams, topics)
    org_id, host_id, other_host = new_id(), new_id(), new_id()
    relay_id = new_id()

    await viewers.ask(org_id, host_id, ask(relay_id))
    assert [a.relay_id for a in await hosts.asks(host_id)] == [relay_id]
    assert await hosts.asks(other_host) == []
    assert await hosts.ask_of(other_host, relay_id) is None, "no other host fetches it"
    assert await hosts.ask_of(host_id, relay_id) is not None

    to_host = viewers.leg(org_id, relay_id, Side.TO_HOST)
    fetched = hosts.leg(org_id, relay_id, Side.TO_HOST)
    waiting = asyncio.ensure_future(fetched.receive(utcnow() + timedelta(seconds=5)))
    await asyncio.sleep(0)
    for n in range(3):
        await to_host.send(f"frame {n}".encode())
    assert await waiting == b"frame 0", "a reader waiting is woken by the frame"
    assert [await fetched.receive(SOON) for _ in range(2)] == [b"frame 1", b"frame 2"]
    with pytest.raises(TimeoutError):
        await fetched.receive(utcnow() + timedelta(milliseconds=50))
    back = viewers.leg(org_id, relay_id, Side.TO_VIEWER)
    with pytest.raises(TimeoutError):
        await back.receive(utcnow() + timedelta(milliseconds=50))

    await viewers.end(host_id, relay_id)
    assert await hosts.ask_of(host_id, relay_id) is None, "an ended relay is no one's"
    assert await hosts.asks(host_id) == []


async def test_a_reader_that_finds_a_frame_let_go_ends_the_relay() -> None:
    """A leg holds `LEG_FRAMES` frames, as the cache bounds it: a reader that
    fell further behind finds the next it needs let go, and the relay
    breaks, never skipping a frame."""
    relay = relay_of(StreamsMemoryImpl(), TopicsMemoryImpl())
    org_id, relay_id = new_id(), new_id()
    sender = relay.leg(org_id, relay_id, Side.TO_HOST)
    for n in range(LEG_FRAMES + 1):
        await sender.send(str(n).encode())
    with pytest.raises(RelayBroken):
        await relay.leg(org_id, relay_id, Side.TO_HOST).receive(SOON)
