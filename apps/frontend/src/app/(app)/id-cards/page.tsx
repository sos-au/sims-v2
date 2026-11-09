"use client";

/**
 * Physical ID-card register: Active sevadars' cards, status filter, print
 * downloads and Mark printed for cards chosen on any page.
 */
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { CardsTable } from "@/components/id-cards/cards-table";
import { MarkPrintedDialog } from "@/components/id-cards/mark-printed-dialog";
import { PrintBar, type BarDialog } from "@/components/id-cards/print-bar";
import { BulkTransitionDialog } from "@/components/id-cards/bulk-transition-dialog";
import { serverMessage } from "@/components/id-cards/server-message";
import { StatusMultiFilter } from "@/components/id-cards/status-multi-filter";
import { useCardSelection } from "@/components/id-cards/use-card-selection";
import {
  downloadIdCardListCsv,
  printDownloadErrorMessage,
  useIdCards,
} from "@/lib/id-cards-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

const PAGE_SIZE = 50;

export default function IdCardsPage() {
  const { centre, centreId, isAllCentres } = useCentre();
  const { canInCentre, isLoading: meLoading } = useCurrentUser();
  const canRead = canInCentre("id_cards.read", centreId);

  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [statuses, setStatuses] = React.useState<string[]>([]);
  const [page, setPage] = React.useState(0);
  const [downloading, setDownloading] = React.useState(false);
  const [dialog, setDialog] = React.useState<BarDialog | null>(null);
  const selection = useCardSelection();

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  function clearAllFilters() {
    setQ("");
    setDebounced("");
    setStatuses([]);
    setPage(0);
  }

  const centreKey = isAllCentres ? "all" : (centreId ?? "");
  const [prevCentreKey, setPrevCentreKey] = React.useState(centreKey);
  if (centreKey !== prevCentreKey) {
    setPrevCentreKey(centreKey);
    selection.clear();
  }

  const filterKey = `${centreKey}|${debounced}|${statuses.join(",")}`;
  const [prevKey, setPrevKey] = React.useState(filterKey);
  if (filterKey !== prevKey) {
    setPrevKey(filterKey);
    setPage(0);
  }

  const { data, isLoading, isError, error, refetch } = useIdCards(
    {
      centreId,
      q: debounced || null,
      statuses,
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    },
    canRead && (isAllCentres || !!centreId),
  );
  const items = React.useMemo(() => data?.items ?? [], [data]);
  const { refresh } = selection;
  React.useEffect(() => refresh(items), [items, refresh]);

  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadIdCardListCsv({
          centreId,
          q: debounced || null,
          statuses,
        }),
      );
      feedback.success("The ID card list was downloaded as a CSV file.");
    } catch (error: unknown) {
      feedback.error({
        title: "ID card list not downloaded",
        description: await printDownloadErrorMessage(
          error,
          "The ID card list cannot be downloaded because the server did not answer. Check the connection, then try again.",
        ),
      });
    } finally {
      setDownloading(false);
    }
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canRead) {
    return (
      <div className="page fade-in field-sheet field-sheet-list">
        <p className="subtitle">
          The ID card register cannot be shown because your role does not allow
          you to see ID cards. Ask your administrator for access.
        </p>
      </div>
    );
  }

  const total = data?.total ?? 0;
  const scopeName = isAllCentres ? "all centres" : (centre?.name ?? "…");
  const filtered = debounced.trim() !== "" || statuses.length > 0;

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">
            {isAllCentres ? "All centres" : scopeName} · ID cards
          </div>
          <h1 className="title">ID Cards</h1>
          <p className="subtitle">
            Cards of Active sevadars at {scopeName}. Print them, then mark them
            as printed. Each sevadar shows once. Choose a status to see every
            card with that status.
          </p>
        </div>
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
      </div>

      <PrintBar
        centreId={centreId}
        selection={selection}
        canPdf={canInCentre("id_cards.print.pdf", centreId)}
        canBadgy={canInCentre("id_cards.print.badgy", centreId)}
        canMark={canInCentre("id_cards.write", centreId)}
        canRevoke={
          canInCentre("id_cards.revoke", centreId) &&
          canInCentre("id_cards.write", centreId)
        }
        onOpen={setDialog}
      />

      <div className="card card-pad list-toolbar" style={{ marginBottom: 16 }}>
        <div className="searchbar list-toolbar-search">
          <Icon name="search" />
          <input
            placeholder="Name or card ID…"
            aria-label="Search by name or card ID"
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
        <span className="muted list-toolbar-results">
          {total.toLocaleString()} results
        </span>
        <StatusMultiFilter value={statuses} onChange={setStatuses} />
      </div>

      {isLoading && <div className="empty card card-pad">Loading…</div>}
      {isError && (
        <div className="empty card card-pad" role="alert">
          {serverMessage(
            error,
            "The ID card list cannot be shown because the server did not answer. Check the connection, then try again.",
          )}
        </div>
      )}
      {!isLoading && !isError && items.length === 0 && (
        <div className="empty card card-pad">
          {filtered
            ? "No cards match these filters. Clear a filter or search for another name or card ID."
            : `No cards to show at ${scopeName} yet. A sevadar's card appears here once their profile has a card ID and their status is Active.`}
        </div>
      )}
      {items.length > 0 && (
        <CardsTable
          items={items}
          selection={selection}
          canPlaceholder={canInCentre(
            "id_cards.placeholder_photo.approve",
            centreId,
          )}
        />
      )}

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        onPage={setPage}
        style={{ marginTop: 16 }}
      />

      {dialog === "mark" && (
        <MarkPrintedDialog
          open
          onOpenChange={(open) => setDialog(open ? "mark" : null)}
          cards={selection.cards}
          onDone={selection.clear}
        />
      )}
      {(dialog === "given" || dialog === "revoke") && (
        <BulkTransitionDialog
          kind={dialog === "given" ? "ACTIVE" : "REVOKED"}
          open
          onOpenChange={(open) => !open && setDialog(null)}
          cards={selection.cards}
          onDone={selection.clear}
        />
      )}
    </div>
  );
}
