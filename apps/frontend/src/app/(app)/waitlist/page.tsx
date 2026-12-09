"use client";

/**
 * Waitlist — sangat people waiting to be brought into active seva, ordered by
 * queue position. Clicking a row opens its dedicated waitlist detail page.
 * The row's pencil icon opens an inline "Change waitlist" quick-edit modal
 * (design parity); it links out to the full waitlist detail page (contact log,
 * planned-leave, assigned-caller chips) for anything that modal can't hold.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import {
  Avatar,
  Badge,
  Field,
  GenderTag,
  fullName,
  inputStyle,
} from "@/components/primitives";
import type { BadgeKind } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { downloadWaitlistListCsv, useWaitlist } from "@/lib/people-api";
import {
  useBulkAssignCaller,
  useBulkUpdateContactPreference,
  useCallers,
  useUpdateWaitlistEntry,
  useWaitlistEntry,
  type WaitlistPatch,
} from "@/lib/waitlist-api";
import { fileUrl } from "@/lib/api";
import type { ContactPreference } from "@/lib/api-types";
import { formatDisplayDate } from "@/lib/utils";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { AssignToRotationModal } from "@/components/waitlist/assign-to-rotation-modal";
import { ScrollCue } from "@/components/scroll-cue";

const PAGE_SIZE = 50;
const MAX_BULK_SELECTION = 100;

const STATUS_OPTS = [
  { value: "WAITING", label: "Waiting" },
  { value: "CONTACTED", label: "Contacted" },
  { value: "ACCEPTED", label: "Accepted" },
  { value: "DECLINED", label: "Declined" },
  { value: "REMOVED", label: "Removed" },
];
const TRANSPORT_OPTS = [
  { value: "OWN_CAR", label: "Own car" },
  { value: "PUBLIC", label: "Public transport" },
  { value: "CARPOOL", label: "Carpool" },
  { value: "BUS", label: "Bus" },
  { value: "OTHER", label: "Other" },
];
const TRANSPORT_LABEL: Record<string, string> = Object.fromEntries(
  TRANSPORT_OPTS.map((o) => [o.value, o.label]),
);
const YES_NO_OPTS = [
  { value: "true", label: "Yes" },
  { value: "false", label: "No" },
];
/** Sangat-level "happy to be contacted?" values (ContactPreference enum). */
const CONTACT_PREF_OPTS: { value: ContactPreference; label: string }[] = [
  { value: "YES", label: "Yes" },
  { value: "NO", label: "No" },
  { value: "UNSPECIFIED", label: "Not specified" },
];

const STATUS_BADGE_KIND: Record<string, BadgeKind> = {
  WAITING: "gray",
  CONTACTED: "indigo",
  ACCEPTED: "ok",
  DECLINED: "danger",
  REMOVED: "gray",
};
const STATUS_LABEL: Record<string, string> = {
  WAITING: "Waiting",
  CONTACTED: "Contacted",
  ACCEPTED: "Accepted",
  DECLINED: "Declined",
  REMOVED: "Removed",
};

export default function WaitlistPage() {
  const router = useRouter();
  const { centre, centreId, isAllCentres } = useCentre();
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [wednesday, setWednesday] = React.useState("");
  const [transport, setTransport] = React.useState("");
  const [year, setYear] = React.useState("");
  const [page, setPage] = React.useState(0);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [bulkCaller, setBulkCaller] = React.useState("");
  const [bulkPref, setBulkPref] = React.useState<ContactPreference | "">("");
  const [assignRotationOpen, setAssignRotationOpen] = React.useState(false);
  const [editingId, setEditingId] = React.useState<string | null>(null);

  const { data: callers = [] } = useCallers(centreId);
  const bulkAssign = useBulkAssignCaller();
  const bulkPrefUpdate = useBulkUpdateContactPreference();

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  function clearAllFilters() {
    setQ("");
    setDebounced("");
    setStatus("");
    setWednesday("");
    setTransport("");
    setYear("");
    setPage(0);
    setSelected(new Set());
  }

  // Adjusting state during render (React-sanctioned pattern) instead of an
  // effect: reset pagination + selection whenever a filter actually changes.
  const filterKey = [
    debounced,
    status,
    wednesday,
    transport,
    year,
    centreId,
  ].join("|");
  const [prevFilterKey, setPrevFilterKey] = React.useState(filterKey);
  if (filterKey !== prevFilterKey) {
    setPrevFilterKey(filterKey);
    setPage(0);
    setSelected(new Set());
  }

  const { data, isLoading, isFetching } = useWaitlist({
    centreId,
    allCentres: isAllCentres,
    search: debounced,
    status: status || undefined,
    wednesdayAvailable: wednesday === "" ? null : wednesday === "true",
    transportMode: transport || undefined,
    year: year ? Number(year) : undefined,
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const list = data?.items ?? [];
  const total = data?.total ?? 0;
  const [downloading, setDownloading] = React.useState(false);

  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadWaitlistListCsv({
          centreId,
          search: debounced || undefined,
          status: status || undefined,
          wednesdayAvailable: wednesday === "" ? null : wednesday === "true",
          transportMode: transport || undefined,
          year: year ? Number(year) : undefined,
        }),
      );
      feedback.success("Waitlist CSV downloaded");
    } catch {
      feedback.error("Could not download waitlist CSV");
    } finally {
      setDownloading(false);
    }
  }

  const allSelected = list.length > 0 && list.every((w) => selected.has(w.id));
  const toggleOne = (id: string) => {
    if (!selected.has(id) && selected.size >= MAX_BULK_SELECTION) {
      feedback.error(`Select up to ${MAX_BULK_SELECTION} entries`);
      return;
    }
    setSelected((prev) => {
      if (!prev.has(id) && prev.size >= MAX_BULK_SELECTION) return prev;
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };
  const toggleAll = () => {
    if (allSelected) {
      setSelected((prev) => {
        const next = new Set(prev);
        list.forEach((w) => next.delete(w.id));
        return next;
      });
      return;
    }
    const unselected = list.filter((w) => !selected.has(w.id));
    const available = MAX_BULK_SELECTION - selected.size;
    if (unselected.length > available) {
      feedback.error(`Select up to ${MAX_BULK_SELECTION} entries`);
    }
    setSelected((prev) => {
      const next = new Set(prev);
      list
        .filter((w) => !next.has(w.id))
        .slice(0, Math.max(0, available))
        .forEach((w) => next.add(w.id));
      return next;
    });
  };
  const assignBulk = () => {
    if (!bulkCaller || bulkAssign.isPending) return;
    const ids = [...selected];
    bulkAssign.mutate(
      { ids, callerId: bulkCaller },
      {
        onSuccess: () => {
          feedback.success(
            `Assigned caller to ${ids.length} ${ids.length === 1 ? "entry" : "entries"}`,
          );
          setSelected(new Set());
          setBulkCaller("");
        },
        onError: () => feedback.error("Could not assign the caller"),
      },
    );
  };
  const applyBulkPref = () => {
    if (!bulkPref || bulkPrefUpdate.isPending) return;
    const ids = [...selected];
    bulkPrefUpdate.mutate(
      { ids, preference: bulkPref },
      {
        onSuccess: ({ failedIds, updatedIds }) => {
          if (failedIds.length > 0) {
            feedback.error(
              `Updated ${updatedIds.length}; could not update ${failedIds.length}`,
            );
          } else {
            feedback.success(
              `Updated contact preference on ${ids.length} ${ids.length === 1 ? "entry" : "entries"}`,
            );
          }
          if (failedIds.length > 0) {
            setSelected(new Set(failedIds));
          } else {
            setSelected(new Set());
            setBulkPref("");
          }
        },
        onError: () =>
          feedback.error("Could not update the contact preference"),
      },
    );
  };

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Waitlist</div>
          <h1 className="title">Seva waitlist</h1>
          <p className="subtitle">
            Sangat people waiting to be brought into active seva — ordered by
            queue position. People need not be sevadars yet.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Can permission="waitlist.export" centreId={centreId}>
            <SimsActionButton
              type="button"
              className="btn btn-ghost"
              onClick={handleDownloadCsv}
              disabled={downloading}
            >
              <Icon name="download" style={{ width: 14, height: 14 }} />
              {downloading ? "Downloading…" : "Download CSV"}
            </SimsActionButton>
          </Can>
        </div>
      </div>

      {/* toolbar */}
      <SimsSurface
        className="card card-pad list-toolbar"
        style={{ marginBottom: 16 }}
      >
        <div className="searchbar list-toolbar-search">
          <Icon name="search" />
          <input
            placeholder="Search name…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <select
          className="toolbar-select"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">All</option>
          {STATUS_OPTS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <select
          className="toolbar-select"
          value={year}
          onChange={(e) => setYear(e.target.value)}
        >
          <option value="">Any date</option>
          {(data?.years ?? []).map((y) => (
            <option key={y} value={String(y)}>
              Added {y}
            </option>
          ))}
        </select>
        <select
          className="toolbar-select"
          value={wednesday}
          onChange={(e) => setWednesday(e.target.value)}
        >
          <option value="">Wednesday: Any</option>
          {YES_NO_OPTS.map((o) => (
            <option key={o.value} value={o.value}>
              Wednesday: {o.label}
            </option>
          ))}
        </select>
        <select
          className="toolbar-select"
          value={transport}
          onChange={(e) => setTransport(e.target.value)}
        >
          <option value="">Transport: Any</option>
          {TRANSPORT_OPTS.map((o) => (
            <option key={o.value} value={o.value}>
              Transport: {o.label}
            </option>
          ))}
        </select>
        <SimsActionButton
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={clearAllFilters}
        >
          Clear All
        </SimsActionButton>
        <span className="muted list-toolbar-results">
          {total === 1 ? "1 result" : `${total.toLocaleString()} results`}
        </span>
      </SimsSurface>

      {/* bulk-assign bar — appears when one or more rows are ticked */}
      {selected.size > 0 && (
        <SimsSurface
          className="card card-pad"
          style={{
            display: "flex",
            gap: 12,
            alignItems: "center",
            flexWrap: "wrap",
            marginBottom: 12,
            background: "var(--indigo-tint2)",
            border: "1px solid var(--indigo)",
          }}
        >
          <span
            style={{ fontWeight: 700, fontSize: 13.5, color: "var(--ink)" }}
          >
            {selected.size} selected
          </span>
          <div className="grow" style={{ flex: 1 }} />
          <select
            value={bulkCaller}
            onChange={(e) => setBulkCaller(e.target.value)}
            style={{ ...inputStyle, maxWidth: 220 }}
          >
            <option value="">Assign caller…</option>
            {callers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <SimsActionButton
            className="btn btn-primary btn-sm"
            disabled={!bulkCaller || bulkAssign.isPending}
            onClick={assignBulk}
          >
            <Icon name="assign" style={{ width: 15, height: 15 }} />
            {bulkAssign.isPending ? "Assigning…" : `Assign to ${selected.size}`}
          </SimsActionButton>
          <div
            style={{
              width: 1,
              height: 22,
              background: "var(--indigo)",
              opacity: 0.4,
            }}
          />
          <select
            value={bulkPref}
            onChange={(e) =>
              setBulkPref(e.target.value as ContactPreference | "")
            }
            style={{ ...inputStyle, maxWidth: 170 }}
          >
            <option value="">Contact pref…</option>
            {CONTACT_PREF_OPTS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <SimsActionButton
            className="btn btn-primary btn-sm"
            disabled={!bulkPref || bulkPrefUpdate.isPending}
            onClick={applyBulkPref}
          >
            <Icon name="check" style={{ width: 15, height: 15 }} />
            {bulkPrefUpdate.isPending
              ? "Updating…"
              : `Set for ${selected.size}`}
          </SimsActionButton>
          <div
            style={{
              width: 1,
              height: 22,
              background: "var(--indigo)",
              opacity: 0.4,
            }}
          />
          <SimsActionButton
            className="btn btn-soft btn-sm"
            onClick={() => setAssignRotationOpen(true)}
          >
            <Icon name="rotation" style={{ width: 15, height: 15 }} /> Assign to
            rotation…
          </SimsActionButton>
          <SimsActionButton
            className="btn btn-ghost btn-sm"
            onClick={() => setSelected(new Set())}
          >
            Clear
          </SimsActionButton>
        </SimsSurface>
      )}

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginBottom: 12 }}
      />

      {/* Eleven columns fit a 1440px screen; on a narrower one the table
          scrolls inside its card, as the allocation and report tables do. */}
      <SimsSurface className="card" style={{ overflow: "hidden" }}>
        <ScrollCue>
          <SimsRecordsTable
            className="tbl waitlist-tbl"
            style={{ minWidth: 1100 }}
          >
            <thead>
              <tr>
                <th style={{ width: 40, textAlign: "center" }}>
                  <input
                    type="checkbox"
                    aria-label="Select all on this page"
                    checked={allSelected}
                    ref={(el) => {
                      if (el)
                        el.indeterminate =
                          !allSelected && list.some((w) => selected.has(w.id));
                    }}
                    onChange={toggleAll}
                    style={{
                      accentColor: "var(--indigo)",
                      width: 16,
                      height: 16,
                      cursor: "pointer",
                    }}
                  />
                </th>
                <th style={{ width: 56 }}>#</th>
                <th>Name</th>
                <th>Suburb</th>
                <th>Added</th>
                <th>Wed. avail.</th>
                <th>Available now</th>
                <th>Transport</th>
                <th>Contact pref.</th>
                <th style={{ textAlign: "center" }}>Tries</th>
                <th>Status</th>
                <th style={{ width: 40 }}></th>
              </tr>
            </thead>
            <tbody>
              {isLoading && (
                <tr>
                  <td
                    colSpan={12}
                    style={{
                      textAlign: "center",
                      padding: 32,
                      cursor: "default",
                    }}
                  >
                    <span className="faint">Loading waitlist…</span>
                  </td>
                </tr>
              )}
              {!isLoading && list.length === 0 && (
                <tr>
                  <td
                    colSpan={12}
                    style={{
                      textAlign: "center",
                      padding: 32,
                      cursor: "default",
                    }}
                  >
                    <span className="faint">
                      No one on the waitlist for this centre.
                    </span>
                  </td>
                </tr>
              )}
              {list.map((w) => {
                const name = fullName(w.first_name, w.last_name);
                const tries = w.contact_count;
                return (
                  <tr
                    key={w.id}
                    onClick={() => router.push(`/waitlist/${w.id}`)}
                  >
                    <td
                      onClick={(e) => e.stopPropagation()}
                      style={{ textAlign: "center" }}
                    >
                      <input
                        type="checkbox"
                        aria-label={`Select ${name}`}
                        checked={selected.has(w.id)}
                        onChange={() => toggleOne(w.id)}
                        style={{
                          accentColor: "var(--indigo)",
                          width: 16,
                          height: 16,
                          cursor: "pointer",
                        }}
                      />
                    </td>
                    <td>
                      <span
                        className="tnum"
                        style={{
                          display: "grid",
                          placeItems: "center",
                          width: 30,
                          height: 30,
                          borderRadius: 8,
                          background: "var(--indigo-tint)",
                          color: "var(--indigo-700)",
                          fontWeight: 800,
                          fontSize: 13,
                        }}
                      >
                        {w.position ?? "—"}
                      </span>
                    </td>
                    <td>
                      <div className="row" style={{ gap: 8 }}>
                        <Avatar
                          name={name}
                          size={30}
                          src={fileUrl(w.photo_url)}
                        />
                        <div>
                          <div
                            className="row"
                            style={{ gap: "4px 6px", flexWrap: "wrap" }}
                          >
                            <b
                              style={{
                                color: "var(--ink)",
                                whiteSpace: "nowrap",
                              }}
                            >
                              {name}
                            </b>
                            <GenderTag g={w.gender} />
                          </div>
                          {/* Its own line under the name, at the 13px floor; a
                              long cycle name wraps instead of widening the table. */}
                          {w.allocation && (
                            <Badge
                              kind="indigo"
                              style={{
                                maxWidth: "100%",
                                margin: "3px 0 2px",
                                padding: "2px 8px",
                                borderRadius: 8,
                                fontSize: 13,
                                lineHeight: 1.3,
                                whiteSpace: "normal",
                              }}
                            >
                              <span
                                title={`${w.allocation.cycle_status} · ${w.allocation.cycle_name}`}
                              >
                                Already in {w.allocation.cycle_name}
                              </span>
                            </Badge>
                          )}
                          <div className="faint" style={{ fontSize: 11 }}>
                            {w.birth_year ? `${w.birth_year} · ` : ""}
                            {w.assigned_caller ?? "Unassigned"}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td style={{ color: "var(--ink-soft)" }}>
                      {w.suburb ?? "—"}
                    </td>
                    <td
                      className="whitespace-nowrap"
                      style={{ color: "var(--ink-soft)" }}
                    >
                      {w.original_waitlisted_at
                        ? (formatDisplayDate(w.original_waitlisted_at) ?? "—")
                        : "—"}
                    </td>
                    <td>
                      {w.wednesday_available ? (
                        <Badge kind="ok">
                          <Icon name="check" /> Yes
                        </Badge>
                      ) : (
                        <Badge kind="gray">No</Badge>
                      )}
                    </td>
                    <td>
                      {w.is_available === null ? (
                        <span className="faint" style={{ fontSize: 13 }}>
                          —
                        </span>
                      ) : w.is_available ? (
                        <Badge kind="ok">
                          <Icon name="check" /> Yes
                        </Badge>
                      ) : (
                        <Badge kind="gray">No</Badge>
                      )}
                    </td>
                    <td className="whitespace-nowrap">
                      <span style={{ fontSize: 13 }}>
                        {w.transport_mode
                          ? (TRANSPORT_LABEL[w.transport_mode] ??
                            w.transport_mode)
                          : "—"}
                      </span>
                    </td>
                    <td>
                      {w.contact_preference === "YES" ? (
                        <Badge kind="ok">
                          <Icon name="check" /> Yes
                        </Badge>
                      ) : w.contact_preference === "NO" ? (
                        <Badge kind="danger">No</Badge>
                      ) : (
                        <span className="faint" style={{ fontSize: 13 }}>
                          —
                        </span>
                      )}
                    </td>
                    <td style={{ textAlign: "center" }}>
                      <span
                        className="tnum"
                        style={{
                          fontWeight: 700,
                          color:
                            tries === 0 ? "var(--warn)" : "var(--ink-soft)",
                        }}
                      >
                        {tries}
                      </span>
                    </td>
                    <td>
                      <Badge kind={STATUS_BADGE_KIND[w.status] ?? "gray"}>
                        {STATUS_LABEL[w.status] ?? w.status}
                      </Badge>
                    </td>
                    <td style={{ textAlign: "center" }}>
                      <button
                        type="button"
                        className="icon-btn"
                        aria-label={`Edit ${name}`}
                        title="Edit"
                        onClick={(event) => {
                          event.stopPropagation();
                          setEditingId(w.id);
                        }}
                      >
                        <Icon name="edit" style={{ width: 15, height: 15 }} />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </SimsRecordsTable>
        </ScrollCue>
      </SimsSurface>

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginTop: 16 }}
      />

      <AssignToRotationModal
        open={assignRotationOpen}
        onOpenChange={setAssignRotationOpen}
        centreId={centreId}
        entryIds={[...selected]}
        knownEntries={list.filter((w) => selected.has(w.id))}
        onAssigned={() => setSelected(new Set())}
      />

      {editingId && (
        <WaitlistEditModal
          key={editingId}
          entryId={editingId}
          centreId={centreId}
          onClose={() => setEditingId(null)}
        />
      )}
    </div>
  );
}

const TRI_OPTS = [
  { value: "", label: "Unknown" },
  { value: "true", label: "Yes" },
  { value: "false", label: "No" },
];

function TriSelect({
  label,
  value,
  onChange,
}: {
  label: string;
  value: boolean | null;
  onChange: (v: boolean | null) => void;
}) {
  return (
    <div className="col" style={{ gap: 5 }}>
      <span
        className="faint"
        style={{ fontSize: 11, fontWeight: 700, letterSpacing: 0.4 }}
      >
        {label.toUpperCase()}
      </span>
      <select
        style={inputStyle}
        value={value === null ? "" : String(value)}
        onChange={(e) =>
          onChange(e.target.value === "" ? null : e.target.value === "true")
        }
      >
        {TRI_OPTS.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

/**
 * "Change waitlist" quick-edit modal (design parity — the row's pencil icon
 * opens this in place, instead of navigating away). Only surfaces fields
 * WaitlistEntryUpdate actually accepts; contact log, planned-leave and the
 * full contact-history timeline stay on the full detail page, linked below.
 */
function WaitlistEditModal({
  entryId,
  centreId,
  onClose,
}: {
  entryId: string;
  centreId: string | null;
  onClose: () => void;
}) {
  const { data: w, isLoading } = useWaitlistEntry(entryId);
  const { data: callers = [] } = useCallers(centreId);
  const update = useUpdateWaitlistEntry(entryId);
  // Local edits layered over the fetched entry — avoids syncing fetched data
  // into state via an effect; each edited key simply shadows the server value.
  const [overrides, setOverrides] = React.useState<WaitlistPatch>({});
  const draft: WaitlistPatch | null = w
    ? {
        is_available:
          "is_available" in overrides ? overrides.is_available : w.is_available,
        wednesday_available:
          "wednesday_available" in overrides
            ? overrides.wednesday_available
            : w.wednesday_available,
        has_family_dependent:
          "has_family_dependent" in overrides
            ? overrides.has_family_dependent
            : w.has_family_dependent,
        transport_mode:
          "transport_mode" in overrides
            ? overrides.transport_mode
            : w.transport_mode,
        family_arrangement:
          "family_arrangement" in overrides
            ? overrides.family_arrangement
            : w.family_arrangement,
        assigned_caller_id:
          "assigned_caller_id" in overrides
            ? overrides.assigned_caller_id
            : (w.assigned_caller?.id ?? null),
        status: "status" in overrides ? overrides.status : w.status,
        contact_preference:
          "contact_preference" in overrides
            ? overrides.contact_preference
            : (w.contact_preference ?? "UNSPECIFIED"),
      }
    : null;
  const setDraft = (patch: WaitlistPatch) =>
    setOverrides((prev) => ({ ...prev, ...patch }));

  const name = w ? fullName(w.first_name, w.last_name) : "";

  const save = () => {
    if (!draft || Object.keys(overrides).length === 0) {
      onClose();
      return;
    }
    update.mutate(overrides, {
      onSuccess: () => {
        feedback.success("Waitlist entry updated");
        onClose();
      },
      onError: () => feedback.error("Could not update waitlist entry"),
    });
  };

  return (
    <div
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        background: "oklch(0.2 0.01 262 / 45%)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        zIndex: 50,
      }}
    >
      <SimsSurface
        onClick={(e) => e.stopPropagation()}
        className="card"
        style={{
          padding: "26px 28px",
          width: 520,
          maxHeight: "86vh",
          overflowY: "auto",
        }}
      >
        <div style={{ fontSize: 18, fontWeight: 700, marginBottom: 2 }}>
          Change waitlist
        </div>
        {!w || isLoading || !draft ? (
          <p className="faint" style={{ fontSize: 13 }}>
            Loading…
          </p>
        ) : (
          <>
            <p className="faint" style={{ fontSize: 13, marginBottom: 20 }}>
              {name} · Originally waitlisted{" "}
              {formatDisplayDate(w.original_waitlisted_at) ?? "—"}
            </p>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(3, 1fr)",
                gap: 12,
                marginBottom: 16,
              }}
            >
              <TriSelect
                label="Available"
                value={draft.is_available ?? null}
                onChange={(v) => setDraft({ is_available: v })}
              />
              <TriSelect
                label="Wednesday available"
                value={draft.wednesday_available ?? null}
                onChange={(v) => setDraft({ wednesday_available: v })}
              />
              <TriSelect
                label="Family dependent"
                value={draft.has_family_dependent ?? null}
                onChange={(v) => setDraft({ has_family_dependent: v })}
              />
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr",
                gap: 12,
                marginBottom: 16,
              }}
            >
              <Field label="Transport">
                <select
                  style={inputStyle}
                  value={draft.transport_mode ?? ""}
                  onChange={(e) =>
                    setDraft({ transport_mode: e.target.value || null })
                  }
                >
                  <option value="">—</option>
                  {TRANSPORT_OPTS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Family arrangements">
                <input
                  style={inputStyle}
                  value={draft.family_arrangement ?? ""}
                  onChange={(e) =>
                    setDraft({ family_arrangement: e.target.value || null })
                  }
                />
              </Field>
            </div>

            <div className="divider" style={{ margin: "4px 0 16px" }} />

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr",
                gap: 12,
                marginBottom: 20,
              }}
            >
              <Field label="Assigned caller">
                <select
                  style={inputStyle}
                  value={draft.assigned_caller_id ?? ""}
                  onChange={(e) =>
                    setDraft({ assigned_caller_id: e.target.value || null })
                  }
                >
                  <option value="">Unassigned</option>
                  {callers.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Status">
                <select
                  style={inputStyle}
                  value={draft.status ?? ""}
                  onChange={(e) => setDraft({ status: e.target.value })}
                >
                  {STATUS_OPTS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Contact preference">
                <select
                  style={inputStyle}
                  value={draft.contact_preference ?? "UNSPECIFIED"}
                  onChange={(e) =>
                    setDraft({
                      contact_preference: e.target.value as ContactPreference,
                    })
                  }
                >
                  {CONTACT_PREF_OPTS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <p className="faint" style={{ fontSize: 13.5, marginBottom: 20 }}>
              Contact log, planned-leave and full history lives on the{" "}
              <Link
                href={`/waitlist/${entryId}`}
                onClick={onClose}
                style={{
                  fontWeight: 600,
                }}
              >
                full profile
              </Link>
              .
            </p>

            <div
              className="row"
              style={{ gap: 10, justifyContent: "flex-end" }}
            >
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                onClick={onClose}
              >
                Cancel
              </SimsActionButton>
              <SimsActionButton
                type="button"
                className="btn btn-primary"
                onClick={save}
                disabled={update.isPending}
              >
                {update.isPending ? "Saving…" : "Save"}
              </SimsActionButton>
            </div>
          </>
        )}
      </SimsSurface>
    </div>
  );
}
