// The slot carries how a product shapes the shell: its chip, its new-org
// page, where a sign-in lands, and a header over its pages alone. An
// address it names that the product or the shell does not serve is refused
// at start, as a shared one is.
import { expect, it } from "vitest";
import { EMPTY_PRODUCT, joinProducts, routePaths, shellRoutes, SlotConflict, type PortalProduct } from "./product";

const page = null;
const platform: PortalProduct = {
  ...EMPTY_PRODUCT,
  routes: [
    { path: "/", element: page },
    { path: "/sessions", element: page },
    { path: "/orgs/new", element: page },
  ],
};
const records: PortalProduct = {
  ...EMPTY_PRODUCT,
  routes: [
    { path: "/records", element: page },
    { path: "/records/:recordId", element: page },
    { path: "/records/new", element: page },
  ],
};
const refusal = (over: Partial<PortalProduct>) => {
  try {
    joinProducts(platform, { ...records, ...over });
  } catch (caught) {
    expect(caught).toBeInstanceOf(SlotConflict);
    return (caught as Error).message;
  }
  throw new Error("joined");
};

it("carries the product's chip, new-org page, and landing into the joined slot", () => {
  const chip = { foot: { label: "All records", to: "/records" }, lists: () => true };
  const landing = () => Promise.resolve(null);
  const joined = joinProducts(platform, { ...records, chip, newOrg: "/records/new", landing });
  expect(joined.chip).toBe(chip);
  expect(joined.newOrg).toBe("/records/new");
  expect(joined.landing).toBe(landing);
  expect(joined.routes).toEqual([...platform.routes, ...records.routes]);
});

it("draws a product's header over its own pages alone, every address as the product gave it", () => {
  const header = () => "header";
  const joined = joinProducts(platform, { ...records, header });
  expect(joined.routes.slice(0, platform.routes.length)).toEqual(platform.routes);
  const [framed] = joined.routes.slice(platform.routes.length);
  expect(framed!.path).toBeUndefined();
  expect(framed!.children).toBe(records.routes);
  expect(routePaths(shellRoutes(joined))).toEqual(["/", "/sessions", "/orgs/new", "/records", "/records/:", "/records/new"]);
  expect(joined.header).toBeUndefined();
});

it("refuses a new-org page that is no page of the product's", () => {
  expect(refusal({ newOrg: "/orgs/new" })).toContain('new-org page "/orgs/new"');
  expect(refusal({ newOrg: "/accounts/new" })).toContain('new-org page "/accounts/new"');
  expect(joinProducts(platform, { ...records, newOrg: "/records/new?from=chip" }).newOrg).toBe("/records/new?from=chip");
});

it("refuses a chip's foot entry that opens no page, and takes one that opens the platform's", () => {
  expect(refusal({ chip: { foot: { label: "Elsewhere", to: "/nowhere" } } })).toContain('opens "/nowhere"');
  expect(joinProducts(platform, { ...records, chip: { foot: { label: "Sessions", to: "/sessions" } } }).chip?.foot?.to).toBe("/sessions");
});
