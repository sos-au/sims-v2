"use client";

/**
 * Seva Report — Spec 10 RPT-04 (v1 Seva Report with dynamic certificate columns).
 * Toolbar cascades Event → Category → Area (areas/categories scoped to the
 * selected event's event type). Role lives behind "More filters"; dynamic
 * certificate columns collapse into a single CERTS health badge.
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
import { Avatar, Badge, Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import { useReportEvents } from "@/lib/allocation-api";
import { downloadSevaReportCsv, useSevaReport } from "@/lib/seva-report-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { getTodayIsoDate } from "@/lib/utils";
import type { SevaRole } from "@/lib/api-types";

const ROLES: { value: "" | SevaRole; label: string }[] = [
  { value: "", label: "Any role" },
  { value: "SEVADAR", label: "Sevadar" },
  { value: "HEAD_SEVADAR", label: "Head Sevadar" },
  { value: "SECOND_INCHARGE", label: "Second Incharge" },
  { value: "RELIEF_SEVADAR", label: "Relief Sevadar" },
  { value: "ASSISTANT_SECRETARY", label: "Assistant Secretary" },
  { value: "TREASURER", label: "Treasurer" },
  { value: "CONVENOR", label: "Convenor" },
  { value: "SECRETARY", label: "Secretary" },
  { value: "NATIONAL_TREASURER", label: "National Treasurer" },
  { value: "CHAIRMAN", label: "Chairman" },
  { value: "REPRESENTATIVE", label: "Representative" },
  { value: "THIRD_INCHARGE", label: "Third Incharge" },
  { value: "SECONDARY", label: "Secondary" },
  { value: "SECONDARY_BEFORE", label: "Secondary (Before)" },
  { value: "SECONDARY_AFTER", label: "Secondary (After)" },
];

export default function SevaReportPage() {
  const router = useRouter();
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.seva.read");

  const [search, setSearch] = React.useState("");
  const [eventId, setEventId] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [areaId, setAreaId] = React.useState("");
  const [role, setRole] = React.useState<"" | SevaRole>("");
  const [moreOpen, setMoreOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);

  const { data: events = [] } = useReportEvents(centreId, isAllCentres);
  const { data: tree = [] } = useSevaAreaFullTree(undefined, centreId);
  const eventTypeId = React.useMemo(
    () => events.find((event) => event.id === eventId)?.event_type_id ?? null,
    [events, eventId],
  );
  const eventTree = React.useMemo(
    () =>
      eventTypeId
        ? tree.filter((category) => category.event_type_id === eventTypeId)
        : tree,
    [eventTypeId, tree],
  );
  const categoryOptions = React.useMemo(
    () => eventTree.map((c) => ({ value: c.id, label: c.name })),
    [eventTree],
  );
  const areaOptions = React.useMemo(() => {
    const source = categoryId
      ? (eventTree.find((c) => c.id === categoryId)?.children ?? [])
      : eventTree.flatMap((c) => c.children ?? []);
    return source.map((a) => ({ value: a.id, label: a.name }));
  }, [eventTree, categoryId]);

  const filters = {
    centreId,
    allCentres: isAllCentres,
    eventId: eventId || null,
    categoryId: categoryId || null,
    areaId: areaId || null,
    role: role || null,
  };

  const { data, isLoading, isError, refetch } = useSevaReport(filters, canRead);

  async function onExport() {
    setExporting(true);
    try {
      await downloadSevaReportCsv(filters);
      feedback.success("Seva report CSV downloaded");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not export seva report",
        description: "Check export permission or MFA, then try again.",
      });
    } finally {
      setExporting(false);
    }
  }

  function clearAllFilters() {
    setSearch("");
    setEventId("");
    setCategoryId("");
    setAreaId("");
    setRole("");
    setMoreOpen(false);
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canRead) {
    return (
      <div className="page fade-in">
        <p className="subtitle">
          You do not have permission to view the seva report.
        </p>
        <Link className="btn btn-ghost btn-sm" href="/reports">
          <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
        </Link>
      </div>
    );
  }

  const allRows = data?.rows ?? [];
  const q = search.trim().toLowerCase();
  const rows = q
    ? allRows.filter((r) =>
        [r.first_name, r.last_name]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(q),
      )
    : allRows;
  const summary = data?.summary;
  const today = getTodayIsoDate();

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <Link
            href="/reports"
            className="row"
            style={{ gap: 6, fontSize: 12.5 }}
          >
            <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
          </Link>
          <h1 className="title" style={{ marginTop: 8 }}>
            Seva Report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — active seva assignments by event,
            category and area, with certificate health.
          </p>
        </div>
        <Can permission="reports.seva.export" centreId={centreId}>
          <SimsActionButton
            type="button"
            className="btn btn-ghost"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Download CSV"}
          </SimsActionButton>
        </Can>
      </div>

      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search sevadar…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="toolbar-select"
            value={eventId}
            onChange={(e) => {
              setEventId(e.target.value);
              setCategoryId("");
              setAreaId("");
            }}
          >
            <option value="">All events</option>
            {events.map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.name}
              </option>
            ))}
          </select>
          <select
            className="toolbar-select"
            value={categoryId}
            onChange={(e) => {
              setCategoryId(e.target.value);
              setAreaId("");
            }}
          >
            <option value="">All categories</option>
            {categoryOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <select
            className="toolbar-select"
            value={areaId}
            onChange={(e) => setAreaId(e.target.value)}
          >
            <option value="">All areas</option>
            {areaOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setMoreOpen((v) => !v)}
          >
            More filters
          </SimsActionButton>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
          <span className="muted list-toolbar-results">
            {summary
              ? `${rows.length.toLocaleString()} of ${(summary.truncated ? summary.total_count : summary.row_count).toLocaleString()} results`
              : ""}
          </span>
        </div>

        {moreOpen && (
          <div
            className="filter-panel-grid"
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 12,
              marginTop: 14,
              paddingTop: 14,
              borderTop: "1px solid var(--line-soft)",
            }}
          >
            <Field label="Role">
              <select
                style={inputStyle}
                value={role}
                onChange={(e) => {
                  const selectedRole = ROLES.find(
                    (option) => option.value === e.target.value,
                  )?.value;
                  if (selectedRole !== undefined) setRole(selectedRole);
                }}
              >
                {ROLES.map((r) => (
                  <option key={r.value || "any"} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        )}
      </SimsSurface>
      {summary?.truncated && (
        <div className="faint" style={{ fontSize: 13, marginBottom: 12 }}>
          Report is limited to first {summary.row_count} assignments.
        </div>
      )}

      {isError && (
        <SimsSurface
          className="empty card card-pad"
          style={{ marginBottom: 16 }}
        >
          Could not load report.{" "}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </SimsActionButton>
        </SimsSurface>
      )}
      {isLoading && (
        <SimsSurface className="empty card card-pad">Loading…</SimsSurface>
      )}
      {!isLoading && !isError && rows.length === 0 && (
        <SimsSurface className="empty card card-pad">
          No active seva assignments in scope.
        </SimsSurface>
      )}

      {!isLoading && rows.length > 0 && (
        <SimsSurface className="card" style={{ overflow: "auto" }}>
          <SimsRecordsTable className="tbl">
            <thead>
              <tr>
                <th>Sevadar</th>
                <th>Category</th>
                <th>Area</th>
                <th>Certs</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const name =
                  [r.first_name, r.last_name].filter(Boolean).join(" ") || "—";
                const certs = Object.values(r.certificates);
                const hasExpired = certs.some(
                  (c) => c.expiry_date && c.expiry_date < today,
                );
                return (
                  <tr
                    key={r.seva_id}
                    onClick={() =>
                      router.push(
                        `/sevadars/${r.sevadar_id}?tab=${encodeURIComponent("Seva history")}`,
                      )
                    }
                  >
                    <td>
                      <div className="row" style={{ gap: 10 }}>
                        <Avatar name={name} size={26} />
                        <b style={{ color: "var(--indigo)" }}>{name}</b>
                      </div>
                    </td>
                    <td className="faint">{r.category_name}</td>
                    <td className="faint">{r.area_name}</td>
                    <td>
                      <Badge kind={hasExpired ? "danger" : "ok"}>
                        {hasExpired ? "Attention" : "OK"}
                      </Badge>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </SimsRecordsTable>
        </SimsSurface>
      )}
    </div>
  );
}
