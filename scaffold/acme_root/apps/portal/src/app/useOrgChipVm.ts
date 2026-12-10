import { useRef } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { tenancy } from "@acme/client";
import { useMe, useMyMemberships, useSwitchOrg } from "../queries/tenancy";
import { useNoticesStore } from "../store/notices";
import { adoptAuthSession } from "./adoptAuthSession";
import { pickLanding, shapedChoices, shapedNote } from "./chipShapeModel";
import { forgetAuthSession, holdAuthSession } from "./forgetAuthSession";
import { inFlight, oneAtATime } from "./oneAtATime";
import { chipChoices } from "./orgChipModel";
import { shellRoutes } from "./product";
import { useSlot } from "./slot";
import { switchOrg } from "./switchOrg";

export function useOrgChipVm() {
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const slot = useSlot();
  const me = useMe();
  const memberships = useMyMemberships();
  const exchange = useSwitchOrg();
  const notify = useNoticesStore((s) => s.notify);
  const switching = useRef(inFlight());
  const choices = shapedChoices(chipChoices(memberships.isPending ? undefined : memberships.data, me.data?.org.id), slot.chip);
  // The slot is fixed at start, so this hook runs on every render or on none.
  const notes = slot.chip?.notes?.(choices.others);
  const foot = slot.chip?.foot;

  // One pick, one exchange: a second click while the first is in flight is dropped.
  const pick = async (membership: tenancy.MembershipChoiceView) => {
    const landing = pickLanding(slot.chip, { pathname, search }, shellRoutes(slot));
    const outcome = await oneAtATime(switching.current, () =>
      switchOrg({
        exchange: () => exchange.mutateAsync(membership.org.id),
        hold: holdAuthSession,
        adopt: adoptAuthSession,
        forget: forgetAuthSession,
        report: notify,
      }),
    );
    // The new tenant starts on its home page, or where the product lands a
    // pick; a page of the old one may not exist here.
    if (outcome === "switched") navigate(landing, { replace: true });
  };

  return {
    orgName: me.data?.org.name ?? "Acme",
    personal: me.data?.org.kind === "personal",
    role: me.data?.role,
    canOpen: me.data !== undefined,
    canSwitch: choices.canSwitch,
    others: choices.others,
    note: (membership: tenancy.MembershipChoiceView) => shapedNote(membership, notes),
    switching: exchange.isPending,
    pick,
    newOrg: () => navigate("/orgs/new"),
    openSettings: () => navigate("/settings"),
    mayInvite: me.data?.permissions.includes("manage_members") ?? false,
    invite: () => navigate("/settings/members"),
    foot: foot ? { label: foot.label, open: () => navigate(foot.to) } : null,
  };
}
