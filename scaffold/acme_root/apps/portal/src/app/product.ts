// The slot a product fills: its pages, its entries in the left bar, its tabs
// and tool cards in a session, its settings, its agents, and its examples,
// and how it shapes four parts of the shell: the org chip, the new-org page,
// where a sign-in lands, and a header above its pages.
// The platform's own entries (`platform.tsx`) have the same shape, and the
// product's (`../product.tsx`) join them here, so a product adds a screen
// without editing a platform file. Two entries with one id, one kind, one
// tool, or one address are refused at start: a product never shadows a
// platform screen in silence.
import { createElement, type ComponentType, type ReactNode } from "react";
import { Outlet, type RouteObject } from "react-router-dom";
import type { agent_sessions, tenancy } from "@acme/client";
import type { Call } from "../features/session/timelineModel";
import { served } from "./shell/supportLinks";

/** What a route says of itself, as its `handle`: one line on the page, and
 * what each of its parameters names. The route catalog lists it, so the
 * support assistant learns the site from the routes the router serves. */
export interface RouteAbout {
  about: string;
  params?: Readonly<Record<string, string>>;
}

/** A session as a product's tab or tool card sees it. */
export interface SlotSession {
  session: agent_sessions.AgentSessionView;
  /** Its steps paired into tool calls, each with what it was asked and
   * what it answered. */
  calls: readonly Call[];
  /** Whether a run holds its loop now, or is about to take it. */
  running: boolean;
  /** Shows one of the session's tabs. */
  open: (tabId: string) => void;
}

/** An entry in the left bar, under New session. */
export interface NavEntry {
  id: string;
  label: string;
  icon: ReactNode;
  to: string;
  /** What the entry's tooltip says. */
  tip: string;
  /** A hook: the number drawn beside the label, or null for none. Called on
   * every render of its entry, as any hook is. */
  count?: () => number | null;
}

/** A tab of a session's right pane. */
export interface SessionTab {
  id: string;
  label: string;
  icon: ReactNode;
  tip: string;
  /** Whether this session has anything for the tab. */
  offered: (s: SlotSession) => boolean;
  /** Whether the tab opens by itself now. It does so once a session, the
   * first time this holds, and a person who closes it keeps it closed. */
  opensItself?: (s: SlotSession) => boolean;
  render: (s: SlotSession) => ReactNode;
}

/** How a tool's call reads in a session. */
export interface ToolView {
  /** One line: what it was asked and what it answered. */
  gist: (input: unknown, output: unknown) => string;
  /** A card in the timeline, in place of the line. */
  card?: (s: SlotSession, call: Call) => ReactNode;
  /** The tab a click on the call opens. */
  tab?: string;
}

/** A section of Settings, with the pages it holds; the first route is its address. */
export interface SettingsEntry {
  group: string;
  id: string;
  label: string;
  icon: ReactNode;
  about: string;
  routes: RouteObject[];
}

/** An agent a person may start a session on. There is no route that lists
 * the kinds, so the slot names them. */
export interface AgentChoice {
  kind: string;
  label: string;
  about: string;
}

/** The examples the fields show while empty, and Home's starter prompts. */
export interface Examples {
  composer?: string;
  reply?: string;
  starters?: readonly string[];
}

/** The page on show, as a pick in the org chip leaves it. */
export interface Here {
  pathname: string;
  search: string;
}

/** The org chip at the top of the left bar, as a product shapes it. A part
 * it leaves out keeps the platform's. */
export interface ChipShape {
  /** Whether the chip offers a place to switch to. A place it refuses is
   * never listed; the place the person is in is still named. */
  lists?: (place: tenancy.MembershipChoiceView) => boolean;
  /** A hook, called on every render of the chip with the places it lists:
   * the note beside each, by its org's id, in place of its role. A place
   * with no note keeps its role. */
  notes?: (places: readonly tenancy.MembershipChoiceView[]) => Readonly<Record<string, string>>;
  /** The entry at the foot of the chip's menu: its label, and the address
   * it opens, a page the shell serves. */
  foot?: { label: string; to: string };
  /** Where a pick lands in the place picked, from the page on show: an
   * address the shell serves, or home. */
  lands?: (here: Here) => string;
}

/** Where a sign-in lands: the place it enters, by its org's id, and the
 * page it opens there. */
export interface SignInLanding {
  orgId: string;
  to: string;
}

export interface PortalProduct {
  routes: RouteObject[];
  nav: NavEntry[];
  sessionTabs: SessionTab[];
  tools: Record<string, ToolView>;
  settings: SettingsEntry[];
  /** The first is the composer's default. */
  agents: AgentChoice[];
  examples: Examples;
  /** The org chip's places, notes, foot entry, and landing. */
  chip?: ChipShape;
  /** The address of the product's page that makes an org with the
   * product's own record beside it. The chip's new-org entry and
   * `/orgs/new` open it, and the platform's page is not shown. */
  newOrg?: string;
  /** Where a sign-in that named no page lands, read from the product's own
   * API with the sign-in's token before any place is entered. Null, a
   * place the person is not in, or a read that fails keeps the platform's
   * choice. */
  landing?: (signIn: tenancy.IssuedLoginView) => Promise<SignInLanding | null>;
  /** Drawn above each of the product's pages, inside the shell, and above
   * no page of the platform's. */
  header?: ComponentType;
}

/** An empty slot: what a product that adds nothing passes. */
export const EMPTY_PRODUCT: PortalProduct = {
  routes: [],
  nav: [],
  sessionTabs: [],
  tools: {},
  settings: [],
  agents: [],
  examples: {},
};

export class SlotConflict extends Error {
  override name = "SlotConflict";
}

/** An address as the router matches it: one leading slash, none trailing,
 * and a parameter by its place, not its name, so `/a/:id` and `/a/:key`
 * are one address. */
export function routeKey(path: string): string {
  const parts = path.split("/").filter((part) => part !== "");
  return `/${parts.map((part) => (part.startsWith(":") ? ":" : part)).join("/")}`;
}

/** Every address a list of routes serves, a child's under its parent's. A
 * route with no path (a layout, an index) serves its parent's address and
 * adds none of its own. */
export function routePaths(routes: readonly RouteObject[], base = ""): string[] {
  return routes.flatMap((route) => {
    const own = route.path === undefined ? base : route.path.startsWith("/") ? route.path : `${base}/${route.path}`;
    const children = route.children ? routePaths(route.children, own) : [];
    return route.path === undefined ? children : [routeKey(own), ...children];
  });
}

function refuseTwice(what: string, values: readonly string[]): void {
  const seen = new Set<string>();
  for (const value of values) {
    if (seen.has(value)) throw new SlotConflict(`Two entries of the portal share the ${what} "${value}".`);
    seen.add(value);
  }
}

function addresses(product: PortalProduct): string[] {
  return [...routePaths(product.routes), ...product.settings.flatMap((entry) => routePaths(entry.routes))];
}

/** A product's header above its page, inside the shell. */
function UnderHeader({ header }: { header: ComponentType }) {
  return createElement("div", { className: "acme-product-page" }, createElement(header), createElement(Outlet));
}

/** A product's pages, under its header when it draws one: a route with no
 * path of its own, so every address stays as the product gave it. */
function underHeader(product: PortalProduct): RouteObject[] {
  if (!product.header || product.routes.length === 0) return product.routes;
  return [{ element: createElement(UnderHeader, { header: product.header }), children: product.routes }];
}

/** The platform's entries and a product's as one slot: the platform's first,
 * but for the agents, where the product's first is the default, and the
 * examples, where the product's replace the platform's. The product's
 * pages draw its header, and the chip, the new-org page, and the landing
 * are the product's. A duplicate is a SlotConflict, and so is a new-org
 * page the product does not serve or a chip's foot entry no page serves. */
export function joinProducts(platform: PortalProduct, product: PortalProduct): PortalProduct {
  refuseTwice("address", [...addresses(platform), ...addresses(product)]);
  refuseTwice("left bar entry", [...platform.nav, ...product.nav].map((entry) => entry.id));
  refuseTwice("session tab", [...platform.sessionTabs, ...product.sessionTabs].map((tab) => tab.id));
  refuseTwice("tool", [...Object.keys(platform.tools), ...Object.keys(product.tools)]);
  refuseTwice("settings section", [...platform.settings, ...product.settings].map((entry) => entry.id));
  refuseTwice("agent kind", [...product.agents, ...platform.agents].map((agent) => agent.kind));
  if (product.newOrg !== undefined && !served(product.newOrg, product.routes)) {
    throw new SlotConflict(`The new-org page "${product.newOrg}" is no page of the product's.`);
  }
  const foot = product.chip?.foot;
  if (foot && !served(foot.to, [...shellRoutes(platform), ...shellRoutes(product)])) {
    throw new SlotConflict(`The org chip's "${foot.label}" opens "${foot.to}", which no page serves.`);
  }
  return {
    chip: product.chip,
    newOrg: product.newOrg,
    landing: product.landing,
    routes: [...platform.routes, ...underHeader(product)],
    nav: [...platform.nav, ...product.nav],
    sessionTabs: [...platform.sessionTabs, ...product.sessionTabs],
    tools: { ...platform.tools, ...product.tools },
    settings: [...platform.settings, ...product.settings],
    agents: [...product.agents, ...platform.agents],
    examples: {
      composer: product.examples.composer ?? platform.examples.composer,
      reply: product.examples.reply ?? platform.examples.reply,
      starters: product.examples.starters ?? platform.examples.starters,
    },
  };
}

/** Every route the shell serves: the pages, then the settings' pages. */
export function shellRoutes(slot: PortalProduct): RouteObject[] {
  return [...slot.routes, ...slot.settings.flatMap((entry) => entry.routes)];
}
