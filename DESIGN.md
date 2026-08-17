---
name: SIMS
description: Sevadar Information Management System — teal actions, cool-cyan surfaces, graphite records-first admin UI
rollout: "The Field Sheet is the system-wide visual language; remaining legacy markup uses shared tokens and primitives."
colors:
  paper: "oklch(0.975 0.005 262)"
  paper-2: "oklch(0.96 0.005 262)"
  surface: "oklch(0.995 0.002 262)"
  surface-2: "oklch(0.97 0.004 262)"
  ink: "oklch(0.24 0.015 262)"
  ink-soft: "oklch(0.4 0.015 262)"
  ink-mute: "oklch(0.5 0.02 262)"
  ink-faint: "oklch(0.52 0.012 262)"
  line: "oklch(0.9 0.008 262)"
  line-soft: "oklch(0.94 0.006 262)"
  line-strong: "oklch(0.85 0.01 262)"
  indigo: "oklch(0.48 0.11 262)"
  indigo-700: "oklch(0.4 0.12 262)"
  indigo-tint: "oklch(0.93 0.025 262)"
  indigo-tint2: "oklch(0.97 0.012 262)"
  gold: "oklch(0.68 0.11 75)"
  gold-ink: "oklch(0.22 0.05 75)"
  gold-700: "oklch(0.58 0.1 75)"
  gold-tint: "oklch(0.94 0.04 75)"
  gold-tint-ink: "oklch(0.4 0.08 70)"
  action: "#2a7f88"
  action-hover: "#174b57"
  action-ink: "#ffffff"
  brand: "#56679f"
  brand-ink: "#ffffff"
  sidebar: "oklch(0.24 0.03 262)"
  sidebar-accent: "oklch(0.3 0.03 262)"
  sidebar-primary: "oklch(0.93 0.025 262)"
  keep: "oklch(0.5 0.055 255)"
  rotate: "oklch(0.6 0.07 75)"
  newin: "oklch(0.52 0.055 160)"
  discont: "oklch(0.54 0.085 25)"
typography:
  display:
    fontFamily: "Source Sans 3, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "30px"
    fontWeight: 800
    lineHeight: 1.1
    letterSpacing: "-1px"
    fontFeature: "tabular-nums"
  headline:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 800
    lineHeight: 1.2
    letterSpacing: "-0.5px"
  title:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 700
    lineHeight: 1.35
    letterSpacing: "-0.2px"
  body:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "normal"
  label:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "11.5px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.5px"
rounded:
  sm: "8px"
  md: "10px"
  lg: "12px"
  xl: "18px"
  pill: "20px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "14px"
  lg: "20px"
  xl: "26px"
  page: "30px 36px 80px"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.action-ink}"
    rounded: "{rounded.md}"
    padding: "8px 10px"
    height: "32px"
    fontWeight: 500
  button-primary-hover:
    backgroundColor: "{colors.action-hover}"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink-soft}"
    rounded: "{rounded.md}"
    padding: "9px 15px"
  button-ghost-hover:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
  button-soft:
    backgroundColor: "{colors.indigo-tint}"
    textColor: "{colors.indigo-700}"
    rounded: "{rounded.md}"
    padding: "9px 15px"
  card:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: "20px 22px"
  input:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: "4px 10px"
    height: "32px"
  badge-indigo:
    backgroundColor: "{colors.indigo-tint}"
    textColor: "{colors.indigo-700}"
    rounded: "{rounded.pill}"
    padding: "3px 10px"
    height: "22px"
  nav-item:
    backgroundColor: "transparent"
    textColor: "oklch(0.85 0.015 262)"
    rounded: "9px"
    padding: "9px 12px"
  nav-item-active:
    backgroundColor: "{colors.sidebar-primary}"
    textColor: "{colors.indigo-700}"
  table-header:
    backgroundColor: "{colors.surface-2}"
    textColor: "{colors.ink-mute}"
    typography: "{typography.label}"
    padding: "11px 14px"
---

# Design System: SIMS

## 1. Overview

### Current rollout

`Sangat Attendance`, the Sevadar register and the Sevadar profile established **The
Field Sheet**: an open cool-cyan register with graphite ink, teal rules, grouped
record fields and restrained closing action bands. This is now the system-wide visual
language, including navigation, authentication, creation forms, reports and settings.
The app remains built for a coordinator or administrator recording and checking centre
data, not for a live event control room. Existing field, table and profile values
remain product data and must not be renamed during visual work.

The pilot's direction contract is recorded in `apps/frontend/src/app/layout.tsx`.
Seed key: `14e5118e`. The frontend can adopt this world screen by screen; the old
Ledger description below remains the incumbent reference for surfaces not yet
migrated.

The earlier Ledger, coral-action and ultramarine/lilac palettes were draft options,
not binding product decisions. The current pilot uses graphite for information,
cool cyan for structure, teal for action and no warm accent in its visual world.
Legacy rotation colours remain only where existing status meaning requires them.

**Legacy Visual Reference: "The Ledger"**

The former SIMS direction looked like a well-kept book of record. Cool slate, dark
ink, ruled lines, warm gold for primary actions and muted indigo for selection. This
remains evidence for migrated surfaces, not authority for the replacement world. The token vocabulary
says this outright — `paper`, `ink`, `line`, `surface` — and the whole system
follows from it. A ledger is not decorated. It is ruled, aligned and legible, and
it earns trust by being the same on every page.

The register is product: design serves the work. Structure comes from 1px lines
and honest alignment, not from cards floating on shadows. Colour is spent almost
entirely on state and consequence. The one theatrical element in the whole system
is the dark indigo sidebar, and it earns its weight by being the only fixed point
on the screen — the paper scrolls past it.

Density is deliberate and uneven. Screens people live in daily — attendance,
rotation, sevadar search — run tight: 13.5px table rows, tabular numerals, 32–34px
control heights. Screens people touch rarely — profile creation, imports,
settings — open up. This is not inconsistency; it is the system reading its own
usage. What this system rejects, in its own words: legacy government database
chrome, consumer SaaS dashboard theatre, corporate branding placed above the task,
and the generic AI admin panel with its identical card grids and uppercase eyebrows.

**Key Characteristics of the Pilot:**

- Cool cyan paper, graphite ink and white working surfaces
- Teal is reserved for primary actions, focus and structural rules
- No orange, red or warm accent in resting pilot surfaces
- Border-first structure; shadows are barely there by design
- Tabular numerals everywhere a number can be compared
- An open masthead instead of a dominant hero block
- Light theme only, on purpose

## 2. Colors

A cool-cyan ground carrying graphite ink, with teal for primary actions and focus,
white for working surfaces, and a four-colour action palette that exists solely for
rotation decisions. No warm accent owns the pilot.

### Primary

- **Teal Action** (`colors.action`): Primary buttons, save actions and focus. It stays
  distinct from legacy warning and destructive hues.
- **Cool Cyan Wash** (`colors.indigo-tint`): Working surfaces, soft controls and
  active table states. It carries structure without competing with action.
- **Brand Slate** (`colors.brand`): SIMS mark and identity accent. It stays quiet so
  the task remains more prominent than branding.
- **Graphite Ink** (`colors.ink`): Primary information text and record values.
- **Indigo Deep** (`colors.indigo-700`): Text on tinted indigo surfaces, and the
  hover or active text state. Never a primary action fill.
- **Indigo Wash** (`colors.indigo-tint`): Soft button fills and indigo badges.
- **Indigo Breath** (`colors.indigo-tint2`): Table row hover, and nothing else.
  It is one step off the paper — that is the point.

### Secondary

The **rotation action palette** is the semantic colour subsystem for operator
decisions, and it maps to four decisions an operator makes about a sevadar in a
rotation cycle. Legacy `--ok`, `--warn` and `--danger` aliases remain for existing
status classes; do not add new uses of those aliases.

- **Continuing Blue** (`colors.keep`): keep in place.
- **Rotating Ochre** (`colors.rotate`): move on.
- **Joining Green** (`colors.newin`): new in this cycle.
- **Ending Clay** (`colors.discont`): discontinue. Also serves as the destructive
  colour across the app.

### Neutral

- **Cool Slate** (`colors.paper`): The page ground. Everything sits on it.
- **Paper Shade** (`colors.paper-2`): Recessed fills — search bar, segmented
  control track, progress track, icon-button hover.
- **Surface** (`colors.surface`) / **Surface Shade** (`colors.surface-2`): Card
  and popover grounds, and the sticky table header. Lighter than the page, not
  darker — surfaces rise toward white, they do not sink into grey.
- **Ink** (`colors.ink`): All primary text. 13.5:1 on paper.
- **Ink Soft** (`colors.ink-soft`): Table body text and secondary labels. 7.1:1.
- **Ink Mute** (`colors.ink-mute`) and **Ink Faint** (`colors.ink-faint`):
  Currently used for subtitles, helper text, table header labels and placeholders.
  **Both fail WCAG AA at body sizes** (3.6:1 and 2.26:1 on paper). See Do's and
  Don'ts; treat these as non-text tokens until corrected.
- **Line** / **Line Soft** / **Line Strong**: The ruling. `line` for card and
  section borders, `line-soft` for table row separators, `line-strong` for input
  strokes and anything that must read as interactive.
- **Sidebar Ground** (`colors.sidebar`): The dark anchor. Paired with
  `sidebar-accent` for hover and `sidebar-primary` for the active item.

### Named Rules

**The Field Sheet Rule.** Teal is the primary action and structural accent. Cool cyan
is its working-surface companion. No orange, red or warm accent enters resting pilot
surfaces. If a new state needs distinguishing, it uses weight, an icon, or a member
of the legacy rotation palette.

**The Rotation Palette Is Reserved.** The four action colours mean rotation
decisions and destructive intent. Using Rotating Ochre for a general warning or
Joining Green for a generic success drains the one place in this app where colour
carries real meaning.

**The Cool-Ground, Graphite-Ink Rule.** Backgrounds, lines and surfaces stay cool and
near-neutral. Teal carries action and focus. Do not add warm tints to resting surfaces
or use action colour as a status shortcut.

**The One-Off Ban.** `--blue: lab(36.54 6.99578 -30.5663)` in `globals.css` is a
single hard-coded value outside the system, used only for the waitlist detail header
band and selected segmented control. It is a defect, not a token. Do not reference
it and do not add siblings to it.

## 3. Typography

**Display Font:** Source Sans 3 (with system-ui, -apple-system, Segoe UI, sans-serif)
**Body Font:** Source Sans 3 — the same family, differentiated by weight
**Label/Mono Font:** None for labels. Technical codes in handoff and settings
surfaces may use the existing monospace exception. Numeric alignment is handled by
`font-variant-numeric: tabular-nums`, not by a mono family.

**Character:** One sans across the entire system, carrying its hierarchy in weight
(400 / 500 / 600 / 700 / 800) and negative tracking rather than in contrast between
families. Source Sans 3 has open shapes and clear numerals at laptop and phone sizes,
which suits a centre hall where space and attention are limited. It is deliberately
not a personality face.

### Hierarchy

- **Display** (800, 30px, tracking -1px, tabular): Statistic values only. The one
  place a number is allowed to be loud.
- **Headline** (800, 28px → 22px below 860px, tracking -0.5px): Page titles. One
  per screen.
- **Title** (700, 16px, tracking -0.2px): Section and card headings.
- **Body** (400, 13.5–14.5px, line-height 1.5): Prose, form values, table cells.
  Subtitles capped at 60ch; general prose must not exceed 75ch.
- **Label** (700, 11.5–12px, tracking 0.5–0.8px, uppercase): Table column headers
  and the section eyebrow.

### Named Rules

**The One-Family Rule.** Source Sans 3 only for general UI. Do not introduce a second
family for headings or ordinary identifiers. Existing technical-code surfaces may
retain their monospace exception.

**The Tabular Rule.** Any number a person might compare down a column — counts,
dates, identifiers, cycle numbers, statistics — carries tabular numerals.
Proportional figures in a table are a bug.

**The Eyebrow Budget.** The uppercase `.eyebrow` kicker currently appears on most
page headers. That is the AI-scaffold pattern by definition. Cap it at one per
screen where it identifies a genuine section family, and prefer none. The page
title already says where you are.

## 4. Elevation

Border-first. Structure is carried by 1px lines in `line`, `line-soft` and
`line-strong`; shadow is a whisper on top of that, never the mechanism. All three
shadow tiers are indigo-tinted at very low alpha (0.05–0.14) rather than neutral
black, so a lifted surface stays inside the palette instead of dropping a grey
smudge on cool slate.

The audit test: if you remove every shadow from a screen and the layout still reads
correctly, the elevation is right. If it collapses, the borders were doing too
little.

### Shadow Vocabulary

- **shadow-sm** (`0 1px 2px oklch(0.3 0.02 262 / 0.06), 0 1px 3px oklch(0.3 0.02
  262 / 0.05)`): Resting cards, the sidebar collapse button, the selected segment
  of a segmented control. Almost imperceptible, and meant to be.
- **shadow** (`0 2px 4px oklch(0.3 0.02 262 / 0.05), 0 6px 16px oklch(0.3 0.02 262
  / 0.08)`): Popovers, dropdowns, anything that overlays content in place.
- **shadow-lg** (`0 12px 32px oklch(0.3 0.02 262 / 0.14), 0 4px 8px oklch(0.3 0.02
  262 / 0.06)`): The mobile sidebar drawer only — the single surface that fully
  covers the page.

### Named Rules

**The Tinted Shadow Rule.** Named elevation tiers use `oklch(0.3 0.02 262 / α)`.
The primary button uses a restrained teal shadow. Never use
`rgba(0,0,0,α)`. A neutral black shadow on cool slate reads as dirt.

**The Two-Surface Ceiling.** Paper, then surface, then an overlay. There is no
third resting elevation. Nested cards are prohibited outright.

## 5. Components

**Canonical: the shadcn / base-ui components in `apps/frontend/src/components/ui`.** The ~40
hand-rolled classes in `globals.css` (`.btn`, `.card`, `.badge`, `.tbl`, `.chip`,
`.seg`, `.tabs`) are a ported prototype and are **legacy**. They carry the approved
visual language but not the focus, ARIA and disabled behaviour the primitives
provide. New work uses the primitives; the legacy classes are restyling targets,
not building blocks. Where the two disagree on a value, the specification below
records the primitive's behaviour and notes the legacy value.

### Buttons

- **Shape:** Gently curved (`rounded.lg`, 12px on the primitive; the legacy `.btn`
  uses 10px).
- **Primary:** Warm Gold ground, Gold Ink text, 500 weight, 32px height and 10px
  horizontal padding on the primitive. Hover reduces the primary fill to 80% opacity.
- **Ghost:** Transparent on a `line-strong` stroke, Ink Soft text. Hover fills to
  surface and darkens the border toward Ink Faint.
- **Soft:** Indigo Wash ground, Indigo Deep text. For secondary actions that still
  belong to the accent family.
- **Focus:** A 3px `ring` at 50% indigo alpha plus a border shift. Never removed,
  never replaced with an outline-none.
- **Active:** 1px downward translate. The only tactile flourish in the system.
- **Disabled:** 50% opacity, pointer events off.

### Chips

- **Style:** Paper Shade ground, 1px `line` border, 8px radius, 12.5px/500 text,
  Ink Soft. Leading icon at 13px in Ink Mute.
- **State:** Selected fills to Indigo Wash with an Indigo border and 700 weight.
  The weight change carries the state as much as the colour does.

### Cards / Containers

- **Corner Style:** 12px (`rounded.lg`).
- **Background:** Surface, one step lighter than the page.
- **Shadow Strategy:** `shadow-sm` at rest. See Elevation.
- **Border:** 1px `line`, always. The border is the structure; the shadow is not.
- **Internal Padding:** 20px vertical, 22px horizontal.

### Inputs / Fields

- **Style:** Transparent ground on a 1px `line-strong` stroke, 12px radius, 32px
  tall, 14px text (16px on mobile to defeat iOS zoom-on-focus).
- **Focus:** Border shifts to `ring` and a 3px indigo ring at 50% alpha appears.
  The search bar variant additionally lifts its ground from Paper Shade to Surface.
- **Error:** `aria-invalid` drives a destructive border and a 3px destructive ring
  at 20% alpha. Colour is never the only signal — the field needs its message.
- **Disabled:** 50% opacity, input ground at 50%, cursor not-allowed.

### Navigation

- **Sidebar:** 248px expanded, 68px collapsed, animated over 220ms on a standard
  ease. Dark indigo ground, section labels in uppercase 10.5px, items at 14px/500
  with a 19px leading icon.
- **States:** Hover fills to `sidebar-accent`. Active fills to `sidebar-primary`,
  goes 600 weight, `sidebar-primary-foreground` text, and grows a 3px rounded
  marker on the left edge.
- **Mobile (≤860px):** The sidebar leaves the grid and becomes an off-canvas
  drawer at 82vw max, over a 45% black backdrop, sliding in over 260ms. Labels
  always show in the drawer regardless of the desktop collapse state.
- **Topbar:** 64px, translucent surface at 85% with a 10px backdrop blur, 1px
  bottom rule. Legacy globals use this as their only backdrop-filter; base-ui modal
  overlays may use their own supported backdrop blur.
- **Tabs:** 14px/600 Ink Mute on a 1px bottom rule; the active tab takes Indigo
  Deep text and a 2px Indigo underline.

### Data Table (signature component)

The densest and most-used surface in SIMS, and the one that most defines it.

- Sticky header on Surface Shade: 11.5px uppercase label text, 0.5px tracking,
  1px `line` bottom rule.
- Body rows: 13.5px, 12px×14px cells, Ink Soft text, `line-soft` separators.
- Row hover: Indigo Breath — one step off paper, no border change, no lift.
- Rows are clickable and must therefore be reachable and activatable by keyboard.
- Below 860px the table scrolls horizontally inside its card at a 640px minimum
  width rather than reflowing. The card takes `overflow-x: auto`.

## 6. Do's and Don'ts

### Do:

- **Do** fix the two AA failures before shipping. `ink-mute` measures **3.60:1**
  on paper and `ink-faint` **2.26:1**; both are used for readable text (subtitles,
  helper copy, table headers, placeholders, empty states). PRODUCT.md commits to
  WCAG 2.2 AA. Move body-level uses to `ink-soft` (7.1:1) and darken `ink-mute`
  to at least L 0.55 before reusing it for text.
- **Do** darken the sidebar `nav-label` (3.75:1 on the sidebar ground) or accept
  it only as a non-text divider.
- **Do** carry every status with a label or icon as well as its colour. The
  rotation palette is the system's only colour language and roughly 1 in 12 men
  cannot separate Rotating Ochre from Joining Green reliably.
- **Do** use tabular numerals on every comparable number.
- **Do** keep the accent under roughly 10% of any screen. If a screen has three
  indigo buttons, two of them are the wrong variant.
- **Do** give every animation a `prefers-reduced-motion: reduce` alternative. The
  sidebar transition, the drawer slide and `.fade-in` currently have none.
- **Do** design new surfaces with the shadcn primitives in
  `apps/frontend/src/components/ui`.
- **Do** test heading copy at 860px and below. The headline drops 28px → 22px
  there; long sevadar and centre names are the overflow risk.

### Don't:

- **Don't** build it to look like a **legacy government database UI** — grey
  chrome, cramped forms, cryptic codes, stacked modals, errors that surface a
  constraint name. That is the bar to clear, not to match.
- **Don't** build it to look like a **consumer SaaS dashboard** — gradient hero
  metrics, celebratory empty states, marketing copy inside the product, tour
  popovers. Nothing here is being sold.
- **Don't** allow **corporate or branded heaviness** — logo-forward layouts,
  colour-drenched surfaces, organisational identity placed above the task.
- **Don't** produce a **generic AI-generated admin panel** — identical card grids,
  an uppercase tracked eyebrow above every section, a decorative icon on every
  heading, three-column feature rows.
- **Don't** nest a card inside a card. Ever.
- **Don't** use `border-left` or `border-right` above 1px as a coloured accent
  stripe. The sidebar active marker is a positioned pseudo-element and is the sole
  sanctioned exception.
- **Don't** use gradient text, `background-clip: text`, or glassmorphism. The
  topbar's backdrop blur is the one permitted blur in the system.
- **Don't** add a second font family for general UI, a second accent hue, or a
  fourth resting elevation.
- **Don't** write `rgba(0,0,0,α)` shadows. Tinted indigo only.
- **Don't** add dark-mode utilities. The system is light-only by decision; the
  `dark:` classes currently scattered through seven files are dead code, since no
  `.dark` token block exists.
- **Don't** load fonts through a remote CSS `@import`. It blocks render on a
  LAN-hosted, sometimes-offline deployment where the request may simply hang.
  Source Sans 3 is bundled locally through Fontsource.
- **Don't** extend the legacy prototype classes. Restyle the primitives instead.

### Anti-pattern tests

- If a screen still reads correctly with every shadow removed, elevation is right.
- If you can't name what a colour means without a legend, it shouldn't be coloured.
- If more than one uppercase eyebrow appears on a page, delete all but one.
- If a heading wraps to three lines at 860px, the copy is too long — not the type
  scale too large.

## 7. Field Sheet System

- **Scene:** a centre laptop after satsang, with a count sheet beside it and no
  requirement for live-event monitoring.
- **Colour:** `#eef5f5` cool-cyan paper for the page, `#ffffff` for working surfaces,
  `#1c3039` graphite ink, `#2a7f88` teal for action and focus, and `#e2f0f0` for
  the form's closing band. No orange, red or warm accent appears in pilot surfaces.
- **Composition:** one title rail, one grouped entry form, then one history ledger;
  no dashboard metrics, decorative hero, or equal card grid.
- **Header:** use an open masthead with a thin teal rule and moderate title weight;
  reserve teal for action and focus so the first glance feels calm rather than urgent.
- **Type:** self-hosted Source Sans 3 at 400, 600 and 700; large title only to
  establish the surface, tabular numerals for counts, readable labels at 12px or
  above.
- **Controls:** square 3px corners, 44–46px inputs, visible teal focus ring,
  keyboard-focusable horizontal table region on narrow screens.
- **States:** labels and text carry meaning with colour; empty, loading, saving,
  export and edit states remain explicit.
- **Responsive rule:** desktop groups related record fields in columns;
  mobile stacks those groups and keeps export controls reachable without horizontal
  page overflow.
- **First viewport:** keep primary Record attendance action visible in a common
  desktop viewport without avoidable scrolling; reduce spacing before reducing input
  size or hiding content.
- **Entry order:** Date is the first form context and aligns with the form's left
  edge. Keep Save after the final field so completion order matches visual order.
