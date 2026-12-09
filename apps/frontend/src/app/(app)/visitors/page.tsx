"use client";

/**
 * Interstate Sevadars — full-page home for cross-centre hosted guests. Was previously a
 * collapsible disclosure at the bottom of the Sevadars list; promoted to its
 * own PEOPLE nav item + page per the updated design. Sevadars list and each
 * sevadar profile's Placements tab both link here.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Avatar, Badge } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate } from "@/lib/utils";
import {
  useEndHostedGuest,
  useHostedGuests,
  useImportHostedGuest,
  type GuestHandoffPacket,
  type HostedGuestRecord,
} from "@/lib/hosted-guests-api";
import { normalizeApiError } from "@/lib/api-error";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";

const STATUSES = ["All", "Active", "Departed"] as const;
type StatusFilter = (typeof STATUSES)[number];

export default function InterstateSevadarsPage() {
  const { centre, centreId } = useCentre();
  const { canInCentre } = useCurrentUser();
  const canWrite = Boolean(centreId && canInCentre("sevadar.write", centreId));
  const { data, isLoading, isError, error } = useHostedGuests(
    centreId ?? undefined,
  );
  const importGuest = useImportHostedGuest();
  const loadError = isError
    ? normalizeApiError(error, {
        title: "Could not load interstate sevadars",
        description: "Try again.",
      })
    : null;
  const endGuest = useEndHostedGuest();

  const [showImport, setShowImport] = React.useState(false);
  const [jsonText, setJsonText] = React.useState("");
  const [q, setQ] = React.useState("");
  const [status, setStatus] = React.useState<StatusFilter>("All");
  const [endRow, setEndRow] = React.useState<HostedGuestRecord | null>(null);

  function clearAllFilters() {
    setQ("");
    setStatus("All");
  }

  const items = data?.items ?? [];
  const activeCount = items.filter((g) => g.status === "ACTIVE").length;

  const filtered = items.filter((g) => {
    if (status === "Active" && g.status !== "ACTIVE") return false;
    if (status === "Departed" && g.status !== "ENDED") return false;
    if (q.trim()) {
      const needle = q.trim().toLowerCase();
      if (!(g.display_name ?? "").toLowerCase().includes(needle)) return false;
    }
    return true;
  });

  function onImport() {
    let packet: GuestHandoffPacket;
    try {
      const parsed = JSON.parse(jsonText) as
        { packet?: GuestHandoffPacket } | GuestHandoffPacket;
      packet =
        "packet" in parsed && parsed.packet
          ? parsed.packet
          : (parsed as GuestHandoffPacket);
    } catch {
      feedback.error("Paste valid handoff JSON from the home centre export");
      return;
    }
    importGuest.mutate(
      { packet, ops_centre_id: centreId ?? undefined },
      {
        onSuccess: (row) => {
          feedback.success(
            `Hosted guest imported (${row.display_name ?? row.home_centre_code})`,
          );
          if (centreId && row.ops_centre_id !== centreId) {
            feedback.info(
              `Guest is registered at ${row.ops_centre_name ?? "the ops centre in the handoff"}. Switch centre to view them here.`,
            );
          }
          setJsonText("");
          setShowImport(false);
        },
        onError: (error) =>
          feedback.errorFrom(error, {
            title: "Could not import hosted guest",
            description: "Try again.",
          }),
      },
    );
  }

  function onEnd(row: HostedGuestRecord) {
    setEndRow(row);
  }

  async function confirmEnd() {
    if (!endRow) return;
    await endGuest.mutateAsync(endRow.id);
    feedback.success("Hosted guest visit ended");
  }

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"}</div>
          <h1 className="title">Interstate Sevadars</h1>
          <p className="subtitle">
            Sevadars hosted here from other centres during events like Master
            Tour or National Satsang — registered from a home-centre handoff
            packet.
          </p>
        </div>
        {canWrite && (
          <SimsActionButton
            type="button"
            className="btn btn-primary"
            onClick={() => setShowImport((v) => !v)}
          >
            <Icon name="plus" /> Import handoff
          </SimsActionButton>
        )}
      </div>

      {showImport && (
        <SimsSurface className="card card-pad" style={{ marginBottom: 20 }}>
          <p className="faint" style={{ fontSize: 12.5, marginTop: 0 }}>
            Paste the export from the home centre to register a visiting sevadar
            here for local attendance, seva, and QR.
          </p>
          <textarea
            aria-label="Handoff JSON"
            value={jsonText}
            onChange={(e) => setJsonText(e.target.value)}
            rows={3}
            placeholder='Paste export from home centre ({"packet":{...}} or packet object)'
            style={{
              display: "block",
              width: "100%",
              marginBottom: 10,
              padding: "9px 10px",
              border: "1px solid var(--line-strong)",
              borderRadius: 7,
              fontSize: 12.5,
              fontFamily: "monospace",
              resize: "vertical",
            }}
          />
          <div className="row" style={{ justifyContent: "flex-end", gap: 10 }}>
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setShowImport(false)}
            >
              Cancel
            </SimsActionButton>
            <SimsActionButton
              type="button"
              className="btn btn-primary btn-sm"
              disabled={!jsonText.trim() || importGuest.isPending}
              onClick={onImport}
            >
              {importGuest.isPending ? "Importing…" : "Import hosted guest"}
            </SimsActionButton>
          </div>
        </SimsSurface>
      )}

      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search name…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <div className="seg">
            {STATUSES.map((s) => (
              <button
                key={s}
                className={status === s ? "on" : ""}
                onClick={() => setStatus(s)}
              >
                {s}
              </button>
            ))}
          </div>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
          <span className="muted list-toolbar-results">
            {activeCount} active · {filtered.length} total
          </span>
        </div>
      </SimsSurface>

      <SimsSurface className="card" style={{ overflow: "hidden" }}>
        <SimsRecordsTable className="tbl">
          <thead>
            <tr>
              <th style={{ width: "28%" }}>Guest</th>
              <th>Home centre</th>
              <th>Reason</th>
              <th>Arrived</th>
              <th>Status</th>
              <th style={{ width: 120 }}></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td
                  colSpan={6}
                  style={{
                    textAlign: "center",
                    padding: "32px",
                    cursor: "default",
                  }}
                >
                  <span className="faint">Loading interstate sevadars…</span>
                </td>
              </tr>
            )}
            {!isLoading && isError && (
              <tr>
                <td
                  colSpan={6}
                  style={{
                    textAlign: "center",
                    padding: "32px",
                    cursor: "default",
                  }}
                >
                  <span className="faint">{loadError?.description}</span>
                </td>
              </tr>
            )}
            {!isLoading && !isError && filtered.length === 0 && (
              <tr>
                <td
                  colSpan={6}
                  style={{
                    textAlign: "center",
                    padding: "32px",
                    cursor: "default",
                  }}
                >
                  <span className="faint">
                    {items.length === 0
                      ? "No hosted guests at this centre yet."
                      : "No interstate sevadars match these filters."}
                  </span>
                </td>
              </tr>
            )}
            {filtered.map((row) => {
              const name = row.display_name ?? "Guest sevadar";
              return (
                <tr key={row.id}>
                  <td>
                    <div className="row" style={{ gap: 11 }}>
                      <Avatar name={name} size={32} />
                      <div style={{ minWidth: 0 }}>
                        <Link
                          href={`/sevadars/${row.local_sevadar_id}`}
                          style={{ fontWeight: 700 }}
                        >
                          {name}
                        </Link>
                        <div className="faint" style={{ fontSize: 12 }}>
                          home ref {row.home_centre_code}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td>{row.home_centre_name}</td>
                  <td className="faint">{row.reason || "—"}</td>
                  <td className="faint">
                    {formatDisplayDate(row.valid_from) ?? "—"}
                  </td>
                  <td>
                    <Badge kind={row.status === "ACTIVE" ? "ok" : "gray"}>
                      {row.status === "ACTIVE" ? "Active" : "Departed"}
                    </Badge>
                  </td>
                  <td>
                    {row.status === "ACTIVE" ? (
                      <SimsActionButton
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={endGuest.isPending}
                        onClick={() => onEnd(row)}
                      >
                        End visit
                      </SimsActionButton>
                    ) : (
                      <span className="faint" style={{ fontSize: 12 }}>
                        {formatDisplayDate(row.valid_to) ?? "Ended"}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </SimsRecordsTable>
      </SimsSurface>
      <ConfirmDialog
        open={endRow !== null}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setEndRow(null);
        }}
        title="End hosted guest visit?"
        description={
          endRow
            ? `End the visit for ${endRow.display_name ?? "this guest"}?`
            : "The guest visit will be marked as ended."
        }
        confirmLabel="End visit"
        destructive
        pending={endGuest.isPending}
        onConfirm={confirmEnd}
      />
    </div>
  );
}
