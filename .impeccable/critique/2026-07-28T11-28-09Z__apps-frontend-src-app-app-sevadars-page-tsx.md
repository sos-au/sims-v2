---
target: sevadars list page
total_score: 18
max_score: 40
na_heuristics: 
p0_count: 1
p1_count: 4
timestamp: 2026-07-28T11-28-09Z
slug: apps-frontend-src-app-app-sevadars-page-tsx
---
Method: dual-agent (A: design review · B: detector + browser evidence), isolated and parallel. Browser automation unavailable to both (Chrome extension not connected; detect.mjs URL scanning needs Puppeteer, not installed). No overlay produced, no rendered-DOM scan. Findings derive from source, computed OKLCH token resolution, and live backend queries.

## Design Health Score

| # | Heuristic | Score | Key issue |
|---|---|---|---|
| 1 | Visibility of system status | 2 | isFetching only renders inside <Pagination>, which returns null under 50 results — refetches silent while stale rows stay on screen |
| 2 | Match system / real world | 3 | Role vocabulary excellent; undercut by raw UUID under every name and unexplained Initiated/Verified |
| 3 | User control and freedom | 1 | Seven filters in useState, nothing in URL, no clear-all, Back resets everything |
| 4 | Consistency and standards | 2 | Four filter idioms in one row; seva-area select hand-rolled, misses active treatment its neighbours get |
| 5 | Error prevention | 2 | Two same-named sevadars distinguished only by UUID fragment, gender letter, phone |
| 6 | Recognition over recall | 2 | Sticky table header defeated by overflow:hidden on the card — headers never stick |
| 7 | Flexibility and efficiency | 1 | No sort, no keyboard row activation, no search hotkey, no page-size, no bulk actions, no export |
| 8 | Aesthetic and minimalist | 3 | Ledger language executed well; result count appears four times, subtitle carries doctrine |
| 9 | Error recovery | 1 | Query error never destructured — a 500 renders as "No sevadars match these filters." |
| 10 | Help and documentation | 1 | Nothing explains Initiated, Verified, or the 8-character code under each name |
| **Total** | | **18/40** | **Poor — major UX work needed** |

## Design Specificity Verdict

**LLM assessment: generic.** Strip seven strings and this is a CRM contacts page or a school SIS student list. Page head → filter toolbar card → table card → Prev/Next pager. No composition decision only sevadar records could have forced. Domain thinking present but lives in strings, not structure (LEAD → Head Sevadar, ASSISTANT_COORDINATOR → Second Incharge, primitives.tsx:310). The page filters on Verified and Initiated but never shows either on a row — precise inversion of PRODUCT.md principle 1. Imports zero components from src/components/ui; built entirely from legacy prototype classes DESIGN.md designates as restyling targets.

**Deterministic scan: clean.** detect.mjs returned [] exit 0 on target, components/sevadars, components/shell, and every directly-imported renderer. Re-run with --no-config still clean. Sanity check across all of apps/frontend/src returns 3 findings, so the tool works:
- side-tab ×2 — components/rotation/board.tsx:457 and :1241, `borderLeft: "3px solid`. Off-target but a direct violation of DESIGN.md's absolute ban.
- broken-image ×1 — lib/api.ts:25. False positive: JSDoc example string, not markup.

The detector's rule set hunts AI-slop tells; this surface has none. It cannot see a keyboard trap or a lying empty state.

**Convergence:** both agents independently computed ink-faint at 2.45:1 on surface and independently found the row keyboard failure.

**Divergence:** A attributed the search placeholder to ink-mute (~3.4:1). B found globals.css contains no ::placeholder rule at all, so it renders at Chrome UA default: 1.86–1.99:1. B is correct; worse than A assessed.

**Visual overlays:** none. Injection never ran; browser mutation unavailable.

## Overall Impression

The design system is carrying a screen that hasn't been designed. Colour, type and rhythm are considered and distinctly this product's own; the interaction model is a default table. Biggest opportunity: the row spends its one secondary line on eight hex characters of a UUID while omitting every fact that would stop a coordinator acting on the wrong record.

## What's Working

1. Role vocabulary and lead-badge gating (primitives.tsx:310, isLeadRole at page.tsx:339) — badge appears only when leadership is the point. Real domain knowledge at zero density cost.
2. Status badges never rely on colour alone (page.tsx:66) — always kind="gray", varies only the dot, label always present. Satisfies colour-blindness requirement and protects the under-10% accent budget.
3. legacy_sevadar_id on the row (page.tsx:345) — the number a coordinator remembers from v1 treated as a real identifier. Needs a label instead of a middot.

## Priority Issues

### [P0] Table rows are pointer-only — primary action unreachable by keyboard
Location: page.tsx:323 — <tr onClick={() => router.push(...)}>, no tabIndex, no role, no onKeyDown. Chevron at :383 is decorative. globals.css:531 sets cursor:pointer. File header comment (line 6) claims "Whole row links to the full-page profile"; the <Link> import at line 9 is used only by the Add button.
Why: WCAG 2.1.1 Keyboard is Level A — below the AA bar PRODUCT.md commits to. Opening a record is the entire point of the screen. Also blocks Cmd-click comparison workflow.
Fix: Wrap first cell content in <Link href={`/sevadars/${s.id}`}> with stretched pseudo-element; drop onClick. Add :focus-visible on .tbl tbody tr:has(a:focus-visible) using --indigo-ring (globals.css:103, currently consumed by nothing).
Command: /impeccable harden

### [P1] The empty state lies, and it is also the error state
Location: page.tsx:106 discards `error`; page.tsx:304 shows "No sevadars match these filters." for every items.length === 0. Verified against live backend: both demo centres return total: 0, so this fires today with no filters applied.
Why: Three unrelated situations collapse into one sentence correct in one case. Coordinator hunts for a filter she never set; admin during a backend restart concludes records are gone.
Fix: Branch three ways — error state with retry; unfiltered-empty with "No sevadars at {centre.name} yet" plus inline Add; filtered-empty keeps current copy plus Clear all filters.
Command: /impeccable clarify

### [P1] WCAG AA contrast failures across seven text elements
Search placeholder 1.86–1.99 (no ::placeholder rule exists); .faint id sub-line / "No active seva" / loading / empty state 2.45; phone + chevron icons 2.45 (target 3.0); inactive status tab labels 3.43; page subtitle 3.60; table column headers 3.79; "N results" count 3.90. All against 4.5 unless noted.
Why: Every readable string in the loading and empty states sits at 2.45:1. PRODUCT.md names older volunteers as a primary group and commits to WCAG 2.2 AA.
Fix: Move every text use of ink-faint to ink-soft (7.67:1). Darken --ink-mute to at least L 0.55. Author a ::placeholder rule.
Command: /impeccable audit

### [P1] Seven filters, no reset, no URL, no memory
Location: page.tsx:90-98 all local state, no useSearchParams, no clear-all. Row nav is router.push, so Back returns a fully reset list.
Why: Desk administrator works a filtered cohort record by record — costs four filter re-applications and N page-clicks per record. Coordinator with zero results must reverse each filter across four control idioms with nothing showing which are active.
Fix: Sync all seven filters plus page to the query string. Add Clear filters ghost button, visible only when something is set. Add one-line applied-filter summary above the table.
Command: /impeccable harden

### [P1] The row omits the provenance the page already filters on
Location: page.tsx:344 renders s.id.slice(0,8) as the most prominent secondary text under every name; verified and initiated (filterable at :201) appear in no cell.
Why: Spends the row's one secondary line on the anti-reference PRODUCT.md names first — cryptic codes — instead of the fact that decides whether to act on the record. The UUID isn't searchable here; search is name/phone only.
Fix: Drop the UUID slice. Sub-line becomes labelled `v1 #4412` plus suburb or household. Move verification onto the row as a small "⚠ Unverified" marker shown only when false.
Command: /impeccable layout

## Persona Red Flags

**Alex (power user):** No column sort (page.tsx:282-286 are inert <th>s). No / or Cmd+K search hotkey. Filters not in URL — cannot bookmark or share a view. Rows are router.push, no Cmd-click. Pagination Prev/Next only, PAGE_SIZE hard-coded to 50. 300ms debounce with no visible acknowledgement under 50 results.

**Sam (keyboard + screen reader):** Cannot open a sevadar at all — disqualifying. Seven text elements below 4.5:1. Search input has no accessible name (page.tsx:154) — placeholder only, no aria-label, while every other toolbar filter is labelled. Status filter is five unrelated buttons, no role="radiogroup", no aria-pressed. Category chips same. No live region on the result count. Table has no <caption>, no scope="col", empty fifth <th>. GenderTag renders the bare enum letter unlabelled. globals.css has exactly one focus-visible rule and one outline:none; chips, seg buttons and rows have no authored focus indicator.

**Harjit (once-a-month coordinator, laptop in hall, queue of four):** The eyebrow reads "MELBOURNE CENTRE CENTRE" — page.tsx:125 is `{centre?.name} Centre` and the live API confirms centres are named "Melbourne Centre"/"Sydney Centre"; same bug at sangat/page.tsx:87. Seventeen controls in one undivided flex-wrap band, no grouping, no reset. Four separate controls labelled "All" in the same row. Chips ~27px tall, seg buttons ~28px against DESIGN.md's 34px. The zero state blames her.

## Minor Observations

- No tabular numerals anywhere in the table; .tnum exists and is applied to no cell.
- Subtitle count is wrong under filtering — filtered total inside "N sevadars on active records".
- Subtitle's second sentence is doctrine, not information, on a daily-density screen.
- Select borders effectively invisible — --line on --surface computes to 1.33:1; seva-area select fill is identical to the card behind it.
- useSevaAreaGroups returns [] in this environment; the control renders one option and still occupies toolbar space.
- Two divergent fmtPhone implementations (page.tsx:58 returns "", sangat/page.tsx:21 returns "—").
- Google Fonts @import still at globals.css:1 on a LAN/offline-leaning deployment.

## Questions to Consider

1. Why does this page let you filter by verification but refuse to show it?
2. Who is the eight-character UUID for?
3. PRODUCT.md says design for frequency, not uniformity — but this page is idiomatically identical to /sangat. Has that principle been applied, or just written down?
4. The sticky header has been broken since the port, and DESIGN.md documents it as a defining property of the signature component. What does that say about the verification loop?
