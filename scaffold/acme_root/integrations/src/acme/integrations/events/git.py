"""A forge's push of a session's commits, and its read of a pull request
and of a file at a commit, as git makes them on the integration's own
host. Each starts from the repository's branches fetched into a fresh,
empty repository. A push fetches the platform's bundle over them with
every object checked, and pushes the one commit named to the one ref
named, forward only: a branch moves only to a commit built on its head, so
no commit on it is lost. Nothing else in the bundle is written. A read
writes nothing to the repository. A pull request's number is held in the
repository as a ref of the twin's own, created once and never moved.
Nothing of the system's or the user's git configuration takes part.

The credential, where the repository asks one, reaches git through the
environment of the commands that ask the repository, as a basic
authorization header for the repository's URL alone: never on a command
line, in a file, or in any message."""

import asyncio
import base64
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path

from acme.integrations.events import ChangedFile
from acme.integrations.exceptions import ProviderRefused, ProviderUnavailable

TIMEOUT_SECONDS = 300.0
"""How long one git command of a push or a read may take, a fetch
included."""
INCOMING = "refs/incoming"
"""Where the bundle's refs land in the fresh repository, apart from the
repository's own."""
BRANCHES = "refs/heads/"
HELD = "refs/remotes/origin/"
"""Where the repository's branches land in the fresh repository."""
PULLS = "refs/twin/pull/"
"""Where the repository holds the number of each pull request the twin
opened, as a ref at the commit its branch was at: a namespace of the
twin's own, since a forge keeps `refs/pull/` to itself and refuses a push
there."""
NUMBERED = re.compile(r"refs/twin/pull/([1-9][0-9]*)")
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
"""A commit's full id, the only way a read names a commit."""
STATUSES = {
    "A": "added",
    "M": "modified",
    "D": "removed",
    "R": "renamed",
    "C": "copied",
    "T": "changed",
}
"""How a file changed, in a forge's words, by git's letter for it."""


async def push_bundle(
    repository: str, ref: str, head: str, bundle: bytes, credential: tuple[str, str] | None
) -> None:
    """Points `ref` of `repository` at `head`, carrying the commits it needs
    from `bundle`. `ProviderRefused` when the bundle does not hold `head`, a
    branch's `head` is not built on the branch's own, or the repository
    refuses the move; `ProviderUnavailable` when the repository cannot be
    reached."""
    with tempfile.TemporaryDirectory(prefix="forge-push-") as root:
        repo, env = await _fetched(Path(root), repository, credential)
        if bundle:
            path = Path(root) / "incoming.bundle"
            path.write_bytes(bundle)
            await _git(
                env,
                repo,
                "-c",
                "fetch.fsckObjects=true",
                "fetch",
                "-q",
                str(path),
                f"+refs/*:{INCOMING}/*",
                refused="the bundle is not one this repository can take",
            )
        await _git(
            env, repo, "cat-file", "-e", f"{head}^{{commit}}", refused=f"no commit {head} came"
        )
        held = ""
        if ref.startswith(BRANCHES):
            listed = HELD + ref.removeprefix(BRANCHES)
            held = await _git(env, repo, "for-each-ref", "--format=%(objectname)", listed)
        if held.strip():
            tip = held.split()[0]
            await _git(
                env,
                repo,
                "merge-base",
                "--is-ancestor",
                tip,
                head,
                refused=(
                    f"{ref} only moves forward, and {head} is not built on its head {tip}: "
                    "add a commit on top of it, never an amend or a rebase (`git reset "
                    f"--soft {tip}` keeps your changes to commit there)"
                ),
            )
        await _git(
            {**env, **_authorized(repository, credential)},
            repo,
            "push",
            "-q",
            "--no-verify",
            repository,
            f"{head}:{ref}",
            refused=f"{repository} took no {ref} at {head}",
        )


async def read_change(
    repository: str, head: str, base: str | None, credential: tuple[str, str] | None
) -> tuple[str, str, tuple[ChangedFile, ...]]:
    """The change branch `head` of `repository` makes onto branch `base`,
    the repository's default branch when None, as a forge shows its pull
    request: the commit `head` is at, the name of `base`, and each file the
    change makes since the commit the two branches share, with its patch.
    `ProviderRefused` when either branch is missing or they share no
    commit; `ProviderUnavailable` when the repository cannot be reached."""
    with tempfile.TemporaryDirectory(prefix="forge-read-") as root:
        repo, env = await _fetched(Path(root), repository, credential)
        if base is None:
            base = await _default_branch(env, repository, credential)
        tip = await _branch(env, repo, repository, head)
        onto = await _branch(env, repo, repository, base)
        since = f"{onto}...{tip}"
        listed = await _git(
            env,
            repo,
            "diff",
            "--find-renames",
            "--name-status",
            "-z",
            since,
            refused=f"{base} and {head} share no commit",
        )
        files: list[ChangedFile] = []
        fields = listed.split("\0")
        at = 0
        while at < len(fields) and fields[at]:
            letter = fields[at][0]
            paths = fields[at + 1 : at + (3 if letter in "RC" else 2)]
            at += 1 + len(paths)
            shown = await _git(
                env,
                repo,
                "diff",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--find-renames",
                since,
                "--",
                *paths,
            )
            files.append(
                ChangedFile(
                    path=paths[-1], status=STATUSES.get(letter, "changed"), patch=_hunks(shown)
                )
            )
        return tip, base, tuple(files)


async def read_blob(
    repository: str, commit: str, path: str, credential: tuple[str, str] | None
) -> bytes:
    """The file at `path` of `repository` at `commit`, a commit's full id.
    `ProviderRefused` for a commit the repository does not hold, or a path
    it holds no file at; `ProviderUnavailable` when the repository cannot
    be reached."""
    if not COMMIT.fullmatch(commit):
        raise ProviderRefused(f"{commit} is not a commit's full id")
    with tempfile.TemporaryDirectory(prefix="forge-read-") as root:
        repo, env = await _fetched(Path(root), repository, credential)
        await _git(
            env,
            repo,
            "cat-file",
            "-e",
            f"{commit}^{{commit}}",
            refused=f"{repository} holds no commit {commit}",
        )
        return await _git_bytes(
            env,
            repo,
            "cat-file",
            "blob",
            f"{commit}:{path}",
            refused=f"{repository} holds no file {path} at {commit}",
        )


async def number_pull_request(
    repository: str, head: str, credential: tuple[str, str] | None
) -> int:
    """A number for the pull request of branch `head` on `repository`, above
    every number the repository holds, and held there from now on as a ref
    at the commit the branch is at (`PULLS`), so no process numbers two
    pull requests of one repository alike. When another process takes the
    number first, the next one is taken. `ProviderRefused` when the branch
    is missing or the repository takes no ref; `ProviderUnavailable` when
    it cannot be reached."""
    with tempfile.TemporaryDirectory(prefix="forge-number-") as root:
        repo, env = await _fetched(Path(root), repository, credential)
        tip = await _branch(env, repo, repository, head)
        authorized = {**env, **_authorized(repository, credential)}
        taken = await _numbers(authorized, repository)
        while True:
            number = max(taken, default=0) + 1
            ref = f"{PULLS}{number}"
            try:
                # A lease that expects no value creates the ref only where
                # there is none: a number another process holds never moves.
                await _git(
                    authorized,
                    repo,
                    "push",
                    "-q",
                    "--no-verify",
                    f"--force-with-lease={ref}:",
                    repository,
                    f"{tip}:{ref}",
                    refused=f"{repository} took no {ref}",
                )
            except ProviderRefused:
                taken = await _numbers(authorized, repository)
                if number not in taken:
                    raise
                continue
            return number


async def _numbers(env: Mapping[str, str], repository: str) -> set[int]:
    """Every pull request's number the repository holds (`PULLS`)."""
    listed = await _git(env, None, "ls-remote", repository, f"{PULLS}*")
    numbers: set[int] = set()
    for line in listed.splitlines():
        _, _, name = line.partition("\t")
        found = NUMBERED.fullmatch(name)
        if found is not None:
            numbers.add(int(found.group(1)))
    return numbers


async def _fetched(
    root: Path, repository: str, credential: tuple[str, str] | None
) -> tuple[Path, dict[str, str]]:
    """A fresh, empty repository under `root` with the branches of
    `repository` fetched into it under `HELD`, and the environment of the
    commands that work in it."""
    repo = root / "repo"
    env = _environment(root)
    await _git(env, None, "init", "-q", "--bare", str(repo))
    await _git(
        {**env, **_authorized(repository, credential)},
        repo,
        "fetch",
        "-q",
        "--no-tags",
        repository,
        f"+{BRANCHES}*:{HELD}*",
    )
    return repo, env


async def _default_branch(
    env: Mapping[str, str], repository: str, credential: tuple[str, str] | None
) -> str:
    """The name of the branch the repository's HEAD points at."""
    listed = await _git(
        {**env, **_authorized(repository, credential)},
        None,
        "ls-remote",
        "--symref",
        repository,
        "HEAD",
    )
    for line in listed.splitlines():
        named, _, _ = line.partition("\t")
        if named.startswith(f"ref: {BRANCHES}"):
            return named.removeprefix(f"ref: {BRANCHES}")
    raise ProviderRefused(f"{repository} names no default branch")


async def _branch(env: Mapping[str, str], repo: Path, repository: str, name: str) -> str:
    """The commit branch `name` of the repository is at, as fetched."""
    found = await _git(
        env,
        repo,
        "rev-parse",
        "--verify",
        "--quiet",
        f"{HELD}{name}^{{commit}}",
        refused=f"{repository} has no branch {name}",
    )
    return found.strip()


def _hunks(shown: str) -> str | None:
    """The hunks of a file's diff, as a forge shows its patch: every line
    from a hunk's `@@` header to the next file's header; None when there
    are none, as for a binary file or a change of its mode alone."""
    kept: list[str] = []
    within = False
    for line in shown.removesuffix("\n").split("\n"):
        if line.startswith("diff --git "):
            within = False
        elif line.startswith("@@"):
            within = True
        if within:
            kept.append(line)
    return "\n".join(kept) if kept else None


async def _git(
    env: Mapping[str, str], repo: Path | None, *args: str, refused: str | None = None
) -> str:
    """One git command, as `_git_bytes` runs it; answers what it printed, as
    text."""
    out = await _git_bytes(env, repo, *args, refused=refused)
    return out.decode(errors="replace")


async def _git_bytes(
    env: Mapping[str, str], repo: Path | None, *args: str, refused: str | None = None
) -> bytes:
    """One git command, with no replacement objects and every path taken as
    it is spelled; answers what it printed. A failure is the `refused`
    message when one is given, and unavailable otherwise; git's own output
    never reaches a message."""
    argv = ["git", "--no-replace-objects", "--literal-pathspecs"]
    if repo is not None:
        argv += ["--git-dir", str(repo)]
    process = await asyncio.create_subprocess_exec(
        *argv,
        *args,
        env=dict(env),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(process.communicate(), TIMEOUT_SECONDS)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise ProviderUnavailable(f"git {args[0]} of the forge ran past its time") from None
    if process.returncode != 0:
        if refused is not None:
            raise ProviderRefused(refused)
        raise ProviderUnavailable(
            f"git {args[0]} of the forge ended with exit {process.returncode}"
        )
    return out


def _environment(home: Path) -> dict[str, str]:
    """An environment of the integration's own: its search path, and nothing
    of the system's or the user's git configuration, nor a prompt for a
    password."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }


def _authorized(url: str, credential: tuple[str, str] | None) -> dict[str, str]:
    """A basic authorization header for requests to `url` alone, so a
    redirect to anywhere else carries none. Nothing when there is no
    credential."""
    if credential is None:
        return {}
    pair = base64.b64encode(f"{credential[0]}:{credential[1]}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"http.{url}.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {pair}",
    }
