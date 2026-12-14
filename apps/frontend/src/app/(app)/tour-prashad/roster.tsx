import { useState } from "react";
import { useQuery, useMutation } from "@tanstack/react-query";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { ActionButton as Button } from "@/components/ui/material-controls";
import api from "@/lib/api";
import type {
  PrashadRoster,
  PrashadPerson,
  PrashadAction,
  PrashadPass,
} from "@/lib/api-types";
import { errorText, status } from "./shared";
import { PrintPasses, Scan } from "./passes";
import { Registration } from "./registration";
import { Reports } from "./reports";
import { initialReport, reportMatches, reportPerson } from "./report-data";
import styles from "./prashad.module.css";

const tabs = [
  "Registration",
  "Passes",
  "Check-in",
  "Distribution",
  "Reports",
] as const;
type Tab = (typeof tabs)[number];
const labels: Record<PrashadAction, string> = {
  cancel: "Cancel registration",
  unlink: "Unlink from family",
  reissue: "Replace pass",
  check_in: "Check in",
  distribute: "Mark received",
  undo_check_in: "Undo check-in",
  undo_distribution: "Undo distribution",
};
// Group only visible matches. Searching or scanning a relative must never
// introduce a second, unrequested person into the results.
function groupFamilies(matches: PrashadPerson[]) {
  const groups = new Map<string, PrashadPerson[]>();
  for (const p of matches) {
    if (!p.sponsor) groups.set(p.key, []);
  }
  for (const p of matches) {
    if (p.sponsor) groups.get(p.sponsor)?.push(p);
  }
  return matches.flatMap((p) => {
    if (p.sponsor && groups.has(p.sponsor)) return [];
    return [p, ...(groups.get(p.key) ?? [])];
  });
}

export function Roster({
  url,
  scope,
  archived,
  tour,
}: {
  url: string;
  scope: string;
  archived: boolean;
  tour: string;
}) {
  const [tab, setTab] = useState<Tab>("Registration");
  const [report, setReport] = useState(initialReport);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [area, setArea] = useState("");
  const [limit, setLimit] = useState(100);
  const [editing, setEditing] = useState<PrashadPerson | null>(null);
  const [confirm, setConfirm] = useState<{
    person: PrashadPerson;
    action: PrashadAction;
  } | null>(null);
  const [notice, setNotice] = useState("");
  // null hides everyone while a scan is unresolved or has failed.
  const [scanned, setScanned] = useState<string | null>("");
  const [passes, setPasses] = useState<PrashadPass[]>([]);
  const query = useQuery({
    queryKey: ["prashad", scope, url],
    queryFn: async ({ signal }) =>
      (await api.get<PrashadRoster>(url, { signal })).data,
    refetchInterval:
      tab === "Check-in" || tab === "Distribution" ? 30000 : false,
  });
  const print = useMutation({
    mutationFn: async (ids: string[]) =>
      (
        await api.post<PrashadPass[]>(url + "/passes", {
          registration_ids: ids,
        })
      ).data,
    onSuccess: setPasses,
  });
  const change = useMutation({
    mutationFn: ({
      person,
      action,
    }: {
      person: PrashadPerson;
      action: PrashadAction;
    }) =>
      api.post(url + "/action", {
        registration_id: person.registration_id,
        version: person.version,
        action,
      }),
    onSuccess: async (_, item) => {
      setNotice(
        item.person.name +
          " · " +
          {
            check_in: "Checked in",
            distribute: "Prashad received",
            cancel: "Registration cancelled",
            unlink: "Family link removed. Registration kept.",
            reissue: "Previous pass invalidated. Print the new pass.",
            undo_check_in: "Check-in reversed",
            undo_distribution: "Distribution reversed",
          }[item.action],
      );
      setScanned("");
      setConfirm(null);
      await query.refetch();
    },
    onError: async () => {
      setConfirm(null);
      await query.refetch();
    },
  });
  if (query.isError)
    return (
      <p role="alert">
        {errorText(query.error)}{" "}
        <button onClick={() => void query.refetch()}>Retry</button>
      </p>
    );
  if (!query.data) return <p role="status">Loading registrations…</p>;
  const { people, session } = query.data;
  const family = session.mode === "sevadars_and_family";
  const byKey = new Map(people.map((p) => [p.key, p]));
  const registered = people.filter((p) => p.registration_id);
  const checked = registered.filter((p) => p.checked_in_at);
  const received = registered.filter((p) => p.received_at);
  const pending = people.length - registered.length;
  const areas = (person: PrashadPerson) =>
    person.sponsor && !person.areas.length
      ? (byKey.get(person.sponsor)?.areas ?? [])
      : person.areas;
  const familyCount = registered.filter(
    (p) => p.sponsor && !p.areas.length,
  ).length;
  const allAreas = [...new Set(people.flatMap((p) => p.areas))].sort();
  const entries =
    tab === "Reports" ? people.map((p) => reportPerson(p, areas(p))) : [];
  const result = reportMatches(entries, report);
  const pool = tab === "Reports" ? result.map((e) => e.person) : people;
  const matches = pool.filter((p) => {
    if (scanned !== "")
      return scanned !== null && p.registration_id === scanned;
    if (tab !== "Registration" && tab !== "Reports" && !p.registration_id)
      return false;
    if (area && !areas(p).includes(area)) return false;
    if (
      filter === "All checked in"
        ? !p.checked_in_at
        : filter && status(p) !== filter
    )
      return false;
    return [p.name, p.sponsor ? byKey.get(p.sponsor)?.name : ""].some((v) =>
      v?.toLowerCase().includes(search.trim().toLowerCase()),
    );
  });
  const rows = family ? groupFamilies(matches) : matches;
  const visible = new Set(rows.slice(0, limit).map((p) => p.key));
  let end = Math.min(limit, rows.length);
  while (end < rows.length && visible.has(rows[end].sponsor ?? "")) end++;
  const printable = rows.flatMap((p) =>
    p.registration_id && !p.review ? [p.registration_id] : [],
  );
  const reset = () => {
    setFilter("");
    setSearch("");
    setArea("");
    setScanned("");
    setLimit(100);
    setNotice("");
    change.reset();
    print.reset();
  };
  function act(person: PrashadPerson, action: PrashadAction) {
    setNotice("");
    if (action === "check_in" || action === "distribute")
      change.mutate({ person, action });
    else setConfirm({ person, action });
  }
  const stats = [
    ["Not registered", pending, "Registration"],
    ["Registered", registered.length, "Passes"],
    ["Checked in", checked.length, "Check-in"],
    ["Received", received.length, "Distribution"],
  ] as const;
  return (
    <>
      <div className={styles.metrics}>
        {stats.map(([label, n, to]) => (
          <button
            key={label}
            onClick={() => {
              reset();
              setTab(to);
              if (to === "Registration" || to === "Distribution")
                setFilter(label);
              if (to === "Check-in") setFilter("All checked in");
            }}
          >
            <span>{label}</span>
            <strong>{n}</strong>
          </button>
        ))}
      </div>
      <div className={styles.tabs}>
        {tabs.map((t) => (
          <button
            key={t}
            aria-pressed={t === tab}
            onClick={() => {
              reset();
              setTab(t);
            }}
          >
            {t}
          </button>
        ))}
      </div>
      <section className={styles.panel}>
        {archived && <p>This tour is archived. Registrations are read-only.</p>}
        {tab === "Registration" && (
          <p className="subtitle">
            Eligible tour allocations are listed once per person. Confirm
            attendance to issue a pass.
          </p>
        )}
        {tab === "Reports" && (
          <>
            <div className={styles.summary}>
              <strong>Event totals</strong>
              <span>{registered.length - familyCount} sevadars</span>
              {family && <span>{familyCount} family members</span>}
              <span>{registered.length - checked.length} yet to arrive</span>
              <span>
                {checked.length - received.length} checked in and awaiting
                Prashad
              </span>
            </div>
            <Reports
              url={url}
              saved={query.data.reports ?? []}
              archived={archived}
              refresh={query.refetch}
              year={session.day.slice(0, 4)}
              entries={entries}
              result={result}
              config={report}
              onChange={(next) => {
                setReport(next);
                setLimit(100);
                setSearch("");
              }}
            />
          </>
        )}
        {(tab === "Check-in" || tab === "Distribution") && !archived && (
          <Scan
            key={tab}
            url={url}
            onStart={() => {
              setNotice("");
              setScanned(null);
            }}
            onResult={(id) => {
              reset();
              setScanned(id);
              void query.refetch();
            }}
          />
        )}
        {scanned !== "" ? (
          <div className={styles.actions}>
            {scanned && (
              <strong>
                {rows.length ? "Pass found" : "Registration not found"}
              </strong>
            )}
            <Button onClick={reset}>Show all</Button>
          </div>
        ) : (
          <div className={styles.controls}>
            <label>
              {tab === "Reports" ? "Search people in this report" : "Search"}
              <input
                type="search"
                placeholder={family ? "Name or family contact" : "Name"}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
            {tab !== "Reports" && (
              <>
                <label>
                  Seva area
                  <select
                    value={area}
                    onChange={(e) => setArea(e.target.value)}
                  >
                    <option value="">All areas</option>
                    {allAreas.map((a) => (
                      <option key={a}>{a}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Status
                  <select
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  >
                    <option value="">All statuses</option>
                    {[
                      "Not registered",
                      "Registered",
                      "All checked in",
                      "Checked in",
                      "Received",
                      "Needs review",
                    ]
                      .filter(
                        (f) => f !== "Not registered" || tab === "Registration",
                      )
                      .map((f) => (
                        <option key={f}>{f}</option>
                      ))}
                  </select>
                </label>
              </>
            )}
            <Button className="btn btn-soft" onClick={reset}>
              {tab === "Reports" ? "Clear search" : "Clear filters"}
            </Button>
          </div>
        )}
        <div className={styles.actions}>
          <strong>
            {rows.length} {rows.length === 1 ? "person" : "people"}
          </strong>
          <Button
            className="btn btn-soft btn-sm"
            onClick={() => void query.refetch()}
          >
            Refresh
          </Button>
          {!archived && tab === "Passes" && (
            <Button
              className="btn btn-primary"
              disabled={
                !printable.length || printable.length > 500 || print.isPending
              }
              onClick={() => print.mutate(printable)}
            >
              Print filtered passes ({printable.length})
            </Button>
          )}
          {tab === "Passes" && printable.length > 500 && (
            <small>Filter to 500 passes or fewer per print job.</small>
          )}
        </div>
        {notice && (
          <p role="status" className={styles.notice}>
            {notice}
          </p>
        )}
        {(change.isError || print.isError) && (
          <p role="alert">{errorText(change.error ?? print.error)}</p>
        )}
        {!rows.length && (
          <p className={styles.empty}>
            {!people.length
              ? "No eligible allocations yet. Save a tour allocation to begin."
              : tab !== "Registration" &&
                  tab !== "Reports" &&
                  !registered.length
                ? "Confirm registrations first."
                : "No one matches this selection."}
          </p>
        )}

        {rows.slice(0, end).map((p) => {
          const id = p.registration_id;
          const action = (kind: PrashadAction, primary = false) => (
            <Button
              type="button"
              className={
                "btn " +
                (primary ? "btn-primary" : "btn-ghost") +
                (kind === "cancel" ? " " + styles.cancel : "")
              }
              disabled={change.isPending}
              onClick={() => act(p, kind)}
            >
              {labels[kind]}
            </Button>
          );
          return (
            <div
              className={styles.row}
              key={p.key}
              role="group"
              aria-label={p.name}
              data-relative={
                p.sponsor && visible.has(p.sponsor) ? "true" : undefined
              }
            >
              <div className={styles.person}>
                <strong>{p.name}</strong>
                <span className={styles.status} data-state={status(p)}>
                  {status(p)}
                </span>
                <small>
                  {p.sponsor
                    ? (p.relationship ?? "Family") +
                      " · " +
                      (byKey.get(p.sponsor)?.name ?? "") +
                      (p.areas.length
                        ? " · Sevadar · " + p.areas.join(" · ")
                        : "")
                    : p.areas.join(" · ") || "Allocation no longer eligible"}
                </small>
              </div>
              <div className={styles.actions}>
                {tab === "Reports" && (
                  <small>
                    {p.age == null ? "Age unknown" : "Age " + p.age} ·{" "}
                    {p.checked_in_at
                      ? "In: " +
                        new Date(p.checked_in_at).toLocaleString("en-AU")
                      : "Not checked in"}
                    {p.received_at
                      ? " · Received: " +
                        new Date(p.received_at).toLocaleString("en-AU")
                      : ""}
                  </small>
                )}
                {!archived && (
                  <>
                    {tab === "Registration" && (
                      <>
                        {!p.review && !p.sponsor && (!id || family) && (
                          <Button
                            className={
                              "btn " + (id ? "btn-ghost" : "btn-primary")
                            }
                            onClick={() => setEditing(p)}
                          >
                            {id ? "Add family" : "Register"}
                          </Button>
                        )}
                        {id && p.sponsor && p.areas.length > 0
                          ? action("unlink")
                          : id && !p.checked_in_at && action("cancel")}
                      </>
                    )}
                    {tab === "Passes" && id && !p.review && (
                      <>
                        <Button
                          className="btn btn-primary"
                          disabled={print.isPending}
                          onClick={() => print.mutate([id])}
                        >
                          Print pass
                        </Button>
                        {action("reissue")}
                      </>
                    )}
                    {tab === "Check-in" &&
                      (p.checked_in_at
                        ? !p.received_at && action("undo_check_in")
                        : !p.review && action("check_in", true))}
                    {tab === "Distribution" &&
                      (p.received_at ? (
                        action("undo_distribution")
                      ) : !p.checked_in_at ? (
                        <small>Check in first</small>
                      ) : (
                        !p.review && action("distribute", true)
                      ))}
                  </>
                )}
              </div>
            </div>
          );
        })}
        {rows.length > end && (
          <Button onClick={() => setLimit(end + 100)}>
            Show next {Math.min(100, rows.length - end)}
          </Button>
        )}
      </section>
      {editing && (
        <Registration
          person={editing}
          url={url}
          scope={scope}
          family={family}
          close={() => setEditing(null)}
          refresh={query.refetch}
          dependants={registered.filter((p) => p.sponsor === editing.key)}
        />
      )}
      {passes.length > 0 && (
        <PrintPasses
          session={session}
          tour={tour}
          passes={passes}
          close={() => setPasses([])}
        />
      )}
      {confirm && (
        <Dialog
          open
          onOpenChange={(open) => {
            if (!open) setConfirm(null);
          }}
        >
          <DialogContent>
            <DialogTitle>{labels[confirm.action]}?</DialogTitle>
            {confirm.action === "unlink" && (
              <p>Their registration and pass will stay active.</p>
            )}
            <p>
              {confirm.person.name} · {session.name}
            </p>
            {confirm.action === "reissue" && (
              <p>The old QR pass will stop working immediately.</p>
            )}
            <div className={styles.actions}>
              <Button onClick={() => setConfirm(null)}>Go back</Button>
              <Button
                className="btn btn-danger"
                disabled={change.isPending}
                onClick={() => change.mutate(confirm)}
              >
                {labels[confirm.action]}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
