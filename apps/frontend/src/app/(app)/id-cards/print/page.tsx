"use client";

/**
 * Card print page — select sevadars and download Paper Print (PDF) or Badgy (XLSX).
 * Downloads create batch audit records only; they do not change card status.
 */
import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Avatar } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import {
  downloadBadgyPackage,
  downloadPaperPrintPdf,
  useAllIdCards,
  type IdCardRead,
} from "@/lib/id-cards-api";
import { useAllSevadars } from "@/lib/people-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { fileUrl } from "@/lib/api";
import { displayReference } from "@/lib/id-display";
import { retainSelectableSelection } from "@/lib/id-card-print";

const PAGE_SIZE = 50;
const EMPTY_CARDS: IdCardRead[] = [];

function notSelectableReason(
  sevadarActive: boolean,
  hasPhoto: boolean,
  canUsePlaceholder: boolean,
  placeholderSelected: boolean,
): string | null {
  if (!sevadarActive) return "Sevadar not Active";
  if (!hasPhoto && !canUsePlaceholder) return "No profile photo";
  if (!hasPhoto && !placeholderSelected)
    return "Select a gender-based placeholder";
  return null;
}

export default function IdCardPrintPage() {
  const searchParams = useSearchParams();
  const initialFormat =
    searchParams.get("format") === "badgy" ? "badgy" : "paper";
  const { centre, centreId } = useCentre();
  const { canInCentre, isLoading: meLoading } = useCurrentUser();
  const canRead = canInCentre("id_cards.read", centreId);
  const canWrite = canInCentre("id_cards.write", centreId);
  const canPlaceholder = canInCentre(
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
    setPlaceholderIds(new Set());
    setPlaceholderReason("");
    setBadgyPassword(null);
  }

  const filterKey = `${centreId}|${debounced}`;
  const [prevKey, setPrevKey] = React.useState(filterKey);
  if (filterKey !== prevKey) {
    setPrevKey(filterKey);
    setPage(0);
    setSelected(new Set());
    setPlaceholderIds(new Set());
    setPlaceholderReason("");
    setBadgyPassword(null);
  }

  // Use the main register's fully paginated rows so every card status remains
  // visible, including centres with more records than one server page.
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

  const cards = register ?? EMPTY_CARDS;
  const qLower = debounced.trim().toLowerCase();
  const filtered = qLower
    ? cards.filter((c) => {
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
    : cards;
  const total = filtered.length;
  const items = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  const isSelectable = React.useCallback(
    (c: (typeof items)[number]) =>
      notSelectableReason(
        activeSevadarIds.has(c.sevadar_id),
        !!c.photo_url,
        canPlaceholder,
        placeholderIds.has(c.sevadar_id),
      ) === null,
    [activeSevadarIds, canPlaceholder, placeholderIds],
  );
  const missingPhotoIds = React.useMemo(
    () =>
      new Set(
        cards.filter((card) => !card.photo_url).map((card) => card.sevadar_id),
      ),
    [cards],
  );

  const selectableIds = React.useMemo(
    () => new Set(cards.filter(isSelectable).map((card) => card.sevadar_id)),
    [cards, isSelectable],
  );
  const [previousSelectableIds, setPreviousSelectableIds] =
    React.useState(selectableIds);
  if (previousSelectableIds !== selectableIds) {
    setPreviousSelectableIds(selectableIds);
    setSelected((prev) => retainSelectableSelection(prev, selectableIds));
    setPlaceholderIds((prev) => {
      const next = new Set(
        Array.from(prev).filter(
          (id) => selectableIds.has(id) && missingPhotoIds.has(id),
        ),
      );
      return next.size === prev.size ? prev : next;
    });
  }
  const effectiveSelected = React.useMemo(
    () => new Set(Array.from(selected).filter((id) => selectableIds.has(id))),
    [selected, selectableIds],
  );
  const printablePlaceholderIds = React.useMemo(
    () =>
      Array.from(placeholderIds).filter(
        (id) => effectiveSelected.has(id) && missingPhotoIds.has(id),
      ),
    [effectiveSelected, missingPhotoIds, placeholderIds],
  );

  function toggle(card: (typeof items)[number]) {
    const id = card.sevadar_id;
    const isSelected = effectiveSelected.has(id);
    const blocked = notSelectableReason(
      activeSevadarIds.has(id),
      !!card.photo_url,
      canPlaceholder,
      placeholderIds.has(id),
    );
    if (blocked) {
      feedback.error(blocked);
      return;
    }
    setBadgyPassword(null);
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    if (isSelected && placeholderIds.has(id)) {
      setPlaceholderIds((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
      if (printablePlaceholderIds.length === 1) setPlaceholderReason("");
    }
  }

  function togglePlaceholder(card: (typeof items)[number]) {
    const id = card.sevadar_id;
    if (!canPlaceholder || card.photo_url || !activeSevadarIds.has(id)) {
      return;
    }
    const usePlaceholder = !placeholderIds.has(id);
    if (!usePlaceholder && printablePlaceholderIds.length === 1) {
      setPlaceholderReason("");
    }
    setBadgyPassword(null);
    setPlaceholderIds((prev) => {
      const next = new Set(prev);
      if (usePlaceholder) next.add(id);
      else next.delete(id);
      return next;
    });
    setSelected((prev) => {
      const next = new Set(prev);
      if (usePlaceholder) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function togglePage() {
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
    if (allOn) {
      setPlaceholderIds((prev) => {
        const next = new Set(prev);
        ids.forEach((id) => next.delete(id));
        return next;
      });
      if (
        printablePlaceholderIds.length > 0 &&
        printablePlaceholderIds.every((id) => ids.includes(id))
      ) {
        setPlaceholderReason("");
      }
    }
  }

  async function onPrint(format: "paper" | "badgy") {
    if (!centreId || effectiveSelected.size === 0) return;
    if (printablePlaceholderIds.length > 0 && !placeholderReason.trim()) {
      feedback.error("Enter a reason for using placeholder photos.");
      return;
    }
    const eligibleSelected = Array.from(effectiveSelected);
    setPrinting(format);
    try {
      const body = {
        centre_id: centreId,
        sevadar_ids: eligibleSelected,
        require_photo: true as const,
        ...(printablePlaceholderIds.length > 0
          ? {
              placeholder_sevadar_ids: printablePlaceholderIds,
              placeholder_reason: placeholderReason.trim(),
            }
          : {}),
      };
      const meta =
        format === "paper"
          ? { ...(await downloadPaperPrintPdf(body)), packagePassword: "" }
          : await downloadBadgyPackage(body);
      feedback.success(
        `Downloaded ${meta.filename} (${meta.itemCount} card${meta.itemCount === 1 ? "" : "s"})` +
          (meta.placeholderCount
            ? ` · ${meta.placeholderCount} placeholder photo${meta.placeholderCount === 1 ? "" : "s"}`
            : "") +
          (meta.skippedMissingPhoto
            ? ` · skipped ${meta.skippedMissingPhoto} without photo`
            : ""),
      );
      setSelected(new Set());
      setPlaceholderIds(new Set());
      setPlaceholderReason("");
      if (format === "badgy" && meta.packagePassword) {
        setBadgyPassword(meta.packagePassword);
      } else {
        setBadgyPassword(null);
      }
      void refetch();
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: `${format === "paper" ? "Paper" : "Badgy"} print failed`,
        description: "Try again.",
      });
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
            {initialFormat === "badgy"
              ? "Badgy Print (XLSX)"
              : "Paper Print (PDF)"}
          </h1>
          <p className="faint" style={{ margin: "4px 0 0", fontSize: 13 }}>
            All cards at {centre?.name ?? "this centre"} are listed. Select
            cards to print.
          </p>
        </div>
        <Can permission="id_cards.write" centreId={centreId}>
          {initialFormat === "badgy" ? (
            <>
              <button
                className="btn btn-primary"
                type="button"
                disabled={
                  !canWrite ||
                  printing !== null ||
                  effectiveSelected.size === 0 ||
                  (printablePlaceholderIds.length > 0 &&
                    !placeholderReason.trim())
                }
                onClick={() => onPrint("badgy")}
              >
                {printing === "badgy"
                  ? "Generating…"
                  : `Download Badgy ZIP (${effectiveSelected.size})`}
              </button>
              <button
                className="btn btn-ghost"
                type="button"
                disabled={
                  !canWrite ||
                  printing !== null ||
                  effectiveSelected.size === 0 ||
                  (printablePlaceholderIds.length > 0 &&
                    !placeholderReason.trim())
                }
                onClick={() => onPrint("paper")}
              >
                {printing === "paper"
                  ? "Generating…"
                  : `Download PDF (${effectiveSelected.size})`}
              </button>
            </>
          ) : (
            <>
              <button
                className="btn btn-primary"
                type="button"
                disabled={
                  !canWrite ||
                  printing !== null ||
                  effectiveSelected.size === 0 ||
                  (printablePlaceholderIds.length > 0 &&
                    !placeholderReason.trim())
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
                  !canWrite ||
                  printing !== null ||
                  effectiveSelected.size === 0 ||
                  (printablePlaceholderIds.length > 0 &&
                    !placeholderReason.trim())
                }
                onClick={() => onPrint("badgy")}
              >
                {printing === "badgy"
                  ? "Generating…"
                  : `Download Badgy ZIP (${effectiveSelected.size})`}
              </button>
            </>
          )}
        </Can>
      </div>

      {badgyPassword && (
        <p className="faint" style={{ margin: "0 0 16px", fontSize: 13 }}>
          Badgy ZIP password: <code>{badgyPassword}</code>
        </p>
      )}

      {printablePlaceholderIds.length > 0 && (
        <div className="card card-pad" style={{ marginBottom: 16 }}>
          <label
            htmlFor="placeholder-reason"
            style={{ display: "grid", gap: 6, maxWidth: 640 }}
          >
            <span style={{ fontWeight: 600 }}>
              Reason for using placeholder photos{" "}
              <span aria-hidden="true">*</span>
            </span>
            <input
              id="placeholder-reason"
              className="toolbar-select"
              style={{ width: "100%" }}
              value={placeholderReason}
              onChange={(event) => setPlaceholderReason(event.target.value)}
              maxLength={500}
              required
              aria-required="true"
            />
          </label>
          <p className="faint" style={{ margin: "6px 0 0", fontSize: 12 }}>
            The reason is stored with the print batch.
          </p>
        </div>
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
        <p style={{ color: "var(--discont)" }}>Could not load ID cards.</p>
      )}
      {!isLoading && items.length === 0 && (
        <div className="card card-pad faint" style={{ textAlign: "center" }}>
          <div>No cards match these filters.</div>
          <div style={{ marginTop: 6, fontSize: 13 }}>
            All registered cards appear here. Only active sevadars can be
            selected for printing.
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
                  sevadarActive,
                  hasPhoto,
                  canPlaceholder,
                  placeholderIds.has(c.sevadar_id),
                );
                const canChoosePlaceholder =
                  canPlaceholder && !hasPhoto && sevadarActive;
                return (
                  <tr key={c.id} style={{ cursor: "default" }}>
                    <td>
                      <input
                        type="checkbox"
                        checked={
                          blockedReason === null &&
                          effectiveSelected.has(c.sevadar_id)
                        }
                        onChange={() => toggle(c)}
                        disabled={blockedReason !== null}
                        aria-label={`Select ${name} card ${c.status}`}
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
                      {canChoosePlaceholder && (
                        <label
                          className="row"
                          style={{
                            justifyContent: "flex-start",
                            gap: 6,
                            marginTop: 6,
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={placeholderIds.has(c.sevadar_id)}
                            onChange={() => togglePlaceholder(c)}
                            aria-label={`Use gender-based placeholder for ${name}`}
                          />
                          <span style={{ fontSize: 11 }}>
                            Use gender-based placeholder
                          </span>
                        </label>
                      )}
                    </td>
                    <td className="faint" style={{ fontSize: 13 }}>
                      {c.qr_credential_id ? "Linked" : "None"}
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
