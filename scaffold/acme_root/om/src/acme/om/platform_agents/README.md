# The platform's agents

The agents the platform ships, and the one session it runs with no agent
at all. This is one of the kinds of thing [Acme is made
of](../../../../README.md).

Every agent here is a kind of the one [loop](../agents/README.md): a
profile with its own powers. A profile names the tools the agent may
call, when its work is done, whose authority its calls run under, the
workspace it works in, and which of its calls run without asking. It
names its tools in toolsets, asks a model size of each model role it
calls, and holds its workspace warm for a while after a loop.

## What it holds

- **Kinds as folders**: each kind sits in `kinds/<kind>/`, beside the
  others. Its `kind.py` holds a typed constant for each version it
  still runs, and `prompts/v<N>.md` each version's prompt, pinned by
  its digest in `prompts/lock.json`
  ([ADR 2073](../../../../../docs/adr/2073-a-kind-ships-its-own-manuals-and-wiki-in-its-folder-and-the-platforms-kinds-are-folders.md)).
  Beside them, `manuals/` holds the kind's own manuals, which open each
  new session's standing text before its tenant's kind manual, and
  `wiki/` the kind's own agent knowledge, which its sessions recall,
  find, and read by `<kind>/<slug>`. Both are the kind's, never a
  tenant's, and a session of another kind never reaches them. A
  product keeps its own kinds as folders the same way, and declares
  each one (`ProductKinds.folders`). A check holds every folder: its
  prompts to their lock, and its texts to their bounds and to the
  lever checks.
- **Toolsets**: the platform's tools in eleven groups a kind takes whole.
  `files` lists, reads, and searches a workspace; `code` changes its
  files and runs commands; `agent_knowledge` searches and reads what the
  team knows; `work_product` validates, opens the pull request, and
  submits the result; `sub_agents` starts sub-agents and waits for them;
  `records` is the assistant's readers; `handoff` hands work to a
  software engineer; `tool_outputs` reads back a result kept outside the
  window; `review` reads a pull request and its files at its head, notes
  findings, and submits a review; `operations` reads the tenant's
  hosts and its budgets' spend; and `validation_sessions` starts a
  validation session at a commit a lead's change delivered, and reads
  its verdict. Every shipped
  kind is built from them, and names alone a tool whose toolset would
  give it more than it may call: analysis runs commands and edits
  nothing. A kind built from toolsets renders the same tool definitions
  as the same tools named one by one, so its sessions' cached prefix
  holds. A product adds toolsets of its own beside these, and never
  changes one of them
  ([ADR 2055](../../../../../docs/adr/2055-a-kind-is-built-from-toolsets-asks-a-size-and-holds-its-workspace-for-its-own-grace.md)).
- **Hand-offs**: a kind hands an objective only to a kind its toolsets
  name a hand-off to. Each hand-off is a tool that starts the one kind
  its name says, `hand_off_to_<kind>`, and its input is a title and an
  objective. The `handoff` toolset holds the software engineer's. A
  product names the kinds of its own a hand-off may start
  (`ProductKinds.handoffs`), such as a lead of its own, and each is a
  toolset, `handoff_to_<kind>`, holding that one tool, which a kind of
  the product's names
  ([ADR 2078](../../../../../docs/adr/2078-a-hand-off-starts-the-one-kind-its-tool-names-and-a-product-declares-the-kinds-of-its-own-it-reaches.md)).
- **Model sizes**: every shipped kind asks L of its own turns and S of
  its compaction, the sizes of the models those roles ran on before,
  but the reviewer, which asks XL of its own turns. The
  [matrix](../matrix/README.md) answers an ask by its size's row, so a
  product's new kind gets a model with no edit to the matrix.
- **A warm grace**: how long a kind's workspace stays held after a loop,
  so a follow-up finds it warm. The software engineer and analysis hold
  theirs for the prompt cache's life, five minutes, the shortest a
  provider the platform calls keeps a request's prefix. A product names
  a grace for each of its kinds, never longer; one it names none for
  takes the cache's life.
- **Prepared early**: nearly every run of the software engineer and of
  analysis works in its workspace, so each prepares it beside the run's
  first model call, and the call that first reaches it waits only for
  what is left of the boot
  ([ADR 1048](../../../../../docs/adr/1048-a-kind-may-prepare-its-workspace-as-its-run-starts.md)).
  A run of theirs that reaches none lets it go at its end, and
  `acme_workspace_prepares_unused_total` counts it by kind, so what
  such runs cost is a reading.
- **The software engineer** takes an objective to a validated,
  reviewable change. It works in a container of its own, from which
  nothing leaves: it reads files, searches the code, changes a file one
  place at a time or writes it whole, and runs commands. It searches and
  reads the [agent knowledge](../agent_knowledge/README.md) its session
  reaches, and suggests an entry for a person to review. It opens its
  pull request on its own branch, which puts its committed head on the
  repository, asks for a validation of that head on a fresh executor,
  and submits its result through the
  [result gate](../evidence/README.md), citing the runs that validation
  wrote. A success counts only when the validation at its head passed.
- **Analysis** reads what a run produced (its logs, telemetry, and
  recordings) in a workspace of its own, searches it and the agent
  knowledge its session reaches, changes nothing, and answers with its
  findings.
- **Sub-agents**: the software engineer and analysis split independent
  work, such as hypotheses to test or checks to run, into sub-agents,
  each in a clean context of its own, and wait for their reports
  ([ADR 1019](../../../../../docs/adr/1019-a-kind-starts-sub-agents-through-a-tool-and-a-report-clears-its-parents-wait.md)).
  A question that only reads or checks runs as analysis, and only work
  that changes code runs as a software engineer.
  Every kind roots the engine's tree: three levels deep, ten sub-agents
  besides its root, one budget and one deadline for all of them. Each
  kind a sub-agent may run as names an agent among those who may start
  it, beside a person, and its share, what one of them may spend over
  its life; the tree's budget still bounds them all
  ([ADR 2043](../../../../../docs/adr/2043-the-platforms-kinds-start-sub-agents-each-under-a-share-the-trees-budget-bounds.md)).
- **A kind's versions**: a session keeps the version of its kind it
  started on, so the software engineer and analysis before they searched
  and edited by one place, and before they started sub-agents, are still
  shipped beside them.
- **The planner** turns findings into tasks. It reads where sessions
  stand, hands new engineering work to a software engineer, and answers
  with its plan: each task and the session it goes to.
- **The platform assistant** helps the people who set up and run their
  part of the platform, on their own permissions. It explains the
  product from its corpus and the agent knowledge base, and cites them.
  It diagnoses by reading the tenant's live records: its sessions, what
  a session's park and its loop wait on, its agent projects, and its
  agent automations with their recent runs. It drafts the tenant's tool
  policy and shows the difference from what is live, and hands
  engineering work to a software engineer. It has no workspace,
  repository, or shell. A session keeps the version of the assistant it
  started on, so the one before its readers is still shipped.
- **The reviewer** reads one pull request through the forge's
  integration: its files and their patches, the checks at its head, and
  a file at its head. It notes each finding with a file, a line, and a
  grade, and submits its review through its result tool, citing its
  reads and findings. It has no workspace and holds no tool that writes
  a file, runs code, or pushes; it comments on the pull request through
  the forge's `comment`, which a person approves. It names an agent
  among those who may start it, and a share, so a lead may start it as a
  sub-agent on a pull request another kind opened
  ([ADR
  2058](../../../../../docs/adr/2058-a-reviewer-and-an-ops-analyst-ship-as-kinds-and-each-only-reads-what-it-judges.md)).
- **The ops analyst** reads the tenant's operations on its person's own
  permissions: its sessions and what they wait on, its hosts and what
  each offers, its budgets and what they spent, and its agent projects
  and agent automations. Every tool it holds reads. A fix it finds
  leaves as an objective a person hands to a software engineer.
- **The support assistant** answers in the portal's support dock. It
  reads and drafts what the assistant does, a product's readers and its
  section of the object model among them, and hands no work on. Its loop
  runs in the request that asks it, within the engine's bounds of a
  request, so the dock shows its answer as it is written
  ([ADR 2071](../../../../../docs/adr/2071-the-support-dock-asks-a-kind-that-answers-in-the-request.md)).
  Every other kind here runs in a worker.
- **A lead** is any kind whose toolsets include `sub_agents`: it starts
  the others, such as a software engineer on a change and the reviewer
  on its pull request, and answers with their reports. It holds every
  tool of the kinds it starts, since a child's tools are cut to its
  parent's. With `validation_sessions`, it validates the commit its
  change delivered on a fresh executor, and reads the verdict before it
  answers. It is no kind of its own here, so no shipped kind takes that
  toolset.
- **The assistant's readers**, each a tool that reads through the asking
  person's own context: `list_agent_sessions`, by status, park reason, and
  agent project, newest first; `read_agent_session`, where one stands, each
  call it holds for approval with the roles that may decide it, and the
  sub-agents it waits for; `read_wait`, its loop's item on the work queue
  and the hosts it may run on; `list_agent_projects` and
  `read_agent_project`; and `list_agent_automations` and
  `read_agent_automation`, with its recent runs. Each answers a record's
  shape, never a session's content, and bounds its list. A product adds
  readers of its own through its slot, and they join the support
  assistant's too.
- **The corpus**: what the [knowledge map](../../../../../llms.txt) lists
  for the tenant's users, read once when the process starts. A document
  listed only for the platform's own people is not in it. Among it is
  [the object model](../../../../../docs/object-model.md): each entity,
  its states and what moves it, and every park reason with what clears
  it, who may, and the reader that shows it. A product's own section is
  a document of its own, which the map lists too and its slot names.
- **A validation session**: one check of an agent project's policy, run
  on a fresh executor with no agent. It holds the agent project, the
  check, the delivered commit it runs at, the base its checks, fixtures,
  and runner come from, the session whose work it validates, when its
  start names one, and, once its run is recorded, which run it was.

## What can happen

- **Review a pull request.** A person, an agent automation, or a lead
  starts a reviewer with the pull request named in its objective. It
  reads the pull request through an installation of the forge its tenant
  connected, and a file at its head; one of another tenant's is refused
  before anything is read. A read lists the files it changes while
  they fit one answer, then their patches, and counts the rest.
  `note_finding` reads the file at that head first and refuses a line
  past its end or a path outside the repository. Each read and each
  finding answers an id, and one that fails names it, so a review that
  could not read its pull request fails citing why. `submit_review`
  ends the loop once the gate accepts it.
- **Ask the ops analyst.** A person asks why something waits or runs
  slow. It reads first, with the assistant's readers, `list_hosts`, and
  `read_spend`, then says what it waits on, what clears it, who may
  clear it, and where, and writes any engineering fix as an objective.
- **Ask support.** A person asks in the support dock. The support
  assistant reads first, answers in the request, and streams its answer;
  where its loop would park, it stops with the cause, and the next
  question runs. Engineering work it names is a person's to start.
- **Ask the assistant.** A person types in an assistant's session. It
  searches the corpus, reads live state, drafts, or hands work on, and
  answers. Asked why something waits, it reads first, then says what it
  waits on, what clears it, who may clear it, and where.
- **Hand work on.** The assistant or the planner starts a software
  engineer session with an objective that stands on its own, and a
  product's kind starts a kind of the product's own that its toolsets
  name a hand-off to, the same way. The new session is in the handing
  session's org, names where it came from, holds only the objective, and
  starts when its person confirms it. The agent that handed it on cannot
  steer it.
- **Apply a draft.** A person who manages the tenant writes the policy a
  draft holds, at the version the draft was drawn from. A policy changed
  since is refused, never written over.
- **Edit a file.** The software engineer's `edit_file` replaces one
  place: a text that matches exactly one place in the file, or a range
  of its lines. A match of more than one place is refused, so an edit
  never lands where the model did not mean, and so is a file past the
  bound one read takes, or one that is not text. A path the session's
  agent project protects is refused at the call, as `write_file` refuses
  it.
- **Search the code.** `search_code` runs the workspace's own search,
  through the transport, wherever the workspace runs, never in the
  platform's process. Its answer is bounded in matches, in each match's
  width, and in the output it reads, and says whether more were left
  out. Its path is one inside the workspace.
- **Search and read agent knowledge.** `search_agent_knowledge` answers
  the reviewed entries the session reaches and the passages of the
  corpus that share the most of a query's words; `read_agent_knowledge`
  reads one whole by its slug, a corpus document by its path.
  `suggest_agent_knowledge` suggests an entry for the session's agent
  project, which waits for a person's review.
- **Open a pull request.** The software engineer's `open_pull_request`
  takes a title and a body, and nothing else. The workspace's committed
  head goes to the session's own branch on its agent project's
  repository, with a push token the workspaces mint for the call and
  check before each write ([ADR
  2022](../../../../../docs/adr/2022-a-repositorys-credentials-are-the-platforms-and-the-agent-never-holds-one.md)).
  The model never sees the token, and names neither the branch nor the
  repository. A second call moves the branch and keeps the one pull
  request. The platform's account pushes for every session, so the head
  is recorded as the session's act, and the branch bound to it, before
  the push, and the pull request once it opens: a comment, a check, or a
  person's push on either finds the session ([intake](../intake/README.md)).
- **Start a validation session.** A member who may write asks for a
  check at a delivered commit, with its checks from a base, as a CI job
  asks through the API. A lead asks through `start_validation_session`,
  naming only the commit and the check. The agent project is its
  session's, the commit must be one the platform validated as the head
  of its session or of a sub-agent below it, the base is the one that
  validation read, and the session it validated is the one whose work
  the new session validates
  ([ADR 2079](../../../../../docs/adr/2079-a-lead-starts-a-validation-session-at-a-commit-its-own-tree-delivered.md)).
  Either way, a check its agent project's policy does not declare is
  refused before anything is written, and so is an agent project whose
  policy is another tenant's. Its `VALIDATION` work goes on the
  platform's own lane of the [work queue](../work/README.md) in the same
  write, and the platform's worker claims it.
- **Run it.** The worker runs the check through the
  [evidence](../evidence/README.md) on a fresh executor: an instance
  nobody used, holding the delivered commit with the protected paths
  from its base, destroyed after the run. A session of a session's work
  runs on that session's pin: on the workspace base it pinned, and on a
  host of its pool when it runs inside its tenant's wall, never in the
  cloud ([ADR
  2062](../../../../../docs/adr/2062-a-validations-checks-run-on-the-base-its-session-pinned-with-no-egress.md)).
  One that names none runs as a session of the cloud that pinned
  nothing. The run is recorded as an execution record, the record every
  run is, and finishing the session names it. A session runs its check once, or, when a requirement rates
  the check, its declared trials: asked again after its runs were kept,
  it finishes with the last and runs nothing. Its verdict is read at the
  check's grade: a run passed when it passed, one of its cases did, and
  what served it meets the strictest grade the policy's requirements ask
  of the check, a twin when none names it. A rated check passes only as
  its requirement judges all its trials together, so one lucky trial
  never passes it. A run on a double, or with a dependency that was not
  there, never passes. A check that cannot run, for good, because the
  policy no longer declares it, no executor offers what it needs, its
  starter or their key no longer may run it, or the session whose work
  it validates is no longer the agent project's, refuses the session
  with that reason: it runs nothing, its work fails for good, and its read
  says `refused` rather than waiting. Work that fails on its last
  attempt for any other reason refuses the session too, with the
  error's class, and still fails for good.
- **Read its verdict.** A member reads a session through the API, and a
  lead through `read_validation_session`, which waits while the check
  waits or runs and answers before its call's deadline. Both answer the
  one verdict the manager reads (`get_verdict`).
- **Purge.** A tenant deleted past its retention loses its validation
  sessions.

## The rules

- **The assistant only reads and hands on.** Its authority is
  delegated, it has no workspace, and each of its tools reads or starts a
  session. A profile of it that names any other tool, or a catalog with
  two tools of one name, is refused when the process starts, and so is a
  product's slot that names a tool the catalog does not hold, one past
  reading and handing on, or one the assistant holds already.
- **The ops analyst and the support assistant only read, and the
  reviewer reads and comments.** The ops analyst's and the support
  assistant's authority is delegated and the reviewer's steady; none has
  a workspace. Every tool the ops analyst and the support assistant hold
  reads, and every tool the reviewer holds reads but the forge's
  comment. A version of any of them that reaches further, whoever
  declares it, is refused when the process starts, over the whole
  catalog, the engine's tools
  included.
- **A review counts only on its own reads and findings.** A reviewer's
  result cites calls of its own session to read the pull request, read
  its files, or note a finding. A success cites only calls that answered
  without failing, a read of the pull request among them; a failure is
  a result once it cites them. The gate reads them from the session's
  history; a history past what it reads is refused.
- **A reader reads what its person may.** Each runs under the context of
  the person who spoke last, read again for the call, so another
  tenant's record, or one marked deleted, is not found, as one that never
  existed is not. A reader's input from the model is checked before it
  runs, and a malformed one is refused.
- **A draft changes nothing.** The assistant cannot apply
  configuration; a person does.
- **The corpus is the map's list for the tenant's users,** by listing,
  never by folder. A line that leads out of the repository is no
  document.
- **A validation session calls no model.** It is a record of its own,
  never an agent session, and asks for no loop, so no runner claims it
  and nothing is spent on it ([ADR
  2024](../../../../../docs/adr/2024-a-validation-session-is-platform-work-on-the-fresh-executor.md)).
- **A validation session never runs where an agent worked.** Its tree
  is read from the agent project's repository by the platform, and its
  protected paths come from its base, whatever the delivered commit
  holds there.
- **A finding lands on a line that is there.** Its file is read at the
  head it names before it is noted.
- **A kind version pins its tool definitions.** A kind rebuilt from
  toolsets with the same tools keeps its version; one whose tools change
  is a new version.
- **A product never changes the platform's toolsets.** A toolset of its
  own under one of their names is refused, and so is a kind that names a
  toolset neither declares, at its version and with its tools.
- **No warm grace runs past the prompt cache's life.** A follow-up later
  than that writes its prefix again, so a held workspace saves it
  little; a product's grace past it is refused.
- **A kind hands work only to a kind it names.** A hand-off starts the
  one kind its tool's name says, in the org of the session that calls
  it; the model names neither the kind nor the org. A call to a hand-off
  the kind's toolsets do not name is refused, and a kind gains no tool
  but the hand-off by naming one. A product's hand-off names a kind of
  its own that a person may start; any other is refused at boot.
- **Nothing routes.** A person chooses an agent by choosing the session
  they type in.
- **A lead validates only what its own change delivered.** The model
  names no agent project and no base. A commit that no session of the
  lead's tree delivered as a head the platform validated is refused,
  and so is another tenant's.
- **Every validation session belongs to one org.**

## How another namespace composes it

A process ships these agents by handing its root the corpus
(`PlatformAgents`); their kinds and tools join the adopter's, and the
tools a product's slot names (`ProductKinds.assistant_tools`) join the
assistant's current version. The document of the product's own section
of the object model that the slot names (`ProductKinds.object_model`)
is named in that version's prompt, after the platform's, and one the
corpus does not hold is refused at boot. The toolsets a product's slot declares
(`ProductKinds.toolsets`) join the platform's, and so does the toolset of
each kind its slot names for a hand-off (`ProductKinds.handoffs`), whose
tool the root builds over the agents manager. The session runner's
held-workspace sweep reads each session's kind's warm grace from the slot
(`ProductKinds.warm_grace`). The tools that read a manager take it late,
once the root has built it; the software engineer's pull request also
takes the intake the process builds over those managers, and with none
it opens nothing. The reviewer's reads take that intake too, and the
root's integrations, which answer the forge; the forge's `comment` joins
the platform's tools unless the process wires its own. The root wraps
the result gate it builds with the review's gate (`impl/gate.py`), which
judges a reviewer's results and hands every other on unchanged. The
agent automations the assistant reads are built over the managers too,
by the session runner, and a process with none refuses those readers.
The maintenance worker's `VALIDATION` handler runs a validation session
(`run_validation`); the evidence the root builds over the platform's
executor runs its check and keeps its execution record.
