"use client";

/**
 * Waitlist — sangat people waiting to be brought into active seva, ordered by
 * queue position. Clicking a row opens that entry's dedicated waitlist detail
 * page (sangat/waitlist summary, assigned caller, contact log).
 */
import * as React from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import {
  Avatar,
  Badge,
  GenderTag,
  fullName,
  inputStyle,
} from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { FilterSelect } from "@/components/filter-select";
import { downloadWaitlistListCsv, useWaitlist } from "@/lib/people-api";
import { useBulkAssignCaller, useCallers } from "@/lib/waitlist-api";
import { fileUrl } from "@/lib/api";
import { formatDisplayDate } from "@/lib/utils";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { AssignToRotationModal } from "@/components/waitlist/assign-to-rotation-modal";

const PAGE_SIZE = 50;

const STATUS_OPTS = [
  { value: "WAITING", label: "Waiting" },
  { value: "CONTACTED", label: "Contacted" },
  { value: "ACCEPTED", label: "Accepted" },
  { value: "DECLINED", label: "Declined" },
  { value: "REMOVED", label: "Removed" },
];
const TRANSPORT_OPTS = [
  { value: "OWN_CAR", label: "Own car" },
  { value: "PUBLIC", label: "Public transport" },
  { value: "CARPOOL", label: "Carpool" },
  { value: "BUS", label: "Bus" },
  { value: "OTHER", label: "Other" },
];
const YES_NO_OPTS = [
  { value: "true", label: "Yes" },
  { value: "false", label: "No" },
];

export default function WaitlistPage() {
  const { centre, centreId } = useCentre();
  const router = useRouter();
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [wednesday, setWednesday] = React.useState("");
  const [available, setAvailable] = React.useState("");
  const [transport, setTransport] = React.useState("");
  const [caller, setCaller] = React.useState("");
  const [year, setYear] = React.useState("");
  const [birthYear, setBirthYear] = React.useState("");
  const [page, setPage] = React.useState(0);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [bulkCaller, setBulkCaller] = React.useState("");
  const [assignRotationOpen, setAssignRotationOpen] = React.useState(false);

  const { data: callers = [] } = useCallers();
  const bulkAssign = useBulkAssignCaller();
  const callerOpts = React.useMemo(
    () => callers.map((c) => ({ value: c.id, label: c.name })),
    [callers],
  );

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 300);
    return () => clearTimeout(t);
  }, [q]);

  // Adjusting state during render (React-sanctioned pattern) instead of an
  // effect: reset pagination + selection whenever a filter actually changes.
  const filterKey = [
    debounced,
    status,
    wednesday,
    available,
    transport,
    caller,
    year,
    birthYear,
    centreId,
  ].join("|");
  const [prevFilterKey, setPrevFilterKey] = React.useState(filterKey);
  if (filterKey !== prevFilterKey) {
    setPrevFilterKey(filterKey);
    setPage(0);
    setSelected(new Set());
  }

  const { data, isLoading, isFetching } = useWaitlist({
    centreId,
    search: debounced,
    status: status || undefined,
    wednesdayAvailable: wednesday === "" ? null : wednesday === "true",
    isAvailable: available === "" ? null : available === "true",
    transportMode: transport || undefined,
    assignedCallerId: caller || undefined,
    year: year ? Number(year) : undefined,
    birthYear: birthYear ? Number(birthYear) : undefined,
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const list = data?.items ?? [];
  const total = data?.total ?? 0;
  const [downloading, setDownloading] = React.useState(false);

  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadWaitlistListCsv({
          centreId,
          search: debounced || undefined,
          status: status || undefined,
          wednesdayAvailable: wednesday === "" ? null : wednesday === "true",
          isAvailable: available === "" ? null : available === "true",
          transportMode: transport || undefined,
          assignedCallerId: caller || undefined,
          year: year ? Number(year) : undefined,
          birthYear: birthYear ? Number(birthYear) : undefined,
        }),
      );
      toast.success("Waitlist CSV downloaded");
    } catch {
      toast.error("Could not download waitlist CSV");
    } finally {
      setDownloading(false);
    }
  }

  const allSelected = list.length > 0 && list.every((w) => selected.has(w.id));
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allSelected) list.forEach((w) => next.delete(w.id));
      else list.forEach((w) => next.add(w.id));
      return next;
    });
  const assignBulk = () => {
    if (!bulkCaller || bulkAssign.isPending) return;
    const ids = [...selected];
    bulkAssign.mutate(
      { ids, callerId: bulkCaller },
      {
        onSuccess: () => {
          toast.success(
            `Assigned caller to ${ids.length} ${ids.length === 1 ? "entry" : "entries"}`,
          );
          setSelected(new Set());
          setBulkCaller("");
        },
        onError: () => toast.error("Could not assign the caller"),
      },
    );
  };

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Waitlist</div>
          <h1 className="title">Seva waitlist</h1>
          <p className="subtitle">
            Sangat people waiting to be brought into active seva — ordered by
            queue position. People need not be sevadars yet.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Can permission="waitlist.export" centreId={centreId}>
            <button
              type="button"
              className="btn"
              onClick={handleDownloadCsv}
              disabled={downloading}
            >
              {downloading ? "Downloading…" : "Download CSV"}
            </button>
          </Can>
        </div>
      </div>

      {/* toolbar */}
      <div
        className="card card-pad"
        style={{
          display: "flex",
          gap: 14,
          alignItems: "center",
          marginBottom: 16,
          flexWrap: "wrap",
        }}
      >
        <div className="searchbar" style={{ maxWidth: 320, flex: "1 1 240px" }}>
          <Icon name="search" />
          <input
            placeholder="Search name or phone…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
          <FilterSelect
            label="Status"
            value={status}
            onChange={setStatus}
            options={STATUS_OPTS}
          />
          <FilterSelect
            label="Wednesday"
            value={wednesday}
            onChange={setWednesday}
            options={YES_NO_OPTS}
          />
          <FilterSelect
            label="Available now"
            value={available}
            onChange={setAvailable}
            options={YES_NO_OPTS}
          />
          <FilterSelect
            label="Transport"
            value={transport}
            onChange={setTransport}
            options={TRANSPORT_OPTS}
          />
          <FilterSelect
            label="Caller"
            value={caller}
            onChange={setCaller}
            options={callerOpts}
            allLabel="Any caller"
          />
          <FilterSelect
            label="Year"
            value={year}
            onChange={setYear}
            options={(data?.years ?? []).map((y) => ({
              value: String(y),
              label: String(y),
            }))}
          />
          <FilterSelect
            label="Birth year"
            value={birthYear}
            onChange={setBirthYear}
            options={(data?.birth_years ?? []).map((y) => ({
              value: String(y),
              label: String(y),
            }))}
          />
        </div>
        <span
          className="muted grow"
          style={{ flex: 1, textAlign: "right", fontSize: 13, fontWeight: 600 }}
        >
          {total.toLocaleString()} results
        </span>
      </div>

      {/* bulk-assign bar — appears when one or more rows are ticked */}
      {selected.size > 0 && (
        <div
          className="card card-pad"
          style={{
            display: "flex",
            gap: 12,
            alignItems: "center",
            flexWrap: "wrap",
            marginBottom: 12,
            background: "var(--indigo-tint2)",
            border: "1px solid var(--indigo)",
          }}
        >
          <span
            style={{ fontWeight: 700, fontSize: 13.5, color: "var(--ink)" }}
          >
            {selected.size} selected
          </span>
          <div className="grow" style={{ flex: 1 }} />
          <select
            value={bulkCaller}
            onChange={(e) => setBulkCaller(e.target.value)}
            style={{ ...inputStyle, maxWidth: 220 }}
          >
            <option value="">Assign caller…</option>
            {callers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <button
            className="btn btn-primary btn-sm"
            disabled={!bulkCaller || bulkAssign.isPending}
            onClick={assignBulk}
          >
            <Icon name="assign" style={{ width: 15, height: 15 }} />
            {bulkAssign.isPending ? "Assigning…" : `Assign to ${selected.size}`}
          </button>
          <div
            style={{
              width: 1,
              height: 22,
              background: "var(--indigo)",
              opacity: 0.4,
            }}
          />
          <button
            className="btn btn-soft btn-sm"
            onClick={() => setAssignRotationOpen(true)}
          >
            <Icon name="rotation" style={{ width: 15, height: 15 }} /> Assign to
            rotation…
          </button>
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => setSelected(new Set())}
          >
            Clear
          </button>
        </div>
      )}

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginBottom: 12 }}
      />

      <div className="card" style={{ overflow: "hidden" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th style={{ width: 40, textAlign: "center" }}>
                <input
                  type="checkbox"
                  aria-label="Select all on this page"
                  checked={allSelected}
                  ref={(el) => {
                    if (el)
                      el.indeterminate =
                        !allSelected && list.some((w) => selected.has(w.id));
                  }}
                  onChange={toggleAll}
                  style={{
                    accentColor: "var(--indigo)",
                    width: 16,
                    height: 16,
                    cursor: "pointer",
                  }}
                />
              </th>
              <th style={{ width: 56 }}>#</th>
              <th>Sangat person</th>
              <th>Wednesday</th>
              <th>Available now</th>
              <th>Transport</th>
              <th>Caller</th>
              <th style={{ textAlign: "center" }}>Contact</th>
              <th style={{ width: 40 }}></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td
                  colSpan={9}
                  style={{
                    textAlign: "center",
                    padding: 32,
                    cursor: "default",
                  }}
                >
                  <span className="faint">Loading waitlist…</span>
                </td>
              </tr>
            )}
            {!isLoading && list.length === 0 && (
              <tr>
                <td
                  colSpan={9}
                  style={{
                    textAlign: "center",
                    padding: 32,
                    cursor: "default",
                  }}
                >
                  <span className="faint">
                    No one on the waitlist for this centre.
                  </span>
                </td>
              </tr>
            )}
            {list.map((w) => {
              const name = fullName(w.first_name, w.last_name);
              const tries = w.contact_count;
              return (
                <tr key={w.id} onClick={() => router.push(`/waitlist/${w.id}`)}>
                  <td
                    onClick={(e) => e.stopPropagation()}
                    style={{ textAlign: "center" }}
                  >
                    <input
                      type="checkbox"
                      aria-label={`Select ${name}`}
                      checked={selected.has(w.id)}
                      onChange={() => toggleOne(w.id)}
                      style={{
                        accentColor: "var(--indigo)",
                        width: 16,
                        height: 16,
                        cursor: "pointer",
                      }}
                    />
                  </td>
                  <td>
                    <span
                      className="tnum"
                      style={{
                        display: "grid",
                        placeItems: "center",
                        width: 30,
                        height: 30,
                        borderRadius: 8,
                        background: "var(--indigo-tint)",
                        color: "var(--indigo-700)",
                        fontWeight: 800,
                        fontSize: 13,
                      }}
                    >
                      {w.position ?? "—"}
                    </span>
                  </td>
                  <td>
                    <div className="row" style={{ gap: 10 }}>
                      <Avatar
                        name={name}
                        size={32}
                        src={fileUrl(w.photo_url)}
                      />
                      <div>
                        <div className="row" style={{ gap: 6 }}>
                          <b style={{ color: "var(--ink)" }}>{name}</b>
                          <GenderTag g={w.gender} />
                          {w.allocation && (
                            <Badge kind="indigo" style={{ fontSize: 10.5 }}>
                              <span
                                title={`${w.allocation.cycle_status} · ${w.allocation.cycle_name}`}
                              >
                                Already in {w.allocation.cycle_name}
                              </span>
                            </Badge>
                          )}
                        </div>
                        <div className="faint" style={{ fontSize: 11.5 }}>
                          {w.original_waitlisted_at
                            ? "Added " +
                              (formatDisplayDate(
                                w.original_waitlisted_at,
                                centre?.timezone,
                              ) ?? "—")
                            : "—"}
                          {w.birth_year ? " · b. " + w.birth_year : ""}
                          {w.suburb ? " · " + w.suburb : ""}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td>
                    {w.wednesday_available ? (
                      <Badge kind="ok">
                        <Icon name="check" /> Yes
                      </Badge>
                    ) : (
                      <Badge kind="gray">No</Badge>
                    )}
                  </td>
                  <td>
                    {w.is_available === null ? (
                      <span className="faint" style={{ fontSize: 13 }}>
                        —
                      </span>
                    ) : w.is_available ? (
                      <Badge kind="ok">
                        <Icon name="check" /> Yes
                      </Badge>
                    ) : (
                      <Badge kind="gray">No</Badge>
                    )}
                  </td>
                  <td>
                    <span style={{ fontSize: 13 }}>
                      {w.transport_mode ?? "—"}
                    </span>
                  </td>
                  <td>
                    {w.assigned_caller ? (
                      <div className="row" style={{ gap: 8 }}>
                        <Avatar name={w.assigned_caller} size={24} />
                        <span style={{ fontSize: 13, color: "var(--ink)" }}>
                          {w.assigned_caller}
                        </span>
                      </div>
                    ) : (
                      <span
                        className="faint"
                        style={{ fontSize: 12.5, fontStyle: "italic" }}
                      >
                        Unassigned
                      </span>
                    )}
                  </td>
                  <td style={{ textAlign: "center" }}>
                    <span
                      className="tnum"
                      style={{
                        fontWeight: 700,
                        color: tries === 0 ? "var(--warn)" : "var(--ink-soft)",
                      }}
                    >
                      {tries}
                    </span>
                    <span className="faint" style={{ fontSize: 11 }}>
                      {" "}
                      tries
                    </span>
                  </td>
                  <td>
                    <Icon
                      name="chevRight"
                      style={{
                        width: 17,
                        height: 17,
                        color: "var(--ink-faint)",
                      }}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginTop: 16 }}
      />

      <AssignToRotationModal
        open={assignRotationOpen}
        onOpenChange={setAssignRotationOpen}
        centreId={centreId}
        entryIds={[...selected]}
        knownEntries={list.filter((w) => selected.has(w.id))}
        onAssigned={() => setSelected(new Set())}
      />
    </div>
  );
}
