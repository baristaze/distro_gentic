# Scaffold conventions

Every `distro-scaffold-*` skill follows these. A skill's own file says
what it adds: its input, the files it creates and changes, and the
steps that differ.

## The shape is a file

The platform's scaffold is the engine's, taken whole, with the
platform's namespaces, apps, and checker in it. Every file a skill
writes has a sibling that shows its shape. In a tree copied from the
scaffold, the sibling is the tree's own file at the path the skill
names. When the tree has no such file, it is the plugin's copy,
`../../scaffold/acme_root/<path>` from the skill's folder, with `acme`
read as the tree's name. Read the sibling, its imports, and its test
before writing. Copy its shape, not its domain.

A skill states only what an agent gets wrong from the files alone. The
lens group it names says the rest: each Violation in
`../../lenses/<group>.md` is a way a copy of the shape still goes
wrong, and `make distro-check` holds the ones a program can find.

`<name>` is the tree's name, the folder under `om/src/`, in the forms
`../../scaffold/new.py` gives it: snake case for the package and the
paths, kebab case for distributions and cloud resources, the upper
snake prefix for the environment, and Title case for prose. Never
assume `acme` in a copy.

A part in the guideline's own shape, such as a namespace, an entity, a
kind of work, or a worker, is the guideline's to scaffold: its
`arch-scaffold-*` skills. A part in the engine's own shape, such as a
tool, a model role, or a model provider's adapter, is the engine's: its
`agentic-scaffold-*` skills. A skill here names the one it hands a part
to, and runs that skill's steps without its gates.

A product's own namespace, one no other product built on the platform
would hold, keeps what `arch-scaffold-namespace` and
`arch-scaffold-entity` write in its own package, the storage roots, its
tables, and the documents, and none of their wiring, as a product's own
kind keeps none of the engine's (`distro-scaffold-agent-kind`, step 1).
Its managers and its purges are one `ProductNamespace` in
`PRODUCT_NAMESPACES`, in `om/src/<name>/om/product_namespaces.py`, and
its routers and its service one `ProductApiNamespace` in `PRODUCT_API`,
in `services/api/src/<name>/services/api/product_api.py`. Every
process's root builds its managers once, and the product's tools, its
service, and its purges read those: a tool through
`managers().products.of(<NAMESPACE>)`. Nothing of it
goes in `om/src/<name>/om/root.py` or `platform_root.py`, the API's
registry, services root, resolver, or container, or the maintenance
worker's purges. The shape is `om/tests/contracts/product_namespace.py`
and `services/api/tests/test_product_api.py`.

## Before writing anything

1. Read `version` in `../../.claude-plugin/plugin.json`, from the
   skill's folder as `realpath` resolves it, and name it in the output
   as "distro_gentic `<version>`, or a later snapshot of main".
2. Read the sections of `../../distro_gentic_spec.md` and the lens group
   the skill names, then the sibling files its steps name.
3. Check every path the skill creates. A file that exists is a
   collision: stop and say so, and never overwrite. An empty folder is
   no collision; the skill writes into it.
4. Ask for everything the input lacks in one message, then proceed.
   When no one answers, as in an unattended run, decide each from the
   product's spec or description and the sibling files, name each
   choice in the output, and go on.

## After writing

Before the first gate, format what was written with the tree's
formatter, `uv run ruff check --fix .` and then `uv run ruff format .`.
A formatter run is no gate run, and no count holds it.

1. Run the tree's fast gate, `make check`, at its root. A gate that
   fails on what the skill wrote is fixed, and the gate runs again: the
   first run plus at most 3 reruns. When the count runs out, stop, and
   leave the tree as the last run left it. A fix edits only files the
   skill created or changed.

   Three failures stop at once, with no fix: one that was there before
   the skill ran; one of the machine (no network, a tool missing); and
   one whose fix takes an exception to a rule of the spec, the engine,
   or the guideline, or removes, skips, or suppresses a test. That fix
   is the person's decision, recorded as an ADR (`distro-deviate`).
2. Print the version, then every file created or changed, one per line,
   from `git status --porcelain --untracked-files=all`, then each choice
   made without an answer, then each command run, once, with the outcome
   of its last run. A stop closes the output with
   `Stopped: <command>: <what went wrong>; <cause>`, the cause one of:
   the count ran out, pre-existing, the machine, needs an exception.

Never commit. A scaffold leaves a working tree for a person to review.
