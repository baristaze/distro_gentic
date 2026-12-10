// Where a sign-in lands when the product names it: only a place the person
// is in, and only a page the shell serves. A sign-in sent from a page goes
// back to it, a sign-in that carried an invitation is never asked about, and
// a product that cannot answer leaves the platform's choice.
import { expect, it, vi } from "vitest";
import type { tenancy } from "@acme/client";
import type { SignInLanding } from "../../app/product";
import { productLanding } from "./landingModel";

const place = (id: string): tenancy.MembershipChoiceView =>
  ({ org: { id, name: id, slug: id, kind: "team" }, user: { id: "u1" }, role: "owner" }) as tenancy.MembershipChoiceView;
const issued = { token: "login_1", expires_at: "2099-01-01T00:00:00Z", memberships: [place("o_ajax"), place("o_beta")] } as tenancy.IssuedLoginView;
const routes = [{ path: "/" }, { path: "/records" }];
const home = { returnTo: "/", invited: false };
const names = (answer: SignInLanding | null) => vi.fn<(signIn: tenancy.IssuedLoginView) => Promise<SignInLanding | null>>(() => Promise.resolve(answer));

it("enters the place and opens the page the product names, asked with the sign-in", async () => {
  const landing = names({ orgId: "o_beta", to: "/records?view=board" });
  expect(await productLanding(landing, issued, home, routes)).toEqual({ membership: place("o_beta"), to: "/records?view=board" });
  expect(landing).toHaveBeenCalledWith(issued);
});

it("keeps the page a sign-in was sent from, and never asks the product", async () => {
  const landing = names({ orgId: "o_beta", to: "/records" });
  expect(await productLanding(landing, issued, { returnTo: "/sessions?view=org", invited: false }, routes)).toBeNull();
  expect(landing).not.toHaveBeenCalled();
});

it("keeps the platform's choice for a sign-in that carried an invitation, and never asks the product", async () => {
  const landing = names({ orgId: "o_beta", to: "/records" });
  expect(await productLanding(landing, issued, { returnTo: "/", invited: true }, routes)).toBeNull();
  expect(landing).not.toHaveBeenCalled();
});

it("keeps the platform's choice when the product names nothing, no place of the person's, or cannot answer", async () => {
  expect(await productLanding(undefined, issued, home, routes)).toBeNull();
  expect(await productLanding(names(null), issued, home, routes)).toBeNull();
  expect(await productLanding(names({ orgId: "o_elsewhere", to: "/records" }), issued, home, routes)).toBeNull();
  expect(await productLanding(() => Promise.reject(new Error("unavailable")), issued, home, routes)).toBeNull();
});

it("opens home in the place named when the page named is none the shell serves", async () => {
  for (const to of ["/nowhere", "//elsewhere.example/records", "https://elsewhere.example/records", "/login"]) {
    expect(await productLanding(names({ orgId: "o_ajax", to }), issued, home, routes)).toEqual({ membership: place("o_ajax"), to: "/" });
  }
});
