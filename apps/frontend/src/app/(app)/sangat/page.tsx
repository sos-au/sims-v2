"use client";

/**
 * Sangat — wider community: all sangat people (sevadars are a subset), with a
 * Sangat table and Households (families) view. Wired to live backend,
 * centre-scoped via the centre switcher.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { Avatar, Badge, GenderTag, fullName } from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import { getApiErrorDetail } from "@/lib/api-error";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { FilterSelect } from "@/components/filter-select";
import { FilterCombobox } from "@/components/filter-combobox";
import { SelectionActionBar } from "@/components/selection-action-bar";
import {
  downloadFamilyListCsv,
  downloadSelectedSangatCsv,
  downloadSangatListCsv,
  useDeleteFamily,
  useFamilies,
  FAMILY_PHONE_TREE_ATTACHED,
  useFamilySuburbs,
  useSangats,
  SANGAT_STATUS_LABELS,
  SANGAT_STATUS_OPTIONS,
  type SangatFilter,
  type SangatStatus,
} from "@/lib/sangat-api";
import {
  familyFriendlyName,
  householdDisplayLabel,
  surnamesFromMembers,
} from "@/lib/family-utils";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

function fmtPhone(p?: string | null) {
  if (!p) return "—";
  const d = p.replace(/\s/g, "");
  if (/^04\d{8}$/.test(d))
    return d.slice(0, 4) + " " + d.slice(4, 7) + " " + d.slice(7);
  return p;
}

type View = "sangats" | "households";
const PAGE_SIZE = 50;
const MAX_SELECTION = 500;
const EMPTY_SELECTION = new Set<string>();
const FAMILY_SEARCH_LIMIT = 50;

const GENDER_OPTS = [
  { value: "MALE", label: "Male" },
  { value: "FEMALE", label: "Female" },
];
const STATUS_OPTS = SANGAT_STATUS_OPTIONS;
const WAITLIST_OPTS = [
  { value: "true", label: "On waitlist" },
  { value: "false", label: "Not on waitlist" },
];

export default function SangatPage() {
  const { centreId, centre, isAllCentres } = useCentre();
  const router = useRouter();
  const searchParams = useSearchParams();
  // A household page links back with ?view=households so the operator lands
  // on the tab they came from. window.location is not used: on a client-side
  // navigation it still holds the previous URL while this page first renders.
  const [view, setView] = React.useState<View>(() =>
    searchParams?.get("view") === "households" ? "households" : "sangats",
  );
  const [search, setSearch] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [filter, setFilter] = React.useState<SangatFilter>("all");
  const [gender, setGender] = React.useState("");
  const [status, setStatus] = React.useState<SangatStatus | "">("");
  const [suburb, setSuburb] = React.useState("");
  const [onWaitlist, setOnWaitlist] = React.useState("");
  const [showFilters, setShowFilters] = React.useState(false);
  const [page, setPage] = React.useState(0);
  const [selection, setSelection] = React.useState({
    key: "",
    ids: EMPTY_SELECTION,
  });
  const familySearch = debounced.trim();
  const activeFilterCount =
    (filter !== "all" ? 1 : 0) +
    (gender ? 1 : 0) +
    (status ? 1 : 0) +
    (onWaitlist ? 1 : 0) +
    (suburb ? 1 : 0);

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(search), 300);
    return () => clearTimeout(t);
  }, [search]);

  const { data: centreSuburbsData } = useFamilySuburbs(centreId, isAllCentres);
  const suburbOptions = React.useMemo(
    () =>
      (centreSuburbsData ?? []).map((name) => ({ value: name, label: name })),
    [centreSuburbsData],
  );
  // Keep a stale selection out of the query until the centre's suburb list
  // confirms it (avoids setState-in-effect when switching centres).
  const activeSuburb =
    suburb && centreSuburbsData != null && centreSuburbsData.includes(suburb)
      ? suburb
      : "";
  const selectionKey = [
    centreId,
    search,
    filter,
    gender,
    status,
    activeSuburb,
    onWaitlist,
    page,
    view,
  ].join("|");
  const selected =
    selection.key === selectionKey ? selection.ids : EMPTY_SELECTION;

  React.useEffect(() => {
    React.startTransition(() => {
      setSelection((current) =>
        current.key === selectionKey
          ? current
          : { key: selectionKey, ids: EMPTY_SELECTION },
      );
    });
  }, [selectionKey]);

  function updateSelection(updater: (current: Set<string>) => Set<string>) {
    setSelection((current) => ({
      key: selectionKey,
      ids: updater(current.key === selectionKey ? current.ids : new Set()),
    }));
  }

  function clearSelection() {
    setSelection({ key: selectionKey, ids: EMPTY_SELECTION });
  }

  function clearAllFilters() {
    setSearch("");
    setDebounced("");
    setFilter("all");
    setGender("");
    setStatus("");
    setSuburb("");
    setOnWaitlist("");
    setView("sangats");
    setPage(0);
    setShowFilters(false);
    clearSelection();
  }

  const {
    data: sangats,
    isLoading: sangatsLoading,
    isFetching: sangatsFetching,
  } = useSangats({
    centreId,
    allCentres: isAllCentres,
    search: debounced,
    filter,
    gender: gender || undefined,
    status: status || undefined,
    suburb: activeSuburb || undefined,
    onWaitlist: onWaitlist === "" ? null : onWaitlist === "true",
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const {
    data: families,
    isLoading: familiesLoading,
    isFetching: familiesFetching,
    isError: familiesError,
    refetch: refetchFamilies,
  } = useFamilies({
    centreId,
    allCentres: isAllCentres,
    search: view === "households" ? familySearch : undefined,
    limit:
      view === "households" && familySearch ? FAMILY_SEARCH_LIMIT : undefined,
  });

  const total = sangats?.total ?? 0;
  const [downloading, setDownloading] = React.useState(false);

  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      if (view === "households") {
        await withTotpStepUp(() =>
          downloadFamilyListCsv({
            centreId,
            search: familySearch || undefined,
          }),
        );
      } else {
        await withTotpStepUp(() =>
          downloadSangatListCsv({
            centreId,
            search: debounced || undefined,
            filter,
            gender: gender || undefined,
            status: status || undefined,
            suburb: activeSuburb || undefined,
            onWaitlist: onWaitlist === "" ? null : onWaitlist === "true",
          }),
        );
      }
      feedback.success("CSV downloaded");
    } catch {
      feedback.error("Could not download CSV");
    } finally {
      setDownloading(false);
    }
  }

  function toggleSelected(id: string) {
    updateSelection((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else if (next.size < MAX_SELECTION) next.add(id);
      else feedback.error(`Select no more than ${MAX_SELECTION} records.`);
      return next;
    });
  }

  function togglePageSelection() {
    const ids = sangats?.items.map((item) => item.id) ?? [];
    const allSelected = ids.length > 0 && ids.every((id) => selected.has(id));
    updateSelection((current) => {
      const next = new Set(current);
      if (allSelected) ids.forEach((id) => next.delete(id));
      else {
        for (const id of ids) {
          if (next.size >= MAX_SELECTION) break;
          next.add(id);
        }
      }
      return next;
    });
  }

  async function handleSelectedCsv() {
    if (!centreId || selected.size === 0) return;
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadSelectedSangatCsv(centreId, Array.from(selected)),
      );
      feedback.success("Selected Sangat CSV downloaded");
      clearSelection();
    } catch {
      feedback.error("Could not download selected Sangat CSV");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name}</div>
          <h1 className="title">Sangat and Households</h1>
          <p className="subtitle">
            The wider community. Sevadars are a subset; sangat people belong to
            households.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          {view === "households" ? (
            <Can permission="family.export" centreId={centreId}>
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                onClick={handleDownloadCsv}
                disabled={downloading}
              >
                {downloading ? "Downloading…" : "Download CSV"}
              </SimsActionButton>
            </Can>
          ) : (
            <Can permission="sangat.export" centreId={centreId}>
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                onClick={handleDownloadCsv}
                disabled={downloading}
              >
                {downloading ? "Downloading…" : "Download CSV"}
              </SimsActionButton>
            </Can>
          )}
          <Can permission="sangat.write">
            <Link className="btn btn-primary" href="/sangat/new">
              <Icon name="plus" /> Add Sangat Person
            </Link>
          </Can>
        </div>
      </div>

      {view === "sangats" && selected.size > 0 && (
        <SelectionActionBar count={selected.size} onClear={clearSelection}>
          <Can permission="sangat.export" centreId={centreId}>
            <SimsActionButton
              type="button"
              className="btn btn-primary btn-sm"
              disabled={downloading}
              onClick={handleSelectedCsv}
            >
              {downloading ? "Preparing…" : "Export selected CSV"}
            </SimsActionButton>
          </Can>
        </SelectionActionBar>
      )}

      {/* stat strip */}
      <div
        className="row"
        style={{ gap: 14, marginBottom: 20, flexWrap: "wrap" }}
      >
        <Stat
          label="Sangat Members"
          value={total ? total.toLocaleString() : "—"}
        />
        <Stat
          label={
            view === "households" && familySearch
              ? "Households shown"
              : "Households"
          }
          value={families?.length ?? "—"}
        />
      </div>

      {/* toolbar */}
      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder={
                view === "households"
                  ? "Search name, phone, suburb or FAM ID…"
                  : "Search name or phone…"
              }
              maxLength={100}
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(0);
              }}
            />
          </div>
          <div className="seg seg-lg">
            <button
              className={view === "sangats" ? "on" : ""}
              onClick={() => setView("sangats")}
            >
              Sangat
            </button>
            <button
              className={view === "households" ? "on" : ""}
              onClick={() => setView("households")}
            >
              Households
            </button>
          </div>
          {view === "sangats" && (
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setShowFilters((v) => !v)}
            >
              <Icon name="filter" style={{ width: 14, height: 14 }} />
              Filters
              {activeFilterCount > 0 && (
                <span className="filter-count">{activeFilterCount}</span>
              )}
            </SimsActionButton>
          )}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
        </div>
        {view === "sangats" && showFilters && (
          <div className="filter-panel">
            <div className="filter-panel-chips">
              {(
                [
                  ["all", "All"],
                  ["sevadars", "Sevadars"],
                  ["non_sevadars", "Sangat"],
                ] as [SangatFilter, string][]
              ).map(([k, label]) => (
                <button
                  key={k}
                  className={"chip" + (filter === k ? " on" : "")}
                  onClick={() => {
                    setFilter(k);
                    setPage(0);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="filter-panel-grid">
              <FilterSelect
                label="Gender"
                className="filter-control"
                value={gender}
                onChange={(value) => {
                  setGender(value);
                  setPage(0);
                }}
                options={GENDER_OPTS}
              />
              <FilterSelect
                label="Status"
                className="filter-control"
                value={status}
                onChange={(value) => {
                  setStatus(value as SangatStatus | "");
                  setPage(0);
                }}
                options={STATUS_OPTS}
              />
              <FilterSelect
                label="Waitlist"
                className="filter-control"
                value={onWaitlist}
                onChange={(value) => {
                  setOnWaitlist(value);
                  setPage(0);
                }}
                options={WAITLIST_OPTS}
              />
              <FilterCombobox
                label="Suburb"
                className="filter-control"
                value={activeSuburb}
                onChange={(value) => {
                  setSuburb(value);
                  setPage(0);
                }}
                options={suburbOptions}
                allLabel="Any suburb"
                placeholder="Type to filter…"
              />
            </div>
            <span className="faint filter-panel-results">
              {sangats?.total ?? 0} sangat people
            </span>
          </div>
        )}
      </SimsSurface>

      {view === "sangats" ? (
        <>
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={total}
            isFetching={sangatsFetching}
            onPage={setPage}
            style={{ marginBottom: 12 }}
          />
          <SimsSurface className="card" style={{ overflow: "hidden" }}>
            <SimsRecordsTable className="tbl">
              <thead>
                <tr>
                  <th style={{ width: 42 }}>
                    <input
                      type="checkbox"
                      aria-label="Select all Sangat on page"
                      checked={
                        (sangats?.items?.length ?? 0) > 0 &&
                        (sangats?.items?.every((item) =>
                          selected.has(item.id),
                        ) ??
                          false)
                      }
                      onChange={togglePageSelection}
                      onClick={(event) => event.stopPropagation()}
                    />
                  </th>
                  <th>Sangat person</th>
                  <th>Household</th>
                  <th>Seva status</th>
                  <th>Suburb</th>
                  <th>Phone</th>
                </tr>
              </thead>
              <tbody>
                {sangatsLoading && (
                  <tr>
                    <td
                      colSpan={6}
                      style={{
                        textAlign: "center",
                        padding: 32,
                        cursor: "default",
                      }}
                    >
                      <span className="faint">Loading sangat people…</span>
                    </td>
                  </tr>
                )}
                {!sangatsLoading && (sangats?.items?.length ?? 0) === 0 && (
                  <tr>
                    <td
                      colSpan={6}
                      style={{
                        textAlign: "center",
                        padding: 32,
                        cursor: "default",
                      }}
                    >
                      <span className="faint">
                        No sangat people match these filters.
                      </span>
                    </td>
                  </tr>
                )}
                {sangats?.items.map((m) => {
                  const name = fullName(m.first_name, m.last_name);
                  return (
                    <tr
                      key={m.id}
                      onClick={() => router.push(`/sangat/${m.id}`)}
                    >
                      <td onClick={(event) => event.stopPropagation()}>
                        <input
                          type="checkbox"
                          aria-label={`Select ${fullName(m.first_name, m.last_name)}`}
                          checked={selected.has(m.id)}
                          onChange={() => toggleSelected(m.id)}
                        />
                      </td>
                      <td>
                        <div className="row" style={{ gap: 11 }}>
                          <Avatar
                            name={name}
                            size={36}
                            src={fileUrl(m.photo_url)}
                          />
                          <div style={{ minWidth: 0 }}>
                            <div className="row" style={{ gap: 7 }}>
                              <span
                                style={{ fontWeight: 700, color: "var(--ink)" }}
                              >
                                {name}
                              </span>
                              <GenderTag g={m.gender} />
                            </div>
                            <div className="faint" style={{ fontSize: 12 }}>
                              {m.human_ref ?? "—"}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td>
                        {(() => {
                          const household = householdDisplayLabel({
                            // The household's own surnames, not this person's.
                            surname: m.family_surnames,
                            humanRef: m.family_label,
                          });
                          return household ? (
                            <span style={{ color: "var(--ink-soft)" }}>
                              {household}
                            </span>
                          ) : (
                            <span className="faint">—</span>
                          );
                        })()}
                      </td>
                      <td>
                        <div
                          className="row"
                          style={{ gap: 6, flexWrap: "wrap" }}
                        >
                          {m.is_sevadar ? (
                            <Badge kind="indigo">
                              Sevadar
                              {m.seva_area
                                ? ` · ${m.seva_area.split(" · ").pop()}`
                                : ""}
                            </Badge>
                          ) : (
                            <Badge kind="gray">Sangat</Badge>
                          )}
                          <Badge kind="gray">
                            {SANGAT_STATUS_LABELS[m.status] ?? m.status}
                          </Badge>
                        </div>
                      </td>
                      <td>{m.suburb ?? <span className="faint">—</span>}</td>
                      <td>
                        <span
                          className="row"
                          style={{
                            gap: 7,
                            fontSize: 13,
                            color: "var(--ink-soft)",
                          }}
                        >
                          <Icon
                            name="phone"
                            style={{
                              width: 14,
                              height: 14,
                              color: "var(--ink-faint)",
                            }}
                          />
                          {fmtPhone(m.mobile)}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </SimsRecordsTable>
          </SimsSurface>
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={total}
            isFetching={sangatsFetching}
            onPage={setPage}
            style={{ marginTop: 16 }}
          />
        </>
      ) : (
        <Households
          families={families}
          search={familySearch}
          isLoading={familiesLoading || familiesFetching}
          isError={familiesError}
          onRetry={() => void refetchFamilies()}
        />
      )}
    </div>
  );
}

function Households({
  families,
  search,
  isLoading,
  isError,
  onRetry,
}: {
  families: import("@/lib/api-types").FamilyItem[] | undefined;
  search: string;
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
}) {
  const deleteFamily = useDeleteFamily();
  // Two-step: the first attempt is refused when a phone-tree form is attached,
  // so the operator is told what else goes before confirming.
  const [pendingDelete, setPendingDelete] = React.useState<{
    id: string;
    title: string;
    phoneTree: boolean;
  } | null>(null);

  const removeHousehold = async (
    familyId: string,
    title: string,
    phoneTreeConfirmed: boolean,
  ) => {
    try {
      await withTotpStepUp(() =>
        deleteFamily.mutateAsync({ familyId, phoneTreeConfirmed }),
      );
      setPendingDelete(null);
      feedback.success(`Deleted the ${title} household`);
    } catch (error) {
      const detail = getApiErrorDetail(error);
      if (detail === FAMILY_PHONE_TREE_ATTACHED) {
        setPendingDelete({ id: familyId, title, phoneTree: true });
        return;
      }
      setPendingDelete(null);
      feedback.errorFrom(error, {
        title: "Could not delete the household",
        description: "Refresh the list and try again.",
      });
    }
  };

  if (isLoading) {
    return (
      <SimsSurface
        className="empty card card-pad"
        style={{ padding: "50px 30px" }}
      >
        <span className="faint">Loading households…</span>
      </SimsSurface>
    );
  }
  if (isError) {
    return (
      <SimsSurface
        className="empty card card-pad"
        style={{ padding: "50px 30px" }}
      >
        <div className="col" style={{ alignItems: "center", gap: 10 }}>
          <span className="faint">Could not load households.</span>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onRetry}
          >
            Try again
          </SimsActionButton>
        </div>
      </SimsSurface>
    );
  }
  if (!families || families.length === 0) {
    return (
      <SimsSurface
        className="empty card card-pad"
        style={{ padding: "50px 30px" }}
      >
        <span className="faint">
          {search
            ? "No households match your search."
            : "No households recorded for this centre."}
        </span>
      </SimsSurface>
    );
  }
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(330px, 1fr))",
        gap: 14,
      }}
    >
      {search && families.length >= FAMILY_SEARCH_LIMIT && (
        <p
          className="faint"
          style={{ fontSize: 12.5, margin: 0, gridColumn: "1 / -1" }}
        >
          Showing first {FAMILY_SEARCH_LIMIT} households. Refine search for
          more.
        </p>
      )}
      {families.map((f) => {
        const title = familyFriendlyName(surnamesFromMembers(f.sangats));
        return (
          <SimsSurface key={f.id} className="card card-pad">
            <div className="row" style={{ gap: 12, marginBottom: 12 }}>
              <div className="grow" style={{ flex: 1, minWidth: 0 }}>
                {/* The title is the link, not the card: the card holds its own
                    controls, and nesting them inside a link is invalid and
                    fights the click. */}
                <Link
                  href={`/families/${f.id}`}
                  style={{ fontWeight: 800, fontSize: 17 }}
                >
                  {title}
                </Link>
                <div className="faint" style={{ fontSize: 12 }}>
                  {f.human_ref ? `${f.human_ref} · ` : ""}
                  {f.sangat_count} sangat person
                  {f.sangat_count === 1 ? "" : "s"}
                  {f.suburb
                    ? ` · ${f.suburb}${f.postcode ? ` ${f.postcode}` : ""}`
                    : ""}
                </div>
              </div>
              {f.sevadar_count > 0 && (
                <Badge kind="indigo">
                  {f.sevadar_count} sevadar{f.sevadar_count === 1 ? "" : "s"}
                </Badge>
              )}
              {/* Deleting a household destroys an issued FAM- reference, so it
                  carries the same permission as deleting a person. Offered only
                  for an empty household: Decision 031 forbids leaving anyone
                  without one. */}
              {f.sangat_count === 0 && (
                <Can permission="person.delete">
                  <SimsActionButton
                    type="button"
                    className="btn btn-ghost btn-sm"
                    aria-label={`Delete the ${title} household`}
                    title="Delete household"
                    disabled={deleteFamily.isPending}
                    onClick={() =>
                      setPendingDelete({
                        id: f.id,
                        title,
                        phoneTree: Boolean(f.phone_tree),
                      })
                    }
                  >
                    <Icon name="trash" style={{ width: 15, height: 15 }} />
                  </SimsActionButton>
                </Can>
              )}
            </div>
            <div className="col" style={{ gap: 6 }}>
              {f.sangats.map((m) => {
                const name = fullName(m.first_name, m.last_name);
                return (
                  <div
                    key={m.id}
                    className="row"
                    style={{
                      gap: 9,
                      padding: "6px 0",
                      borderTop: "1px solid var(--line-soft)",
                      alignItems: "center",
                    }}
                  >
                    {/* Square like the household avatar, sized to the two
                        lines beside it and kept under the household's 40 so
                        the card still reads household-then-members. */}
                    <Avatar
                      name={name}
                      size={36}
                      square
                      src={fileUrl(m.photo_url)}
                    />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <Link
                        href={`/sangat/${m.id}`}
                        style={{
                          fontSize: 13,
                          fontWeight: 600,
                        }}
                      >
                        {name}
                      </Link>
                      {(m.mobile || m.contact_preference) && (
                        <div className="faint" style={{ fontSize: 12 }}>
                          {m.mobile ? fmtPhone(m.mobile) : null}
                          {m.mobile && m.contact_preference ? " · " : ""}
                          {m.contact_preference
                            ? `Contact: ${m.contact_preference === "YES" ? "Yes" : m.contact_preference === "NO" ? "No" : "—"}`
                            : null}
                        </div>
                      )}
                    </div>
                    {m.is_sevadar && (
                      <span style={{ marginLeft: "auto" }}>
                        <Badge kind="gray">Sevadar</Badge>
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </SimsSurface>
        );
      })}
      <HouseholdDeleteDialog
        pending={pendingDelete}
        busy={deleteFamily.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={(phoneTreeConfirmed) => {
          if (!pendingDelete) return;
          void removeHousehold(
            pendingDelete.id,
            pendingDelete.title,
            phoneTreeConfirmed,
          );
        }}
      />
    </div>
  );
}

function HouseholdDeleteDialog({
  pending,
  busy,
  onCancel,
  onConfirm,
}: {
  pending: { id: string; title: string; phoneTree: boolean } | null;
  busy: boolean;
  onCancel: () => void;
  onConfirm: (phoneTreeConfirmed: boolean) => void;
}) {
  return (
    <ConfirmDialog
      open={pending !== null}
      onOpenChange={(open) => {
        if (!open) onCancel();
      }}
      title="Delete this household?"
      description={
        pending
          ? `The ${pending.title} household holds nobody. Its household record and FAM- reference are removed for good.`
          : ""
      }
      consequences={
        pending?.phoneTree
          ? [
              "The attached phone-tree form is deleted with the household.",
              "This cannot be undone.",
            ]
          : ["This cannot be undone."]
      }
      confirmLabel="Delete household"
      destructive
      pending={busy}
      onConfirm={() => onConfirm(Boolean(pending?.phoneTree))}
    />
  );
}

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <SimsSurface className="card card-pad" style={{ flex: 1, minWidth: 180 }}>
      <div className="muted" style={{ fontSize: 13, fontWeight: 600 }}>
        {label}
      </div>
      <div className="stat-num" style={{ marginTop: 6 }}>
        {value}
      </div>
    </SimsSurface>
  );
}
