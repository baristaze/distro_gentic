# ADR 2042: A product fills the portal's slot and never shadows a platform screen

**Status**: accepted (2026-10-05)

## Context

The portal is the screen a person starts, watches, and steers sessions
from. A product built on the platform adds screens of its own: a page
for its own records, an entry in the left bar, a tab in a session, a
card for one of its tools, a section of Settings, an agent of its own,
and the examples its fields show. With no hook for these, it edits the
platform's routes, its left bar, and its session page, and every base
move fights those edits.

A product also shapes four parts of the shell it does not own. The org
chip offers each of a person's places, and a product whose orgs each
hold a record of its own serves only those. The new-org page makes an
org with nothing of the product in it. A sign-in lands on home, or on
the picker, when the product knows the place and the page it belongs
on. And a product's pages share a header the shell does not draw.
Without a hook for these, a product draws a second switcher and a
second entry page, and the platform's stay beside them.

The server side already answers this for kinds
([ADR 2025](2025-a-product-adds-its-own-kinds-through-the-registries-the-platforms-go-through.md)):
a product hands its kinds to one registry the platform's own go
through, and a name held twice is refused at boot.

## Decision

**The portal has one slot, and the platform's own entries fill it the
same way.** `src/app/product.ts` names its shape: routes, left bar
entries, session tabs, tool views, settings sections, agents, and
examples. The platform's entries sit in `src/app/platform.tsx`. A
product fills `src/product.tsx`, which the base ships empty, and edits
no other file of the portal.

**Four parts of the shell take a product's shape, each optional.** A
part the product leaves out keeps the platform's, and the platform sets
none of them.

- `chip`: which places the org chip lists, the note beside each in
  place of its role, an entry at the foot of its menu, and where a pick
  lands in the place picked, from the page on show.
- `newOrg`: the address of the product's page that makes an org with
  its record beside it. The chip's new-org entry and `/orgs/new` open
  it, and the platform's page is not shown. It is a page of the
  product's own, never one at a platform address.
- `landing`: the place and the page a sign-in lands on when it named no
  page, read from the product's own API with the sign-in's token before
  any place is entered. A sign-in sent from a page still goes back to
  it. A sign-in that carried an invitation never asks the product, which
  cannot tell the place the invitation added: it enters the only place,
  or shows the picker, as with no product.
- `header`: drawn above each of the product's pages, inside the shell.
  The product's routes sit under a route with no path that draws it, so
  no address moves and no platform page draws it.

**The shell joins the two once, at start, and refuses what they share.**
`joinProducts` throws a `SlotConflict` on an address two routes serve
(a parameter counts by its place, not its name), and on a left bar
entry, a session tab, a tool, a settings section, or an agent kind
named twice. It throws one too on a new-org page the product does not
serve, and on a chip's foot entry no page serves. The app stops before
anything renders, so a product never shadows a platform screen in
silence.

**The order is the platform's, but for the agents and the examples.**
Routes, left bar entries, tabs, and settings list the platform's first.
The product's agents come first, so its first is the composer's
default, and its examples replace the platform's where it gives them.

**A screen reads the joined slot from the shell**, through a React
context, never by importing the product. The sign-in callback sits
outside the shell, so its route hands it the slot the same way. A test
hands a screen the slot it needs, and no page imports the module that
imports it.

**What a product names at run time is held to the shell's pages.** A
pick's landing and a sign-in's page are taken only when they name an
address on this site that a route serves; otherwise the pick opens home,
and the sign-in opens home in the place named. A sign-in's place is
taken only when it is one of the person's own. A product's read that
fails, or names no place, leaves the only place or the picker, as with
no product.

## Consequences

- There is no route that lists agent kinds, so the slot names them. A
  kind the slot does not name can still run; it is not offered on Home.
- A left bar entry's count is a hook, called on every render of its
  entry, so it reads through the query cache like any screen.
- The settings sections are entries of the slot with their own routes,
  so a product's section sits beside the platform's, and the search
  finds both.
- The chip and a sign-in's last step are the engine's files, which the
  platform edits to read the slot
  ([ADR 2064](2064-the-platform-wires-in-files-of-its-own-and-a-product-declares-its-namespaces.md)).
- The chip's places, notes, and landing are hooks and functions of the
  slot, so the slot never holds a person's places, and a note reads
  through the query cache like any screen.
- A product that needs another platform screen to change still changes
  the platform. The slot holds what a product adds, and the four parts
  of the shell it shapes, not a platform screen it replaces.
