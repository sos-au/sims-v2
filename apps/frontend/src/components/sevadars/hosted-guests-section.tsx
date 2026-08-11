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
    <section style={{ marginTop: 24 }}>
      <h2 className="sec" style={{ fontSize: 14, marginBottom: 8 }}>
        Hosted guests (cross-centre)
      </h2>
      <p
        className="faint"
        style={{ fontSize: 13, marginTop: 0, marginBottom: 12 }}
      >
        When each centre runs its own SIMS database, import a handoff packet
        from the home centre to register a visiting sevadar here for local
        attendance, seva, and QR.
      </p>
      <div
        style={{
          display: "grid",
          gap: 8,
          marginBottom: 14,
          padding: 12,
          border: "1px solid var(--line)",
          borderRadius: 8,
        }}
      >
        <label style={{ fontSize: 13 }}>
          Handoff JSON
          <textarea
            value={jsonText}
            onChange={(e) => setJsonText(e.target.value)}
            rows={4}
            placeholder='Paste export from home centre ({"packet":{...}} or packet object)'
            style={{
              display: "block",
              width: "100%",
              marginTop: 4,
              fontFamily: "monospace",
            }}
          />
        </label>
        <button
          type="button"
          className="btn btn-sm"
          disabled={!jsonText.trim() || importGuest.isPending}
          onClick={onImport}
        >
          {importGuest.isPending ? "Importing…" : "Import hosted guest"}
        </button>
      </div>
      {isLoading ? (
        <p className="faint">Loading hosted guests…</p>
      ) : items.length === 0 ? (
        <p className="faint">No hosted guests at this centre.</p>
      ) : (
        <div style={{ display: "grid", gap: 8 }}>
          {items.map((row) => (
            <div
              key={row.id}
              className="row"
              style={{
                justifyContent: "space-between",
                gap: 12,
                fontSize: 13,
                padding: "8px 0",
                borderBottom: "1px solid var(--line)",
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
    </section>
  );
}
