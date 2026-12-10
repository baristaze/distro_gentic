// The product's part of the portal: what it adds to the platform's pages,
// left bar, session tabs, tool cards, settings, agents, and examples, and how
// it shapes the org chip, the new-org page, where a sign-in lands, and a
// header above its pages, in the shape `app/product.ts` gives. The platform
// ships it empty and fills its own in `app/platform.tsx`; a product fills
// this one and edits no platform file. An entry whose id or address is the
// platform's is refused at start. A part it leaves out keeps the platform's.
import type { PortalProduct } from "./app/product";

export const PRODUCT: PortalProduct = {
  routes: [], // its pages, inside the shell
  nav: [], // { id, label, icon, to, tip, count?() }: the left bar, under the platform's
  sessionTabs: [], // { id, label, icon, tip, offered(s), opensItself?(s), render(s) }
  tools: {}, // name -> { gist(input, output), card?(s, call), tab? }
  settings: [], // { group, id, label, icon, about, routes }
  agents: [], // { kind, label, about }: the first is the composer's default
  examples: {}, // { composer?, reply?, starters? }
  // chip: { lists?(place), notes?(places), foot?: { label, to }, lands?(here) }
  // newOrg: the address of its page that makes an org with its record
  // landing: async (signIn) => ({ orgId, to }) or null, for a sign-in that named no page
  // header: a component drawn above each of its pages
};
