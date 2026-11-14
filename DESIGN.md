---
name: SIMS
description: "Field Sheet records interface for calm, precise sevadar operations"
colors:
  paper: "oklch(0.975 0.005 262)"
  paper-2: "oklch(0.96 0.005 262)"
  surface: "oklch(0.995 0.002 262)"
  surface-2: "oklch(0.97 0.004 262)"
  field-paper: "#eef5f5"
  field-surface: "#ffffff"
  field-ink: "#1c3039"
  field-ink-soft: "#4e6873"
  field-rule: "#c9dadd"
  field-teal: "#2a7f88"
  field-teal-dark: "#174b57"
  field-teal-wash: "#e2f0f0"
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
  indigo-ring: "oklch(0.55 0.1 262 / 0.32)"
  action: "#2a7f88"
  action-hover: "#174b57"
  action-ink: "#ffffff"
  brand: "#56679f"
  brand-ink: "#ffffff"
  keep: "oklch(0.5 0.055 255)"
  keep-tint: "oklch(0.955 0.018 255)"
  keep-line: "oklch(0.82 0.04 255)"
  rotate: "oklch(0.6 0.07 75)"
  rotate-tint: "oklch(0.955 0.025 80)"
  rotate-line: "oklch(0.84 0.055 75)"
  newin: "oklch(0.52 0.055 160)"
  newin-tint: "oklch(0.955 0.02 160)"
  newin-line: "oklch(0.83 0.045 160)"
  discont: "oklch(0.54 0.085 25)"
  discont-tint: "oklch(0.955 0.025 25)"
  discont-line: "oklch(0.85 0.05 25)"
  gold: "oklch(0.68 0.11 75)"
  gold-ink: "oklch(0.22 0.05 75)"
  gold-700: "oklch(0.58 0.1 75)"
  gold-tint: "oklch(0.94 0.04 75)"
  gold-tint-ink: "oklch(0.4 0.08 70)"
  ok: "oklch(0.5 0.06 145)"
  ok-tint: "oklch(0.94 0.025 145)"
  warn: "oklch(0.68 0.11 75)"
  warn-tint: "oklch(0.94 0.04 75)"
  danger: "oklch(0.55 0.15 25)"
  danger-tint: "oklch(0.955 0.025 25)"
  field-ring: "#bfe0e1"
  sidebar: "oklch(0.24 0.03 262)"
  sidebar-accent: "oklch(0.3 0.03 262)"
  sidebar-accent-foreground: "white"
  sidebar-primary: "oklch(0.93 0.025 262)"
  sidebar-primary-foreground: "oklch(0.4 0.12 262)"
  sidebar-foreground: "oklch(0.85 0.015 262)"
  sidebar-ring: "oklch(0.48 0.11 262)"
  sidebar-border: "oklch(0.32 0.02 262 / 0.6)"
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
  action:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 500
    lineHeight: 1.5
    letterSpacing: "normal"
  compact:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "normal"
  card-title:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 500
    lineHeight: 1.35
    letterSpacing: "normal"
  chip:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "12.5px"
    fontWeight: 500
    lineHeight: 1.2
    letterSpacing: "normal"
  field-sheet-title:
    fontFamily: "Source Sans 3, system-ui, sans-serif"
    fontSize: "clamp(2.1rem, 3.2vw, 3rem)"
    fontWeight: 600
    lineHeight: 0.98
    letterSpacing: "-0.04em"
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
  id-card: "3.718% / 5.66%"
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
    rounded: "{rounded.lg}"
    padding: "8px 10px"
    height: "32px"
    typography: "{typography.action}"
  button-primary-hover:
    backgroundColor: "color-mix(in oklch, {colors.action} 80%, transparent)"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: "8px 10px"
    height: "32px"
    typography: "{typography.action}"
  button-ghost-hover:
    backgroundColor: "{colors.paper-2}"
    textColor: "{colors.ink}"
  button-legacy-soft:
    backgroundColor: "{colors.indigo-tint}"
    textColor: "{colors.indigo-700}"
    rounded: "{rounded.md}"
    padding: "9px 15px"
  input:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: "4px 10px"
    height: "32px"
    typography: "{typography.body}"
  card:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.xl}"
    padding: "16px"
    typography: "{typography.body}"
  badge:
    backgroundColor: "{colors.paper-2}"
    textColor: "{colors.ink-soft}"
    rounded: "{rounded.pill}"
    padding: "3px 10px"
    height: "22px"
    typography: "{typography.compact}"
  chip:
    backgroundColor: "{colors.paper-2}"
    textColor: "{colors.ink-soft}"
    rounded: "{rounded.sm}"
    padding: "5px 10px"
    typography: "{typography.chip}"
  nav-item:
    backgroundColor: "transparent"
    textColor: "{colors.sidebar-accent-foreground}"
    rounded: "9px"
    padding: "9px 12px"
  nav-item-active:
    backgroundColor: "{colors.sidebar-primary}"
    textColor: "{colors.sidebar-primary-foreground}"
    rounded: "9px"
    padding: "9px 12px"
  table-header:
    backgroundColor: "{colors.surface-2}"
    textColor: "{colors.ink-soft}"
    typography: "{typography.label}"
    padding: "11px 14px"
  field-sheet:
    backgroundColor: "{colors.field-paper}"
    textColor: "{colors.field-ink}"
    rounded: "0"
    padding: "0"
  field-sheet-title:
    backgroundColor: "{colors.field-paper}"
    textColor: "{colors.field-ink}"
    rounded: "0"
    padding: "18px 0 16px"
    typography: "{typography.field-sheet-title}"
---

# Design System: SIMS

## Overview

**Creative North Star: "The Field Sheet"**

SIMS is a calm working surface for people maintaining a defensible record of
centre service. The interface feels like an open count sheet: cool paper, graphite
ink, ruled groups and one clear teal action. It does not compete with the work or
turn operational data into dashboard theatre.

The visual system has two speeds. Daily registers and search surfaces are dense,
aligned and fast to scan. Occasional forms, imports and settings give labels and
records more room. The visual language stays consistent through tokens, focus
states and honest alignment rather than forcing every screen into one density.

**Key Characteristics:**

- Cool-cyan paper and white working surfaces
- Graphite information hierarchy with teal action and Field Sheet rules
- Border-first structure with restrained tinted elevation
- Source Sans 3 at readable volunteer-friendly sizes
- Tables and forms that preserve provenance, state and scope

## Colors

The palette is cool, near-neutral and operational. Teal carries action; indigo
supports navigation and selection; the rotation colours are semantic and reserved.

### Primary

- **Teal Action** (`colors.action`): Primary buttons, save actions and the Field
  Sheet rule. Generic primitive focus uses the indigo ring; Field Sheet controls
  use the pale `colors.field-ring`, while generic primitives such as `SelectTrigger`
  keep `--ring`. Section-register rows use the darker `colors.field-teal-dark` ring
  for contrast. The dark companion is used for hover and pressed emphasis.
- **Field Sheet Teal Wash** (`colors.field-teal-wash`): Closing action bands and
  light structural emphasis on the pilot surface.

### Secondary

- **Service Indigo** (`colors.indigo`): Selection, links, active tabs and small
  navigation accents. It is supporting colour, not the main call to action.
- **Indigo Wash** (`colors.indigo-tint`): Soft buttons, badges and selected states.
- **Brand Slate** (`colors.brand`): SIMS identity mark. Keep it quiet beside the
  record.

### Tertiary

- **Continuing Blue** (`colors.keep`, `colors.keep-tint`, `colors.keep-line`):
  Rotation decision to keep a person in place.
- **Rotating Ochre** (`colors.rotate`, `colors.rotate-tint`, `colors.rotate-line`):
  Rotation decision to move a person on.
- **Joining Green** (`colors.newin`, `colors.newin-tint`, `colors.newin-line`):
  New person joining a cycle.
- **Ending Clay** (`colors.discont`, `colors.discont-tint`, `colors.discont-line`):
  Discontinue and destructive intent.

### Legacy Semantic Aliases

- **Legacy Gold** (`colors.gold`, `colors.gold-tint`): Existing warning and
  rotation styling. Do not use for new primary actions.
- **Status Aliases** (`colors.ok`, `colors.warn`, `colors.danger`): Existing
  badge and verification classes. New status work should use an explicit semantic
  label and the reserved rotation palette where appropriate.

### Neutral

- **Cool Paper** (`colors.paper`): Global page ground.
- **Paper Shade** (`colors.paper-2`): Recessed search, filter and control tracks.
- **Surface** / **Surface Shade** (`colors.surface`, `colors.surface-2`): Working
  panels, popovers and sticky table headers.
- **Graphite Ink** (`colors.ink`): Primary record values and headings.
- **Soft Ink** (`colors.ink-soft`): Supporting labels and table body text.
- **Mute Ink** / **Faint Ink** (`colors.ink-mute`, `colors.ink-faint`): Existing
  low-emphasis tokens. Check contrast before using either for readable body copy.
- **Rules** (`colors.line`, `colors.line-soft`, `colors.line-strong`): Borders,
  separators and interactive strokes.
- **Sidebar Ground** (`colors.sidebar`): The single dark anchor in the shell.
- **Sidebar Foreground** (`colors.sidebar-foreground`): Current navigation text
  value; legacy `.nav-item` repeats it as a literal and should use the token when
  that class is migrated.
- **Field Sheet Focus Ring** (`colors.field-ring`): CSS variable for Field Sheet
  input and textarea focus. Section-register rows use `colors.field-teal-dark` for
  stronger contrast.

### Named Rules

**The Teal Action Rule.** Teal is for action and Field Sheet structural rules.
Generic primitive focus uses the indigo ring; do not use teal as a generic status
colour. Auth inputs retain existing teal focus treatment until that legacy surface
is migrated.

**The Rotation Palette Rule.** Keep, rotate, new-in and discontinue colours mean
specific roster decisions. Pair every colour with text, an icon or a shape.

**The Cool Ground Rule.** Resting surfaces remain cool and near-neutral. Do not add
warm background treatments or decorative gradients.

**The One-Off Blue Ban.** Existing `--blue` is a hard-coded waitlist detail value
and selected segmented-control highlight. Do not reference it or add siblings; move
those uses to named tokens when that legacy surface is migrated.

## Typography

**Display Font:** Source Sans 3 (with system-ui, -apple-system, Segoe UI, sans-serif)

**Body Font:** Source Sans 3 (with system-ui, sans-serif)

**Label/Mono Font:** No separate UI label family. Existing technical-code surfaces
may retain their established monospace exception.

**Character:** One open sans family carries the hierarchy through weight, size and
tracking. It keeps names, dates and counts readable on a centre laptop or phone.
The bundle currently loads Source Sans 3 at 400, 600 and 700. Browser font matching
uses the closest available loaded face for 500 action/card-title and 800 display/
headline requests until those cuts are bundled.

### Hierarchy

- **Display** (800, 30px, 1.1): Statistic values only; always tabular.
- **Headline** (800, 28px, 1.2): One general page title. Drops to 22px below 860px.
- **Field Sheet title** (600, `clamp(2.1rem, 3.2vw, 3rem)`, 0.98): Attendance
  title rail variant; it is deliberately lighter and larger than the general page
  headline.
- **Title** (700, 16px, 1.35): Standalone section headings.
- **Body** (400, 14px, 1.5): Prose and form values. Dense tables use 13.5px. Keep
  prose below 75ch and subtitles below 60ch.
- **Label** (700, 11.5px, 0.5px tracking, uppercase): Table headers and genuine
  section labels. Avoid decorative eyebrows.

### Named Rules

**The One-Family Rule.** Do not add a second general-purpose typeface.

**The Tabular Rule.** Counts, dates, identifiers and comparable numbers use
tabular numerals.

**The Eyebrow Budget Rule.** Use no more than one uppercase kicker on a screen,
and only when it identifies a real section family.

## Layout

The desktop shell is a two-column grid: a 248px sidebar and a flexible content
column. The sidebar can collapse to 68px. The topbar is 64px high; content scrolls
inside the main column rather than moving the shell.

Standard pages use a 1320px maximum width with `30px 36px 80px` padding. Wide
registers can use 1620px. At 860px and below, page padding becomes `16px 14px
60px`, headings reduce to 22px, and the sidebar becomes an off-canvas drawer up
to 82vw wide. The drawer always shows full labels and uses a 45% backdrop.

Tables stay tables on small screens. They scroll horizontally inside their card at
a 640px minimum width. Search and filter toolbars wrap; two-column form grids become
single-column below the surface-specific breakpoint.

The Field Sheet composition is an open title rail, grouped record form and history
ledger. It avoids equal metric grids, decorative hero blocks and nested cards.

## Elevation & Depth

SIMS is border-first. A surface should remain understandable when shadows are
removed. Working panels use a light tinted shadow only where the incumbent
component needs separation; popovers use the middle tier; the mobile drawer is the
only large lift. Shadows use cool indigo-tinted black, never neutral black.

### Shadow Vocabulary

- **Resting** (`--shadow-sm`): Cards, collapse control and selected segments.
- **Overlay** (`--shadow`): Search results, popovers and dropdowns.
- **Drawer** (`--shadow-lg`): Mobile sidebar only.
- **Card object** (`--id-card-shadow`): The profile's ID card faces only, a
  printed object lifted off the page: `0 1px 1px`, `0 2px 5px -1px` and
  `0 10px 22px -8px` in `oklch(0.3 0.02 262)` at 0.05, 0.08 and 0.18. A card
  that no longer works drops to the first two layers (`--id-card-shadow-flat`).
- **Legacy action glow:** Existing `.btn-primary:hover` uses a restrained teal glow;
  this is a legacy action exception, not a new elevation tier.
- **Focus ring** (`--indigo-ring`, `--field-ring` or section-register
  `--field-teal-dark`): Keyboard focus. Never remove the ring or replace it with
  `outline: none`.

### Named Rules

**The Two-Surface Ceiling Rule.** Use paper, surface and one overlay. Do not stack
resting cards inside cards.

**The Tinted Shadow Rule.** Keep elevation inside the cool palette. A neutral black
shadow reads as dirt on cool paper.

## Shapes

The form language is gently curved, not playful: 8px small controls, 10px standard
controls, 12px fields and 18px canonical cards. Pills are reserved for badges and
counts. Borders carry structure; coloured side stripes and heavy corner effects do
not.

The profile's ID card faces use the CR80 card corner, 3.18 mm, written as
`--id-card-radius: 3.718% / 5.66%` (`rounded.id-card`) so the corner stays circular
at any card size. It is for the card drawing only, not for controls.

The Field Sheet exception is intentionally flatter: its record panels have square
corners, no shadow and a thin rule. This makes the attendance surface read like a
sheet without changing product data or control behaviour.

## Components

New work uses the shadcn/base-ui primitives in `apps/frontend/src/components/ui`.
The older `.btn`, `.card`, `.badge`, `.tbl`, `.tabs` and `.seg` classes remain in
the stylesheet for existing surfaces and should be migrated, not extended.

### Buttons

- **Shape:** Gently curved, 10px legacy or 12px primitive radius.
- **Primary primitive:** Teal action fill, white text, 12px radius, 32px height and
  compact padding. The legacy `.btn-primary` uses the same action colour with a
  10px radius.
- **Ghost primitive:** Transparent, 12px radius, compact padding and a visible
  focus ring. The legacy `.btn-ghost` adds a strong rule.
- **Soft legacy:** Indigo wash with deep indigo text for secondary actions.
- **Hover / Focus:** Teal darkens on legacy Field Sheet actions; primitives retain
  a visible ring and a restrained fill change. Active state moves down 1px.
- **Disabled:** Reduced opacity and no pointer interaction.

### Status Badges

Badges are compact semantic labels: paper shade or tinted background, 1px rule when
needed, 20px pill radius and 12px semibold text. Status and rotation states change
colour and background while retaining the 600 weight.

### Filter Chips

Interactive filter chips use paper shade, a 1px rule, 8px radius, 12.5px medium
text and a pointer cursor. Selected chips use indigo wash, indigo border and 700
weight. Do not use interactive chips as a substitute for status badges.
There is no standalone chip primitive; existing `.chip` styling is legacy. New
filter controls should use a button primitive with this visual treatment, then
migrate legacy `.chip` usage without extending its global class.

### Cards / Containers

- **Corner Style:** 12px legacy card or 18px primitive card.
- **Background:** Surface against paper; Field Sheet panels use white against cool
  cyan paper.
- **Shadow Strategy:** One restrained resting tier, or none on Field Sheet panels.
- **Border:** 1px rule or primitive foreground ring.
- **Internal Padding:** 16px primitive spacing; 20px vertical and 22px horizontal
  on legacy card padding.

Canonical card titles use 500 weight; the 700 title role remains for standalone
section headings.

### Inputs / Fields

Inputs are transparent or near-white with a 1px strong rule, 12px radius and 32px
primitive height. Text is 16px on mobile to prevent focus zoom and 14px at desktop.
Attendance Field Sheet forms use 3px radius and taller 42-46px controls for touch
and scanning. Other form routes retain their own primitive or legacy radius. Focus
changes the border and adds a 3px ring. Invalid fields use destructive border, ring
and an explicit message. Disabled fields reduce opacity and block interaction.

### Navigation

The shell uses a dark 248px sidebar with 14px navigation labels, 11.5px section
labels and version text, 19px icons and 9px item corners. Hover uses the
sidebar accent. Active navigation uses a light indigo wash, deep indigo text,
heavier weight and a 3px marker. The topbar is a
64px translucent surface with a 10px blur and bottom rule. On mobile the sidebar is
an 82vw-or-less drawer with full labels and a dimmed backdrop.

### Data Table

The register is the signature component: sticky surface-shade header, uppercase
11.5px labels, 13.5px body rows, tabular numerals, 1px separators and a quiet
indigo-tint row hover. Rows with links or buttons must be keyboard reachable; do not
make a plain `<tr>` interactive without link/button semantics. On narrow screens the
table scrolls inside its containing card rather than breaking columns. The canonical
header uses `colors.ink-soft`; legacy `.tbl thead th` retains `colors.ink-mute` until
that class is migrated.

### Scroll Cue

A table that can scroll sideways sits in `ScrollCue`
(`apps/frontend/src/components/scroll-cue.tsx`): a `.scroll-cue` frame inside the
card and a `.scroll-cue__viewport` that scrolls. A soft 28px inset shade in
`oklch(0.3 0.02 262 / 0.42)` fades in on each edge that has more columns past it,
over the header and the rows alike, and fades out at the ends. No shade shows when
the table fits. Use it for every wide register instead of an unmarked
`overflow-x: auto`. A column pinned with `position: sticky` (the Waiting approvals
Decision column) takes `z-index: 4`, above the shade, so the shade never dims it.

### ID Card Face

The profile's card drawing. Each face is its own card: card-stock white
(`colors.field-surface`), a 1px edge in `oklch(0.3 0.02 262 / 0.14)`, the CR80
radius and the card-object shadow. Every position comes from `draw_card` in
`apps/backend/app/services/id_card_paper_pdf.py`; do not add content to a face.
A card that no longer works keeps its surface but greys its print.

- **QR box:** while covered it is the Show QR code button. Once shown, nothing
  sits on the code; Hide QR code is a 13px text button on the caption line under
  the QR column. A card that was never printed shows a grey Not printed box with
  nothing to press. A failure shows Try again in the danger tone.
- **Labels:** 13px or larger; a small box uses the short word (Show, Loading).
- **Motion:** the code resolves from `blur(6px)` to sharp in 360ms on
  `--id-card-ease: cubic-bezier(0.16, 1, 0.3, 1)`; under reduced motion it is
  instant.

### Field Sheet

The Field Sheet uses cool paper, graphite records, a thin teal title rule and a
teal-wash closing band. Its title rail is open rather than boxed; its entry and
history groups are flat white panels. Date context appears first, the primary save
action follows the final field, and export controls remain reachable on mobile.

## Do's and Don'ts

### Do:

- **Do** make state, provenance and centre scope visible beside the record.
- **Do** use the UI primitives for new work and preserve their focus and disabled
  behaviour.
- **Do** use tabular numerals wherever values are compared.
- **Do** check muted tokens before reuse, and use `ink-soft` for body-level text.
  Measured on surface, paper and field paper: `ink-mute` is 5.88:1, 5.56:1 and
  5.41:1; `ink-faint` is 5.43:1, 5.14:1 and 4.99:1. On the sidebar ground the section
  labels are 8.26:1, the version text 7.71:1 and the build suffix 5.33:1. All pass
  4.5:1.
- **Do** provide labels or icons alongside every status colour.
- **Do** honour `prefers-reduced-motion` for shell, drawer and fade transitions.
- **Do** keep primary actions visible in the first common desktop viewport.

### Don't:

- **Don't** use government-database chrome, cryptic codes or constraint-name errors.
- **Don't** add consumer SaaS dashboard theatre, decorative metric grids or
  marketing copy inside operational screens.
- **Don't** add gradients, glassmorphism or warm resting backgrounds.
- **Don't** nest a card inside another resting card.
- **Don't** use a coloured border stripe as decoration. Structural Field Sheet rules,
  the active sidebar marker and existing rotation decision bands are sanctioned
  semantic exceptions; do not add new decorative stripes.
- **Don't** remove focus treatment or rely on hover-only controls.
- **Don't** extend legacy prototype classes when a primitive can be restyled.
- **Don't** load fonts from remote CSS. Source Sans 3 is bundled for LAN-first use.
