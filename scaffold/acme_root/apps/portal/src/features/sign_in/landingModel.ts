// Where a sign-in lands when the product names it (`PortalProduct.landing`):
// the place it enters and the page it opens there. The platform's choice
// stands whenever the product's does not: a sign-in sent from a page goes
// back to it, a sign-in that carried an invitation is never asked about,
// and a product that names nothing, a place the person is not in, or a
// read that fails leaves the only place or the picker. No React.
import type { tenancy } from "@acme/client";
import type { RouteObject } from "react-router-dom";
import type { PortalProduct } from "../../app/product";
import { served, sitePath } from "../../app/shell/supportLinks";
import { landingPath } from "./signInModel";

/** What the sign-in carried when it started: the page it was sent from,
 * and whether it came with an invitation, which says nothing of the place
 * it added, so the product cannot name it. */
export interface SentSignIn {
  returnTo: string;
  invited: boolean;
}

export interface ProductLanding {
  membership: tenancy.MembershipChoiceView;
  /** A page the shell serves, or home. */
  to: string;
}

export async function productLanding(
  landing: PortalProduct["landing"],
  issued: tenancy.IssuedLoginView,
  sent: SentSignIn,
  routes: readonly RouteObject[],
): Promise<ProductLanding | null> {
  if (!landing || sent.invited || landingPath(sent.returnTo) !== "/") return null;
  let named;
  try {
    named = await landing(issued);
  } catch {
    return null;
  }
  const membership = issued.memberships.find((place) => place.org.id === named?.orgId);
  if (!named || !membership) return null;
  const to = sitePath(named.to);
  return { membership, to: to !== null && served(to, routes) ? to : "/" };
}
