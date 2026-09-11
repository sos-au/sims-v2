"use client";

/**
 * Paper Print (PDF) — select cards that still need a first download and download
 * the Decision 021 / Plan 08 Package 2b-paper A4 PDF (v1 idcard-generation layout).
 *
 * Row set is the ID Cards register filtered to DRAFT / READY / PRINT_FAILED.
 * Selectable = Active sevadar, profile photo, and card status DRAFT that has not
 * already been written into a generated batch. Successful Download PDF / Badgy
 * advances DRAFT → READY ("output downloaded"). READY rows stay visible so the
 * operator can see why they are blocked; mark Printed on the card detail after
 * the physical job. PRINT_FAILED needs attention on the detail page first.
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Avatar } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import {
  downloadBadgyPackage,
  downloadPaperPrintPdf,
  useAllIdCards,
  useIdCardBatches,
} from "@/lib/id-cards-api";
import { useAllSevadars } from "@/lib/people-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { fileUrl } from "@/lib/api";
import { displayReference } from "@/lib/id-display";
import { formatDisplayDate } from "@/lib/utils";
import { retainSelectableSelection } from "@/lib/id-card-print";

const PAGE_SIZE = 50;
const NEEDS_PRINT_STATUSES = new Set(["DRAFT", "READY", "PRINT_FAILED"]);

function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  return typeof detail === "string" && detail.trim() ? detail : fallback;
}

function notSelectableReason(
  status: string,
  sevadarActive: boolean,
  hasPhoto: boolean,
  alreadyGenerated: boolean,
): string | null {
  if (status === "READY") {
    return "Output downloaded — mark Printed after physical print";
  }
  if (status !== "DRAFT") return `Card status: ${status}`;
  if (!sevadarActive) return "Sevadar not Active";
  if (!hasPhoto) return "No profile photo";
  // Safety net if a DRAFT somehow already has batch output.
  if (alreadyGenerated) return "Already generated — use Download again above";
  return null;
}

export default function IdCardPaperPrintPage() {
  const { centre, centreId } = useCentre();
  const { canInCentre, isLoading: meLoading } = useCurrentUser();
  const canRead = canInCentre("id_cards.read", centreId);
  const canWrite = canInCentre("id_cards.write", centreId);

  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [page, setPage] = React.useState(0);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [handoffIds, setHandoffIds] = React.useState<Set<string>>(new Set());
  const [handoffRevision, setHandoffRevision] = React.useState<string | null>(
    null,
  );
  const [batchId, setBatchId] = React.useState<string | null>(null);
  const [badgyPassword, setBadgyPassword] = React.useState<string | null>(null);
  const [printing, setPrinting] = React.useState<"paper" | "badgy" | null>(
    null,
  );

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  function clearAllFilters() {
    setQ("");
    setDebounced("");
    setPage(0);
    setSelected(new Set());
    setHandoffIds(new Set());
    setHandoffRevision(null);
    setBatchId(null);
    setBadgyPassword(null);
  }

  const filterKey = `${centreId}|${debounced}`;
  const [prevKey, setPrevKey] = React.useState(filterKey);
  if (filterKey !== prevKey) {
    setPrevKey(filterKey);
    setPage(0);
    setSelected(new Set());
    setHandoffIds(new Set());
    setHandoffRevision(null);
    setBatchId(null);
    setBadgyPassword(null);
  }

  // Same register the main /id-cards page reads — this screen's row set is a
  // filtered subset of it, not a separately-computed candidate list. Fully
  // paginated (not a single capped fetch) so centres with more cards/sevadars
  // than one page don't silently lose rows off the end.
  const {
    data: register,
    isLoading,
    isError,
    refetch,
  } = useAllIdCards({ centreId }, canRead && !!centreId);
  const { data: sevadarDirectory } = useAllSevadars(centreId);
  const activeSevadarIds = React.useMemo(() => {
    const s = new Set<string>();
    for (const sv of sevadarDirectory ?? []) {
      // SevadarStatus.ACTIVE serialises as "Active" (title case), not "ACTIVE".
      if (sv.status === "Active") s.add(sv.id);
    }
    return s;
  }, [sevadarDirectory]);

  const { data: batches, refetch: refetchBatches } = useIdCardBatches(
    centreId,
    canRead && !!centreId,
  );

  // Sevadars already attached to a generated batch cannot be printed again via
  // a fresh POST — only via batch regenerate. Match backend 409 rule.
  const alreadyGeneratedIds = React.useMemo(() => {
    const ids = new Set<string>();
    for (const batch of batches ?? []) {
      for (const sevadarId of batch.selected_sevadar_ids ?? []) {
        ids.add(sevadarId);
      }
    }
    return ids;
  }, [batches]);

  const needsPrint = React.useMemo(
    () => (register ?? []).filter((c) => NEEDS_PRINT_STATUSES.has(c.status)),
    [register],
  );
  const qLower = debounced.trim().toLowerCase();
  const filtered = qLower
    ? needsPrint.filter((c) => {
        const name = [c.sevadar_first_name, c.sevadar_last_name]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        const ref = displayReference(
          c.sevadar_human_ref,
          c.simsv1_sevadar_id,
        ).toLowerCase();
        const simsv1CardId = (c.simsv1_card_id ?? "").toLowerCase();
        return (
          name.includes(qLower) ||
          ref.includes(qLower) ||
          simsv1CardId.includes(qLower)
        );
      })
    : needsPrint;
  const total = filtered.length;
  const items = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  const isSelectable = React.useCallback(
    (c: (typeof items)[number]) =>
      notSelectableReason(
        c.status,
        activeSevadarIds.has(c.sevadar_id),
        !!c.photo_url,
        alreadyGeneratedIds.has(c.sevadar_id),
      ) === null,
    [activeSevadarIds, alreadyGeneratedIds],
  );

  const selectableIds = React.useMemo(
    () =>
      new Set([
        ...needsPrint.filter(isSelectable).map((c) => c.sevadar_id),
        ...handoffIds,
      ]),
    [handoffIds, needsPrint, isSelectable],
  );
  const [previousSelectableIds, setPreviousSelectableIds] =
    React.useState(selectableIds);
  if (previousSelectableIds !== selectableIds) {
    setPreviousSelectableIds(selectableIds);
    setSelected((prev) => retainSelectableSelection(prev, selectableIds));
  }
  const effectiveSelected = React.useMemo(
    () => new Set(Array.from(selected).filter((id) => selectableIds.has(id))),
    [selected, selectableIds],
  );
  const registerSevadarIds = React.useMemo(
    () => new Set(needsPrint.map((card) => card.sevadar_id)),
    [needsPrint],
  );
  const handoffOnlyCount = Array.from(handoffIds).filter(
    (id) => !registerSevadarIds.has(id),
  ).length;

  React.useEffect(() => {
    if (!centreId) return;
    const raw = sessionStorage.getItem("sims.card.handoff");
    if (!raw) return;
    try {
      const handoff = JSON.parse(raw) as {
        centreId?: string;
        ids?: string[];
        revision?: string;
      };
      if (
        handoff.centreId !== centreId ||
        !handoff.ids?.length ||
        !handoff.revision
      ) {
        sessionStorage.removeItem("sims.card.handoff");
        return;
      }
      React.startTransition(() => {
        setHandoffIds(new Set(handoff.ids));
        setSelected(new Set(handoff.ids));
        setHandoffRevision(handoff.revision ?? null);
      });
      sessionStorage.removeItem("sims.card.handoff");
    } catch {
      sessionStorage.removeItem("sims.card.handoff");
    }
  }, [centreId, selectableIds]);

  function toggle(id: string) {
    const card = needsPrint.find((c) => c.sevadar_id === id);
    const blocked =
      card != null
        ? notSelectableReason(
            card.status,
            activeSevadarIds.has(id),
            !!card.photo_url,
            alreadyGeneratedIds.has(id),
          )
        : "Not eligible";
    if (blocked) {
      toast.error(blocked);
      return;
    }
    setBadgyPassword(null);
    setHandoffRevision(null);
    if (batchId) {
      setBatchId(null);
      setSelected(effectiveSelected.has(id) ? new Set() : new Set([id]));
      return;
    }
    setBatchId(null);
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function togglePage() {
    setBadgyPassword(null);
    setHandoffRevision(null);
    setBatchId(null);
    const ids = items.filter(isSelectable).map((c) => c.sevadar_id);
    const allOn =
      ids.length > 0 && ids.every((id) => effectiveSelected.has(id));
    setSelected((prev) => {
      const next = new Set(
        Array.from(prev).filter((id) => selectableIds.has(id)),
      );
      if (allOn) ids.forEach((id) => next.delete(id));
      else ids.forEach((id) => next.add(id));
      return next;
    });
  }

  async function onPrint(format: "paper" | "badgy") {
    if (!centreId || effectiveSelected.size === 0) return;
    const eligibleSelected = Array.from(effectiveSelected);
    if (eligibleSelected.length === 0) {
      toast.error(
        "No selectable DRAFT cards. READY cards were already downloaded — use Download again on a batch, or mark Printed on the card detail.",
      );
      setSelected(new Set());
      setBatchId(null);
      return;
    }
    setPrinting(format);
    try {
      // Fresh download only — never reuse batchId from a prior success here;
      // regenerate is explicit via onBatchDownload.
      const body = {
        centre_id: centreId,
        sevadar_ids: eligibleSelected,
        ...(handoffRevision ? { selection_revision: handoffRevision } : {}),
        require_photo: true as const,
      };
      const meta =
        format === "paper"
          ? { ...(await downloadPaperPrintPdf(body)), packagePassword: "" }
          : await downloadBadgyPackage(body);
      toast.success(
        `Downloaded ${meta.filename} (${meta.itemCount} card${meta.itemCount === 1 ? "" : "s"})` +
          (meta.skippedMissingPhoto
            ? ` · skipped ${meta.skippedMissingPhoto} without photo`
            : ""),
      );
      setBatchId(null);
      setSelected(new Set());
      setHandoffIds(new Set());
      setHandoffRevision(null);
      if (format === "badgy" && meta.packagePassword) {
        setBadgyPassword(meta.packagePassword);
      } else {
        setBadgyPassword(null);
      }
      void refetch();
      void refetchBatches();
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : errorDetail(
              error,
              `${format === "paper" ? "Paper" : "Badgy"} print failed.`,
            ),
      );
    } finally {
      setPrinting(null);
    }
  }

  async function onBatchDownload(
    batch: NonNullable<typeof batches>[number],
    format: "paper" | "badgy",
  ) {
    const selectedIds = batch.selected_sevadar_ids ?? [];
    if (!centreId || selectedIds.length === 0) return;
    setPrinting(format);
    try {
      const body = {
        centre_id: centreId,
        sevadar_ids: selectedIds,
        batch_id: batch.id,
        require_photo: true as const,
      };
      if (format === "paper") {
        await downloadPaperPrintPdf(body);
        setBadgyPassword(null);
      } else {
        const meta = await downloadBadgyPackage(body);
        setBadgyPassword(meta.packagePassword || null);
      }
      toast.success(
        `Downloaded ${format === "paper" ? "PDF" : "Badgy ZIP"} from ${batch.batch_number} using current template`,
      );
      void refetchBatches();
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : errorDetail(error, "Could not regenerate this batch."),
      );
    } finally {
      setPrinting(null);
    }
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canRead) {
    return (
      <div className="page fade-in">
        <p className="subtitle">
          You need <code>id_cards.read</code> for Paper Print.
        </p>
      </div>
    );
  }

  return (
    <div className="page fade-in">
      <Link
        href="/id-cards"
        className="row"
        style={{
          gap: 6,
          fontSize: 12.5,
          color: "var(--ink-mute)",
          marginBottom: 16,
        }}
      >
        <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> ID-card
        register
      </Link>
      <div
        className="row id-card-print-head"
        style={{ justifyContent: "space-between", marginBottom: 16, gap: 12 }}
      >
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 750 }}>
            Paper Print (PDF)
          </h1>
          <p className="faint" style={{ margin: "4px 0 0", fontSize: 13 }}>
            Cards at {centre?.name ?? "this centre"} awaiting a first download
            (DRAFT). Download PDF or Badgy marks them READY — not yet Printed.
            Confirm Printed on the card detail after the physical job. Use
            Download again above to regenerate a previous batch.
          </p>
        </div>
        <Can permission="id_cards.write" centreId={centreId}>
          <button
            className="btn btn-primary"
            type="button"
            disabled={
              !canWrite || printing !== null || effectiveSelected.size === 0
            }
            onClick={() => onPrint("paper")}
          >
            {printing === "paper"
              ? "Generating…"
              : `Download PDF (${effectiveSelected.size})`}
          </button>
          <button
            className="btn btn-ghost"
            type="button"
            disabled={
              !canWrite || printing !== null || effectiveSelected.size === 0
            }
            onClick={() => onPrint("badgy")}
          >
            {printing === "badgy"
              ? "Generating…"
              : `Download Badgy ZIP (${effectiveSelected.size})`}
          </button>
        </Can>
      </div>

      {handoffOnlyCount > 0 && (
        <div
          className="card card-pad"
          role="status"
          style={{
            display: "flex",
            alignItems: "center",
            gap: 12,
            marginBottom: 16,
          }}
        >
          <span>
            {handoffOnlyCount} preflight-eligible record
            {handoffOnlyCount === 1 ? " has" : "s have"} no existing card row.
            They remain selected for first card generation.
          </span>
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() => {
              setSelected(new Set());
              setHandoffIds(new Set());
              setHandoffRevision(null);
            }}
          >
            Clear preflight selection
          </button>
        </div>
      )}

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div
          className="row"
          style={{ justifyContent: "space-between", gap: 12, marginBottom: 8 }}
        >
          <div>
            <strong>Previous generated batches</strong>
            <div className="faint" style={{ fontSize: 13, marginTop: 3 }}>
              Generated output stays here. Download again to regenerate with the
              current approved template; this does not mark cards printed.
            </div>
          </div>
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() => void refetchBatches()}
          >
            Refresh
          </button>
        </div>
        {(batches ?? []).length === 0 ? (
          <p className="faint" style={{ margin: 0, fontSize: 13 }}>
            No generated batches yet.
          </p>
        ) : (
          <div style={{ display: "grid", gap: 8 }}>
            {(batches ?? []).map((batch) => (
              <div
                key={batch.id}
                className="row"
                style={{ justifyContent: "space-between", gap: 12 }}
              >
                <div>
                  <strong>{batch.batch_number}</strong>
                  <div className="faint" style={{ fontSize: 12.5 }}>
                    {batch.item_count} card{batch.item_count === 1 ? "" : "s"} ·{" "}
                    {batch.output_format === "PAPER_PDF" ? "PDF" : "Badgy ZIP"}{" "}
                    · {formatDisplayDate(batch.created_at.slice(0, 10)) ?? "—"}
                  </div>
                </div>
                <Can permission="id_cards.write" centreId={centreId}>
                  <div className="row" style={{ gap: 8 }}>
                    <button
                      className="btn btn-ghost btn-sm"
                      type="button"
                      onClick={() => void onBatchDownload(batch, "paper")}
                      disabled={printing !== null || !canWrite}
                    >
                      Download PDF again
                    </button>
                    <button
                      className="btn btn-ghost btn-sm"
                      type="button"
                      onClick={() => void onBatchDownload(batch, "badgy")}
                      disabled={printing !== null || !canWrite}
                    >
                      Download Badgy again
                    </button>
                  </div>
                </Can>
              </div>
            ))}
          </div>
        )}
      </div>

      {badgyPassword && (
        <p className="faint" style={{ margin: "0 0 16px", fontSize: 13 }}>
          Badgy ZIP password: <code>{badgyPassword}</code>
        </p>
      )}

      <div className="card card-pad list-toolbar" style={{ marginBottom: 16 }}>
        <div className="searchbar list-toolbar-search">
          <Icon name="search" />
          <input
            placeholder="Name, human reference, SIMS v1 ID or card ID…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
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
      </div>

      {isLoading && <p className="faint">Loading…</p>}
      {isError && (
        <p style={{ color: "var(--discont)" }}>Could not load candidates.</p>
      )}
      {!isLoading && items.length === 0 && (
        <div className="card card-pad faint" style={{ textAlign: "center" }}>
          <div>No cards match these filters.</div>
          <div style={{ marginTop: 6, fontSize: 13 }}>
            Cards with status DRAFT, READY or PRINT_FAILED appear here. Only
            DRAFT cards with a photo are selectable. READY means the file was
            already downloaded — mark Printed on the card detail after physical
            print, or use Download again above to regenerate.
          </div>
        </div>
      )}

      {items.length > 0 && (
        <div className="card" style={{ overflow: "hidden" }}>
          <table className="tbl" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th style={{ width: 40 }}>
                  <input
                    type="checkbox"
                    aria-label="Select page"
                    checked={
                      items.filter(isSelectable).length > 0 &&
                      items
                        .filter(isSelectable)
                        .every((i) => effectiveSelected.has(i.sevadar_id))
                    }
                    onChange={togglePage}
                  />
                </th>
                <th>Sevadar</th>
                <th>Card status</th>
                <th>Photo</th>
                <th>QR</th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => {
                const name =
                  [c.sevadar_first_name, c.sevadar_last_name]
                    .filter(Boolean)
                    .join(" ") || "—";
                const hasPhoto = !!c.photo_url;
                const sevadarActive = activeSevadarIds.has(c.sevadar_id);
                const blockedReason = notSelectableReason(
                  c.status,
                  sevadarActive,
                  hasPhoto,
                  alreadyGeneratedIds.has(c.sevadar_id),
                );
                return (
                  <tr key={c.id} style={{ cursor: "default" }}>
                    <td>
                      <input
                        type="checkbox"
                        checked={effectiveSelected.has(c.sevadar_id)}
                        onChange={() => toggle(c.sevadar_id)}
                        disabled={blockedReason !== null}
                        aria-label={`Select ${name}`}
                        title={blockedReason ?? undefined}
                      />
                    </td>
                    <td>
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
                              c.simsv1_sevadar_id,
                            )}
                          </div>
                          {c.simsv1_card_id && (
                            <div className="faint" style={{ fontSize: 11 }}>
                              SIMS v1 card ID: {c.simsv1_card_id}
                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {c.status}
                      {blockedReason && (
                        <div style={{ fontSize: 11 }}>{blockedReason}</div>
                      )}
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {hasPhoto ? "Yes" : "Missing"}
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {c.qr_credential_id ? "Active" : "Will issue"}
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
    </div>
  );
}
