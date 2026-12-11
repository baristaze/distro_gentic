"""An integration's twin names its provenance on every record it writes, and
the configured root refuses it anywhere but a local environment: what it
signs, what it verifies, and what it records say `twin`, whatever a
delivery claims. The forge's twin holds each owner's repositories by an
installation of that owner's own, and refuses a write through any other,
and a read of a pull request too: one recorded in it, or, made to write,
one it opened, which it reads from the repository it pushed to. A twin
started again names a branch's pull request by the id the one before
gave it, never by a number the repository already gave, and holds none
the one before opened until it is opened again."""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from acme.integrations.events import (
    INTEGRATIONS,
    ChangedFile,
    IntegrationAbsentImpl,
    PullRequestRead,
)
from acme.integrations.events.twin import (
    SIGNATURE_HEADER,
    IntegrationTwinImpl,
    sign,
    twin_installation,
)
from acme.integrations.exceptions import (
    DeliveryRefused,
    ProviderRefused,
    ProviderUnavailable,
    UnsafeIntegration,
)
from acme.integrations.impl.configured import IntegrationsConfiguredImpl
from acme.integrations.settings import IntegrationsSettings

NOW = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)


def settings(**values: object) -> IntegrationsSettings:
    return IntegrationsSettings.model_validate({"_env_file": None, **values})


def comment(twin: IntegrationTwinImpl, **changes: object) -> tuple[bytes, dict[str, str]]:
    fields: dict[str, object] = {
        "arrival": "comment",
        "author_kind": "person",
        "pull_request": "acme/app#7",
        "text": "Why is the build slow?",
        **changes,
    }
    return twin.deliver("org-1", NOW, **fields)


def test_every_record_the_twin_writes_names_it() -> None:
    twin = IntegrationTwinImpl("forge")
    payload, headers = comment(twin)
    body = json.loads(payload)
    assert body["provenance"] == "twin"
    assert body["delivery_id"].startswith("twin_") and body["author_id"].startswith("twin_")
    event = twin.verify_delivery(payload, headers, NOW)
    assert (event.delivery_id, event.installation) == (body["delivery_id"], "org-1")
    assert twin.provenance == "twin"


async def test_a_message_the_platform_posts_is_recorded_as_the_twins() -> None:
    twin = IntegrationTwinImpl("chat")
    posted = await twin.post("ann", "The session waits for your approval: /v1/x")
    assert posted.provenance == "twin" and posted.id.startswith("twin_")
    assert twin.posted == [posted]


async def test_each_owners_repositories_are_written_through_an_installation_of_its_own() -> None:
    twin = IntegrationTwinImpl("forge")
    ajax, brio = "https://example.test/ajax/first.git", "https://example.test/Brio/first.git"
    assert await twin.installation_of(ajax) == twin_installation("ajax")
    assert await twin.installation_of("ajax/first#3") == twin_installation("ajax")
    assert (
        await twin.installation_of(brio) == twin_installation("brio") != twin_installation("ajax")
    )

    await twin.push(ajax, "refs/heads/x", "abc", b"", installation=twin_installation("ajax"))
    opened = await twin.open_pull_request(
        ajax, "x", "main", "T", "B", installation=twin_installation("ajax")
    )
    assert await twin.installation_of(opened.id) == twin_installation("ajax")
    await twin.post(opened.id, "Fixed.", installation=twin_installation("ajax"))
    for installation in (twin_installation("brio"), None):
        with pytest.raises(ProviderRefused):
            await twin.post("ajax/first#3", "Fixed.", installation=installation)
    with pytest.raises(ProviderRefused):
        await twin.push(brio, "refs/heads/x", "abc", b"", installation=twin_installation("ajax"))
    with pytest.raises(ProviderRefused):
        await twin.installation_of("twin_pull_request_999999")
    assert twin.refs == {(ajax, "refs/heads/x"): "abc"} and len(twin.posted) == 1


def test_a_body_that_claims_to_be_real_is_still_the_twins() -> None:
    twin = IntegrationTwinImpl("forge")
    body = {
        "delivery_id": "d-1",
        "installation": "org-1",
        "arrival": "check",
        "author_kind": "bot",
        "author_id": "ci",
        "author_name": "ci",
        "check": "failed",
        "occurred_at": NOW.isoformat(),
        "provenance": "real",
    }
    payload = json.dumps(body).encode()
    twin.verify_delivery(
        payload, {SIGNATURE_HEADER: sign(payload, "twin-integration-secret", NOW)}, NOW
    )
    assert twin.provenance == "twin"


@pytest.mark.parametrize(
    "tamper",
    ["no_header", "other_secret", "changed_body", "old", "not_an_event"],
)
def test_a_delivery_that_does_not_check_out_is_refused(tamper: str) -> None:
    twin = IntegrationTwinImpl("forge")
    payload, headers = comment(twin)
    if tamper == "no_header":
        headers = {}
    elif tamper == "other_secret":
        headers = {SIGNATURE_HEADER: sign(payload, "another", NOW)}
    elif tamper == "changed_body":
        payload = payload.replace(b"slow", b"fast")
    elif tamper == "old":
        headers = {
            SIGNATURE_HEADER: sign(payload, "twin-integration-secret", NOW - timedelta(minutes=6))
        }
    else:
        payload = b'{"delivery_id": "d"}'
        headers = {SIGNATURE_HEADER: sign(payload, "twin-integration-secret", NOW)}
    with pytest.raises(DeliveryRefused):
        twin.verify_delivery(payload, headers, NOW)


@pytest.mark.parametrize("environment", ["dev", "staging", "production"])
def test_the_twin_refuses_to_start_outside_local(environment: str) -> None:
    with pytest.raises(UnsafeIntegration, match="ACME_INTEGRATIONS=twin"):
        IntegrationsConfiguredImpl(settings(integrations="twin"), environment, True)


@pytest.mark.parametrize("environment", ["dev", "staging", "production"])
@pytest.mark.parametrize(
    ("setting", "values"),
    [
        ("ACME_FORGE_TWIN_USERNAME", {"forge_twin_username": "forge"}),
        ("ACME_FORGE_TWIN_PASSWORD", {"forge_twin_password": "forge-writes"}),
    ],
)
def test_the_forge_twins_credential_is_refused_outside_local(
    environment: str, setting: str, values: dict[str, object]
) -> None:
    with pytest.raises(UnsafeIntegration, match=setting):
        IntegrationsConfiguredImpl(settings(**values), environment, True)


@pytest.mark.parametrize("environment", ["local", "test"])
def test_the_twin_serves_every_integration_locally(environment: str) -> None:
    root = IntegrationsConfiguredImpl(settings(integrations="twin"), environment, False)
    for name in INTEGRATIONS:
        integration = root.get_integration(name)
        assert isinstance(integration, IntegrationTwinImpl) and integration.provenance == "twin"
    assert "forge=twin" in root.describe()


async def test_an_integration_this_process_lacks_refuses_every_call() -> None:
    root = IntegrationsConfiguredImpl(settings(), "staging", True)
    absent = root.get_integration("forge")
    assert isinstance(absent, IntegrationAbsentImpl)
    with pytest.raises(ProviderUnavailable):
        absent.verify_delivery(b"{}", {}, NOW)
    with pytest.raises(ProviderUnavailable):
        await absent.post("ann", "hello")
    with pytest.raises(ProviderUnavailable):
        await absent.read_pull_request("acme/app#7", installation="1")


async def test_a_recorded_pull_request_reads_back_through_its_owners_installation() -> None:
    forge, chat = IntegrationTwinImpl("forge"), IntegrationTwinImpl("chat")
    recorded = PullRequestRead(
        address="acme/app#7",
        url="twin://acme/app/pull/7",
        title="Handle the empty cart",
        body="",
        state="open",
        head="c2",
        head_ref="sessions/7",
        base_ref="main",
        files=(ChangedFile(path="src/cart.py", status="modified", patch="@@ -1 +1 @@\n-a\n+b"),),
        provenance="real",
    )
    forge.record_pull_request(recorded, {"src/cart.py": b"b\n"})
    mine = twin_installation("acme")

    read = await forge.read_pull_request("acme/app#7", installation=mine)
    assert read.provenance == "twin" and read.files == recorded.files
    assert await forge.read_file("acme/app#7", "src/cart.py", "c2", installation=mine) == b"b\n"
    for refused in (
        forge.read_pull_request("acme/app#7", installation=twin_installation("other")),
        forge.read_pull_request("acme/app#8", installation=mine),
        forge.read_file("acme/app#7", "src/cart.py", "c1", installation=mine),
        chat.read_pull_request("acme/app#7", installation=mine),
    ):
        with pytest.raises(ProviderRefused):
            await refused


def git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args], check=True, capture_output=True, text=True
    )
    return done.stdout.rstrip()


def a_repository(tmp_path: Path) -> tuple[str, str, bytes]:
    """A repository of the owner `ajax` on disk, whose `main` holds a cart
    and a note, and a branch `sessions/7` that changes the cart, adds a
    file, and removes the note: the repository, the branch's head, and the
    bundle of its commits, as the platform pushes them."""
    repository = tmp_path / "ajax" / "first.git"
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(repository)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "src").mkdir()
    (seed / "src" / "cart.py").write_text("a\n")
    (seed / "note.txt").write_text("a note\n")
    git(seed, "add", "src", "note.txt")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "1")
    git(seed, "push", "-q", str(repository), "main")
    git(seed, "checkout", "-q", "-b", "sessions/7")
    (seed / "src" / "cart.py").write_text("b\n")
    (seed / "src" / "new.py").write_text("NEW = 1\n")
    git(seed, "rm", "-q", "note.txt")
    git(seed, "add", "src")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "2")
    git(seed, "bundle", "create", "-q", str(tmp_path / "work.bundle"), "sessions/7")
    return str(repository), git(seed, "rev-parse", "HEAD"), (tmp_path / "work.bundle").read_bytes()


@pytest.mark.parametrize("base", ["main", None], ids=["onto-main", "onto-the-default"])
async def test_a_pull_request_the_writing_twin_opened_reads_back_from_its_repository(
    tmp_path: Path, base: str | None
) -> None:
    repository, head, bundle = a_repository(tmp_path)
    forge, mine = IntegrationTwinImpl("forge", writes=True), twin_installation("ajax")
    await forge.push(repository, "refs/heads/sessions/7", head, bundle, installation=mine)
    opened = await forge.open_pull_request(
        repository, "sessions/7", base, "Fix the cart", "It held a.", installation=mine
    )

    # Named by its id, as the platform records it, or as owner/name#n.
    for named in (opened.id, "ajax/first#1", "Ajax/First#1"):
        read = await forge.read_pull_request(named, installation=mine)
        assert (read.address, read.url, read.title, read.body, read.state) == (
            "ajax/first#1",
            opened.url,
            "Fix the cart",
            "It held a.",
            "open",
        )
        assert (read.head, read.head_ref, read.base_ref, read.provenance) == (
            head,
            "sessions/7",
            "main",
            "twin",
        )
        assert [(f.path, f.status, f.patch) for f in read.files] == [
            ("note.txt", "removed", "@@ -1 +0,0 @@\n-a note"),
            ("src/cart.py", "modified", "@@ -1 +1 @@\n-a\n+b"),
            ("src/new.py", "added", "@@ -0,0 +1 @@\n+NEW = 1"),
        ]
    assert await forge.read_file("ajax/first#1", "src/cart.py", head, installation=mine) == b"b\n"
    assert await forge.read_file(opened.id, "src/new.py", head, installation=mine) == b"NEW = 1\n"
    for refused in (
        forge.read_file("ajax/first#1", "note.txt", head, installation=mine),
        forge.read_file("ajax/first#1", "src/cart.py", "0" * 40, installation=mine),
        forge.read_file("ajax/first#1", "src/cart.py", "sessions/7", installation=mine),
        forge.read_pull_request("ajax/first#2", installation=mine),
    ):
        with pytest.raises(ProviderRefused):
            await refused


async def test_a_pull_request_the_twin_opened_is_read_through_its_owners_installation_alone(
    tmp_path: Path,
) -> None:
    repository, head, bundle = a_repository(tmp_path)
    forge, mine = IntegrationTwinImpl("forge", writes=True), twin_installation("ajax")
    await forge.push(repository, "refs/heads/sessions/7", head, bundle, installation=mine)
    opened = await forge.open_pull_request(
        repository, "sessions/7", "main", "Fix the cart", "", installation=mine
    )
    other = twin_installation("brio")

    # A read through another owner's installation is refused, as a write
    # through it is, and an address of that owner's names nothing of ajax's.
    for refused in (
        forge.push(repository, "refs/heads/sessions/7", head, b"", installation=other),
        forge.open_pull_request(repository, "sessions/7", "main", "T", "", installation=other),
        forge.read_pull_request(opened.id, installation=other),
        forge.read_pull_request("ajax/first#1", installation=other),
        forge.read_file("ajax/first#1", "src/cart.py", head, installation=other),
        forge.read_pull_request("brio/first#1", installation=other),
    ):
        with pytest.raises(ProviderRefused, match="holds no"):
            await refused


async def test_a_twin_started_again_names_a_branchs_pull_request_alike_and_holds_none_before(
    tmp_path: Path,
) -> None:
    repository, head, bundle = a_repository(tmp_path)
    mine = twin_installation("ajax")
    before = IntegrationTwinImpl("forge", writes=True)
    await before.push(repository, "refs/heads/sessions/7", head, bundle, installation=mine)
    opened = await before.open_pull_request(
        repository, "sessions/7", "main", "Fix the cart", "", installation=mine
    )

    # Its process starts again: the twin holds no pull request the one
    # before opened, and says so, until the platform opens it again.
    after = IntegrationTwinImpl("forge", writes=True)
    for refused in (
        after.read_pull_request(opened.id, installation=mine),
        after.read_pull_request("ajax/first#1", installation=mine),
    ):
        with pytest.raises(ProviderRefused, match="since its process started"):
            await refused
    await after.push(repository, "refs/heads/sessions/7", head, b"", installation=mine)
    again = await after.open_pull_request(
        repository, "sessions/7", "main", "Fix the cart", "", installation=mine
    )
    assert (again.id, again.url) == (opened.id, opened.url.replace("/pull/1", "/pull/2"))
    assert (await after.read_pull_request(opened.id, installation=mine)).head == head

    # Nothing else it mints repeats what the one before minted.
    said = [await twin.post(opened.id, "Fixed.", installation=mine) for twin in (before, after)]
    assert said[0].id != said[1].id


async def test_a_twin_started_again_never_numbers_a_pull_request_as_the_one_before_did(
    tmp_path: Path,
) -> None:
    repository, head, bundle = a_repository(tmp_path)
    mine = twin_installation("ajax")
    before = IntegrationTwinImpl("forge", writes=True)
    await before.push(repository, "refs/heads/sessions/7", head, bundle, installation=mine)
    theirs = await before.open_pull_request(
        repository, "sessions/7", "main", "Fix the cart", "", installation=mine
    )

    # Its process starts again, and another session opens a pull request.
    after = IntegrationTwinImpl("forge", writes=True)
    await after.push(repository, "refs/heads/sessions/8", head, b"", installation=mine)
    ours = await after.open_pull_request(
        repository, "sessions/8", "main", "Fix the cart again", "", installation=mine
    )
    assert ours.url != theirs.url
    assert (await after.read_pull_request("ajax/first#2", installation=mine)).head_ref == (
        "sessions/8"
    )
    # The earlier session's number names nothing the twin holds: refused,
    # never answered with the pull request it opened since.
    with pytest.raises(ProviderRefused, match="no pull request ajax/first#1 it opened since"):
        await after.read_pull_request("ajax/first#1", installation=mine)


async def test_a_twin_made_not_to_write_answers_only_the_pull_requests_recorded_in_it() -> None:
    forge, mine = IntegrationTwinImpl("forge"), twin_installation("ajax")
    repository = "https://example.test/ajax/first.git"
    await forge.push(repository, "refs/heads/x", "abc", b"", installation=mine)
    opened = await forge.open_pull_request(repository, "x", "main", "T", "B", installation=mine)

    for refused in (
        forge.read_pull_request(opened.id, installation=mine),
        forge.read_pull_request("ajax/first#1", installation=mine),
        forge.read_file("ajax/first#1", "src/cart.py", "abc", installation=mine),
    ):
        with pytest.raises(ProviderRefused, match="holds no"):
            await refused
    recorded = PullRequestRead(
        address="ajax/first#1",
        url="twin://ajax/first/pull/1",
        title="T",
        body="B",
        state="open",
        head="abc",
        head_ref="x",
        base_ref="main",
        files=(ChangedFile(path="src/cart.py", status="modified"),),
        provenance="real",
    )
    forge.record_pull_request(recorded, {"src/cart.py": b"b\n"})
    read = await forge.read_pull_request("ajax/first#1", installation=mine)
    assert read == recorded.model_copy(update={"provenance": "twin"})
    assert await forge.read_file("ajax/first#1", "src/cart.py", "abc", installation=mine) == b"b\n"
