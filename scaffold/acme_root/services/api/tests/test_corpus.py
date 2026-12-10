"""The platform's agents ship by default: a deployed process reads their
corpus from the folder it names, and each image that ships them, the API's,
the session runner's, and the maintenance worker's, carries that folder's
knowledge map and every document the map lists for tenant users. A local
run serves them too: a process run from the tree with `.env.example` as its
`.env`, and each container of the compose stack."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from acme.om.exceptions import UnsafeConfiguration
from acme.om.platform_agents import rules
from acme.om.platform_agents.catalog import KNOWLEDGE_MAP
from acme.om.platform_agents.settings import PlatformAgentsSettings, shipped_agents
from acme.services.api.settings import ApiSettings


def repository_root() -> Path:
    """The checkout this test runs in: the nearest folder above it with an
    `.env.example`, so a copy that is not yet a repository reads its own."""
    here = Path(__file__).resolve().parent
    return next(p for p in (here, *here.parents) if (p / ".env.example").is_file())


def copied(dockerfile: str) -> set[str]:
    """The repository paths a Dockerfile's `COPY` lines take from the build
    context: every source but the last word, and none from another stage."""
    sources: set[str] = set()
    for line in dockerfile.splitlines():
        words = line.split()
        if not words or words[0] != "COPY" or any(w.startswith("--from") for w in words):
            continue
        sources.update(w.rstrip("/") for w in words[1:-1] if not w.startswith("--"))
    return sources


def settings(corpus_root: Path | None) -> PlatformAgentsSettings:
    return PlatformAgentsSettings.model_validate({"_env_file": None, "corpus_root": corpus_root})


def ships_the_agents(dockerfile: str) -> bool:
    return KNOWLEDGE_MAP in copied(dockerfile)


def workdirs(dockerfile: str) -> set[str]:
    """Every working directory a Dockerfile's stages set."""
    return {
        words[1]
        for words in (line.split() for line in dockerfile.splitlines())
        if len(words) == 2 and words[0] == "WORKDIR"
    }


@pytest.mark.parametrize("image", ["api", "agent-session-runner", "maintenance"])
def test_each_image_that_ships_the_agents_carries_the_map_and_every_document_it_lists_for_tenants(
    image: str,
) -> None:
    root = repository_root()
    sources = copied((root / f"deployment/docker/{image}.Dockerfile").read_text())
    listed = [
        entry.path for entry in rules.listed((root / KNOWLEDGE_MAP).read_text(), rules.TENANT_USERS)
    ]

    missing = [
        path
        for path in (KNOWLEDGE_MAP, *listed)
        if not any(path == source or path.startswith(f"{source}/") for source in sources)
    ]

    assert listed and not missing, f"the {image} image copies none of: {missing}"


def test_outside_local_a_process_that_names_no_corpus_is_refused() -> None:
    with pytest.raises(UnsafeConfiguration, match="no corpus root"):
        shipped_agents(settings(None), "prod")

    assert shipped_agents(settings(None), "local") is None


def test_a_named_corpus_ships_every_document_listed_for_tenants() -> None:
    root = repository_root()

    shipped = shipped_agents(settings(root), "prod")

    assert shipped is not None
    paths = [document.path for document in shipped.corpus.documents]
    assert paths == [
        entry.path for entry in rules.listed((root / KNOWLEDGE_MAP).read_text(), rules.TENANT_USERS)
    ]
    assert all(re.search(r"\S", document.text) for document in shipped.corpus.documents)


def test_a_process_run_from_the_tree_on_the_example_env_as_it_stands_ships_the_agents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`.env.example` copied whole as `.env`, and the API run from the tree,
    which reads it there: its kinds are the platform's too, with nothing
    added, so a product's first local start of a kind is served."""
    root = repository_root()
    monkeypatch.chdir(root)
    for name in ("ACME_ENVIRONMENT", "ACME_CORPUS_ROOT"):
        monkeypatch.delenv(name, raising=False)

    settings = ApiSettings.model_validate({"_env_file": root / ".env.example"})
    shipped = shipped_agents(settings, settings.environment)

    assert settings.environment == "local"
    assert settings.corpus_root is not None and settings.corpus_root.resolve() == root
    assert shipped is not None and shipped.corpus.documents


def test_each_container_of_the_compose_stack_that_ships_the_agents_names_its_images_corpus() -> (
    None
):
    """The API and the maintenance worker in the compose stack name the
    folder their image carries the knowledge map under, as a deployed
    environment names it."""
    root = repository_root()
    compose = yaml.safe_load((root / "deployment/local/docker-compose.full.yml").read_text())
    named: dict[str, Any] = {}
    for name, service in compose["services"].items():
        build = service.get("build")
        if build is None:
            continue
        dockerfile = (root / "deployment/local" / build["context"] / build["dockerfile"]).read_text()
        if ships_the_agents(dockerfile):
            named[name] = (service["environment"].get("ACME_CORPUS_ROOT"), workdirs(dockerfile))

    assert {"api", "maintenance"} <= named.keys(), named
    assert all({corpus} == carried for corpus, carried in named.values()), named
