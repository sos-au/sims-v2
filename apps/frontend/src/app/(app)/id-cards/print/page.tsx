"use client";

/**
 * Paper Print (PDF) — select new or unprinted cards and download
 * the Decision 021 / Plan 08 Package 2b-paper A4 PDF (v1 idcard-generation layout).
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Avatar, Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import {
  downloadBadgyPackage,
  downloadPaperPrintPdf,
  useIdCardBatches,
  usePaperPrintCandidates,
} from "@/lib/id-cards-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { fileUrl } from "@/lib/api";
import { displayReference } from "@/lib/id-display";
import { formatDisplayDate } from "@/lib/utils";

const PAGE_SIZE = 50;

function placeholderLabel(gender: string | null | undefined): string {
  if (gender === "M") return "male artwork";
  if (gender === "F") return "female artwork";
  return "neutral artwork";
}

function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  return typeof detail === "string" && detail.trim() ? detail : fallback;
}

export default function IdCardPaperPrintPage() {
  const { centre, centreId } = useCentre();
  const { canInCentre, isLoading: meLoading } = useCurrentUser();
  const canRead = canInCentre("id_cards.read", centreId);
  const canWrite = canInCentre("id_cards.write", centreId);
  const canApprovePlaceholder = canInCentre(
    "id_cards.placeholder_photo.approve",
    centreId,
  );

  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [page, setPage] = React.useState(0);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [placeholderIds, setPlaceholderIds] = React.useState<Set<string>>(
    new Set(),
  );
  const [placeholderReason, setPlaceholderReason] = React.useState("");
  const [batchId, setBatchId] = React.useState<string | null>(null);
  const [badgyPassword, setBadgyPassword] = React.useState<string | null>(null);
  const [printing, setPrinting] = React.useState<"paper" | "badgy" | null>(
    null,
  );

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  const filterKey = `${centreId}|${debounced}`;
  const [prevKey, setPrevKey] = React.useState(filterKey);
  if (filterKey !== prevKey) {
    setPrevKey(filterKey);
    setPage(0);
    setSelected(new Set());
    setPlaceholderIds(new Set());
    setPlaceholderReason("");
    setBatchId(null);
    setBadgyPassword(null);
  }

  const { data, isLoading, isError, refetch } = usePaperPrintCandidates(
    {
      centreId,
      q: debounced || null,
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    },
    canRead && !!centreId,
  );
  const { data: batches, refetch: refetchBatches } = useIdCardBatches(
    centreId,
    canRead && !!centreId,
  );

  const items = data?.items ?? [];
  const total = data?.total ?? 0;

  function toggle(id: string) {
    setBadgyPassword(null);
    if (batchId) {
      setBatchId(null);
      setSelected(selected.has(id) ? new Set() : new Set([id]));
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

  function togglePlaceholder(candidate: (typeof items)[number]) {
    if (candidate.has_photo || !canApprovePlaceholder) return;
    setBadgyPassword(null);
    if (placeholderIds.has(candidate.sevadar_id)) {
      setPlaceholderIds((prev) => {
        const next = new Set(prev);
        next.delete(candidate.sevadar_id);
        return next;
      });
      return;
    }
    const approved = window.confirm(
      `No profile photo is available for this sevadar. Use approved ${placeholderLabel(candidate.gender)} for this output only? The profile will remain marked Missing.`,
    );
    if (!approved) return;
    setPlaceholderIds((prev) => new Set(prev).add(candidate.sevadar_id));
  }

  function togglePage() {
    setBadgyPassword(null);
    setBatchId(null);
    const ids = items.map((i) => i.sevadar_id);
    const allOn = ids.length > 0 && ids.every((id) => selected.has(id));
    if (batchId) {
      setBatchId(null);
      setSelected(allOn ? new Set() : new Set(ids));
      return;
    }
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOn) ids.forEach((id) => next.delete(id));
      else ids.forEach((id) => next.add(id));
      return next;
    });
  }

  async function onPrint(format: "paper" | "badgy") {
    if (!centreId || selected.size === 0) return;
    const selectedPlaceholderIds = Array.from(placeholderIds).filter((id) =>
      selected.has(id),
    );
    if (selectedPlaceholderIds.length > 0 && !placeholderReason.trim()) {
      toast.error("Enter a reason before using placeholder photos");
      return;
    }
    setPrinting(format);
    try {
      const body = {
        centre_id: centreId,
        sevadar_ids: Array.from(selected),
        ...(batchId ? { batch_id: batchId } : {}),
        placeholder_sevadar_ids: selectedPlaceholderIds,
        placeholder_reason: placeholderReason.trim() || null,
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
            : "") +
          (meta.placeholderCount
            ? ` · ${meta.placeholderCount} placeholder${meta.placeholderCount === 1 ? "" : "s"}`
            : ""),
      );
      setBatchId(meta.batchId || null);
      if (format === "badgy" && meta.packagePassword) {
        setBadgyPassword(meta.packagePassword);
      } else {
        setBadgyPassword(null);
      }
      void refetch();
      void refetchBatches();
    } catch (error) {
      toast.error(
        errorDetail(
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
    const placeholderIds = batch.placeholder_sevadar_ids ?? [];
    if (!centreId || selectedIds.length === 0) return;
    setPrinting(format);
    try {
      const body = {
        centre_id: centreId,
        sevadar_ids: selectedIds,
        batch_id: batch.id,
        placeholder_sevadar_ids: placeholderIds,
        placeholder_reason: batch.placeholder_reason,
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
      toast.error(errorDetail(error, "Could not regenerate this batch."));
    } finally {
      setPrinting(null);
    }
  }

  if (meLoading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }
  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <p className="faint">You need id_cards.read for Paper Print.</p>
      </div>
    );
  }

  return (
    <div style={{ padding: "20px 24px 40px", maxWidth: 1100 }}>
      <Link
        href="/id-cards"
        className="faint"
        style={{ fontSize: 13, display: "inline-block", marginBottom: 12 }}
      >
        ← ID-card register
      </Link>
      <div
        className="row"
        style={{ justifyContent: "space-between", marginBottom: 16, gap: 12 }}
      >
        <div>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 750 }}>
            Paper Print (PDF)
          </h1>
          <p className="faint" style={{ margin: "4px 0 0", fontSize: 13 }}>
            Sevadars at {centre?.name ?? "this centre"} with no completed card
            output. Download creates or refreshes a DRAFT register card and uses
            its check-in URL in the output. It does not mark cards printed.
            Revoke/replace a lost card to reprint.
          </p>
        </div>
        <Can permission="id_cards.write" centreId={centreId}>
          <button
            className="btn btn-primary"
            type="button"
            disabled={!canWrite || printing !== null || selected.size === 0}
            onClick={() => onPrint("paper")}
          >
            {printing === "paper"
              ? "Generating…"
              : `Download PDF (${selected.size})`}
          </button>
          <button
            className="btn btn-ghost"
            type="button"
            disabled={!canWrite || printing !== null || selected.size === 0}
            onClick={() => onPrint("badgy")}
          >
            {printing === "badgy"
              ? "Generating…"
              : `Download Badgy ZIP (${selected.size})`}
          </button>
        </Can>
      </div>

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

      {placeholderIds.size > 0 && (
        <div
          className="card card-pad"
          role="alert"
          style={{ marginBottom: 16, borderColor: "var(--warn)" }}
        >
          <strong>Placeholder photos selected</strong>
          <p className="faint" style={{ margin: "4px 0 10px", fontSize: 13 }}>
            Profile photo remains missing. Placeholder artwork applies to this
            output only and never changes profile media.
          </p>
          <Field label="Reason for placeholder approval">
            <input
              style={{ ...inputStyle, width: "min(100%, 520px)" }}
              value={placeholderReason}
              onChange={(event) => setPlaceholderReason(event.target.value)}
              placeholder="e.g. urgent batch required before photo appointment"
              maxLength={500}
              required
            />
          </Field>
        </div>
      )}

      <div
        className="row"
        style={{ gap: 10, marginBottom: 16, alignItems: "flex-end" }}
      >
        <Field label="Search">
          <input
            style={{ ...inputStyle, minWidth: 220 }}
            placeholder="Name, human reference or legacy ID…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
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
        <p style={{ color: "var(--discont)" }}>Could not load candidates.</p>
      )}
      {!isLoading && items.length === 0 && (
        <div className="card card-pad faint" style={{ textAlign: "center" }}>
          <div>No eligible cards match these filters.</div>
          <div style={{ marginTop: 6, fontSize: 13 }}>
            Active sevadars with no live card, or with an unrendered DRAFT/READY
            card, appear here. Generated batches stay in history above; use
            Download again to regenerate them.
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
                      items.length > 0 &&
                      items.every((i) => selected.has(i.sevadar_id))
                    }
                    onChange={togglePage}
                  />
                </th>
                <th>Sevadar</th>
                <th>Photo</th>
                <th>Placeholder</th>
                <th>QR</th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => {
                const name =
                  [c.first_name, c.last_name].filter(Boolean).join(" ") || "—";
                return (
                  <tr key={c.sevadar_id} style={{ cursor: "default" }}>
                    <td>
                      <input
                        type="checkbox"
                        checked={selected.has(c.sevadar_id)}
                        onChange={() => toggle(c.sevadar_id)}
                        aria-label={`Select ${name}`}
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
                              c.legacy_sevadar_id,
                            )}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {c.has_photo ? (
                        "Yes"
                      ) : (
                        <>
                          <span>Missing</span>
                          <br />
                          <span style={{ fontSize: 11 }}>
                            Profile warning retained
                          </span>
                        </>
                      )}
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {c.has_photo ? (
                        "Not needed"
                      ) : canApprovePlaceholder ? (
                        <label className="row" style={{ gap: 6 }}>
                          <input
                            type="checkbox"
                            checked={placeholderIds.has(c.sevadar_id)}
                            onChange={() => togglePlaceholder(c)}
                            aria-label={`Use ${placeholderLabel(c.gender)} for ${name}`}
                          />
                          <span>Use {placeholderLabel(c.gender)}</span>
                        </label>
                      ) : (
                        "Admin approval required"
                      )}
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {c.has_active_qr ? "Active" : "Will issue"}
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
    </div>
  );
}
