"use client";

/**
 * Physical ID-card register — centre-scoped list with status / expiry filters.
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Avatar, Badge, Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { downloadIdCardListCsv, useIdCards } from "@/lib/id-cards-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { fileUrl } from "@/lib/api";
import { formatDisplayDate } from "@/lib/utils";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { displayReference } from "@/lib/id-display";

const PAGE_SIZE = 50;

const STATUS_OPTS = [
  "",
  "DRAFT",
  "READY",
  "PRINTED",
  "PRINT_FAILED",
  "DISTRIBUTION_PENDING",
  "ACTIVE",
  "DAMAGED",
  "REVOKED",
  "REPLACED",
  "EXPIRED",
  "RETURNED",
  "VOID",
] as const;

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

export default function IdCardsPage() {
  const { centre, centreId } = useCentre();
  const { canInCentre, isLoading: meLoading } = useCurrentUser();
  const canRead = canInCentre("id_cards.read", centreId);

  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [expiresBefore, setExpiresBefore] = React.useState("");
  const [page, setPage] = React.useState(0);
  const [downloading, setDownloading] = React.useState(false);

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  const filterKey = `${centreId}|${debounced}|${status}|${expiresBefore}`;
  const [prevKey, setPrevKey] = React.useState(filterKey);
  if (filterKey !== prevKey) {
    setPrevKey(filterKey);
    setPage(0);
  }

  const { data, isLoading, isError, refetch } = useIdCards(
    {
      centreId,
      q: debounced || null,
      status: status || null,
      expiresBefore: expiresBefore || null,
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    },
    canRead && !!centreId,
  );

  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadIdCardListCsv({
          centreId,
          q: debounced || null,
          status: status || null,
          expiresBefore: expiresBefore || null,
        }),
      );
      toast.success("ID-card CSV downloaded");
    } catch {
      toast.error("Could not download ID-card CSV");
    } finally {
      setDownloading(false);
    }
  }

  if (meLoading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }
  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <p className="faint">
          You need id_cards.read to view the ID-card register.
        </p>
      </div>
    );
  }

  const items = data?.items ?? [];
  const total = data?.total ?? 0;

  return (
    <div style={{ padding: "20px 24px 40px", maxWidth: 1100 }}>
      <div
        className="row"
        style={{ justifyContent: "space-between", marginBottom: 16, gap: 12 }}
      >
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 750 }}>ID cards</h1>
          <p className="faint" style={{ margin: "4px 0 0", fontSize: 13 }}>
            Physical card register for {centre?.name ?? "this centre"} — issue,
            distribution and handover (PAR-014).
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Can permission="id_cards.export" centreId={centreId}>
            <button
              type="button"
              className="btn"
              onClick={handleDownloadCsv}
              disabled={downloading}
            >
              {downloading ? "Downloading…" : "Download CSV"}
            </button>
          </Can>
          <Can permission="id_cards.write" centreId={centreId}>
            <Link className="btn btn-primary" href="/id-cards/print">
              Paper Print (PDF)
            </Link>
          </Can>
        </div>
      </div>

      <div
        className="row"
        style={{
          gap: 10,
          flexWrap: "wrap",
          marginBottom: 16,
          alignItems: "flex-end",
        }}
      >
        <Field label="Search">
          <input
            style={{ ...inputStyle, minWidth: 200 }}
            placeholder="Name or card code…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </Field>
        <Field label="Status">
          <select
            style={inputStyle}
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {STATUS_OPTS.map((s) => (
              <option key={s || "all"} value={s}>
                {s || "All statuses"}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Expires before">
          <input
            type="date"
            style={inputStyle}
            value={expiresBefore}
            onChange={(e) => setExpiresBefore(e.target.value)}
          />
        </Field>
        <button
          className="btn btn-ghost btn-sm"
          type="button"
          onClick={() => refetch()}
        >
          Refresh
        </button>
      </div>

      {isLoading && <p className="faint">Loading…</p>}
      {isError && (
        <p style={{ color: "var(--discont)" }}>Could not load ID cards.</p>
      )}
      {!isLoading && items.length === 0 && (
        <div className="card card-pad faint" style={{ textAlign: "center" }}>
          No ID cards match these filters. Issue a card from a sevadar’s ID
          &amp; QR tab.
        </div>
      )}

      {items.length > 0 && (
        <div className="card" style={{ overflow: "hidden" }}>
          <table className="table" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th>Sevadar</th>
                <th>Card</th>
                <th>Status</th>
                <th>Issued</th>
                <th>Expires</th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => {
                const name =
                  [c.sevadar_first_name, c.sevadar_last_name]
                    .filter(Boolean)
                    .join(" ") || "—";
                return (
                  <tr key={c.id}>
                    <td>
                      <Link
                        href={`/id-cards/${c.id}`}
                        style={{ color: "inherit", textDecoration: "none" }}
                      >
                        <div className="row" style={{ gap: 10 }}>
                          <Avatar
                            name={name}
                            size={32}
                            square
                            src={fileUrl(c.photo_url)}
                          />
                          <div>
                            <div style={{ fontWeight: 600 }}>{name}</div>
                            <div className="faint" style={{ fontSize: 12 }}>
                              {displayReference(
                                c.sevadar_human_ref,
                                c.legacy_sevadar_id,
                              )}
                            </div>
                          </div>
                        </div>
                      </Link>
                    </td>
                    <td>
                      <code style={{ fontSize: 12.5 }}>{c.card_code}</code>
                    </td>
                    <td>
                      <Badge kind={statusKind(c.status)}>
                        {c.status}
                        {c.is_expired ? " · expired date" : ""}
                      </Badge>
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {formatDisplayDate(c.issued_at.slice(0, 10)) ?? "—"}
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {formatDisplayDate(c.expires_at) ?? "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        onPage={setPage}
      />

      <Can permission="id_cards.write" centreId={centreId}>
        <p className="faint" style={{ marginTop: 16, fontSize: 12.5 }}>
          Tip: open a{" "}
          <Link href="/sevadars" style={{ color: "var(--accent)" }}>
            sevadar profile
          </Link>{" "}
          → ID &amp; QR to issue the first card.
        </p>
      </Can>
    </div>
  );
}
