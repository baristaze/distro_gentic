// The org chip as a product shapes it: the places it lists, the note beside
// each, and where a pick lands, which is never an address the shell does
// not serve or one that leaves the site.
import { expect, it } from "vitest";
import type { tenancy } from "@acme/client";
import { pickLanding, shapedChoices, shapedNote } from "./chipShapeModel";
import { chipChoices } from "./orgChipModel";

const place = (id: string, name: string, kind: "team" | "personal" = "team"): tenancy.MembershipChoiceView =>
  ({ org: { id, name, slug: id, kind }, user: { id: "u1" }, role: "owner" }) as tenancy.MembershipChoiceView;
const places = [place("o_own", "Own", "personal"), place("o_ajax", "Ajax"), place("o_beta", "Beta")];
const routes = [{ path: "/" }, { path: "/records" }, { path: "/records/:recordId" }];
const here = { pathname: "/records/r1", search: "?view=board" };

it("lists every place but the current one when the product leaves the list alone", () => {
  const choices = chipChoices(places, "o_ajax");
  expect(shapedChoices(choices, undefined)).toBe(choices);
  expect(shapedChoices(choices, {})).toBe(choices);
});

it("lists only the places the product serves, and offers no switch when none is left", () => {
  const teams = { lists: (one: tenancy.MembershipChoiceView) => one.org.kind !== "personal" };
  expect(shapedChoices(chipChoices(places, "o_ajax"), teams).others.map((one) => one.org.id)).toEqual(["o_beta"]);
  expect(shapedChoices(chipChoices(places.slice(0, 2), "o_ajax"), teams)).toEqual({ canSwitch: false, others: [] });
});

it("notes a place with the product's note, and with its role where the product has none", () => {
  expect(shapedNote(places[1]!, { o_ajax: "active" })).toBe("active");
  expect(shapedNote(places[2]!, { o_ajax: "active" })).toBe("owner");
  expect(shapedNote(places[0]!, undefined)).toBe("owner · personal");
});

it("lands a pick on the product's address when the shell serves it, and home otherwise", () => {
  expect(pickLanding(undefined, here, routes)).toBe("/");
  expect(pickLanding({ lands: (at) => `${at.pathname}${at.search}` }, here, routes)).toBe("/records/r1?view=board");
  for (const to of ["/nowhere", "//elsewhere.example/records", "https://elsewhere.example/records", "records"]) {
    expect(pickLanding({ lands: () => to }, here, routes)).toBe("/");
  }
});
