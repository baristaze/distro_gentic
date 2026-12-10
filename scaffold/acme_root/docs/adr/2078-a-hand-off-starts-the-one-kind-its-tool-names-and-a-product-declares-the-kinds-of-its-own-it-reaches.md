# ADR 2078: A hand-off starts the one kind its tool names, and a product declares the kinds of its own it reaches

**Status**: accepted (2026-12-10)

## Context

A hand-off starts a session of another kind, a root of its own tree,
with a self-contained objective. The engine makes that session in the
handing session's org, under the principal its calls run under, names
where it came from, and waits for its person to confirm it. The
platform shipped one hand-off, to its software engineer, in the
`handoff` toolset that the platform assistant and the planner name.

A product adds kinds of its own through its slot, leads among them: a
kind that carries a change through the sub-agents it starts. A kind of
the product's that only reads finds what should change, and had no way
to hand that work to the product's lead. A person had to carry its
words from one session to the other.

The hand-off's target could be a field of its input, checked against a
list the kind holds. The model would then name the kind, and every
check of that list would sit in the tool's run.

## Decision

**A hand-off tool starts one kind, the one its name says.** The tool
that hands work to a kind is `hand_off_to_<kind>`. Its input is a title
and an objective, never a kind or an org, so the model reaches only the
kind the tool names, in the org of the session that calls it. The
software engineer's is `hand_off_to_software_engineer`, and its
definition is unchanged.

**A kind names, in its toolsets, the kinds it may hand work to.** Each
hand-off to a kind of a product's own is a toolset of its own,
`handoff_to_<kind>`, which holds that one tool. A kind that names it
may hand an objective to that kind. A call to a hand-off its toolsets
do not name is to a tool it does not hold, and is refused as one.

**A product declares the kinds of its own a hand-off may start.** Its
slot names them (`ProductKinds.handoffs`). The root builds each one's
tool over the agents manager, and its toolset joins those the product's
kinds may name. A name that is no agent kind of the product's own is
refused at boot, and so is one whose latest version a person may not
start, since its person confirms the session a hand-off makes. A
product's own toolset under a hand-off's name is refused too.

## Consequences

- A product's lead takes an objective as the software engineer does,
  and no platform file names it.
- A kind that reads and hands off gains one tool by it, of the spawn
  class. Every other tool it holds is as it was. A kind the platform
  holds to reading alone, such as the ops analyst, still refuses it.
- A hand-off to one of the platform's own kinds stays the platform's to
  ship: a product's slot names none of them.
- The portal shows any `hand_off_to_<kind>` call as a hand-off to that
  kind. A product's part of the portal's slot may give its line.
