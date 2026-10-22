# Handoff: SIMS Custom Reports — UX redesign

## Overview
Redesign of the **Custom Reports** feature in SIMS v2 (`apps/frontend/src/app/(app)/reports/*`). It covers saved SQL queries and SQL-backed dashboards, which replace the external Metabase instance. The goal is a smoother path from typed SQL to dashboard and less friction overall, while keeping the current implementation's scope:

- **Queries stay raw SQL text that users type.** There is no visual builder and no abstraction over the SQL. A read-only table reference is the only aid.
- Only the existing surfaces are redesigned: Reports hub, Saved queries list, Query editor (new + edit), Dashboards list, Dashboard view, and the Add-card flow.
- **One new concept: dashboard tabs.** Each dashboard is split into named tabs. A card gets **its own tab by default**, or can be **added to an existing tab**, where cards sit side by side.

There are **two directions** in the design files. Both are high fidelity and fully specified below. **Confirm with the product owner which one to build** (or a mix). If nobody decides, build **1a Workbench**.

- **1a — Workbench:** fewer pages. Saved queries and dashboards become tabs on the Reports hub. The query editor is one screen with SQL, results and a side inspector. Dashboard tabs run across the top.
- **1b — Field Sheet steps:** keeps today's separate pages. The editor reads top to bottom (1 Name it → 2 Write the query → 3 Check the results → teal closing band to save). Dashboard tabs are a vertical list on the left. Cards are added from a right-hand drawer.

## About the design files
The files in `design/` are **design references built in HTML**. They are clickable prototypes that show the intended look and behaviour; they are not production code. Recreate them in the existing SIMS frontend (Next.js App Router, React, Tailwind v4, shadcn/base-ui primitives in `src/components/ui`, the `Icon` registry in `src/components/icon.tsx`, React Query hooks in `src/lib/reports-dashboard-api.ts`). Follow `DESIGN.md` and `PRODUCT.md` at the repo root.

Open `design/Reports Redesign.dc.html` in a browser (keep all files in the same folder). It is a pan/zoom canvas with:
- **1a** frames: Query editor, Dashboard, Reports hub, Mobile editor, Mobile dashboard
- **1b** frames: Query editor, Dashboard, Saved queries, Mobile editor, Mobile dashboard
- **0** frames: the *current* UI recreated from code, as a baseline

Every frame is interactive: run queries, switch tabs, edit dashboards, add cards, delete with confirmation, and so on. `ReportsPrototype.dc.html` holds all screens and logic; its `direction` prop is `current | A | B` and its `mobile` prop is a boolean. `ReportChart.dc.html` renders a result as a table, bar, line or pie chart. `reports-data.js` holds the demo data.

## Fidelity
**High fidelity.** Colours, type, spacing and states are final and use existing SIMS tokens only (Field Sheet variant). Build them pixel-faithfully with the codebase's primitives and the existing Field Sheet CSS (`.field-sheet-list`, `.section-register*`, `.btn*`, `.seg`, `.chip`, `.tbl` overrides in `globals.css`).

---

## Bugs in the current implementation (fix as part of this work)
1. **The query editor is unstyled.** `queries/new/page.tsx` and `queries/[id]/edit/page.tsx` use `.field-row`, `.field-label`, `.input`, `.field-hint`, `.field-actions`, `.btn-secondary` and `.alert*`, and none of these exist in `globals.css`. Because of Tailwind preflight, the inputs and textarea render borderless and transparent, and "Run" looks like plain text.
2. **Register actions are clipped.** On `queries/page.tsx` and `dashboards/page.tsx`, the Edit/Open/Delete buttons are a third child of `.section-register-row`, whose grid is `46px minmax(0,1fr) 20px`. They overflow the 20px arrow column and get cut off by `.section-register{overflow:hidden}`. Inside `.field-sheet`, the Delete button also gets red fill with teal text, because `.field-sheet .btn-ghost` overrides `.btn-danger`'s colour.
3. **Charts are near-invisible.** `query-result-table.tsx` colours bars and lines with `var(--accent, #2563eb)`, but `--accent` is defined as `--indigo-tint2` (L 0.97).
4. **Dashboard cards overflow on phones.** The grid is `repeat(auto-fill, minmax(480px,1fr))`.
5. **Weak dashboard card controls.** The refresh button uses the `check` icon, removing a card uses `window.confirm`, and the chart-type control is an unstyled native select.
6. **No way back from a query to its dashboards.** Nothing shows which dashboards use a query, and going from new SQL to a dashboard card takes about five page visits.

---

## Data model and API changes

Existing (unchanged): `SavedQuery {id, name, description, sql, created_by, created_at, updated_at}`, `Dashboard {id, name, description, created_by, created_at}`, and run results `{columns, rows, row_count, truncated}`.

**New: dashboard tabs.**
```
DashboardTab  { id, dashboard_id, name (≤120), position int }
DashboardCard { …existing…, tab_id → DashboardTab.id (NOT NULL), position int  // position is now *within the tab* }
```
- Migration: for every existing card, create one tab named after the card's saved query (`saved_query.name`) at the card's current position, and set `tab_id`.
- Endpoints, following the existing reports-dashboard router:
  - `GET /dashboards/{id}` returns `tabs: [{id,name,position,cards:[…]}]`, ordered by tab position then card position. Keep `cards` flat as well if other consumers depend on it.
  - `POST /dashboards/{id}/tabs {name}`, `PATCH /dashboards/{id}/tabs/{tabId} {name?, position?}`, `DELETE …/tabs/{tabId}` (only when empty, or cascade).
  - `POST /dashboards/{id}/cards` accepts `{saved_query_id, chart_type, tab_id?: string | "new", tab_name?}`. When `tab_id` is missing or `"new"`, the server creates a tab named `tab_name ?? saved_query.name` and returns `{card, tab}`.
  - `PATCH …/cards/{cardId}` accepts `{chart_type?, tab_id?: string | "new", position?}`. When a card leaves a tab and the tab becomes empty, delete that tab.
- **Usage lookup:** the query editor and lists need "dashboards using this query". Add `used_on: [{dashboard_id, dashboard_name, chart_type}]` to the `SavedQuery` list/detail response, or add `GET /queries/{id}/usage`.
- **Deleting a query** that is used on dashboards: the confirm dialog lists the affected dashboards. The server removes those cards (and any tabs left empty) in the same transaction.
- Permissions are unchanged: `reports.dashboard.read` and `reports.dashboard.write`.

---

## Shared visual system (both directions)
All of this already exists in `globals.css` / `DESIGN.md`. Hex values are given for reference.

| Token | Value | Use |
|---|---|---|
| field-paper | `#eef5f5` | page ground (`.content.field-sheet`) |
| field-surface | `#ffffff` | panels |
| field-ink | `#1c3039` | primary text |
| field-ink-soft | `#4e6873` | secondary text, labels |
| field-rule | `#c9dadd` | panel borders |
| row rule | `#e0ebec` | inner separators |
| table head bg / rule | `#edf6f6` / `#b8d0d2` | register headers |
| row hover | `#f2f9f9` | |
| field-teal | `#2a7f88` | primary button, 2px title rule, active tab line |
| field-teal-dark | `#174b57` | ghost button text, eyebrow, links |
| field-teal-wash | `#e2f0f0` | seg track, selected chip, closing band |
| field-ring | `#bfe0e1` | focus ring (3px) |
| ghost border | `#a9c4c7` | `.field-sheet .btn-ghost` |
| field input border / bg | `#afc9cc` / `#fcfefe` | inputs, SQL editor |
| danger text / tint / fill | `oklch(0.46 0.14 25)` / `oklch(0.955 0.025 25)` / `oklch(0.55 0.15 25)` | delete actions |
| ok tint / text | `oklch(0.94 0.025 145)` / `oklch(0.4 0.1 145)` | "Just added" badge |
| warn tint / text | `oklch(0.94 0.04 75)` / `oklch(0.4 0.08 70)` | "Unsaved changes" pill |

**Chart palette:** single-series colour is `#2a7f88` on a `#edf6f6` track. Pie colours in order: `#2a7f88, #56679f, #174b57, #8fbcc0, #a9b3d6, #c9dadd`. This replaces the `#2563eb…` palette and the `var(--accent)` usage.

**Type:** Source Sans 3 only. Field Sheet title: 40px desktop / 33.6px mobile (`clamp(2.1rem,3.2vw,3rem)`), weight 600, letter-spacing −0.04em. Section h2: 16px/700/−0.2px. Card/tab-panel h2: 16–18px/700. Body 14–14.5px. Labels 12.5px/700 `#4e6873`. Table header 11.5px/700/0.5px uppercase `#174b57`. Table body 13.5px, tabular numerals. SQL: `ui-monospace, "SF Mono", Menlo, Consolas, monospace`, 13px (1a) / 13.5px (1b), line-height 20px.

**Shapes:** Field Sheet panels are square-cornered (`border-radius:0`), with a 1px `#c9dadd` border and no shadow. Buttons use a 10px radius (sm 8px). Inputs and seg tracks use 3px. Badges use a 20px pill. Dialogs and drawers are square, use the `--shadow-lg` elevation, and sit on a backdrop of `oklch(0 0 0 / .35)`.

**Buttons:** use `.btn .btn-primary` (teal fill, white text, hover `#174b57`) and `.btn .btn-ghost` (transparent, `#174b57` text, `#a9c4c7` border, hover `#e2f0f0`). Padding is `9px 15px`, 13.5px/600. `.btn-sm` is `6px 11px`, 12.5px. Destructive actions are text buttons in danger colour with a danger-tint hover, except the confirm dialog's **Delete**, which is a solid danger fill.

**Segmented control (chart type):** track `#e2f0f0`, border 1px `#c9dadd`, radius 3, padding 3, gap 2. Each button is `6px 13px`, 13px/600, radius 7. The active button is white with `#174b57` text; inactive buttons are transparent with `#4e6873` text. Items: **Table** (`table` icon), **Bar** (`bar-chart-3`), **Line** (`line-chart`), **Pie** (`pie-chart`). These are lucide icons; add `table`, `line-chart`, `pie-chart`, `database`, `play`, `refresh-cw`, `layout-dashboard`, `arrow-*`, `trash-2` and `alert-triangle` to `icon.tsx` as needed.

**Page head ("title rail", existing `.field-sheet-list .page-head`):** grid `minmax(0,1fr) auto`, padding `18px 0 16px`, 2px `#2a7f88` bottom rule, margin-bottom 14–22px. The eyebrow (12px/700/0.08em uppercase `#174b57`) spans row 1. Title in column 1, actions in column 2 on the **same row as the title**, subtitle spanning below. Pages without an eyebrow use a back link *above* the rail (13px/600 `#174b57`, `chevron-left` 15px), and their actions sit on row 1 beside the title. **Mobile (≤860px):** one column; actions drop below the title.

**SQL editor block:** a 1px border, `#fcfefe` background, and a flex row containing:
- a **line-number gutter**: `<pre>`, right-aligned, padding `13px 10px 13px 14px`, min-width 46px, bg `#f2f8f8`, right border `#e0ebec`, colour `#4e6873` at 75% opacity, with at least 10 lines shown;
- a **textarea** with `wrap="off"`, horizontal scroll, no resize, height = lines × 20px + 26px (auto-grows), caret `#2a7f88`, and an `inset 0 0 0 2px #bfe0e1` ring on focus.

⌘/Ctrl+Enter runs the query. Keep `spellcheck=false`.

**Result states (results panel):**
- Idle: centred, "Run the query to see its results here." (14px, `#4e6873`, min-height 150).
- Running: "Running…".
- Error: an `role="alert"` box with a 1px `oklch(0.85 0.05 25)` border, danger-tint background and danger text. It has an `alert-triangle` icon, the bold line **"The query didn’t run"**, then a plain-language message. Map backend errors to plain language, for example:
  - non-SELECT → "Only SELECT queries can run here. Start the query with SELECT or WITH."
  - unknown table → "There is no table called “user”. Check Tables for the names you can query."
- Done: a meta line "11 rows · 0.12 s" (12.5px, tabular), then the chart. For bar, line and pie, show the hint "Bar, line and pie charts use the first column for labels and the second for values." The preview runs on the first **100 rows**; dashboards show up to **5,000** (existing caps).

**Chart renderer (replaces `query-result-table.tsx`):**
- **Table:** the Field Sheet table style. Numeric columns (every value numeric) are right-aligned; the first column is weight 600. Cells padded 9px 14px when dense, otherwise 12px 14px. Show "Showing N of M rows" below when capped.
- **Bar:** horizontal rows in a grid `minmax(80px,28%) 1fr 52px`, gap 12. Bar height 18, track `#edf6f6`, fill `#2a7f88`, value right-aligned 700. Caption "{value col} by {label col}". At most 12 bars.
- **Line:** 170px plot with left and bottom 1px `#c9dadd` axes and dashed gridlines at 0, 50% and 100%. The y-axis starts at **0**, and its maximum rounds up to a nice number. 2px `#2a7f88` polyline. Dots are 9px white with a 2px teal border and a title tooltip "label: value". X labels: `YYYY-MM` becomes a short month name; when there are more than 6 points, show about 5 evenly spaced labels plus the last.
- **Pie:** a 160px donut (92px white hole showing the **total**, 22px/800, with the label "total"). Legend rows: 12px square swatch · label · value (700) · percentage.
- If the chart can't be drawn (fewer than 2 columns, or a non-numeric column 2): "Charts need a label column and a number column. Group the rows, or show as a table."

**Toast:** bottom-right (full width with 12px insets on mobile). Dark background `oklch(0.24 0.03 262)`, white 14px text, `check-circle-2` icon in `#bfe0e1`, and an optional underlined action in `#bfe0e1` (**Undo**, **Open dashboard**). Auto-hides after about 4.5s. Use the existing sonner/`feedback` helper, restyled.

**Confirm dialog (replaces `window.confirm`):** 460px wide, 20/22px padding.
- Title "Delete “{name}”?" (18px/700).
- Body for a query used on dashboards: "Its cards will also be removed from: {dashboard names}. This can’t be undone." For a query on no dashboard: "It isn’t on any dashboard. This can’t be undone."
- Body for a dashboard: "The {n} cards on it will be removed. The saved queries stay. This can’t be undone."
- Buttons: **Keep it** (ghost) and **Delete** (danger fill).

---

## Direction 1a — Workbench

### Reports hub (`/reports`)
- Title rail: eyebrow "Melbourne · Reports" (the current centre name), title **Reports**, subtitle "Built-in centre reports, plus the dashboards and SQL queries your centre writes." Actions: **New dashboard** (ghost, `layout-dashboard`) and **New query** (primary, `plus`).
- **Custom reports** section (h2 + "Written in SQL by your centre" 13px soft):
  - Toolbar panel (white, border with no bottom, padding 12px 14px): a seg tablist **Dashboards {n} | Saved queries {n}**, and a search field (white, `#c9dadd` border, radius 10, min-height 40, max-width 420) whose placeholder depends on the tab.
  - Register table (white, bordered, `overflow-x:auto`, min-width 720/820):
    - **Dashboards tab** columns `minmax(260px,2.6fr) 100px 120px 150px`: Dashboard (name 14.5px/700 `#174b57`, plus the card names joined with " · " on one ellipsised line) · Cards (right-aligned) · Created · Created by. The whole row is a button that opens the dashboard.
    - **Saved queries tab** columns `minmax(260px,2.4fr) minmax(170px,1.3fr) 110px 130px 120px`: Query (name as a link-button, description ellipsised) · On dashboards (teal underlined links, or "Not on a dashboard" in soft text) · Last edited (relative) · Edited by · actions (**Edit** ghost-sm with `pencil`, plus a 32px `trash-2` icon button that opens the confirm dialog).
  - Empty search: "No saved queries match “{q}”."
- **Operational reports** section: the existing `.section-register` rows for the 5 built-in reports. Row min-height drops from 82 to 72px; the reports themselves are unchanged.
- The separate `/reports/queries` and `/reports/dashboards` routes redirect to `/reports?tab=queries|dashboards`.

### Query editor (`/reports/queries/new`, `/reports/queries/[id]/edit`)
- Back link "Reports · Saved queries". The title rail shows the **live query name**, or "New query" / "Untitled query" when empty. Actions on row 1:
  - an **Unsaved changes** warn pill (7px dot), shown while dirty;
  - **Close** (ghost);
  - **Save query** / **Save changes** (primary, `check`).
- Body: a wrapping flex with gap 16.
  - **Main** (`flex:999 1 520px`), two stacked panels:
    1. **SQL** panel. Header (padding 10px 12px 10px 16px): "SQL" 15px/700, then "SELECT only · preview shows the first 100 rows" 12.5px soft, then on the right a **Run** button (primary-sm, `play` 14px, plus a ⌘↵ kbd chip). Below the header, the SQL editor block.
    2. **Results** panel. Header: "Results", the meta line, then on the right "Preview as" with the chart seg (icons + labels, 12.5px). Body padding 16, min-height 180, showing the result states.
  - **Inspector** (`flex:1 1 300px; max-width:380px`), three panels (padding 14px 16px 16px, gap 12):
    1. **Details**:
       - **Name** input (40px, 3px radius). On an empty-name save, the border turns danger and shows "Give the query a name so people can find it."
       - **Description (optional)** textarea, 2 rows, placeholder "What does it show, and who is it for?".
       - When editing, a **Delete query** danger text button.
    2. **On dashboards**:
       - The list of dashboards using the query. Each row is a button: chart-type icon · dashboard name (600) · type label · chevron. It navigates to the dashboard.
       - A note: "Changes show up on these N dashboards the next time they refresh." / "Not on a dashboard yet." / "Save the query to use it on a dashboard."
       - Divider, then **Add to a dashboard**: dashboard chips (3px radius, 12.5px, no wrap; selected chip `#e2f0f0` / `#2a7f88` / 700), then an icon-only chart-type seg, then a ghost-sm button labelled **Add to dashboard**, or **Save and add** when the query is new or dirty. It saves first if needed, then adds the card **as a new tab** on that dashboard. Toast: "Saved and added to {dashboard} as a new tab." with an **Open dashboard** action.
    3. **Tables — Reference only**: a collapsible list of queryable tables (mono 13px/600 name, "{n} columns" 12px soft, chevron). Expanded, it shows the column names in mono 12.5px soft. **Read-only; clicking does not insert text.** Source the list from the backend (the same whitelist the query runner enforces).
- When editing an existing query, it runs automatically on open, so results are visible immediately.
- After saving, stay on the editor (`editId` set). Toast "Query saved." / "Changes saved."

### Dashboard (`/reports/dashboards/[id]`)
- Back link "Reports · Dashboards". Title rail with the dashboard name.
  - **View mode** actions: **Refresh** (ghost, `refresh-cw`; shows "Refreshing…" while running, and each card shows "Refreshing…"), **Edit dashboard** (ghost, `pencil`), **Add card** (primary).
  - **Edit mode** actions: **Delete dashboard** (danger text), **Add card** (ghost), **Done** (primary). The name and description become inputs (the name input is title-size).
  - The description is the subtitle.
  - Meta line, 13px soft: "{t} tabs · {n} cards · refreshed {rel} · created by {name} on {date}".
- **Tab bar** (`role="tablist"`): a horizontal row with a 1px `#c9dadd` bottom rule that scrolls horizontally on overflow. Each tab:
  - padding `11px 16px`, 14px;
  - active: weight 700, `#174b57`, with a 2px `#2a7f88` underline at `margin-bottom:-1px`;
  - inactive: weight 600, `#4e6873`, transparent underline;
  - leading icon: the card's chart-type icon, or `layout-grid` when the tab has more than one card;
  - a count pill (11.5px/700, `#e2f0f0` / `#174b57`) when the tab has more than one card;
  - a 7px green dot when the tab holds a just-added card.
  - A trailing `plus` icon button opens Add card.
- **Edit mode, tab row:** a **Tab name** input (36px, max 340px) plus **Move tab left/right** icon buttons (32px, 1px `#a9c4c7` border, radius 8; 40% opacity at the ends). Hint: "Cards on the same tab sit side by side."
- **Tab panel:** a grid of the tab's cards. Desktop: `repeat(auto-fit, minmax(min(100%,460px),1fr))`, gap 16, padding-top 14. Mobile: a single column. A tab with one card is full width. **Each card** is a white bordered panel:
  - **Header** (padding 14px 16px 12px 18px, bottom rule): query name (16px/700), a "Just added" ok badge, and the description (13px soft).
    - View mode, on the right: "{Type} · {n} rows" (with type icon, 12.5px soft, no wrap) and an **Edit query** ghost-sm that opens the editor.
    - Edit mode, on the right:
      - an icon-only chart-type seg (30×26 buttons);
      - when the tab has more than one card, **Move earlier/later in this tab** (`arrow-left/right`);
      - a **Move to tab…** select listing the other tabs, plus "Its own new tab" when the current tab has more than one card;
      - a **Remove card** icon (`x`, danger). Removal is immediate, with a toast "Card removed from dashboard." and **Undo**. A tab left empty is removed.
  - **Body:** padding 16px 18px 18px, min-height 240, chart at up to 50 rows.
  - **Footer** (12.5px soft, top rule): "Query by {name} · Refreshed {rel}".
  - A newly added card gets a `#2a7f88` border and a `0 0 0 3px #bfe0e1` ring until you leave edit mode or navigate away, and its tab becomes active.
- **Empty dashboard:** a centred white panel (padding 44px 20px): "No cards on this dashboard yet" / "Each card shows one saved query as a table or a chart. Pick a query to start." / **Add card**.
- **Add card dialog:** modal, 820px max, square, `--shadow-lg`.
  - Header: "Add a card to {dashboard}" and a close `x`.
  - Body is two columns that wrap:
    - **Left** (`flex:1 1 320px`): a search field "Search saved queries…" and a radio list (max-height 340, scrolls). Each option is a radio dot, the query name (14px/700) and a meta line "{cols} columns · {rows} rows · on {n} dashboards". The selected option uses `#e2f0f0` / `#2a7f88`. Then a **Write a new query** link.
    - **Right** (`flex:1 1 340px`):
      - **Show as**: the chart seg, defaulting to the type this query already uses elsewhere.
      - **Put it on**: a radio for **Its own new tab (default)**, then "Or add it to an existing tab" with a radio chip per existing tab. Note: "A tab called “{query name}” will be added. You can rename it later." / "The card will sit alongside the other cards on “{tab}”."
      - A **preview** (bordered, min-height 220; up to 5 rows): "Pick a query to preview the card." until one is chosen.
  - Footer: **Cancel**, and **Add card** (primary; 55% opacity and inert until a query is picked).
  - Toast: "Added “{query}” as a new tab." / "Added to the “{tab}” tab."

---

## Direction 1b — Field Sheet steps

### Reports hub (`/reports`)
- Title rail: "Melbourne · Reports", **Reports**, subtitle as in 1a, and a **New query** primary action.
- Two `.section-register` groups, each with an h2 and a soft note:
  - **Custom reports** ("Written in SQL by your centre"), two rows:
    - **Dashboards** (`layout-dashboard`): "Saved queries arranged as tables and charts, refreshed when you open them." Meta line (12.5px/600 `#174b57`): "{n} dashboards".
    - **Saved queries** (`database`): "SQL SELECT queries. Write one, check the results, then add it to any dashboard." Meta line: "{n} queries · last edited {rel}".
  - **Operational reports** ("Built into SIMS"): the 5 built-in rows, unchanged.

### Saved queries (`/reports/queries`)
- Back link "Reports". Rail: **Saved queries**, with **New query** (primary) on row 1. Subtitle: "SQL SELECT queries written by your centre. Each one can feed any number of dashboard cards."
- Register table, columns `minmax(260px,2.2fr) minmax(200px,1.5fr) 150px 150px`, row padding 14px 16px:
  - Query: name 15px/700, description 13px soft.
  - On dashboards: chips (white, `#c9dadd` border, radius 3, `layout-dashboard` 13px, 12.5px/600 `#174b57`, no wrap; hover `#e2f0f0`). Clicking a chip opens that dashboard. "Not on a dashboard" when unused.
  - Last edited: relative date, with "by {name}" on a second line (12.5px soft).
  - Actions: **Edit** (ghost-sm) and **Delete** (danger text-sm). Both are always visible, fixing bug #2.

### Dashboards (`/reports/dashboards`)
- Back link, rail **Dashboards**, and **New dashboard** (primary). Clicking it shows an inline white panel: **Dashboard name** input (42px; Enter submits), **Create and open** (primary, 42px), **Cancel**.
- Register rows (`layout-dashboard` icon): name, description, and a meta line "{n} cards · {card names joined by ' · '}" (12.5px/600 `#174b57`, ellipsised). The whole row is a link to the dashboard.

### Query editor
- Back link "Saved queries". Rail with the live title. Action on row 1: **Delete query** (danger text, no wrap; edit only). Subtitle: "Write a SELECT query, check the results, then save it for use on dashboards."
- Page max-width is 1180px, with three stacked white panels (margin 14). Each panel header (padding 12px 18px, bottom rule) has a **step number** (24px square, 1px `#2a7f88` border, 13px/700 `#174b57`) and an h2:
  1. **Name it**: a two-column grid (`repeat(auto-fit,minmax(min(100%,280px),1fr))`, gap 14) with **Name** and **Description (optional)** inputs (44px, 15px). Validation as in 1a.
  2. **Write the query**:
     - the SQL editor block (13.5px);
     - a row with **Run query** (primary, `play`), the hint "Or press ⌘ Enter. Only SELECT queries run. The preview shows the first 100 rows; dashboards show up to 5,000.", and a **Show tables you can query** toggle (`database`).
     - The toggle reveals a read-only schema grid (`repeat(auto-fill,minmax(190px,1fr))`, 1px gaps on `#e0ebec`). Each cell is a mono table name (700, `#174b57`) followed by its columns.
  3. **Check the results**: the header also holds the meta line and, on the right, the chart seg (with labels). The body shows the result states (the table is wrapped in a 1px `#e0ebec` border) and the chart hint.
- **Closing band** (the last part of panel 3): background `#e2f0f0`, top rule `#c9dadd`, padding 16px 18px.
  - **Left:** "Also add it to a dashboard?" (13px/700 `#174b57`), then chips **Not now** (default) plus one per dashboard. When a dashboard is chosen, an icon-only chart-type seg appears.
  - **Right:** **Cancel** (ghost on white), then **Save query** / **Save changes**, or **Save and add to {dashboard}** (primary, `check`).
  - Saving with a dashboard selected adds the card **as a new tab**, navigates to that dashboard with the tab active, and toasts "Saved and added to {dashboard} as a new tab." Saving without one returns to Saved queries and toasts "Query saved."

### Dashboard
- Back link "Dashboards", then the rail.
  - **View mode** actions: **Refresh**, **Arrange** (ghost, `pencil`).
  - **Edit mode** actions: **Delete dashboard** and **Done**; the name and description become inputs.
  - Meta line as in 1a.
- **Layout:** a wrapping flex with gap 16:
  - **Tab list** (`role="tablist"`, `aria-orientation="vertical"`): `flex:1 1 240px; max-width:300px` (100% on mobile), white, bordered.
    - Header row: "{t} tabs · {n} cards" (12.5px/700 soft).
    - One row per tab: padding 12px 14px, 14px. Type or grid icon, name, a count pill when the tab has more than one card, and the new-card dot. The active tab gets background `#e2f0f0`, `inset 3px 0 0 #2a7f88`, text `#174b57`/700.
    - A final **Add a card** row (`plus`, 13.5px/600 `#174b57`).
  - **Tab panel** (`flex:999 1 520px`, a grid with gap 12): in edit mode, the tab-name row (move buttons use `arrow-up/down`), then the card grid and card anatomy exactly as in 1a.
- **Empty dashboard:** the same panel as 1a, with copy "Each card shows one saved query as a table or a chart, on its own tab." and **Add a card**.
- **Add card drawer:** a right-side sheet, 460px (full width on mobile), with a 64px header (title "Add a card", 2px teal bottom rule, close `x`). Body (padding 18px 20px, gap 18) has numbered steps:
  1. **Pick a saved query**: a bordered radio list, with options as in 1a.
  2. **Choose how to show it**: a 2×2 tile grid. Each tile has an icon and label (14px/700) plus a 12.5px soft description:
     - Table: "Every column, row by row"
     - Bar: "Compare amounts across labels"
     - Line: "Show change over time"
     - Pie: "Show parts of a whole"
     - The selected tile gets a `#2a7f88` border and white background.
  3. **Choose where it goes**: the same **Its own new tab (default)** / existing-tab radios and note as in 1a.
  - Then a **Preview** (bordered, up to 5 rows).
  - Footer band (`#e2f0f0`): a **Write a new query** link on the left, then **Cancel** and **Add card**.

---

## Shell and responsive behaviour
- Use the existing shell (`components/shell/*`) unchanged. In the redesign, the **Reports** nav item stays active on every `/reports/**` route; today it is active only on `/reports` exactly (see `isActive` in `sidebar.tsx`).
- At ≤860px the page padding is `16px 14px 60px`; title rails go to one column with actions below; inspector and side panels wrap under the main column; register tables scroll horizontally inside their panel; dashboard card grids drop to one column; 1a tabs scroll horizontally; the 1b tab list goes full width above the panel; the add-card drawer goes full width. The mobile frames in the canvas show the expected result.
- Honour `prefers-reduced-motion`. No new animations are introduced.

## Accessibility
- Tabs: `role="tablist"`/`tab`/`tabpanel`, `aria-selected`, and arrow-key navigation, with the vertical orientation in 1b.
- Every icon-only button has an `aria-label` and a `title`. Seg controls are radio groups or buttons with a visible selected state; colour is never the only signal.
- Focus rings: Field Sheet inputs use `0 0 0 3px #bfe0e1` with a `#2a7f88` border; the SQL textarea uses the inset ring. The confirm dialog is an `alertdialog` that traps focus, and Esc closes dialogs and drawers.
- Contrast: body copy uses `#1c3039`/`#4e6873` on white or `#eef5f5`. Do not use `ink-mute`/`ink-faint` for readable text (DESIGN.md).

## State (per screen)
- **Editor:**
  - `draft {name, description, sql}`, `dirty`, `nameError`;
  - `run {status: idle|running|done|error, result, error, elapsedMs}`;
  - `previewChartType`;
  - 1a: `pin {dashboardId, chartType}`; 1b: `pin {dashboardId|null, chartType}`.
  - React Query: `useSavedQuery`, `useRunAdhocQuery`, `useCreate/UpdateSavedQuery`, `useAddCard`, plus the usage lookup.
- **Dashboard:**
  - `activeTabId` (fall back to the first tab; set to the target tab after an add or move), `editMode`, `refreshing`, `justAddedCardId`;
  - `addCard {open, queryId, chartType, placement: "new"|tabId, search}`.
  - Card results come from `useRunSavedQuery` per card. Refresh re-runs them all.
- **Hub (1a):** `tab: dashboards|queries` (kept in the URL `?tab=`), `search`.

## Screenshots
Static captures of each screen are in `screenshots/`. They are scaled down from the 1440×900 desktop and 390×844 mobile frames; open the HTML for full fidelity.
- `01-1a-hub-dashboards.png`
- `02-1a-hub-saved-queries.png`
- `03-1a-query-editor.png`
- `04-1a-dashboard-tab-with-two-cards.png`
- `05-1a-dashboard-edit-mode.png`
- `06-1a-add-card-dialog.png`
- `07-1b-hub.png`
- `08-1b-saved-queries.png`
- `09-1b-dashboards-list.png`
- `10-1b-query-editor.png`
- `11-1b-dashboard-tab-with-two-cards.png`
- `12-1b-dashboard-edit-mode.png`
- `13-1b-add-card-drawer.png`
- `14-1a-mobile-query-editor.png`
- `15-1a-mobile-dashboard.png`
- `16-1b-mobile-query-editor.png`
- `17-1b-mobile-dashboard.png`
- `18-current-query-editor.png`
- `19-current-dashboard.png`
- `20-current-saved-queries.png`

## Files
- `design/Reports Redesign.dc.html`: the overview canvas (open this first).
- `design/ReportsPrototype.dc.html`: all screens for both directions, plus a recreation of the current UI. In the template, search for `edA`, `edB`, `dashA`, `dashB`, `hubA`, `hubReg`, `listB`, `addA` and `addB` to find each screen. The logic class (`screenVals`) holds the copy, the state transitions and the tab/card operations (`withTab`, `moveToTab`, `moveInTab`, `moveTab`, `prune`).
- `design/ReportChart.dc.html`: the chart and table renderer (table, bar, line, pie, and the empty/invalid states).
- `design/reports-data.js`: demo queries, results, dashboards with tabs, and the schema list.
- `design/sims-icon.js`: a lucide icon loader used only by the prototype; in the app, use `components/icon.tsx`.
- `design/support.js`: the prototype runtime; not needed for implementation.

## Source files to change (SIMS v2)
- `apps/frontend/src/app/(app)/reports/page.tsx` (hub)
- `apps/frontend/src/app/(app)/reports/queries/page.tsx`, `queries/new/page.tsx`, `queries/[id]/edit/page.tsx` (merge new and edit into one editor component)
- `apps/frontend/src/app/(app)/reports/dashboards/page.tsx`, `dashboards/[id]/page.tsx`
- `apps/frontend/src/components/reports/query-result-table.tsx`: replace with the new chart renderer
- `apps/frontend/src/lib/reports-dashboard-api.ts`: add tab types and hooks, card `tab_id`, and usage
- `apps/frontend/src/components/icon.tsx`: register the new icons
- `apps/frontend/src/components/shell/sidebar.tsx`: keep Reports active on sub-routes
- Backend: the reports-dashboard models, routes and migration for `dashboard_tab` and `dashboard_card.tab_id`
