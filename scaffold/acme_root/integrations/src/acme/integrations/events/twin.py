"""An integration's twin: deterministic, in-process, and for a local
environment only (the configured root refuses it anywhere else). It
speaks the delivery shape the ingress reads, signs its own deliveries, and
records every message the platform posts through it.

It names its provenance on every record it writes: each delivery it signs
says `twin`, as does each message it records, and every id it mints
starts with `twin_`. And what it verifies is a twin's event whatever the
body claims, since the integration says what served it, never the
delivery.

The platform keeps the ids the twin mints past the twin's process, so a
process started again never mints an id an earlier one gave to something
else. A pull request's id follows from its repository and its branch, as
a forge holds one pull request a branch: every process names a branch's
pull request alike, and never like another branch's. Its number, made to
write, is never one the repository already gave (below). Every other id
carries a mark drawn when the process starts.

The signature is HMAC-SHA256 over `<timestamp>.<body>` under the twin's
secret, the timestamp in whole seconds, sent as `t=<timestamp>,
v1=<signature>` in `Twin-Signature`, and checked inside a five-minute
window in constant time. An installation's grant is signed the same way
over `<timestamp>.installation:<installation>`, and carried as
`<installation>;t=<timestamp>, v1=<signature>`.

The forge's twin holds the refs the platform points and the pull requests
it opens, by name and head. Its system has one installation per repository
owner, `twin_installation_<owner>`, which holds every repository of that
owner, the segment before the repository's name; a forge write goes
through the installation of its repository's owner, and a write through
any other installation, or through none, is refused, as a real forge's is.
So two tenants each connect an installation of their own. Made to write
(`writes`), it also pushes each ref's commits to the repository for real,
from the platform's bundle, as a forge does (`git.py`), with a
repository's `credential` where it is given one: the local stack's forge
twin writes, so the next loop finds what was pushed. And it answers a read
of a pull request it opened, named by its id or as `owner/name#n`, from
the repository as it is: the commit its branch is at, the files it changes
since its base, and its files at a commit, so a review runs on the local
stack as it does on a forge. It numbers a pull request above every number
its repository holds, and holds the number there as a ref of its own
(`git.py`), so no process numbers two pull requests of one repository
alike. It answers only the pull requests it opened since its process
started, and refuses a read of any other, by its id or by its number. One
an earlier process opened answers by its id once the platform opens it
again, under a new number. Made not to write, it holds names alone,
numbered from 1, with no commits behind them. A pull request
recorded in it, with its files at its head (`record_pull_request`),
answers a read whether it writes or not.
Every read goes through its owner's installation, as a write does. Any
other integration's twin holds no repository, and a chat's ignores the
installation a post names."""

import hashlib
import hmac
import itertools
import json
import secrets
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from acme.integrations.events import (
    IntegrationInterface,
    OpenedPullRequest,
    PostedMessage,
    Provenance,
    ProvidedEvent,
    PullRequestRead,
    delivery_key,
)
from acme.integrations.events.git import (
    number_pull_request,
    push_bundle,
    read_blob,
    read_change,
)
from acme.integrations.exceptions import DeliveryRefused, ProviderRefused

SIGNATURE_HEADER = "twin-signature"
TOLERANCE = timedelta(minutes=5)
TWIN_SECRET = "twin-integration-secret"
"""The secret every twin signs with; never a real integration's."""

TWIN = "twin"
FORGE = "forge"
TWIN_INSTALLATION = "twin_installation"
"""What every installation of a twin's system is named from: there is one
per repository owner, named by `twin_installation`."""


def twin_installation(owner: str) -> str:
    """The installation of a twin's system that holds every repository of
    `owner`."""
    return f"{TWIN_INSTALLATION}_{owner.lower()}"


def owner_of(target: str) -> str | None:
    """The owner of the repository `target` names: the segment before the
    repository's name, in its address (`https://host/owner/name.git`, or a
    path) or in a pull request's name (`owner/name#12`); None when it names
    a single segment."""
    segments = _segments(target)
    return segments[-2].lower() if len(segments) > 1 else None


def address_of(repository: str, number: int) -> str:
    """The name of pull request `number` of `repository`, as a forge names
    it: `owner/name#12`, the repository's name without `.git`, lowercase."""
    owner, name = _segments(repository)[-2:]
    return f"{owner}/{name.removesuffix('.git')}#{number}".lower()


def pull_request_id(repository: str, head: str) -> str:
    """The id of the pull request of branch `head` on `repository`, the same
    in every process: one a branch, as a forge holds one."""
    digest = hashlib.sha256(f"{repository}\n{head}".encode()).hexdigest()
    return f"twin_pull_request_{digest[:32]}"


def _segments(target: str) -> list[str]:
    path = target.partition("#")[0]
    if "://" in path:
        path = urlsplit(path).path
    return [segment for segment in path.split("/") if segment]


def sign(payload: bytes, secret: str, at: datetime) -> str:
    """The header a delivery of `payload` carries at `at`."""
    stamp = int(at.timestamp())
    digest = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={stamp}, v1={digest}"


def _granted(installation: str) -> bytes:
    """What an installation's grant signs: never a delivery's body, which is
    JSON."""
    return f"installation:{installation}".encode()


def verified(payload: bytes, signature: str | None, secret: str, now: datetime) -> dict[str, Any]:
    """The delivery's body, once its signature checks out at `now`;
    `DeliveryRefused` otherwise, naming what failed and never the secret."""
    verified_signature(payload, signature, secret, now)
    try:
        body = json.loads(payload)
    except json.JSONDecodeError, UnicodeDecodeError:
        raise DeliveryRefused("the body is not JSON") from None
    if not isinstance(body, dict):
        raise DeliveryRefused("the body is not a delivery")
    return body


def verified_signature(payload: bytes, signature: str | None, secret: str, now: datetime) -> None:
    """Nothing, once `signature` over `payload` checks out at `now`;
    `DeliveryRefused` otherwise, naming what failed and never the secret."""
    if not signature:
        raise DeliveryRefused("no signature")
    try:
        stamp, digest = (part.strip() for part in signature.split(","))
        if not stamp.startswith("t=") or not digest.startswith("v1="):
            raise ValueError
        at = int(stamp[2:])
    except ValueError:
        raise DeliveryRefused("the signature is not t=..., v1=...") from None
    if abs(int(now.timestamp()) - at) > TOLERANCE.total_seconds():
        raise DeliveryRefused("the signature's timestamp is outside the window")
    expected = hmac.new(secret.encode(), f"{at}.".encode() + payload, hashlib.sha256).hexdigest()
    given = digest[3:]
    if not given.isascii() or not hmac.compare_digest(given, expected):
        raise DeliveryRefused("the signature did not check out")


class IntegrationTwinImpl(IntegrationInterface):
    def __init__(
        self,
        name: str,
        secret: str = TWIN_SECRET,
        writes: bool = False,
        credential: tuple[str, str] | None = None,
    ) -> None:
        self._name = name
        self._secret = secret
        self._writes = writes
        self._credential = credential
        self._counter = itertools.count(1)
        self._mark = secrets.token_hex(4)
        self.posted: list[PostedMessage] = []
        """Every message the platform posted through the twin, in order."""
        self.refs: dict[tuple[str, str], str] = {}
        """Each ref the platform pointed, by repository and full name: its
        head."""
        self.pull_requests: list[OpenedPullRequest] = []
        """Every pull request the platform opened through the twin, in order."""
        self._addresses: dict[str, str] = {}
        """The name of each pull request the twin opened, `owner/name#n`, by
        its id."""
        self._recorded: dict[str, PullRequestRead] = {}
        self._contents: dict[tuple[str, str, str], bytes] = {}

    def record_pull_request(self, read: PullRequestRead, files: Mapping[str, bytes]) -> None:
        """Holds a pull request as its system would answer a read of it, and
        `files`, each path's content at its head, so a read answers the
        recorded pull request, and its files at its head, as the twin's."""
        repository = read.address.partition("#")[0].lower()
        self._recorded[read.address.lower()] = read.model_copy(update={"provenance": TWIN})
        for path, content in files.items():
            self._contents[(repository, read.head, path)] = content

    def _id(self, kind: str) -> str:
        return f"twin_{kind}_{self._mark}_{next(self._counter):06d}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def provenance(self) -> Provenance:
        return TWIN

    def deliver(
        self, installation: str, at: datetime, **event: object
    ) -> tuple[bytes, dict[str, str]]:
        """A delivery the twin's system sends at `at`: its body and its
        headers. `event` holds the event's fields in the platform's terms
        (`ProvidedEvent`); the twin mints the delivery's id, and an author's
        when the event names none, and says it served the delivery."""
        body = {
            "delivery_id": self._id("delivery"),
            "installation": installation,
            "author_id": self._id("account"),
            "author_name": "twin",
            "occurred_at": at.isoformat(),
            **{key: value for key, value in event.items() if value is not None},
            "provenance": TWIN,
        }
        payload = json.dumps(body, default=str).encode()
        return payload, {SIGNATURE_HEADER: sign(payload, self._secret, at)}

    def grant(self, installation: str, at: datetime) -> str:
        """The grant the twin's system hands the person who installs the
        platform as `installation`, at `at`."""
        return f"{installation};{sign(_granted(installation), self._secret, at)}"

    async def verify_installation(self, grant: str, now: datetime) -> str:
        installation, _, signature = grant.rpartition(";")
        if not installation:
            raise DeliveryRefused("the grant names no installation")
        verified_signature(_granted(installation), signature, self._secret, now)
        return installation

    def verify_delivery(
        self, payload: bytes, headers: Mapping[str, str], now: datetime
    ) -> ProvidedEvent:
        body = verified(payload, headers.get(SIGNATURE_HEADER), self._secret, now)
        # What served it is the twin's word: a provenance the body states is
        # read as nothing.
        body.pop("provenance", None)
        delivery_id = body.get("delivery_id")
        if not isinstance(delivery_id, str) or not delivery_id:
            raise DeliveryRefused("the body names no delivery")
        try:
            return ProvidedEvent.model_validate(
                {**body, "key": delivery_key(self._name, delivery_id)}
            )
        except ValidationError:
            raise DeliveryRefused("the body is not an event") from None

    async def installation_of(self, target: str) -> str:
        self._holds_repositories()
        return self._installation_of(target)

    async def post(
        self, address: str, text: str, mark: str | None = None, *, installation: str | None = None
    ) -> PostedMessage:
        if self._name == FORGE:
            self._through(installation, address)
        message = PostedMessage(
            id=self._id("message"),
            address=address,
            text=text,
            provenance=TWIN,
            posted_at=datetime.now(UTC),
            mark=mark,
        )
        self.posted.append(message)
        return message

    async def push(
        self, repository: str, ref: str, head: str, bundle: bytes, *, installation: str
    ) -> None:
        self._holds_repositories()
        self._through(installation, repository)
        if self._writes:
            await push_bundle(repository, ref, head, bundle, self._credential)
        self.refs[(repository, ref)] = head

    async def open_pull_request(
        self,
        repository: str,
        head: str,
        base: str | None,
        title: str,
        body: str,
        *,
        installation: str,
    ) -> OpenedPullRequest:
        self._holds_repositories()
        self._through(installation, repository)
        if (repository, f"refs/heads/{head}") not in self.refs:
            raise ProviderRefused(f"{repository} has no branch {head}")
        held = self._held(repository, head)
        if held is not None:
            return held
        number = len(self.pull_requests) + 1
        if self._writes:
            number = await number_pull_request(repository, head, self._credential)
            # Another call of this process may have opened it meanwhile.
            held = self._held(repository, head)
            if held is not None:
                return held
        opened = OpenedPullRequest(
            id=pull_request_id(repository, head),
            url=f"twin://{repository}/pull/{number}",
            repository=repository,
            head=head,
            base=base,
            title=title,
            body=body,
            provenance=TWIN,
        )
        self.pull_requests.append(opened)
        self._addresses[opened.id] = address_of(repository, number)
        return opened

    async def read_pull_request(self, address: str, *, installation: str) -> PullRequestRead:
        self._holds_repositories()
        self._through(installation, address)
        held = self._recorded.get(address.lower())
        if held is not None:
            return held
        opened = self._opened(address)
        if opened is None:
            since = " it opened since its process started" if self._writes else ""
            raise ProviderRefused(f"the twin holds no pull request {address}{since}")
        head, base, files = await read_change(
            opened.repository, opened.head, opened.base, self._credential
        )
        return PullRequestRead(
            address=self._addresses[opened.id],
            url=opened.url,
            title=opened.title,
            body=opened.body,
            state="open",
            head=head,
            head_ref=opened.head,
            base_ref=base,
            files=files,
            provenance=TWIN,
        )

    async def read_file(self, address: str, path: str, ref: str, *, installation: str) -> bytes:
        self._holds_repositories()
        self._through(installation, address)
        repository = address.partition("#")[0].lower()
        content = self._contents.get((repository, ref, path))
        if content is not None:
            return content
        opened = self._opened(address)
        if opened is None:
            raise ProviderRefused(f"{repository} holds no file {path} at {ref}")
        return await read_blob(opened.repository, ref, path, self._credential)

    def _held(self, repository: str, head: str) -> OpenedPullRequest | None:
        """The pull request of branch `head` on `repository` the twin opened
        since its process started, if any."""
        return next(
            (
                pull
                for pull in self.pull_requests
                if (pull.repository, pull.head) == (repository, head)
            ),
            None,
        )

    def _opened(self, address: str) -> OpenedPullRequest | None:
        """The pull request the twin opened that `address` names, by its id
        or as `owner/name#n`, once the twin writes: one that does not holds
        no repository to read it from."""
        if not self._writes:
            return None
        named = address.lower()
        return next(
            (pull for pull in self.pull_requests if named in (pull.id, self._addresses[pull.id])),
            None,
        )

    def _holds_repositories(self) -> None:
        if self._name != FORGE:
            raise ProviderRefused(f"the {self._name} twin holds no repository")

    def _installation_of(self, target: str) -> str:
        """The installation of the owner of the repository `target` names,
        or of the one a pull request the twin opened is on."""
        owner = owner_of(target)
        if owner is None:
            opened = next((pull for pull in self.pull_requests if pull.id == target), None)
            owner = None if opened is None else owner_of(opened.repository)
        if owner is None:
            raise ProviderRefused(
                f"{target} names no repository of the twin's, nor a pull request it opened "
                "since its process started"
            )
        return twin_installation(owner)

    def _through(self, installation: str | None, target: str) -> None:
        if installation != self._installation_of(target):
            raise ProviderRefused(f"installation {installation} holds no {target}")

    def describe(self) -> str:
        return f"{self._name}=twin"

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None
