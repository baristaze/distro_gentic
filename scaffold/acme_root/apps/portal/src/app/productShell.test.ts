// @vitest-environment jsdom
// A product shapes four parts of the shell through its slot: the org chip,
// the new-org page, where a sign-in lands, and a header above its pages.
// The real routes, shell, chip, and sign-in callback run with a product in
// the slot, over a fake transport that answers by the token the tab holds.
import { act, createElement, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { tenancy } from "@acme/client";
import { useAuthSessionStore } from "../store/authSession";
import { rememberSignIn } from "../store/signInState";
import { queryClient } from "./queryClient";
import { routes } from "./routes";

interface Call {
  method: "get" | "post";
  path: string;
  token: string | null;
  body?: unknown;
}

const net = vi.hoisted(() => ({
  calls: [] as Call[],
  token: (): string | null => null,
  get: (path: string): Promise<unknown> => Promise.reject(new Error(`no read for ${path}`)),
  post: (path: string, body: unknown): Promise<unknown> => Promise.reject(new Error(`no answer for ${path} ${String(body)}`)),
}));

/** What the product's landing was asked with, and what it answers. */
const landing = vi.hoisted(() => ({
  asked: [] as string[],
  answer: { orgId: "o_beta", to: "/records?view=board" } as { orgId: string; to: string } | null,
}));

vi.mock("./api", () => ({
  api: {
    get: (path: string) => {
      net.calls.push({ method: "get", path, token: net.token() });
      return net.get(path);
    },
    post: (path: string, body: unknown, options?: { token?: string | null }) => {
      net.calls.push({ method: "post", path, token: options?.token !== undefined ? options.token : net.token(), body });
      return net.post(path, body);
    },
    patch: () => Promise.resolve({}),
  },
}));
vi.mock("./config", () => ({ runtimeConfig: () => ({ environment: "local" }) }));
vi.mock("../realtime/RealtimeProvider", () => ({ RealtimeProvider: ({ children }: { children: ReactNode }) => children }));
vi.mock("../product", async () => {
  const { createElement: h } = await import("react");
  const { EMPTY_PRODUCT } = await import("./product");
  const page = (title: string) => h("div", { className: "acme-app" }, h("h1", null, title));
  return {
    PRODUCT: {
      ...EMPTY_PRODUCT,
      routes: [
        { path: "/records", element: page("Records"), handle: { about: "The org's records" } },
        { path: "/records/new", element: page("A new org and its record"), handle: { about: "A new org with its record" } },
      ],
      chip: {
        lists: (place: tenancy.MembershipChoiceView) => place.org.kind !== "personal",
        notes: (places: readonly tenancy.MembershipChoiceView[]) =>
          Object.fromEntries(places.map((place) => [place.org.id, `${place.org.slug} record: active`])),
        foot: { label: "All records", to: "/records" },
        lands: (here: { pathname: string; search: string }) => (here.pathname === "/records" ? `/records${here.search}` : "/"),
      },
      newOrg: "/records/new",
      landing: (signIn: tenancy.IssuedLoginView) => {
        landing.asked.push(signIn.token);
        return Promise.resolve(landing.answer);
      },
      header: () => h("div", { className: "product-header" }, "The product's header"),
    },
  };
});
vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);

const at = "2026-09-01T00:00:00Z";
const user: tenancy.UserView = { id: "u1", email: "admin@example.test", display_name: "Admin", created_at: at } as tenancy.UserView;
const orgOf = (id: string, name: string, slug: string, kind: "team" | "personal" = "team"): tenancy.OrgView =>
  ({ id, name, slug, kind, created_at: at, deleted_at: null }) as tenancy.OrgView;
const orgs = {
  ajax: orgOf("o_ajax", "Ajax", "ajax"),
  beta: orgOf("o_beta", "Beta", "beta"),
  admin: orgOf("o_admin", "Admin's own", "admin", "personal"),
};
type Slug = keyof typeof orgs;
const tokenOf = (slug: Slug) => `ses_${slug}`;
const slugOf = (token: string | null) => (Object.keys(orgs) as Slug[]).find((slug) => tokenOf(slug) === token);
const places = (): tenancy.MembershipChoiceView[] => Object.values(orgs).map((org) => ({ org, user, role: "owner" }));

function answer(path: string): unknown {
  const slug = slugOf(net.token());
  if (!slug) throw new Error(`read without a session: ${path}`);
  if (path === "/v1/me") {
    return { app: "portal", role: "owner", permissions: ["read", "write"], user, org: orgs[slug] } satisfies tenancy.MeView;
  }
  if (path.startsWith("/v1/auth/memberships")) return { items: places(), next_cursor: null };
  if (path.startsWith("/v1/users")) return { items: [user], next_cursor: null };
  if (path.startsWith("/v1/agent-sessions")) return { items: [], next_cursor: null };
  if (path.startsWith("/v1/agent-knowledge")) return [];
  if (path.startsWith("/v1/agent-projects")) return { items: [], next_cursor: null };
  if (path === "/v1/flags") return { flags: {} } satisfies tenancy.FlagsView;
  if (path === "/v1/me/identity") return { id: "i1", email: user.email, operator_role: null, created_at: at, time_zone: null };
  throw new Error(`no read for ${path}`);
}

function exchange(orgId: string): tenancy.IssuedAuthSessionView {
  const slug = (Object.keys(orgs) as Slug[]).find((key) => orgs[key].id === orgId)!;
  return { token: tokenOf(slug), expires_at: "2099-01-01T00:00:00Z", org: orgs[slug], user, role: "owner" } as tenancy.IssuedAuthSessionView;
}

net.token = () => useAuthSessionStore.getState().token;
net.get = (path) => {
  try {
    return Promise.resolve(answer(path));
  } catch (cause) {
    return Promise.reject(cause as Error);
  }
};
net.post = (path, body) => {
  if (path === "/v1/auth/sessions") return Promise.resolve(exchange((body as { org_id: string }).org_id));
  if (path === "/v1/auth/callback") {
    return Promise.resolve({ token: "login_1", expires_at: "2099-01-01T00:00:00Z", memberships: places() } satisfies tenancy.IssuedLoginView);
  }
  return Promise.reject(new Error(`no answer for ${path}`));
};

const container = document.createElement("div");
document.body.append(container);
let root: ReturnType<typeof createRoot>;
let router: ReturnType<typeof createMemoryRouter>;

const settle = async () => {
  for (let turn = 0; turn < 10; turn += 1) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  }
};
const here = () => `${router.state.location.pathname}${router.state.location.search}`;
/** The org the chip at the top of the left bar names, past its avatar's letter. */
const shownOrg = () => container.querySelector(".acme-org-home")?.textContent?.slice(1) ?? null;
const buttons = () => [...container.querySelectorAll<HTMLElement>("button, [role='menuitem']")];
const button = (text: string) => buttons().find((node) => node.textContent?.includes(text)) as HTMLElement;
const switcher = () => container.querySelector("button[aria-label='Switch or create an organization']") as HTMLButtonElement;
const posts = (path: string) => net.calls.filter((call) => call.method === "post" && call.path === path);
const header = () => container.querySelector(".acme-main .product-header");

/** Mounts the app at `path`, afresh: a router provider keeps the state of
 * the first router it was handed. */
async function open(path: string) {
  await act(async () => root.render(null));
  router = createMemoryRouter(routes, { initialEntries: [path] });
  await act(async () => {
    root.render(createElement(QueryClientProvider, { client: queryClient }, createElement(RouterProvider, { router })));
  });
  await settle();
}

beforeEach(() => {
  queryClient.clear();
  net.calls.length = 0;
  landing.asked.length = 0;
  landing.answer = { orgId: "o_beta", to: "/records?view=board" };
  useAuthSessionStore.getState().setAuthSession(tokenOf("ajax"), "ajax");
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.render(null));
  useAuthSessionStore.getState().clear();
});

it("lists the places the product serves in the chip, each with its note, and its foot entry", async () => {
  await open("/records?view=board");
  await act(async () => switcher().click());

  const menu = container.ownerDocument.querySelector("[role='menu']")!;
  expect(menu.textContent).toContain("Beta");
  expect(menu.textContent).toContain("beta record: active");
  expect(menu.textContent).not.toContain("Admin's own");
  expect(menu.textContent).not.toContain("owner · personal");
  expect(menu.textContent).toContain("All records");

  await act(async () => button("All records").click());
  await settle();
  expect(here()).toBe("/records");
});

it("opens the product's address in the place picked", async () => {
  await open("/records?view=board");
  await act(async () => switcher().click());
  await act(async () => button("Beta").click());
  await settle();

  expect(posts("/v1/auth/sessions").map((call) => call.body)).toEqual([{ org_id: "o_beta" }]);
  expect(shownOrg()).toBe("Beta");
  expect(here()).toBe("/records?view=board");
});

it("opens the product's new-org page from the chip and from /orgs/new, and the platform's makes no org", async () => {
  await open("/orgs/new");
  expect(here()).toBe("/records/new");
  expect(router.state.historyAction).toBe("REPLACE");
  expect(container.querySelector("h1")!.textContent).toBe("A new org and its record");
  expect(container.textContent).not.toContain("New organization");

  await open("/");
  await act(async () => switcher().click());
  await act(async () => button("New organization").click());
  await settle();
  expect(here()).toBe("/records/new");
  expect(container.querySelector("h1")!.textContent).toBe("A new org and its record");
  expect(posts("/v1/orgs")).toHaveLength(0);
});

it("draws the product's header above each of its pages, and above no platform page", async () => {
  for (const path of ["/records", "/records/new"]) {
    await open(path);
    const page = container.querySelector(".acme-main h1")!;
    expect(header()?.textContent).toBe("The product's header");
    expect(header()!.compareDocumentPosition(page) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
  for (const path of ["/", "/sessions", "/settings", "/settings/profile"]) {
    await open(path);
    expect(container.querySelector(".acme-main h1")).not.toBeNull();
    expect(header()).toBeNull();
  }
});

it("enters the place and opens the page the product names once a sign-in that named none comes back", async () => {
  useAuthSessionStore.getState().clear();
  rememberSignIn("state_named_none", { returnTo: "/", invitationToken: null, codeVerifier: "verifier" });
  await open("/auth/callback?code=c1&state=state_named_none");

  expect(landing.asked).toEqual(["login_1"]);
  expect(posts("/v1/auth/sessions")).toEqual([expect.objectContaining({ token: "login_1", body: { org_id: "o_beta" } })]);
  expect(here()).toBe("/records?view=board");
  expect(shownOrg()).toBe("Beta");
  expect(container.querySelector(".acme-main h1")!.textContent).toBe("Records");
});

it("returns a sign-in sent from a page to it, and never asks the product", async () => {
  useAuthSessionStore.getState().clear();
  rememberSignIn("state_from_page", { returnTo: "/sessions?view=org", invitationToken: null, codeVerifier: "verifier" });
  await open("/auth/callback?code=c2&state=state_from_page");
  expect(landing.asked).toEqual([]);

  await act(async () => button("Ajax").click());
  await settle();
  expect(posts("/v1/auth/sessions").map((call) => call.body)).toEqual([{ org_id: "o_ajax" }]);
  expect(here()).toBe("/sessions?view=org");
  expect(shownOrg()).toBe("Ajax");
});

it("keeps the platform's choice when the product names a place the person is not in", async () => {
  useAuthSessionStore.getState().clear();
  landing.answer = { orgId: "o_elsewhere", to: "/records" };
  rememberSignIn("state_not_a_place", { returnTo: "/", invitationToken: null, codeVerifier: "verifier" });
  await open("/auth/callback?code=c3&state=state_not_a_place");

  expect(landing.asked).toEqual(["login_1"]);
  expect(posts("/v1/auth/sessions")).toHaveLength(0);
  expect(container.textContent).toContain("Admin's own");
  expect(container.textContent).toContain("Beta");
});

it("never asks the product where a sign-in that carried an invitation lands, and keeps the platform's path", async () => {
  useAuthSessionStore.getState().clear();
  rememberSignIn("state_invited", { returnTo: "/", invitationToken: "inv_1", codeVerifier: "verifier" });
  await open("/auth/callback?code=c4&state=state_invited");

  expect(posts("/v1/auth/callback").map((call) => call.body)).toEqual([expect.objectContaining({ invitation_token: "inv_1" })]);
  expect(landing.asked).toEqual([]);
  expect(posts("/v1/auth/sessions")).toHaveLength(0);
  expect(container.textContent).toContain("Admin's own");

  await act(async () => button("Ajax").click());
  await settle();
  expect(posts("/v1/auth/sessions").map((call) => call.body)).toEqual([{ org_id: "o_ajax" }]);
  expect(here()).toBe("/");
  expect(shownOrg()).toBe("Ajax");
});
