"use client";

/**
 * Sevadars list — faithful port of screen-sevadars.jsx, wired to the live
 * /sevadars API (centre-scoped, category filter + search). Whole row links to
 * the full-page profile.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import {
  Avatar,
  Badge,
  Field,
  GenderTag,
  fullName,
  inputStyle,
  isLeadRole,
  roleLabel,
} from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { SelectionActionBar } from "@/components/selection-action-bar";
import { useSevaAreaGroups } from "@/lib/areas-api";
import {
  downloadSevadarListCsv,
  downloadSevaAssignmentListCsv,
  downloadSelectedProfileArchive,
  downloadSelectedSevadarCsv,
  preflightSelectedIdCards,
  useSevadars,
} from "@/lib/people-api";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import type { Sevadar } from "@/lib/api-types";
import { displayReference } from "@/lib/id-display";

const CATEGORIES = [
  "All",
  "Satsang",
  "Property",
  "Administration",
  "Master Tour",
  "Spiritual",
  "National",
];
const STATUSES = [
  "All",
  "Active",
  "Cancelled",
  "On Break",
  "Pipeline",
  "Closed",
  "Blocked",
];
const STATUS_LABEL: Record<string, string> = {
  All: "All",
  Active: "Active",
  Cancelled: "Cancelled",
  "On Break": "On Break",
  Pipeline: "Pipeline",
  Closed: "Closed",
  Blocked: "Blocked",
};
const GENDER_OPTS = [
  { value: "MALE", label: "Male" },
  { value: "FEMALE", label: "Female" },
];
const YES_NO_OPTS = [
  { value: "true", label: "Yes" },
  { value: "false", label: "No" },
];
const PAGE_SIZE = 50;
const MAX_SELECTION = 500;
const EMPTY_SELECTION = new Set<string>();

function fmtPhone(p?: string | null) {
  if (!p) return "";
  const d = p.replace(/\s/g, "");
  if (/^04\d{8}$/.test(d))
    return d.slice(0, 4) + " " + d.slice(4, 7) + " " + d.slice(7);
  return p;
}

function statusBadge(s: string) {
  const label = STATUS_LABEL[s] ?? s;
  if (s === "Active")
    return (
      <Badge kind="gray" dot="var(--indigo)">
        {label}
      </Badge>
    );
  if (s === "Blocked")
    return (
      <Badge kind="gray" dot="var(--danger)">
        {label}
      </Badge>
    );
  return (
    <Badge kind="gray" dot="var(--ink-faint)">
      {label}
    </Badge>
  );
}

export default function SevadarsPage() {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [cat, setCat] = React.useState("All");
  const [status, setStatus] = React.useState("All");
  const [gender, setGender] = React.useState("");
  const [initiated, setInitiated] = React.useState("");
  const [sevaAreaId, setSevaAreaId] = React.useState("");
  const [minAge, setMinAge] = React.useState("");
  const [maxAge, setMaxAge] = React.useState("");
  const [showFilters, setShowFilters] = React.useState(false);
  const [page, setPage] = React.useState(0);
  const [selection, setSelection] = React.useState({
    key: "",
    ids: EMPTY_SELECTION,
  });
  const areaGroups = useSevaAreaGroups(centreId);
  const parsedMinAge = minAge === "" ? null : Number(minAge);
  const parsedMaxAge = maxAge === "" ? null : Number(maxAge);
  const ageFilterActive =
    (parsedMinAge != null && Number.isFinite(parsedMinAge)) ||
    (parsedMaxAge != null && Number.isFinite(parsedMaxAge));
  const activeFilterCount =
    (cat !== "All" ? 1 : 0) +
    (gender ? 1 : 0) +
    (initiated ? 1 : 0) +
    (sevaAreaId ? 1 : 0) +
    (ageFilterActive ? 1 : 0);

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  const { data, isLoading, isFetching } = useSevadars({
    centreId,
    category: cat,
    search: debounced,
    status,
    gender: gender || undefined,
    initiated: initiated === "" ? null : initiated === "true",
    sevaAreaId: sevaAreaId || undefined,
    minAge:
      parsedMinAge != null && Number.isFinite(parsedMinAge)
        ? parsedMinAge
        : undefined,
    maxAge:
      parsedMaxAge != null && Number.isFinite(parsedMaxAge)
        ? parsedMaxAge
        : undefined,
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const items: Sevadar[] = data?.items ?? [];
  const total = data?.total ?? 0;
  const selectionKey = [
    centreId,
    q,
    cat,
    status,
    gender,
    initiated,
    sevaAreaId,
    minAge,
    maxAge,
    page,
  ].join("|");
  const selected =
    selection.key === selectionKey ? selection.ids : EMPTY_SELECTION;

  React.useEffect(() => {
    React.startTransition(() => {
      setSelection((current) =>
        current.key === selectionKey
          ? current
          : { key: selectionKey, ids: EMPTY_SELECTION },
      );
    });
  }, [selectionKey]);

  function updateSelection(updater: (current: Set<string>) => Set<string>) {
    setSelection((current) => ({
      key: selectionKey,
      ids: updater(current.key === selectionKey ? current.ids : new Set()),
    }));
  }

  function clearSelection() {
    setSelection({ key: selectionKey, ids: EMPTY_SELECTION });
  }

  function clearAllFilters() {
    setQ("");
    setDebounced("");
    setCat("All");
    setStatus("All");
    setGender("");
    setInitiated("");
    setSevaAreaId("");
    setMinAge("");
    setMaxAge("");
    setPage(0);
    setShowFilters(false);
    clearSelection();
  }

  const [downloading, setDownloading] = React.useState(false);
  const [downloadingAssignments, setDownloadingAssignments] =
    React.useState(false);

  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadSevadarListCsv({
          centreId,
          category: cat,
          status,
          gender: gender || undefined,
          initiated: initiated === "" ? null : initiated === "true",
          sevaAreaId: sevaAreaId || undefined,
          minAge:
            parsedMinAge != null && Number.isFinite(parsedMinAge)
              ? parsedMinAge
              : undefined,
          maxAge:
            parsedMaxAge != null && Number.isFinite(parsedMaxAge)
              ? parsedMaxAge
              : undefined,
          search: debounced || undefined,
        }),
      );
      feedback.success("Sevadar CSV downloaded");
    } catch {
      feedback.error("Could not download sevadar CSV");
    } finally {
      setDownloading(false);
    }
  }

  async function handleDownloadAssignmentsCsv() {
    setDownloadingAssignments(true);
    try {
      await withTotpStepUp(() =>
        downloadSevaAssignmentListCsv({
          centreId,
          category: cat,
          sevaAreaId: sevaAreaId || undefined,
          search: debounced || undefined,
        }),
      );
      feedback.success("Seva assignment CSV downloaded");
    } catch {
      feedback.error("Could not download seva assignment CSV");
    } finally {
      setDownloadingAssignments(false);
    }
  }

  function toggleSelected(id: string) {
    updateSelection((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else if (next.size < MAX_SELECTION) next.add(id);
      else feedback.error(`Select no more than ${MAX_SELECTION} records.`);
      return next;
    });
  }

  function togglePageSelection() {
    const ids = items.map((item) => item.id);
    const allSelected = ids.length > 0 && ids.every((id) => selected.has(id));
    updateSelection((current) => {
      const next = new Set(current);
      if (allSelected) ids.forEach((id) => next.delete(id));
      else {
        for (const id of ids) {
          if (next.size >= MAX_SELECTION) break;
          next.add(id);
        }
      }
      return next;
    });
  }

  async function handleSelectedCsv() {
    if (!centreId || selected.size === 0) return;
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadSelectedSevadarCsv(centreId, Array.from(selected)),
      );
      feedback.success("Selected Sevadar CSV downloaded");
      clearSelection();
    } catch {
      feedback.error("Could not download selected Sevadar CSV");
    } finally {
      setDownloading(false);
    }
  }

  async function handleSelectedProfiles() {
    if (!centreId || selected.size === 0) return;
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadSelectedProfileArchive(centreId, Array.from(selected)),
      );
      feedback.success("Selected profile archive downloaded");
      clearSelection();
    } catch {
      feedback.error("Could not download selected profile archive");
    } finally {
      setDownloading(false);
    }
  }

  async function handleCardPreflight() {
    if (!centreId || selected.size === 0) return;
    setDownloading(true);
    try {
      const result = await preflightSelectedIdCards(
        centreId,
        Array.from(selected),
      );
      if (result.eligible_ids.length === 0) {
        sessionStorage.removeItem("sims.card.handoff");
        const reasons = Array.from(
          new Set(result.excluded.map((item) => item.reason)),
        ).join(", ");
        feedback.error(
          `No selected cards are eligible${reasons ? `: ${reasons}` : "."}`,
        );
        return;
      }
      const warnings = Object.entries(result.warnings)
        .map(([reason, ids]) => `${reason.replaceAll("_", " ")}: ${ids.length}`)
        .join(", ");
      sessionStorage.setItem(
        "sims.card.handoff",
        JSON.stringify({
          centreId,
          ids: result.eligible_ids,
          revision: result.selection_revision,
        }),
      );
      if (result.excluded.length > 0) {
        const reasons = Array.from(
          new Set(result.excluded.map((item) => item.reason)),
        ).join(", ");
        feedback.warning(
          `${result.excluded.length} selected records need attention${reasons ? `: ${reasons}` : ""}${warnings ? `; ${warnings}` : ""}`,
        );
      } else if (warnings) {
        feedback.warning(`Card preflight warnings: ${warnings}`);
      } else {
        feedback.success(
          `${result.eligible_ids.length} cards ready for preflight`,
        );
      }
      router.push(result.handoff_url);
    } catch {
      feedback.error("Could not preflight selected cards");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"}</div>
          <h1 className="title">Sevadars</h1>
          <p className="subtitle">
            {data?.total ?? 0} sevadars on active records. Every sevadar is a
            sangat person first.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Can permission="sevadar.export" centreId={centreId}>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={handleDownloadCsv}
              disabled={downloading || downloadingAssignments}
            >
              {downloading ? "Downloading…" : "Download CSV"}
            </button>
          </Can>
          <Can permission="seva.export" centreId={centreId}>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={handleDownloadAssignmentsCsv}
              disabled={downloading || downloadingAssignments}
            >
              {downloadingAssignments
                ? "Downloading…"
                : "Download assignments CSV"}
            </button>
          </Can>
          <Can permission="sevadar.write">
            <Link className="btn btn-primary" href="/sevadars/new">
              <Icon name="plus" /> Add sevadar
            </Link>
          </Can>
        </div>
      </div>

      {selected.size > 0 && (
        <SelectionActionBar count={selected.size} onClear={clearSelection}>
          <Can permission="sevadar.export" centreId={centreId}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={downloading}
              onClick={handleSelectedCsv}
            >
              {downloading ? "Preparing…" : "Export selected CSV"}
            </button>
          </Can>
          <Can permission="sevadar.profile.export" centreId={centreId}>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={downloading}
              onClick={handleSelectedProfiles}
            >
              Profile archive
            </button>
          </Can>
          <Can permission="id_cards.read" centreId={centreId}>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={downloading}
              onClick={handleCardPreflight}
            >
              ID-card preflight
            </button>
          </Can>
        </SelectionActionBar>
      )}

      {/* toolbar */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search name or phone…"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(0);
              }}
            />
          </div>
          <div className="seg">
            {STATUSES.map((s) => (
              <button
                key={s}
                className={status === s ? "on" : ""}
                onClick={() => {
                  setStatus(s);
                  setPage(0);
                }}
              >
                {STATUS_LABEL[s]}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setShowFilters((v) => !v)}
          >
            <Icon name="filter" style={{ width: 14, height: 14 }} />
            Filters
            {activeFilterCount > 0 && (
              <span className="filter-count">{activeFilterCount}</span>
            )}
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </button>
          <span className="muted list-toolbar-results">
            {total.toLocaleString()} results
          </span>
        </div>

        {showFilters && (
          <div className="filter-panel">
            <div
              className="row"
              style={{ gap: 7, flexWrap: "wrap", marginBottom: 12 }}
            >
              {CATEGORIES.map((c) => (
                <button
                  key={c}
                  onClick={() => {
                    setCat(c);
                    setPage(0);
                  }}
                  className={"chip" + (cat === c ? " on" : "")}
                >
                  {c}
                </button>
              ))}
            </div>
            <div className="filter-panel-grid">
              <Field label="Gender">
                <select
                  style={inputStyle}
                  value={gender}
                  onChange={(e) => {
                    setGender(e.target.value);
                    setPage(0);
                  }}
                >
                  <option value="">All</option>
                  {GENDER_OPTS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Initiated">
                <select
                  style={inputStyle}
                  value={initiated}
                  onChange={(e) => {
                    setInitiated(e.target.value);
                    setPage(0);
                  }}
                >
                  <option value="">All</option>
                  {YES_NO_OPTS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Seva area">
                <select
                  style={inputStyle}
                  value={sevaAreaId}
                  onChange={(e) => {
                    setSevaAreaId(e.target.value);
                    setPage(0);
                  }}
                >
                  <option value="">All</option>
                  {areaGroups.map((g) => (
                    <optgroup key={g.category} label={g.category}>
                      {g.areas.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </Field>
              <Field label="Min age">
                <input
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={120}
                  step={1}
                  style={inputStyle}
                  placeholder="Any"
                  value={minAge}
                  onChange={(e) => {
                    setMinAge(e.target.value);
                    setPage(0);
                  }}
                />
              </Field>
              <Field label="Max age">
                <input
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={120}
                  step={1}
                  style={inputStyle}
                  placeholder="Any"
                  value={maxAge}
                  onChange={(e) => {
                    setMaxAge(e.target.value);
                    setPage(0);
                  }}
                />
              </Field>
            </div>
          </div>
        )}
      </div>

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginBottom: 12 }}
      />

      {/* table */}
      <div className="card" style={{ overflow: "hidden" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th style={{ width: 42 }}>
                <input
                  type="checkbox"
                  aria-label="Select all Sevadars on page"
                  checked={
                    items.length > 0 &&
                    items.every((item) => selected.has(item.id))
                  }
                  onChange={togglePageSelection}
                  onClick={(event) => event.stopPropagation()}
                />
              </th>
              <th style={{ width: "24%" }}>Sevadar</th>
              <th>Phone</th>
              <th>Age</th>
              <th>Seva area</th>
              <th>Status</th>
              <th style={{ width: 40 }}></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td
                  colSpan={7}
                  style={{
                    textAlign: "center",
                    padding: "32px",
                    cursor: "default",
                  }}
                >
                  <span className="faint">Loading sevadars…</span>
                </td>
              </tr>
            )}
            {!isLoading && items.length === 0 && (
              <tr>
                <td
                  colSpan={7}
                  style={{
                    textAlign: "center",
                    padding: "32px",
                    cursor: "default",
                  }}
                >
                  <span className="faint">
                    No sevadars match these filters.
                  </span>
                </td>
              </tr>
            )}
            {items.map((s) => {
              const name = fullName(s.first_name, s.last_name);
              return (
                <tr key={s.id} onClick={() => router.push(`/sevadars/${s.id}`)}>
                  <td onClick={(event) => event.stopPropagation()}>
                    <input
                      type="checkbox"
                      aria-label={`Select ${name}`}
                      checked={selected.has(s.id)}
                      onChange={() => toggleSelected(s.id)}
                    />
                  </td>
                  <td>
                    <div className="row" style={{ gap: 11 }}>
                      <Avatar
                        name={name}
                        size={36}
                        src={fileUrl(s.photo_url)}
                      />
                      <div style={{ minWidth: 0 }}>
                        <div className="row" style={{ gap: 7 }}>
                          <span
                            style={{ fontWeight: 700, color: "var(--ink)" }}
                          >
                            {name}
                          </span>
                          <GenderTag g={s.gender} />
                          {isLeadRole(s.role) && (
                            <Badge kind="indigo">{roleLabel(s.role)}</Badge>
                          )}
                        </div>
                        <div className="faint" style={{ fontSize: 12 }}>
                          {displayReference(s.human_ref, s.simsv1_sevadar_id)}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td>
                    <span
                      className="row"
                      style={{
                        gap: 7,
                        fontSize: 13,
                        fontWeight: 600,
                        color: "var(--ink-soft)",
                      }}
                    >
                      <Icon
                        name="phone"
                        style={{
                          width: 14,
                          height: 14,
                          color: "var(--ink-faint)",
                        }}
                      />
                      {fmtPhone(s.mobile) || "—"}
                    </span>
                  </td>
                  <td className="tnum">{s.age ?? "—"}</td>
                  <td>
                    <div style={{ fontWeight: 600, color: "var(--ink)" }}>
                      {s.current_seva?.area ?? "—"}
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      {s.current_seva
                        ? `${s.current_seva.category} · ${s.current_seva.sub_area ?? ""}`
                        : "No active seva"}
                    </div>
                  </td>
                  <td>{statusBadge(s.status)}</td>
                  <td>
                    <Icon
                      name="chevRight"
                      style={{
                        width: 17,
                        height: 17,
                        color: "var(--ink-faint)",
                      }}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginTop: 16 }}
      />

      <div className="field-sheet-list-footer-link" style={{ marginTop: 18 }}>
        <Link
          href="/visitors"
          style={{ fontSize: 12.5, fontWeight: 600, color: "var(--indigo)" }}
        >
          Interstate sevadars (cross-centre) →
        </Link>
      </div>
    </div>
  );
}
