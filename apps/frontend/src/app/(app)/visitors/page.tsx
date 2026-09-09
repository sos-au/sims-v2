"use client";

/**
 * Interstate Sevadars — full-page home for cross-centre hosted guests. Was previously a
 * collapsible disclosure at the bottom of the Sevadars list; promoted to its
 * own PEOPLE nav item + page per the updated design. Sevadars list and each
 * sevadar profile's Placements tab both link here.
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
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

const STATUSES = ["All", "Active", "Departed"] as const;
type StatusFilter = (typeof STATUSES)[number];

function errDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          return String((item as { msg: unknown }).msg);
        }
        return null;
      })
      .filter(Boolean);
    if (parts.length) return parts.join("; ");
  }
  return fallback;
}

export default function InterstateSevadarsPage() {
  const { centre, centreId } = useCentre();
  const { canInCentre } = useCurrentUser();
  const canWrite = Boolean(centreId && canInCentre("sevadar.write", centreId));
  const { data, isLoading, isError, error } = useHostedGuests(
    centreId ?? undefined,
  );
  const importGuest = useImportHostedGuest();
  const endGuest = useEndHostedGuest();

  const [showImport, setShowImport] = React.useState(false);
  const [jsonText, setJsonText] = React.useState("");
  const [q, setQ] = React.useState("");
  const [status, setStatus] = React.useState<StatusFilter>("All");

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
      toast.error("Paste valid handoff JSON from the home centre export");
      return;
    }
    importGuest.mutate(
      { packet, ops_centre_id: centreId ?? undefined },
      {
        onSuccess: (row) => {
          toast.success(
            `Hosted guest imported (${row.display_name ?? row.home_centre_code})`,
          );
          if (centreId && row.ops_centre_id !== centreId) {
            toast.message(
              `Guest is registered at ${row.ops_centre_name ?? "the ops centre in the handoff"}. Switch centre to view them here.`,
            );
          }
          setJsonText("");
          setShowImport(false);
        },
        onError: (error) =>
          toast.error(errDetail(error, "Could not import hosted guest")),
      },
    );
  }

  function onEnd(row: HostedGuestRecord) {
    if (!window.confirm(`End visit for ${row.display_name ?? "guest"}?`))
      return;
    endGuest.mutate(row.id, {
      onSuccess: () => toast.success("Hosted guest visit ended"),
      onError: (error) => toast.error(errDetail(error, "Could not end visit")),
    });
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
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setShowImport((v) => !v)}
          >
            <Icon name="plus" /> Import handoff
          </button>
        )}
      </div>

      {showImport && (
        <div className="card card-pad" style={{ marginBottom: 20 }}>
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
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setShowImport(false)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={!jsonText.trim() || importGuest.isPending}
              onClick={onImport}
            >
              {importGuest.isPending ? "Importing…" : "Import hosted guest"}
            </button>
          </div>
        </div>
      )}

      <div className="card card-pad" style={{ marginBottom: 16 }}>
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
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </button>
          <span className="muted list-toolbar-results">
            {activeCount} active · {filtered.length} total
          </span>
        </div>
      </div>

      <div className="card" style={{ overflow: "hidden" }}>
        <table className="tbl">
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
                  <span className="faint">
                    {errDetail(error, "Could not load interstate sevadars.")}
                  </span>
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
                          style={{ fontWeight: 700, color: "var(--ink)" }}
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
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={endGuest.isPending}
                        onClick={() => onEnd(row)}
                      >
                        End visit
                      </button>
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
        </table>
      </div>
    </div>
  );
}
