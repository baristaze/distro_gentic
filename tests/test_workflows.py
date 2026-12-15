"""The repository's own workflows sign in to Docker Hub for a job's pulls
alone. Docker Hub refuses an anonymous pull past a limit the runner's address
shares, so each job that starts a container or builds an image signs in first.
The sign-in leaves the token in the runner's Docker config, where any process
of the job reads it. So a job that starts the stack pulls every image it
starts and signs out before a step installs a package or runs the
repository's code, a job that builds an image is signed in for Docker's own
build actions alone, and each skips its steps while the username or the token
is unset."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
COMPOSE = "scaffold/acme_root/deployment/local/docker-compose.yml"
# Where the scaffold's code names the two images a container workspace runs
# on: the default of the provider and of a host, and the default of the
# settings the integration suite's workspaces are built from.
SCAFFOLD = ROOT / "scaffold" / "acme_root"
WORKSPACE_IMAGES = (
    (SCAFFOLD / "infra/src/acme/infra/agent_workspaces/container.py", r'^DEFAULT_IMAGE = "(\S+)"$'),
    (SCAFFOLD / "infra/src/acme/infra/agent_root.py", r'^    agent_workspace_image: str = "(\S+)"$'),
)

SIGNED_IN = "env.DOCKERHUB_SIGN_IN == 'true'"
SIGN_IN_FLAG = "vars.DOCKERHUB_USERNAME != '' && secrets.DOCKERHUB_TOKEN != '' }}"
BUILD = (
    "uses: docker/setup-buildx-action@",
    "name: build ${{ matrix.image }} without pushing\n        uses: docker/build-push-action@",
)
STARTS_A_CONTAINER = (
    "make infra-up",
    "scripts/release_before.sh",
    "docker compose",
    "docker run",
    "docker build",
    "docker/build-push-action@",
)
JOB = re.compile(r"^  ([A-Za-z0-9_-]+):\n((?:(?:    .*)?\n)+)", re.MULTILINE)


def _jobs(text: str) -> dict[str, str]:
    """Each job of a workflow, by its key: the lines indented under it."""
    return dict(JOB.findall(text.split("\njobs:\n", 1)[1]))


def _steps(job: str) -> list[str]:
    """A job's steps, each as its own lines, with the comments above it out.
    A job that calls another workflow has none."""
    _, found, steps = job.partition("    steps:\n")
    body = "\n".join(line for line in steps.splitlines() if not line.lstrip().startswith("#"))
    return re.split(r"^      - ", body, flags=re.MULTILINE)[1:] if found else []


def _docker_jobs() -> list[tuple[str, str]]:
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in _jobs(path.read_text(encoding="utf-8")).items():
            if any(mark in step for step in _steps(job) for mark in STARTS_A_CONTAINER):
                found.append((f"{path.name}:{name}", job))
    return found


def _suite_images() -> list[str]:
    """The images the integration suite pulls itself when they are absent,
    read from where the scaffold's code names them."""
    found = []
    for path, pattern in WORKSPACE_IMAGES:
        names = re.findall(pattern, path.read_text(encoding="utf-8"), flags=re.MULTILINE)
        assert len(names) == 1, path
        found += names
    assert len(set(found)) == len(found)
    return sorted(found)


def _is(step: str, marks: tuple[str, ...]) -> bool:
    return any(mark in step for mark in marks)


def test_a_job_that_pulls_an_image_is_signed_in_to_docker_hub_for_the_pull_alone() -> None:
    jobs = _docker_jobs()
    assert [name for name, _ in jobs] == ["ci.yml:scaffold", "ci.yml:release-before", "ci.yml:images"]
    for name, job in jobs:
        flag = re.findall(r"^      DOCKERHUB_SIGN_IN: \$\{\{ (.*)$", job.split("    steps:\n", 1)[0], flags=re.MULTILINE)
        # Every term of the flag is and-ed, so an unset username or token
        # leaves it false whatever stands before them.
        assert len(flag) == 1 and flag[0].endswith(SIGN_IN_FLAG) and "||" not in flag[0], name
        steps = _steps(job)
        sign_in = [i for i, step in enumerate(steps) if "uses: docker/login-action@" in step]
        sign_out = [i for i, step in enumerate(steps) if step.rstrip().endswith("run: docker logout")]
        assert len(sign_in) == 1 and len(sign_out) == 1, name
        first, last = sign_in[0], sign_out[0]
        assert f"if: {SIGNED_IN}\n" in steps[first], name
        assert "username: ${{ vars.DOCKERHUB_USERNAME }}\n" in steps[first], name
        assert "password: ${{ secrets.DOCKERHUB_TOKEN }}" in steps[first], name
        assert f"if: always() && {SIGNED_IN}\n" in steps[last], name
        between, rest = steps[first + 1 : last], "".join(steps[last + 1 :])
        if name.endswith(":images"):
            # Between the two there are Docker's own build actions and
            # nothing else, and no build follows the sign-out.
            assert between and all(_is(step, BUILD) for step in between), name
            assert not _is(rest, BUILD), name
        else:
            # The three come before every other step but the checkout, so no
            # package the job installs and no code of the repository is there
            # to read the token.
            assert first == 1 and steps[0].startswith("uses: actions/checkout@"), name
            assert len(between) == 1 and f"if: {SIGNED_IN}\n" in between[0], name
            # The one pull holds the stack's images and the suite's: a pull
            # the suite made after the sign-out would be anonymous.
            pulls = [f"docker compose -f {COMPOSE} pull --quiet"]
            pulls += [f"docker pull --quiet {image}" for image in _suite_images()]
            assert between[0].rstrip().endswith("run: |\n" + "\n".join(f"          {pull}" for pull in pulls)), name
        assert "docker/login-action@" not in rest and "DOCKERHUB" not in rest, name
    assert (ROOT / COMPOSE).is_file()
    text = "".join(path.read_text(encoding="utf-8") for path in sorted(WORKFLOWS.glob("*.yml")))
    assert "secrets.DOCKERHUB_USERNAME" not in text
    assert text.count("secrets.DOCKERHUB_TOKEN") == 2 * len(jobs)


def test_the_job_that_runs_both_gates_signs_in_only_where_it_starts_the_stack() -> None:
    """The scaffold job runs the fast gate and the integration suite as one
    matrix. Only the suite starts the stack, so the flag is false in the
    fast gate, which pulls nothing."""
    job = _jobs((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["scaffold"]
    assert "        gate: [fast gate, integration suite]\n" in job
    assert f"      DOCKERHUB_SIGN_IN: ${{{{ matrix.gate != 'fast gate' && {SIGN_IN_FLAG}\n" in job
    starts = [step for step in _steps(job) if "make infra-up" in step]
    assert len(starts) == 1 and "if: matrix.gate == 'integration suite'\n" in starts[0]


def test_the_pull_names_every_image_the_copys_stack_starts() -> None:
    """The copy is made after the sign-out, so the pull reads the scaffold's
    compose file: `new.py` renames no image, since none carries the
    scaffold's name."""
    images = re.findall(r"^\s+image: (\S+)$", (ROOT / COMPOSE).read_text(encoding="utf-8"), flags=re.MULTILINE)
    assert images and not [image for image in images if "acme" in image]
