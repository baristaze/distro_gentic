# Changelog

The latest release is listed here; every release's notes, older ones
included, stay on its GitHub release. Releases are tagged
`vMAJOR.MINOR.PATCH`; see `CONTRIBUTING.md` for what bumps which
number.

## 0.43.0 (2026-12-15)

The platform's base moves to the engine's v0.36.0, on the guideline's
v0.69.0: a signed-in person reads the invitations sent to the address
their sign-in proved, in any org, and accepts one without the email's
link. Minor: no rule of the platform's is removed or reversed.

To move, a copy takes the base with
`/distro-gentic:distro-upgrade-scaffold`, and applies the core
migration `202612151500` it brings: a `proven_email` column on
`core.auth_sessions` and an index on the invited address. A session
issued before the move proves no address, and reads and accepts no
invitation until its person signs in again. A copy that wants its CI's
pulls signed in sets the repository variable `DOCKERHUB_USERNAME` and
the secret `DOCKERHUB_TOKEN`; without them its jobs pull anonymously,
as before.

### Changed

- **The base is the engine's v0.36.0** (#274). The render merges with
  one conflict, in the scaffold's staging-deploy workflow, where the
  session runner image's build stays and the sign-out comes after it.
  No migration of the platform's is re-pointed. The spec and the lenses
  cite the engine at v0.36.0 and the guideline at v0.69.0.
- **The platform's own workflow jobs sign in to Docker Hub for their
  pulls alone** (#274), when the variable and the secret are set. A job
  that runs the integration suite also pulls the two images the suite
  runs a workspace on, and each job signs out before any step that
  runs the repository's code.
