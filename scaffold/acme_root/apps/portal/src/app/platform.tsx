// The platform's own part of the portal, in the shape a product fills
// (`product.ts`): its pages, its entries in the left bar, its settings, the
// agents it ships, and the examples its fields show. The shell joins it with
// the product's and refuses an entry the two share.
import { AuditPage } from "../features/audit/AuditPage";
import { AgentAutomationPage } from "../features/agent_automations/AgentAutomationPage";
import { AgentAutomationsPage } from "../features/agent_automations/AgentAutomationsPage";
import { HomePage } from "../features/home/HomePage";
import { EntryPage } from "../features/agent_knowledge/EntryPage";
import { AgentKnowledgePage } from "../features/agent_knowledge/AgentKnowledgePage";
import { ModelsPage } from "../features/models/ModelsPage";
import { NewOrgPage } from "../features/new_org/NewOrgPage";
import { AgentPlaybooksPage } from "../features/agent_playbooks/AgentPlaybooksPage";
import { AgentProjectPage } from "../features/agent_projects/AgentProjectPage";
import { AgentProjectsPage } from "../features/agent_projects/AgentProjectsPage";
import { PLATFORM_TABS } from "../features/session/PaneTabs";
import { SessionPage } from "../features/session/SessionPage";
import { PLATFORM_GISTS } from "../features/session/toolGists";
import { SessionsPage } from "../features/sessions/SessionsPage";
import { ApiKeysPage } from "../features/settings/ApiKeysPage";
import { GeneralPage } from "../features/settings/GeneralPage";
import { MembersPage } from "../features/settings/MembersPage";
import { ProfilePage } from "../features/settings/ProfilePage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { SignOnPage } from "../features/settings/SignOnPage";
import { UsagePage } from "../features/usage/UsagePage";
import {
  AuditIcon,
  AgentAutomationIcon,
  BotIcon,
  DocumentIcon,
  KeyIcon,
  AgentKnowledgeIcon,
  OrgIcon,
  AgentProjectIcon,
  SignOnIcon,
  UsageIcon,
  UserIcon,
  UsersIcon,
} from "../design/kit";
import { Navigate } from "react-router-dom";
import { useAgentKnowledge } from "../queries/agentKnowledge";
import { Moved } from "./Moved";
import type { PortalProduct } from "./product";
import { paramNames } from "./routeCatalog";
import { useSlot } from "./slot";

/** How many suggested entries wait on a review; null until read. */
function useSuggestedCount(): number | null {
  return useAgentKnowledge("suggested").data?.length ?? null;
}

/** `/orgs/new`: the product's new-org page when it names one, in this
 * one's place in the history, so an org is never made without the
 * product's record beside it; the platform's page otherwise. */
function NewOrg() {
  const page = useSlot().newOrg;
  return page === undefined ? <NewOrgPage /> : <Navigate to={page} replace />;
}

/** The addresses the portal moved, and where each lands now: what is set up
 * once went under Settings, and the calls waiting on a person are the
 * sessions that need one. A `:name` in the new address takes the old one's. */
export const MOVED: readonly { from: string; to: string }[] = [
  { from: "/agent-projects", to: "/settings/agent-projects" },
  { from: "/agent-projects/:agentProjectId", to: "/settings/agent-projects/:agentProjectId" },
  { from: "/models", to: "/settings/models" },
  { from: "/agent-playbooks", to: "/settings/agent-playbooks" },
  { from: "/audit", to: "/settings/audit" },
  { from: "/usage", to: "/settings/usage" },
  { from: "/approvals", to: "/sessions?needs=you" },
];

export const PLATFORM: PortalProduct = {
  routes: [
    { path: "/", element: <HomePage />, handle: { about: "Home: a box to describe a task, the agent and the agent project it starts on, and starter prompts" } },
    {
      path: "/sessions",
      element: <SessionsPage />,
      handle: { about: "Sessions: the person's own first, then the org's org-wide ones to join (`?view=org`), filtered by status, by agent, and by title; `?needs=you` shows the ones waiting on a person" },
    },
    {
      path: "/sessions/:sessionId",
      element: <SessionPage />,
      handle: {
        about: "One session: its status and what it waits on, its chat, and a pane of what it did (its steps, workspace, changes, evidence, and sub-agents)",
        params: { sessionId: "the session's id" },
      },
    },
    { path: "/agent-automations", element: <AgentAutomationsPage />, handle: { about: "The org's agent automations, a new one, and the agent automation principal" } },
    {
      path: "/agent-automations/:agentAutomationId",
      element: <AgentAutomationPage />,
      handle: { about: "One agent automation: its state, what fires it, what it does, its limits, whom it runs as, its brief, and its edit", params: { agentAutomationId: "the agent automation's id" } },
    },
    { path: "/agent-knowledge", element: <AgentKnowledgePage />, handle: { about: "Agent knowledge: what every session should know, and the suggestions waiting on a review" } },
    { path: "/agent-knowledge/:entryId", element: <EntryPage />, handle: { about: "One agent knowledge entry, its review, and its edit", params: { entryId: "the entry's id" } } },
    { path: "/settings", element: <SettingsPage />, handle: { about: "Settings: every section, by group" } },
    { path: "/orgs/new", element: <NewOrg />, handle: { about: "A new org of the signed-in person's own" } },
    ...MOVED.map(({ from, to }) => ({
      path: from,
      element: <Moved to={to} />,
      handle: { about: `An old address: it lands on \`${to}\``, params: Object.fromEntries(paramNames(from).map((name) => [name, `as \`${to}\` names it`])) },
    })),
  ],
  nav: [
    {
      id: "agent_automations",
      label: "Agent automations",
      icon: <AgentAutomationIcon />,
      to: "/agent-automations",
      tip: "What starts or messages a session on an event or a schedule",
    },
    {
      id: "agent_knowledge",
      label: "Agent knowledge",
      icon: <AgentKnowledgeIcon />,
      to: "/agent-knowledge",
      tip: "What every session should know; the count is suggestions to review",
      count: useSuggestedCount,
    },
  ],
  // The tabs of a session's right pane.
  sessionTabs: PLATFORM_TABS,
  // How each of the platform's tools reads in a session's timeline.
  tools: Object.fromEntries(Object.entries(PLATFORM_GISTS).map(([name, gist]) => [name, { gist }])),
  settings: [
    {
      group: "Personal",
      id: "profile",
      label: "Profile",
      icon: <UserIcon />,
      about: "Your name, the theme, and your account",
      routes: [{ path: "/settings/profile", element: <ProfilePage /> }],
    },
    {
      group: "Organization",
      id: "general",
      label: "General",
      icon: <OrgIcon />,
      about: "The org's name, its storage, and its deletion",
      routes: [{ path: "/settings/general", element: <GeneralPage /> }],
    },
    {
      group: "Organization",
      id: "members",
      label: "Members",
      icon: <UsersIcon />,
      about: "Who is in the org, their roles, and invitations",
      routes: [{ path: "/settings/members", element: <MembersPage /> }],
    },
    {
      group: "Organization",
      id: "usage",
      label: "Usage",
      icon: <UsageIcon />,
      about: "Each budget and what its window spent",
      routes: [{ path: "/settings/usage", element: <UsagePage /> }],
    },
    {
      group: "Organization",
      id: "audit",
      label: "Audit",
      icon: <AuditIcon />,
      about: "What happened in the org, and who did it",
      routes: [{ path: "/settings/audit", element: <AuditPage /> }],
    },
    {
      group: "Agents",
      id: "agent_projects",
      label: "Agent projects",
      icon: <AgentProjectIcon />,
      about: "Each bound to its repository, and the credential it is read with",
      routes: [
        { path: "/settings/agent-projects", element: <AgentProjectsPage /> },
        {
          path: "/settings/agent-projects/:agentProjectId",
          element: <AgentProjectPage />,
          handle: { about: "One agent project: its repository, the credential it is read with, its name, and its removal", params: { agentProjectId: "the agent project's id" } },
        },
      ],
    },
    {
      group: "Agents",
      id: "models",
      label: "Models and keys",
      icon: <BotIcon />,
      about: "The org's own provider keys, and its model for each role",
      routes: [{ path: "/settings/models", element: <ModelsPage /> }],
    },
    {
      group: "Agents",
      id: "agent_playbooks",
      label: "Agent playbooks",
      icon: <DocumentIcon />,
      about: "The team's procedures, as versioned briefs",
      routes: [{ path: "/settings/agent-playbooks", element: <AgentPlaybooksPage /> }],
    },
    {
      group: "Security",
      id: "api-keys",
      label: "API keys",
      icon: <KeyIcon />,
      about: "Keys a program calls the API with, as the org",
      routes: [{ path: "/settings/api-keys", element: <ApiKeysPage /> }],
    },
    {
      group: "Security",
      id: "sign-on",
      label: "Single sign-on",
      icon: <SignOnIcon />,
      about: "Sign-in through the org's own identity provider",
      routes: [{ path: "/settings/sign-on", element: <SignOnPage /> }],
    },
  ],
  agents: [
    { kind: "software_engineer", label: "Software engineer", about: "Changes code in the agent project's repository, validates it, and opens a pull request." },
    { kind: "analysis", label: "Analysis", about: "Reads what a run produced and answers with findings; it changes nothing." },
    { kind: "planner", label: "Planner", about: "Turns findings into tasks, and hands engineering work to a software engineer." },
    {
      kind: "platform_assistant",
      label: "Platform assistant",
      about: "Answers how the platform works and drafts configuration a person applies.",
    },
  ],
  examples: {
    composer: 'Describe a task, e.g. "Fix the failing test in tests/test_dates.py and open a pull request"',
    reply: 'Reply or steer, e.g. "Also add a test for leap years"',
    starters: [
      "Find why the nightly build fails and propose a fix",
      "Add a test for leap years to tests/test_dates.py",
      "Summarize what changed in the last ten merged pull requests",
    ],
  },
};
