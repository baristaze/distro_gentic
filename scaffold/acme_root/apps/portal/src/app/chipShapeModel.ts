// Pure: the org chip as a product shapes it through the slot (`ChipShape`):
// the places it lists, the note beside each, and where a pick lands. A part
// the product leaves out keeps the platform's (`orgChipModel.ts`). No React,
// no fetch.
import type { tenancy } from "@acme/client";
import type { RouteObject } from "react-router-dom";
import { placeNote, type ChipChoices } from "./orgChipModel";
import type { ChipShape, Here } from "./product";
import { served, sitePath } from "./shell/supportLinks";

/** The places the chip offers, those the product lists among them. */
export function shapedChoices(choices: ChipChoices, shape: ChipShape | undefined): ChipChoices {
  const lists = shape?.lists;
  if (!lists) return choices;
  const others = choices.others.filter((place) => lists(place));
  return { canSwitch: others.length > 0, others };
}

/** What a place is called beside its name: the product's note, or its role. */
export function shapedNote(place: tenancy.MembershipChoiceView, notes: Readonly<Record<string, string>> | undefined): string {
  return notes?.[place.org.id] ?? placeNote(place);
}

/** Where a pick lands in the place picked: the product's address when the
 * shell serves it, and home otherwise. */
export function pickLanding(shape: ChipShape | undefined, here: Here, routes: readonly RouteObject[]): string {
  if (!shape?.lands) return "/";
  const to = sitePath(shape.lands(here));
  return to !== null && served(to, routes) ? to : "/";
}
