"""A pull request the forge's twin opens binds to its own session, whatever
process opened it. The platform keeps a session's work past the twin's
process, and a local stack starts that process again whenever a setting or
the code changes: a pull request opened after a restart is never named like
one an earlier process opened for another session, and a session's own,
opened again, is named as it was."""

import subprocess
from pathlib import Path
from uuid import UUID

from acme.integrations.events.twin import IntegrationTwinImpl, twin_installation
from acme.om.agent_workspaces.rules import session_branch
from acme.om.intake.tools import FORGE
from acme.om.intake.types.link import HandleKind

from contracts.intake import Wired, wired

INSTALLATION = twin_installation("ajax")


def git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args], check=True, capture_output=True, text=True
    )
    return done.stdout.rstrip()


def a_repository(tmp_path: Path, *branches: str) -> tuple[str, dict[str, tuple[str, bytes]]]:
    """A repository of the owner `ajax` on disk whose `main` holds one file,
    and for each branch, its head and the bundle of its commit on `main`,
    as the platform pushes them."""
    repository, seed = tmp_path / "ajax" / "first.git", tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(repository)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    author = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    (seed / "work.txt").write_text("main\n")
    git(seed, "add", "work.txt")
    git(seed, *author, "commit", "-qm", "main")
    git(seed, "push", "-q", str(repository), "main")
    pushed: dict[str, tuple[str, bytes]] = {}
    for n, branch in enumerate(branches):
        git(seed, "checkout", "-q", "-b", branch, "main")
        (seed / "work.txt").write_text(f"{branch}\n")
        git(seed, *author, "commit", "-qam", branch)
        bundle = tmp_path / f"{n}.bundle"
        git(seed, "bundle", "create", "-q", str(bundle), branch)
        pushed[branch] = (git(seed, "rev-parse", "HEAD"), bundle.read_bytes())
    return str(repository), pushed


async def test_pull_requests_opened_either_side_of_a_restart_bind_to_their_own_sessions(
    tmp_path: Path,
) -> None:
    platform: Wired = wired(tmp_path)
    first, second = await platform.start(), await platform.start()
    branches = {session: session_branch(session) for session in (first, second)}
    repository, pushed = a_repository(tmp_path, *branches.values())

    async def opened_and_bound(forge: IntegrationTwinImpl, session: UUID) -> str:
        """The session's branch pushed and its pull request opened through
        `forge`, as the platform does, and bound as the session's work."""
        branch = branches[session]
        head, bundle = pushed[branch]
        await forge.push(
            repository, f"refs/heads/{branch}", head, bundle, installation=INSTALLATION
        )
        opened = await forge.open_pull_request(
            repository, branch, "main", "T", "", installation=INSTALLATION
        )
        bound = await platform.intake.bind_work(
            platform.owner, session, HandleKind.PULL_REQUEST, opened.id
        )
        assert bound.agent_session_id == session
        return opened.id

    theirs = await opened_and_bound(IntegrationTwinImpl(FORGE, writes=True), first)
    # The process starts again: another twin over the same repository.
    restarted = IntegrationTwinImpl(FORGE, writes=True)
    ours = await opened_and_bound(restarted, second)
    # The first session, opening its pull request again, is answered its own.
    assert await opened_and_bound(restarted, first) == theirs != ours

    for session, handle in ((first, theirs), (second, ours)):
        work = await platform.intake.get_work(platform.owner, session)
        assert [(bound.kind, bound.handle) for bound in work] == [(HandleKind.PULL_REQUEST, handle)]
