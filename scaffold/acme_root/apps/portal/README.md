# Acme portal

The browser app a signed-in person uses: React, TypeScript, Vite, TanStack
Query, and Zustand. It holds the shell every product screen sits in:
sign-in, the left bar of sessions, the search over the whole app, the org
chip and switch, settings, and one realtime channel.

## The shell and the product's slot

A signed-in page sits beside the left bar. From the top: the org chip,
Search (⌘K), New session, Agent automations, Agent knowledge with its
count of suggestions to review, the product's entries, and the person's
own sessions, the ones they made or take part in, grouped by what they
ask: Needs you, Running, and Recent, each sub-agent under its parent.
The user chip at the foot holds Settings, Profile, the theme, the
keyboard shortcuts, and Sign out. ⌘B folds the bar; its edge drags to
resize.

Sessions (`/sessions`) shows the person's own first, and the org's
org-wide ones in a second view (`?view=org`), where a member joins one. A
session's header says who steers it and who sees it. Its creator makes it
private or org-wide, and its steerer hands the steer to one who takes
part. A participant who does not steer writes a suggestion, which reaches
the agent as data.

What is set up once lives in Settings (`/settings`, ⌘,), out of the bar a
person scans every day. There, Settings' own bar takes the left bar's
place: back to the app, a search (`/`), and the sections by group.
Personal holds the profile; Organization its general facts, members,
usage, and audit; Agents the agent projects, models and keys, and agent
playbooks; Security the API keys and single sign-on; and a product adds
its own. An old address (`/agent-projects`, `/models`,
`/agent-playbooks`, `/audit`, `/usage`) lands on its section, and
`/approvals` on the sessions that need you.

Every text field shows a realistic example of what goes in, and an ⓘ says
what a field means where its name does not. `watermarks.test.ts` holds
every platform screen to it.

A product adds its pages, left bar entries, session tabs, tool cards,
settings, agents, and examples in `src/product.tsx`, and edits no platform
file. The platform's own sit in `src/app/platform.tsx` in the same shape.
The same file shapes four parts of the shell, each optional: the places
the org chip lists, the note beside each, its foot entry, and where a
pick lands; the page `/orgs/new` opens; where a sign-in that named no
page and carried no invitation lands; and a header above the product's
pages. The shell joins the
two and refuses an id or an address they share, so a product never
shadows a platform screen
([ADR 2042](../../docs/adr/2042-a-product-fills-the-portals-slot-and-never-shadows-a-platform-screen.md)).
Each route says what it shows in its `handle`: one line, and what each
parameter names. The route catalog lists them, and
[`docs/portal-routes.md`](../../docs/portal-routes.md) is its Markdown, in
the support assistant's corpus. Its test fails while a page says nothing
or the document differs; `vitest run -u src/app/routeCatalog.test.ts`
writes it again.

## Support

"?" beside the user chip, ⌘/, or "Ask support" in the search opens the
support dock: a conversation with the support assistant at the right
edge, beside whatever page is open. ✕ or Esc closes it. The dock is the
shell's own column, so it never shares one with the page. When a session's
page is short of room, its pane folds to its icon rail first, and only then
does the dock narrow, never leaving the story under its minimum. Under 1100
pixels the dock is a sheet over the page, and Expand gives the chat the
page's width.

A link in a reply is a chip only when the router serves its address; it
opens that page in the main area and leaves the dock as it is. Any other
link shows as its words and its address. Each question carries the page the
person is on, as data. The support assistant answers in the request that
asks it, so its answer shows as it is written, with no queue before its
first word; an answer a park stopped short says why, and the next question
runs ([ADR 2071](../../docs/adr/2071-the-support-dock-asks-a-kind-that-answers-in-the-request.md)).
One question runs at a time. The dock keeps its draft and its conversation
while the person moves between pages, and continues a person's standing
conversation only when it is their own
([ADR 2045](../../docs/adr/2045-the-support-dock-continues-a-conversation-only-when-it-is-the-persons-own.md)).

## Layout

- `@acme/client`, from [clients/typescript/](../../clients/typescript/README.md):
  the one transport client and the types generated from the API's document.
  The portal calls `fetch` nowhere and never reads the generated schema.
- `src/app/`: routes, the slot (`product.ts`, `platform.tsx`), the query
  cache, the auth session, and the one client instance the app shares.
  `src/app/shell/` is the frame: the left bar, Settings' own bar, the
  search, and their keys.
- `src/features/<name>/`: one folder per screen, a pure model, a
  view-model hook, and a page. `home/` is the composer that starts a
  session on an agent and an agent project. `sessions/` is Sessions,
  with its two views and its filters; `session/` is
  one session's page: its thread, timeline, tools, evidence, changes, and
  children, live while it runs, and an agent playbook invoked into it by
  name from its header. The org's records and settings each have
  their own: `agent_projects/`, `models/` (the org's own provider keys
  and its model for each role), `agent_automations/`,
  `agent_playbooks/`, `agent_knowledge/`, `audit/`, `usage/`, and
  `settings/` (the overview, the profile, the org's general facts,
  members, API keys, and single sign-on). `providers/` is the banner a
  page shows while the org's sessions wait on a model provider. A secret
  field is write-only: the form sends it once, and the page shows only
  who set it and when. A new API key's secret shows once, until Done.
- `src/queries/`: query keys and hooks, one file per API namespace.
  `flags.ts` reads the auth session's flags as one snapshot from the API, and a
  view-model reads a flag with `useFlag`. No flag vendor's SDK is in the
  bundle.
- `src/realtime/`: the socket and its router. A push about a user reads
  that one member and places it (`hints.ts`); any other push invalidates
  the queries of its entity.
- `src/store/`, `src/design/`: client state and the design kit. The kit's
  views (a diff, a log, Markdown, JSON, a sortable table, a lightbox, a
  command palette, a tooltip, a popover, a pane's splitter) each keep their
  logic in a pure `*Model.ts` beside them. Its icons are Lucide's, drawn
  the kit's way by `kitIcon`. Markdown never becomes HTML.
- `e2e/`: the browser check, Playwright against a running stack.

## Run

```bash
pnpm --filter @acme/portal dev    # http://localhost:5173, /v1 goes to 127.0.0.1:8000
pnpm --filter @acme/portal test
make openapi                      # regenerates the client's types
```

A person signs in only through the identity provider, at `/login`. On
the local stack the portal signs in through WorkOS's Staging
application. Without its key the API answers `503`, the page says
sign-in is not available, and nobody signs in. With
`ACME_IDENTITY_PROVIDER=twin` in `.env`, for the API on the host and
the one `make up` runs alike, `/login` leads to the twin's own page,
which asks for an address and comes back through `/auth/callback`
signed in ([ADR 0110](../../docs/adr/0110-where-the-twin-is-the-provider-a-browser-signs-in-through-its-own-page.md)).

WorkOS offers an email code, Google, Microsoft, Apple, GitHub, and the
org's single sign-on, with passwords off
([the runbook](../../docs/runbooks/providers/workos.md)).

No browser check signs in through a page. A check mints a login for each
person it needs with `acme-api mint-local-login`, in one process on the
local database (`e2e/signIn.ts`). It exchanges each login for an auth
session in the org through the API, as the portal does after a sign-in,
and puts the session in the portal's session storage before the page
loads. The seeded people are plus-addresses of `SEED_EMAIL`, as
`make seed` makes them: the shell's, else `.env`'s, else git's
`user.email`.

The browser check needs the whole stack up: the API, the maintenance
worker, the session runner on the scripted provider, and this dev server.
It starts none of them. The session runner reads its script from
`ACME_LLM_SCRIPT`, which `portal_check.py` writes, and a session's kind
is registered only when `ACME_CORPUS_ROOT` is set, as `.env.example` sets
it:

```bash
uv run --package acme-api python services/api/tests/portal_check.py script .local/model-script.json
# start the runner with ACME_LLM_PROVIDERS=scripted, ACME_LLM_SCRIPT,
# and ACME_LLM_SCRIPT_PACE_SECONDS=0.15
ACME_PORTAL_URL=http://127.0.0.1:5173 pnpm --filter @acme/portal e2e
```

The script holds one turn, so the runner restarts before the check runs
again. The pace keeps the run open long enough to see it under Running.
The check signs in as the seeded owner, starts a session on Home, sees it
under Running and then Recent in the left bar, and reads its chat and, in
the panel, its evidence. It then signs in a person of another org, who
finds no row of it and nothing at its address. The hand-over check
(`e2e/handover.spec.ts`) runs on the same stack, after a restart of the
runner: the owner lets a session's run end, shares it with the org, and
takes control, and finds End this run beside Give it back. The seeded
member sees who holds it and End this run, never Run or Give it back.
The owner ends the run there, which ends the loop cancelled. The records check needs
only the API, on the scripted providers, and this dev server: in Settings
the owner makes an agent project with a read credential, saves a
provider key, and creates an API key, and then makes an agent
automation; each is read back from the API. The credential's password
and the provider key come back in no reply and on no screen, and the API
key shows once, then on no screen. Their screenshots land in
`e2e/screenshots/`, which git ignores.

The timeline check plays the software engineer's scene: it thinks, takes
its baseline, plans, starts two analysis sub-agents and waits for their
reports, runs a failing test, edits, runs it again, opens a pull
request, asks its person, validates, and submits its result. Its API and runner are `portal_stack.py`'s, which
register a scene software engineer and analysis that work in a directory
on this host and clone the org's repository from a folder of bare ones;
the forge is its twin, seeded with it. The runner runs one loop at a
time, since one script answers every session, and a scene plays once per
runner:

```bash
uv run --package acme-api python services/api/tests/portal_check.py script .local/scene.json --scene software_engineer
# with ACME_FORGE_INTEGRATION=twin and ACME_AGENT_WORKSPACE_BACKEND=host set for
# the seed, both processes, and the check, and PORTAL_REPOSITORIES naming
# an empty folder:
uv run --package acme-api python services/api/tests/portal_stack.py api --port 8000
uv run --package acme-agent-session-runner python services/api/tests/portal_stack.py runner
ACME_PORTAL_URL=http://127.0.0.1:5173 pnpm --filter @acme/portal e2e e2e/timeline.spec.ts
```

The check writes the scene's repository and its agent project's policy
itself (`portal_check.py scene`). It sees the first thought and words
stream before their step lands, pauses and resumes the session from its
header, approves each command it holds, answers its question, and opens
a work block and a diff. Each moment is shot light and dark.

The pane check plays the same scene on the same stack, with
`PORTAL_API_URL` naming the API:

```bash
PORTAL_API_URL=http://127.0.0.1:8000 ACME_PORTAL_URL=http://127.0.0.1:5173 pnpm --filter @acme/portal e2e e2e/pane.spec.ts
```

It sees Workspace open itself while the session runs and Changes once it
delivers, opens a step from a line of a work block, and opens the other
views from "+". It then takes control and runs `pytest -q`: the local
stack runs no host, so `portal_check.py host` stands in for the one that
holds the workspace, on a clone of the scene's repository at the
software engineer's branch. It gives control back and reads the agent's
reply, hides and shows the pane, and reloads to find its tabs kept.

The sub-agents check runs on the same stack, with `ACME_CORPUS_ROOT` set
for the check too, as `.env` sets it, since the tree it writes starts the
scene's software engineer, and on a runner of its own, since it plays the
scene:

```bash
ACME_PORTAL_URL=http://127.0.0.1:5173 pnpm --filter @acme/portal e2e e2e/subagents.spec.ts
```

The scene never has a sub-agent ask its person, so `portal_check.py tree`
first writes a software engineer's tree through storage, within its
bounds: one answer that starts two sub-agents, a park on them, the first
one's report, and the second at work. The check reads the card that
follows each child, opens the report's child and comes back from its
first card, and folds the parent's row in the left bar. The tree's next
beats park the second child on its person, which raises a toast on the
page open, then end it, which settles the card. Then the check plays the
scene: the software engineer's answer starts two analysis sub-agents,
and the check follows each child's row until it is done, reads each
report, and finds the tree's bounds in the Sub-agents tab: 2 of the 10
sub-agents it may start.

The sharing check runs on the stack the sessions check runs on, with the
sharing script, which holds a turn for each of its two sessions:

```bash
uv run --package acme-api python services/api/tests/portal_check.py script .local/model-script.json --scene sharing
ACME_PORTAL_URL=http://127.0.0.1:5173 pnpm --filter @acme/portal e2e e2e/sharing.spec.ts
```

The seeded owner starts a session and makes it org-wide; the seeded member
starts one, which stays private. The member finds the owner's in the
org's view and joins it, and never their own private one there; in the
session they write a suggestion. The owner's role sees every session for
an audit: the API lists the member's private one to them, and the org's
view still shows none of it. The owner reads the suggestion, hands the
steer to the member, and the page then says the member steers.
