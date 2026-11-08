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
  downloadBadgyPackage,
  downloadIdCardListCsv,
  downloadPaperPrintPdf,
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
  "PRINTED",
  "ACTIVE",
  "DAMAGED",
  "REVOKED",
  "RETURNED",
] as const;
const BULK_SELECTABLE_STATUS: Record<string, true> = {
  DRAFT: true,
  PRINTED: true,
  ACTIVE: true,
  DAMAGED: true,
};

function statusKind(
  status: string,
): "ok" | "warn" | "danger" | "gray" | "indigo" {
  if (status === "ACTIVE") return "ok";
  if (status === "PRINTED") return "indigo";
  if (status === "DAMAGED") return "warn";
  if (status === "REVOKED") return "danger";
  return "gray";
}

export default function IdCardsPage() {
  const { centre, centreId, isAllCentres } = useCentre();
  const { canInCentre, isLoading: meLoading } = useCurrentUser();
  const canRead = canInCentre("id_cards.read", centreId);
  const canRevoke = canInCentre("id_cards.revoke", centreId);

  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [page, setPage] = React.useState(0);
  const [downloading, setDownloading] = React.useState(false);
  const [printing, setPrinting] = React.useState<null | "paper" | "badgy">(
    null,
  );
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const sevadarMap = React.useRef<Map<string, string>>(new Map());
  const [bulkStatus, setBulkStatus] = React.useState<
    "" | "PRINTED" | "ACTIVE" | "REVOKED"
  >("");
  const [bulkReason, setBulkReason] = React.useState("");
  const [handedTo, setHandedTo] = React.useState<"SELF" | "OTHER">("SELF");
  const [handoverDetails, setHandoverDetails] = React.useState("");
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

  const filterKey = `${isAllCentres ? "all" : centreId}|${debounced}|${status}`;
  const [prevKey, setPrevKey] = React.useState(filterKey);
  if (filterKey !== prevKey) {
    setPrevKey(filterKey);
    setPage(0);
  }

  const { data, isLoading, isError, refetch } = useIdCards(
    {
      centreId,
      q: debounced || null,
      statuses: status ? [status] : [],
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    },
    canRead && (isAllCentres || !!centreId),
  );

  const loadedItems = data?.items ?? [];
  React.useEffect(() => {
    for (const item of loadedItems) {
      sevadarMap.current.set(item.id, item.sevadar_id);
    }
  }, [loadedItems]);

  async function handlePrint(format: "paper" | "badgy") {
    if (selected.size === 0 || !centreId) return;
    setPrinting(format);
    try {
      const sevadarIds = Array.from(selected)
        .map((cardId) => sevadarMap.current.get(cardId))
        .filter((id): id is string => !!id);
      if (sevadarIds.length === 0) {
        feedback.error("No printable cards selected");
        return;
      }
      const body = {
        centre_id: centreId,
        sevadar_ids: sevadarIds,
        require_photo: true as const,
      };
      if (format === "paper") {
        const result = await withTotpStepUp(() => downloadPaperPrintPdf(body));
        feedback.success(
          `Paper print PDF downloaded — ${result.itemCount} card(s)`,
        );
      } else {
        const result = await withTotpStepUp(() => downloadBadgyPackage(body));
        let msg = `Badgy package downloaded — ${result.itemCount} card(s)`;
        if (result.packagePassword) {
          msg += `. Password: ${result.packagePassword}`;
        }
        feedback.success(msg);
      }
    } catch (error: unknown) {
      const detail =
        error instanceof Error && error.message ? error.message : undefined;
      feedback.errorFrom(error, {
        title:
          format === "paper"
            ? "Could not download paper print PDF"
            : "Could not download Badgy package",
        description: detail || "Try again.",
      });
    } finally {
      setPrinting(null);
    }
  }

  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadIdCardListCsv({
          centreId,
          q: debounced || null,
          statuses: status ? [status] : [],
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
    const ids = items
      .filter((item) => BULK_SELECTABLE_STATUS[item.status])
      .map((item) => item.id);
    const allSelected = ids.length > 0 && ids.every((id) => selected.has(id));
    setSelected((previous) => {
      const next = new Set(previous);
      if (allSelected) ids.forEach((id) => next.delete(id));
      else ids.forEach((id) => next.add(id));
      return next;
    });
  }

  async function handleBulkTransition(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!bulkStatus) return;
    if (!bulkReason.trim()) {
      feedback.error("Enter a reason before updating selected cards");
      return;
    }
    if (
      bulkStatus === "ACTIVE" &&
      handedTo === "OTHER" &&
      !handoverDetails.trim()
    ) {
      feedback.error("Enter who collected the card");
      return;
    }
    try {
      await bulkTransition.mutateAsync({
        card_ids: Array.from(selected),
        to_status: bulkStatus,
        reason: bulkReason.trim(),
        ...(bulkStatus === "ACTIVE"
          ? {
              handover: {
                handed_to: handedTo,
                handover_details:
                  handedTo === "OTHER" ? handoverDetails.trim() : null,
              },
            }
          : {}),
      });
      setSelected(new Set());
      setBulkStatus("");
      setBulkReason("");
      setHandoverDetails("");
      feedback.success(`Selected cards marked ${bulkStatus}`);
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not update selected cards",
        description:
          "Check that every selected card can use the chosen transition, then try again.",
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
  const selectableItems = items.filter(
    (item) => BULK_SELECTABLE_STATUS[item.status],
  );
  const total = data?.total ?? 0;

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · ID cards</div>
          <h1 className="title">ID Cards</h1>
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
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => handlePrint("paper")}
              disabled={selected.size === 0 || printing !== null}
            >
              <Icon name="download" style={{ width: 14, height: 14 }} />
              {printing === "paper" ? "Downloading…" : "Paper Print (PDF)"}
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => handlePrint("badgy")}
              disabled={selected.size === 0 || printing !== null}
            >
              <Icon name="download" style={{ width: 14, height: 14 }} />
              {printing === "badgy" ? "Downloading…" : "Badgy Print (XLSX)"}
            </button>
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
        <Can permission="id_cards.write" centreId={centreId}>
          <form
            className="card card-pad"
            onSubmit={handleBulkTransition}
            style={{
              display: "flex",
              gap: 10,
              alignItems: "flex-end",
              flexWrap: "wrap",
              marginBottom: 16,
            }}
          >
            <span style={{ fontSize: 12.5, fontWeight: 600 }}>
              {selected.size} selected
            </span>
            <label style={{ display: "grid", gap: 4 }}>
              <span className="muted">Action</span>
              <select
                className="toolbar-select"
                value={bulkStatus}
                onChange={(e) =>
                  setBulkStatus(
                    e.target.value as "" | "PRINTED" | "ACTIVE" | "REVOKED",
                  )
                }
                required
              >
                <option value="">Choose…</option>
                <option value="PRINTED">Mark printed</option>
                <option value="ACTIVE">Activate (handover)</option>
                {canRevoke && <option value="REVOKED">Revoke</option>}
              </select>
            </label>
            <label style={{ display: "grid", gap: 4, flex: "1 1 220px" }}>
              <span className="muted">Reason / audit note</span>
              <input
                className="toolbar-select"
                value={bulkReason}
                onChange={(e) => setBulkReason(e.target.value)}
                maxLength={500}
                required
              />
            </label>
            {bulkStatus === "ACTIVE" && (
              <>
                <label style={{ display: "grid", gap: 4 }}>
                  <span className="muted">Handed to</span>
                  <select
                    className="toolbar-select"
                    value={handedTo}
                    onChange={(e) =>
                      setHandedTo(e.target.value as "SELF" | "OTHER")
                    }
                  >
                    <option value="SELF">SELF</option>
                    <option value="OTHER">OTHER</option>
                  </select>
                </label>
                {handedTo === "OTHER" && (
                  <label style={{ display: "grid", gap: 4, flex: "1 1 220px" }}>
                    <span className="muted">Handover details</span>
                    <input
                      className="toolbar-select"
                      value={handoverDetails}
                      onChange={(e) => setHandoverDetails(e.target.value)}
                      maxLength={255}
                      required
                    />
                  </label>
                )}
              </>
            )}
            <button
              type="submit"
              className={
                bulkStatus === "REVOKED"
                  ? "btn btn-sm"
                  : "btn btn-primary btn-sm"
              }
              style={
                bulkStatus === "REVOKED"
                  ? { background: "oklch(0.5 0.15 25)", color: "white" }
                  : undefined
              }
              disabled={bulkTransition.isPending || !bulkStatus}
            >
              {bulkTransition.isPending ? "Saving…" : "Apply action"}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setSelected(new Set())}
              disabled={bulkTransition.isPending}
            >
              Clear selection
            </button>
          </form>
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
                    aria-label="Select eligible cards on this page"
                    checked={
                      selectableItems.length > 0 &&
                      selectableItems.every((item) => selected.has(item.id))
                    }
                    disabled={selectableItems.length === 0}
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
                        disabled={!BULK_SELECTABLE_STATUS[c.status]}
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
                      <code style={{ fontSize: 12.5 }}>{c.card_id}</code>
                      {c.card_id && (
                        <div className="faint" style={{ fontSize: 11 }}>
                          SIMS v1 card ID: {c.card_id}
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
