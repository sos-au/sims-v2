"use client";

/**
 * Physical ID-card register: Active sevadars' cards, status filter, print
 * downloads and Mark printed for cards chosen on any page.
 */
import * as React from "react";
import Link from "next/link";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { CardsTable } from "@/components/id-cards/cards-table";
import { MarkPrintedDialog } from "@/components/id-cards/mark-printed-dialog";
import { PrintBar, type BarDialog } from "@/components/id-cards/print-bar";
import { BulkTransitionDialog } from "@/components/id-cards/bulk-transition-dialog";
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

  const { data, isLoading, isError, refetch } = useIdCards(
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
          You need <code>id_cards.read</code> to view the ID-card register.
        </p>
      </div>
    );
  }

  const total = data?.total ?? 0;

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · ID cards</div>
          <h1 className="title">ID Cards</h1>
          <p className="subtitle">
            Cards of Active sevadars at {centre?.name ?? "this centre"}. Print
            them, then mark them as printed.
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
        canRevoke={canInCentre("id_cards.revoke", centreId)}
        onOpen={setDialog}
      />

      <div className="card card-pad list-toolbar" style={{ marginBottom: 16 }}>
        <div className="searchbar list-toolbar-search">
          <Icon name="search" />
          <input
            placeholder="Name or card code…"
            aria-label="Search by name or card code"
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
        <div className="empty card card-pad">Could not load ID cards.</div>
      )}
      {!isLoading && !isError && items.length === 0 && (
        <div className="empty card card-pad">
          No ID cards match these filters. Issue a card from a sevadar&rsquo;s
          ID &amp; QR tab.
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

      <Can permission="id_cards.write" centreId={centreId}>
        <p className="faint" style={{ marginTop: 16, fontSize: 11.5 }}>
          Tip: open a <Link href="/sevadars">sevadar profile</Link> → ID &amp;
          QR to issue the first card.
        </p>
      </Can>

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
