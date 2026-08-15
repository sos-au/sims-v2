# Product

## Register

product

## Users

Two groups, often the same people wearing different hats.

**Centre coordinators** run seva operations at a centre. They register and verify
sevadars, run rotation cycles, work the waitlist and check people in at events.
Context is a laptop in a hall, sometimes with a queue in front of them, sometimes
on a phone. Many are older volunteers. None of them chose this software or trained
on it; several use it a handful of times a month and forget the flows in between.

**Desk-based administrators** maintain the records the coordinators depend on:
member and family profiles, addresses, documents, certificates, ID cards, roles and
reference data, imports and reports. Their context is unhurried and accuracy-driven.
They are the ones who notice when a record is wrong, and the ones who have to fix it.

The job in both cases is the same: keep an accurate, defensible record of who serves
where, and make the next operational decision from it without leaving the tool.

## Product Purpose

SIMS is the system of record for sevadar management at Radha Soami Satsang Beas
centres — members and families, sevadar lifecycle, seva areas and assignments,
attendance and QR check-in, waitlist, rotation rosters, documents and ID cards,
reports and audit history.

It replaces a v1 system and must reach parity with it before adding to it. It runs
locally at a centre (Docker, SQLite, LAN) as often as it runs hosted, so it has to
work on a modest laptop over a local network with no assumption of connectivity or
external services.

Success is unglamorous: a coordinator completes intake, rotation or check-in
without asking anyone for help, and the resulting record survives an audit six
months later.

## Brand Personality

Calm, precise, plain-spoken.

Calm because the interface is a tool for volunteer service, not a product competing
for attention — it should be the least interesting thing on the screen. Precise
because the specs are built around provenance, audit and evidence; a record's state
and origin must always be legible, never inferred. Plain-spoken because the people
using it are volunteers, not operators of enterprise software: no jargon, no codes
without labels, errors that say what to do next.

**A tension to resolve per surface, not to average away.** Density and speed matter
on the screens people live in daily — attendance intake, rotation, sevadar search —
and comfort matters on the screens they touch rarely — profile creation, imports,
settings. Design each surface for its actual frequency of use. Do not apply one
uniform density to both; the result would be too cramped for the occasional user
and too slow for the daily one.

## Anti-references

- **Legacy government database UI.** Grey chrome, cramped forms, cryptic codes,
  stacked modals, error messages that report a constraint name. The bar SIMS has
  to clear, not match.
- **Consumer SaaS dashboard.** Gradient hero metrics, celebratory empty states,
  marketing copy inside the product, tour popovers. Nothing here is being sold.
- **Corporate or branded heaviness.** Logo-forward layouts, colour-drenched
  surfaces, organisational identity placed above the task.
- **Generic AI-generated admin panel.** Identical card grids, an uppercase tracked
  eyebrow above every section, decorative icons on every heading, three-column
  feature rows. Template output with no point of view.

## Design Principles

1. **The record is the product.** State, provenance and scope are visible on the
   surface, not buried in a detail view or a log. If a value came from an import,
   a legacy ID or a retrospective entry, the screen says so.
2. **Design for frequency, not for uniformity.** Daily screens earn density and
   keyboard speed. Rare screens earn breathing room and guidance. One system, two
   speeds.
3. **Explainable to a volunteer.** If a label, state or error can't be understood
   by someone who last used SIMS three weeks ago, it's wrong — regardless of how
   accurate it is.
4. **Quiet by default; emphasis is a budget.** Colour, weight and motion are spent
   on consequence — destructive actions, blocked states, things that need a
   decision. Everything else recedes.
5. **Works where it's actually used.** A centre laptop over LAN, offline-leaning,
   mid-event, on mixed screen sizes. Performance and responsive behaviour are
   correctness, not polish.

## Accessibility & Inclusion

Target: **WCAG 2.2 AA**.

- Body text ≥4.5:1 against its background; large text ≥3:1. Placeholder and helper
  text held to the same 4.5:1, not left at a muted default.
- Keyboard-complete: every flow, including tables, dialogs and check-in, operable
  without a pointer. Visible focus everywhere.
- `prefers-reduced-motion` honoured on every animation.
- Status must never be carried by colour alone — the rotation action palette
  (keep / rotate / new-in / discontinue) needs a label or shape alongside the hue.
- Older users are a primary group, not an edge case: generous hit targets, no
  reliance on hover-only affordances, no sub-13px type for content.
