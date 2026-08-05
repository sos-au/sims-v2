"use client";

/**
 * ID-card detail — status timeline and allowed transitions / replace.
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Avatar, Badge, Field, inputStyle } from "@/components/primitives";
import {
  useIdCard,
  useReplaceIdCard,
  useTransitionIdCard,
} from "@/lib/id-cards-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { fileUrl } from "@/lib/api";
import { formatDisplayDate } from "@/lib/utils";

const NEXT: Record<string, string[]> = {
  DRAFT: ["READY", "VOID"],
  READY: ["PRINTED", "DRAFT", "VOID"],
  PRINTED: ["DISTRIBUTION_PENDING", "PRINT_FAILED", "VOID"],
  PRINT_FAILED: ["READY", "PRINTED", "VOID"],
  DISTRIBUTION_PENDING: ["ACTIVE", "RETURNED", "VOID"],
  ACTIVE: ["REVOKED", "EXPIRED", "DAMAGED", "RETURNED"],
  DAMAGED: ["REVOKED", "VOID"],
  RETURNED: ["VOID", "REVOKED"],
};

const REVOKE = new Set(["REVOKED", "VOID", "REPLACED"]);

function statusKind(
  status: string,
): "ok" | "warn" | "danger" | "gray" | "indigo" {
  if (status === "ACTIVE") return "ok";
  if (
    status === "DISTRIBUTION_PENDING" ||
    status === "READY" ||
    status === "PRINTED"
  )
    return "indigo";
  if (status === "DAMAGED" || status === "PRINT_FAILED" || status === "EXPIRED")
    return "warn";
  if (status === "REVOKED" || status === "VOID") return "danger";
  return "gray";
}

export default function IdCardDetailPage() {
  const params = useParams<{ id: string }>();
  const cardId = params.id;
  const router = useRouter();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("id_cards.read");
  const canWrite = can("id_cards.write");
  const canRevoke = can("id_cards.revoke");

  const { data: card, isLoading, isError } = useIdCard(cardId, canRead);
  const transition = useTransitionIdCard(cardId);
  const replace = useReplaceIdCard(cardId);

  const [toStatus, setToStatus] = React.useState("");
  const [reason, setReason] = React.useState("");
  const [handedTo, setHandedTo] = React.useState<"SELF" | "OTHER">("SELF");
  const [handoverDetails, setHandoverDetails] = React.useState("");
  const statusKey = card?.status ?? "";
  const [prevStatus, setPrevStatus] = React.useState(statusKey);
  if (statusKey !== prevStatus) {
    setPrevStatus(statusKey);
    setToStatus("");
    setReason("");
  }

  if (meLoading || isLoading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }
  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <p className="faint">You need id_cards.read to view this card.</p>
      </div>
    );
  }
  if (isError || !card) {
    return (
      <div style={{ padding: 24 }}>
        <p style={{ color: "var(--discont)" }}>ID card not found.</p>
        <Link href="/id-cards">Back to register</Link>
      </div>
    );
  }

  const name =
    [card.sevadar_first_name, card.sevadar_last_name]
      .filter(Boolean)
      .join(" ") || "—";
  const nextStatuses = (NEXT[card.status] ?? []).filter(
    (s) => !REVOKE.has(s) || canRevoke,
  );

  async function onTransition(e: React.FormEvent) {
    e.preventDefault();
    if (!toStatus) return;
    try {
      await transition.mutateAsync({
        to_status: toStatus,
        reason: reason || null,
        handover:
          toStatus === "ACTIVE"
            ? {
                handed_to: handedTo,
                handover_details:
                  handedTo === "OTHER" ? handoverDetails || null : null,
              }
            : undefined,
      });
      toast.success(`Card marked ${toStatus}`);
    } catch {
      toast.error("Transition failed");
    }
  }

  async function onReplace() {
    if (
      !window.confirm(
        "Replace this card? The current card becomes REPLACED and a new DRAFT card is issued.",
      )
    )
      return;
    try {
      const next = await replace.mutateAsync({});
      toast.success("Replacement card issued");
      router.push(`/id-cards/${next.id}`);
    } catch {
      toast.error("Replace failed — need id_cards.revoke");
    }
  }

  return (
    <div style={{ padding: "20px 24px 40px", maxWidth: 860 }}>
      <Link
        href="/id-cards"
        className="faint"
        style={{
          fontSize: 13,
          display: "inline-flex",
          gap: 6,
          marginBottom: 12,
        }}
      >
        <Icon name="chevLeft" /> ID-card register
      </Link>

      <div
        className="row"
        style={{ gap: 14, alignItems: "center", marginBottom: 20 }}
      >
        <Avatar name={name} size={48} square src={fileUrl(card.photo_url)} />
        <div style={{ flex: 1 }}>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 750 }}>{name}</h1>
          <div className="faint" style={{ fontSize: 13 }}>
            <code>{card.card_code}</code>
            {" · "}
            <Link href={`/sevadars/${card.sevadar_id}`}>Open sevadar</Link>
          </div>
        </div>
        <Badge kind={statusKind(card.status)}>
          {card.status}
          {card.is_expired ? " · date expired" : ""}
        </Badge>
      </div>

      <div
        className="card card-pad"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 14,
          marginBottom: 20,
        }}
      >
        <div>
          <div className="faint" style={{ fontSize: 11.5 }}>
            Issued
          </div>
          <div>{formatDisplayDate(card.issued_at.slice(0, 10)) ?? "—"}</div>
        </div>
        <div>
          <div className="faint" style={{ fontSize: 11.5 }}>
            Expires
          </div>
          <div>{formatDisplayDate(card.expires_at) ?? "—"}</div>
        </div>
        <div>
          <div className="faint" style={{ fontSize: 11.5 }}>
            Handover
          </div>
          <div>
            {card.handed_to
              ? `${card.handed_to}${
                  card.handed_over_at
                    ? ` · ${formatDisplayDate(card.handed_over_at.slice(0, 10))}`
                    : ""
                }`
              : "—"}
          </div>
        </div>
        <div>
          <div className="faint" style={{ fontSize: 11.5 }}>
            Comments
          </div>
          <div>{card.comments || "—"}</div>
        </div>
      </div>

      <Can permission="id_cards.write">
        {canWrite && nextStatuses.length > 0 && (
          <form
            onSubmit={onTransition}
            className="card card-pad"
            style={{ marginBottom: 20 }}
          >
            <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Update status</h2>
            <div
              className="row"
              style={{ gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}
            >
              <Field label="Next status">
                <select
                  style={inputStyle}
                  value={toStatus}
                  onChange={(e) => setToStatus(e.target.value)}
                  required
                >
                  <option value="">Choose…</option>
                  {nextStatuses.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Reason">
                <input
                  style={{ ...inputStyle, minWidth: 200 }}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Optional"
                />
              </Field>
              {toStatus === "ACTIVE" && (
                <>
                  <Field label="Handed to">
                    <select
                      style={inputStyle}
                      value={handedTo}
                      onChange={(e) =>
                        setHandedTo(e.target.value as "SELF" | "OTHER")
                      }
                    >
                      <option value="SELF">SELF</option>
                      <option value="OTHER">OTHER</option>
                    </select>
                  </Field>
                  {handedTo === "OTHER" && (
                    <Field label="Handover details">
                      <input
                        style={{ ...inputStyle, minWidth: 200 }}
                        value={handoverDetails}
                        onChange={(e) => setHandoverDetails(e.target.value)}
                        required
                      />
                    </Field>
                  )}
                </>
              )}
              <button
                className="btn btn-primary"
                type="submit"
                disabled={transition.isPending || !toStatus}
              >
                {transition.isPending ? "Saving…" : "Apply"}
              </button>
            </div>
          </form>
        )}
      </Can>

      <Can permission="id_cards.revoke">
        {canRevoke &&
          [
            "DRAFT",
            "READY",
            "PRINTED",
            "PRINT_FAILED",
            "DISTRIBUTION_PENDING",
            "ACTIVE",
            "DAMAGED",
          ].includes(card.status) && (
            <div className="card card-pad" style={{ marginBottom: 20 }}>
              <h2 style={{ margin: "0 0 8px", fontSize: 16 }}>Replace card</h2>
              <p className="faint" style={{ margin: "0 0 12px", fontSize: 13 }}>
                Retires this card as REPLACED and issues a new DRAFT successor
                (one live card per sevadar).
              </p>
              <button
                className="btn btn-ghost"
                type="button"
                onClick={onReplace}
                disabled={replace.isPending}
              >
                {replace.isPending ? "Replacing…" : "Replace with new card"}
              </button>
            </div>
          )}
      </Can>

      <Section title="Event history">
        {(card.events ?? []).length === 0 && (
          <p className="faint">No events recorded.</p>
        )}
        <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
          {(card.events ?? []).map((ev) => (
            <li
              key={ev.id}
              style={{
                padding: "10px 0",
                borderBottom: "1px solid var(--line)",
                fontSize: 13.5,
              }}
            >
              <strong>{ev.event_type}</strong>
              <span className="faint">
                {" "}
                · {formatDisplayDate(ev.occurred_at.slice(0, 10)) ?? "—"} ·{" "}
                {ev.source}
              </span>
              {ev.reason ? (
                <div className="faint" style={{ marginTop: 2 }}>
                  {ev.reason}
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section style={{ marginBottom: 24 }}>
      <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>{title}</h2>
      {children}
    </section>
  );
}
