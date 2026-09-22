"use client";

/**
 * Physical ID-card register — centre-scoped list with status filters.
 */
import * as React from "react";
import Link from "next/link";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Avatar, Badge } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import {
  downloadIdCardListCsv,
  useBulkTransitionIdCards,
  useIdCards,
} from "@/lib/id-cards-api";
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
  if (status === "DAMAGED" || status === "PRINT_FAILED") return "warn";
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
  const [page, setPage] = React.useState(0);
  const [downloading, setDownloading] = React.useState(false);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [voidReason, setVoidReason] = React.useState(
    "Generated output was not physically printed",
  );
  const bulkTransition = useBulkTransitionIdCards();

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  function clearAllFilters() {
    setQ("");
    setDebounced("");
    setStatus("");
    setPage(0);
    setSelected(new Set());
  }

  const filterKey = `${centreId}|${debounced}|${status}`;
  const [prevKey, setPrevKey] = React.useState(filterKey);
  if (filterKey !== prevKey) {
    setPrevKey(filterKey);
    setPage(0);
    setSelected(new Set());
  }

  const { data, isLoading, isError, refetch } = useIdCards(
    {
      centreId,
      q: debounced || null,
      status: status || null,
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
        }),
      );
      feedback.success("ID-card CSV downloaded");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not download ID-card CSV",
        description: "Try again.",
      });
    } finally {
      setDownloading(false);
    }
  }

  function togglePage() {
    const ids = items.map((item) => item.id);
    const allSelected = ids.length > 0 && ids.every((id) => selected.has(id));
    setSelected((previous) => {
      const next = new Set(previous);
      if (allSelected) ids.forEach((id) => next.delete(id));
      else ids.forEach((id) => next.add(id));
      return next;
    });
  }

  async function handleBulkVoid() {
    if (!voidReason.trim()) {
      feedback.error("Enter a reason before voiding");
      return;
    }
    try {
      await bulkTransition.mutateAsync({
        card_ids: Array.from(selected),
        to_status: "VOID",
        reason: voidReason.trim(),
      });
      setSelected(new Set());
      feedback.success("Selected cards marked VOID");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not void selected cards",
        description: "Try again.",
      });
    }
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canRead) {
    return (
      <div className="page fade-in field-sheet field-sheet-list">
        <p className="subtitle">
          You need <code>id_cards.read</code> to view the ID-card register.
        </p>
      </div>
    );
  }

  const items = data?.items ?? [];
  const total = data?.total ?? 0;

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · ID cards</div>
          <h1 className="title">ID cards</h1>
          <p className="subtitle">
            Physical card register for {centre?.name ?? "this centre"} — issue,
            distribution and handover.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Can permission="id_cards.export" centreId={centreId}>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={handleDownloadCsv}
              disabled={downloading}
            >
              <Icon name="download" style={{ width: 14, height: 14 }} />
              {downloading ? "Downloading…" : "Download CSV"}
            </button>
          </Can>
          <Can permission="id_cards.write" centreId={centreId}>
            <Link className="btn btn-primary" href="/id-cards/print">
              Paper Print (PDF)
            </Link>
            <Link className="btn btn-ghost" href="/id-cards/print">
              Badgy Print (XLSX)
            </Link>
          </Can>
        </div>
      </div>

      <div className="card card-pad list-toolbar" style={{ marginBottom: 16 }}>
        <div className="searchbar list-toolbar-search">
          <Icon name="search" />
          <input
            placeholder="Name or card code…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <select
          className="toolbar-select"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          {STATUS_OPTS.map((s) => (
            <option key={s || "all"} value={s}>
              {s || "All statuses"}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={clearAllFilters}
        >
          Clear All
        </button>
        <button
          className="btn btn-ghost btn-sm"
          type="button"
          onClick={() => refetch()}
        >
          Refresh
        </button>
        <span className="muted list-toolbar-results">
          {total.toLocaleString()} results
        </span>
      </div>

      {selected.size > 0 && (
        <Can permission="id_cards.revoke" centreId={centreId}>
          <div
            className="card card-pad"
            style={{
              display: "flex",
              gap: 10,
              alignItems: "center",
              flexWrap: "wrap",
              marginBottom: 16,
              background: "oklch(0.97 0.03 25)",
              border: "1px solid oklch(0.85 0.05 25)",
            }}
          >
            <span style={{ fontSize: 12.5, fontWeight: 600 }}>
              {selected.size} selected
            </span>
            <input
              className="toolbar-select"
              style={{ flex: "1 1 260px" }}
              value={voidReason}
              onChange={(e) => setVoidReason(e.target.value)}
              placeholder="Reason (e.g. Generated output was not physically printed)"
            />
            <button
              type="button"
              className="btn btn-sm"
              style={{ background: "oklch(0.5 0.15 25)", color: "white" }}
              onClick={() => void handleBulkVoid()}
              disabled={bulkTransition.isPending}
            >
              {bulkTransition.isPending ? "Voiding…" : "Void selected"}
            </button>
          </div>
        </Can>
      )}

      {isLoading && <div className="empty card card-pad">Loading…</div>}
      {isError && (
        <div className="empty card card-pad">Could not load ID cards.</div>
      )}
      {!isLoading && !isError && items.length === 0 && (
        <div className="empty card card-pad">
          No ID cards match these filters. Issue a card from a sevadar&rsquo;s
          ID &amp; QR tab, or open the print screen to select eligible active
          sevadars.
          <br />
          <Link href="/id-cards/print">Open card print</Link>
        </div>
      )}

      {items.length > 0 && (
        <div className="card" style={{ overflow: "hidden" }}>
          <table className="tbl">
            <thead>
              <tr>
                <th style={{ width: 40 }}>
                  <input
                    type="checkbox"
                    aria-label="Select page"
                    checked={
                      items.length > 0 &&
                      items.every((item) => selected.has(item.id))
                    }
                    onChange={togglePage}
                  />
                </th>
                <th>Sevadar</th>
                <th>Card</th>
                <th>Issued</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => {
                const name =
                  [c.sevadar_first_name, c.sevadar_last_name]
                    .filter(Boolean)
                    .join(" ") || "—";
                return (
                  <tr key={c.id} style={{ cursor: "default" }}>
                    <td onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        aria-label={`Select ${name}`}
                        checked={selected.has(c.id)}
                        onChange={() =>
                          setSelected((previous) => {
                            const next = new Set(previous);
                            if (next.has(c.id)) next.delete(c.id);
                            else next.add(c.id);
                            return next;
                          })
                        }
                      />
                    </td>
                    <td>
                      <Link
                        href={`/id-cards/${c.id}`}
                        style={{ color: "inherit", textDecoration: "none" }}
                      >
                        <div className="row" style={{ gap: 10 }}>
                          <Avatar
                            name={name}
                            size={30}
                            square
                            src={fileUrl(c.photo_url)}
                          />
                          <div>
                            <div
                              style={{
                                fontWeight: 600,
                                color: "var(--indigo)",
                              }}
                            >
                              {name}
                            </div>
                            <div className="faint" style={{ fontSize: 11 }}>
                              {displayReference(
                                c.sevadar_human_ref,
                                c.simsv1_sevadar_id,
                              )}
                            </div>
                          </div>
                        </div>
                      </Link>
                    </td>
                    <td>
                      <code style={{ fontSize: 12.5 }}>{c.card_code}</code>
                      {c.simsv1_card_id && (
                        <div className="faint" style={{ fontSize: 11 }}>
                          SIMS v1 card ID: {c.simsv1_card_id}
                        </div>
                      )}
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {formatDisplayDate(c.issued_at.slice(0, 10)) ?? "—"}
                    </td>
                    <td>
                      <Badge kind={statusKind(c.status)}>{c.status}</Badge>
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
        style={{ marginTop: 16 }}
      />

      <Can permission="id_cards.write" centreId={centreId}>
        <p className="faint" style={{ marginTop: 16, fontSize: 11.5 }}>
          Tip: open a <Link href="/sevadars">sevadar profile</Link> → ID &amp;
          QR to issue the first card.
        </p>
      </Can>
    </div>
  );
}
