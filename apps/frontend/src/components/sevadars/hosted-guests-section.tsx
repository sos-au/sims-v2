"use client";

import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  useEndHostedGuest,
  useHostedGuests,
  useImportHostedGuest,
  type GuestHandoffPacket,
  type HostedGuestRecord,
} from "@/lib/hosted-guests-api";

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

export function HostedGuestsSection() {
  const { centreId } = useCentre();
  const { canInCentre } = useCurrentUser();
  const canWrite = Boolean(centreId && canInCentre("sevadar.write", centreId));
  const { data, isLoading } = useHostedGuests(centreId ?? undefined);
  const importGuest = useImportHostedGuest();
  const endGuest = useEndHostedGuest();
  const [jsonText, setJsonText] = React.useState("");
  const [open, setOpen] = React.useState(false);

  if (!centreId || !canWrite) return null;

  const onImport = () => {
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
      { packet, ops_centre_id: centreId },
      {
        onSuccess: (row) => {
          toast.success(
            `Hosted guest imported (${row.display_name ?? row.home_centre_code})`,
          );
          setJsonText("");
        },
        onError: (error) =>
          toast.error(errDetail(error, "Could not import hosted guest")),
      },
    );
  };

  const onEnd = (row: HostedGuestRecord) => {
    if (!window.confirm(`End visit for ${row.display_name ?? "guest"}?`))
      return;
    endGuest.mutate(row.id, {
      onSuccess: () => toast.success("Hosted guest visit ended"),
      onError: (error) => toast.error(errDetail(error, "Could not end visit")),
    });
  };

  const items = data?.items ?? [];

  return (
    <section style={{ marginTop: 18 }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        style={{
          background: "none",
          border: "none",
          padding: 0,
          marginBottom: open ? 10 : 0,
          fontSize: 12.5,
          fontWeight: 600,
          color: "var(--indigo)",
          cursor: "pointer",
        }}
      >
        {open ? "−" : "+"} Hosted guests (cross-centre)
      </button>
      {open && (
        <div className="card card-pad">
          <p
            className="faint"
            style={{ fontSize: 12.5, marginTop: 0, marginBottom: 12 }}
          >
            When each centre runs its own SIMS database, import a handoff packet
            from the home centre to register a visiting sevadar here for local
            attendance, seva, and QR.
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
          <div
            className="row"
            style={{ justifyContent: "space-between", gap: 12 }}
          >
            <span className="faint" style={{ fontSize: 12 }}>
              {isLoading
                ? "Loading hosted guests…"
                : items.length === 0
                  ? "No hosted guests at this centre."
                  : `${items.length} hosted guest${items.length === 1 ? "" : "s"} at this centre.`}
            </span>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={!jsonText.trim() || importGuest.isPending}
              onClick={onImport}
            >
              {importGuest.isPending ? "Importing…" : "Import hosted guest"}
            </button>
          </div>
          {items.length > 0 && (
            <div style={{ display: "grid", gap: 8, marginTop: 14 }}>
              {items.map((row) => (
                <div
                  key={row.id}
                  className="row"
                  style={{
                    justifyContent: "space-between",
                    gap: 12,
                    fontSize: 13,
                    padding: "10px 0 0",
                    borderTop: "1px solid var(--line-soft)",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>
                      {row.display_name ?? "Guest sevadar"}{" "}
                      <span className="faint">from {row.home_centre_name}</span>
                    </div>
                    <div className="faint">
                      {row.status} · home ref {row.home_centre_code}
                      {row.reason ? ` · ${row.reason}` : ""}
                    </div>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    <Link
                      href={`/sevadars/${row.local_sevadar_id}`}
                      className="btn btn-sm btn-ghost"
                    >
                      Open profile
                    </Link>
                    {row.status === "ACTIVE" && (
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        disabled={endGuest.isPending}
                        onClick={() => onEnd(row)}
                      >
                        End visit
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
