"use client";

/**
 * Bring waitlist sangat people into an OPEN rotation cycle — filter the waitlist (status,
 * availability, transport, caller, year, birth year, search), then either take the
 * top N of the filtered/queue-ordered result or hand-pick specific people. Always
 * submits an explicit `waitlist_entry_ids` list (never the backend's bare `count`
 * mode) so the filters are actually respected — `count` alone only knows "top N
 * WAITING", not any of these narrower criteria.
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { FilterSelect } from "@/components/filter-select";
import {
  Avatar,
  Badge,
  GenderTag,
  fullName,
  inputStyle,
} from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import { useWaitlist } from "@/lib/people-api";
import { useIntakeWaitlist } from "@/lib/rotation-api";
import { useCallers } from "@/lib/waitlist-api";

const STATUS_OPTS = [
  { value: "WAITING", label: "Waiting" },
  { value: "CONTACTED", label: "Contacted" },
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

export function WaitlistIntakeModal({
  open,
  onOpenChange,
  cycleId,
  centreId,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  cycleId: string;
  centreId: string;
}) {
  const [q, setQ] = React.useState("");
  const [status, setStatus] = React.useState("WAITING");
  const [wednesday, setWednesday] = React.useState("");
  const [available, setAvailable] = React.useState("");
  const [transport, setTransport] = React.useState("");
  const [caller, setCaller] = React.useState("");
  const [year, setYear] = React.useState("");
  const [birthYear, setBirthYear] = React.useState("");
  const [pickMode, setPickMode] = React.useState(false);
  const [topN, setTopN] = React.useState(10);
  const [picked, setPicked] = React.useState<Set<string>>(new Set());

  const { data: callers = [] } = useCallers(centreId);
  const callerOpts = React.useMemo(
    () => callers.map((c) => ({ value: c.id, label: c.name })),
    [callers],
  );

  const { data, isLoading } = useWaitlist({
    centreId: open ? centreId : null,
    search: q,
    status: status || undefined,
    wednesdayAvailable: wednesday === "" ? null : wednesday === "true",
    isAvailable: available === "" ? null : available === "true",
    transportMode: transport || undefined,
    assignedCallerId: caller || undefined,
    year: year ? Number(year) : undefined,
    birthYear: birthYear ? Number(birthYear) : undefined,
    limit: 200,
  });
  const items = data?.items ?? [];
  const topSlice = items.slice(0, topN);
  const idsToSubmit = pickMode ? [...picked] : topSlice.map((w) => w.id);

  const intake = useIntakeWaitlist();

  const reset = () => {
    setQ("");
    setStatus("WAITING");
    setWednesday("");
    setAvailable("");
    setTransport("");
    setCaller("");
    setYear("");
    setBirthYear("");
    setPickMode(false);
    setTopN(10);
    setPicked(new Set());
  };

  const togglePick = (id: string) =>
    setPicked((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const onSubmit = () => {
    if (idsToSubmit.length === 0 || intake.isPending) return;
    intake.mutate(
      { cycleId, waitlist_entry_ids: idsToSubmit },
      {
        onSuccess: (r) => {
          feedback.success(r.message);
          onOpenChange(false);
          reset();
        },
        onError: (error: unknown) =>
          feedback.errorFrom(error, {
            title: "Could not bring in waitlist people",
            description: "Try again.",
          }),
      },
    );
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        onOpenChange(v);
        if (!v) reset();
      }}
    >
      <DialogContent
        showCloseButton={false}
        className="p-0 sm:max-w-[640px] overflow-hidden gap-0"
      >
        <div
          className="card-pad"
          style={{ borderBottom: "1px solid var(--line)" }}
        >
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div>
              <h2 className="sec" style={{ fontSize: 17 }}>
                Bring in from waitlist
              </h2>
              <div className="sec-sub" style={{ marginTop: 3 }}>
                Filter the waitlist, then take the top N or hand-pick — each
                becomes a NEW proposal.
              </div>
            </div>
            <button className="icon-btn" onClick={() => onOpenChange(false)}>
              <Icon name="x" />
            </button>
          </div>
        </div>

        <div
          className="card-pad"
          style={{ maxHeight: "65vh", overflowY: "auto" }}
        >
          <div className="searchbar" style={{ marginBottom: 12 }}>
            <Icon name="search" />
            <input
              placeholder="Search name or phone…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <div
            className="row"
            style={{ gap: 8, flexWrap: "wrap", marginBottom: 14 }}
          >
            <FilterSelect
              label="Status"
              value={status}
              onChange={setStatus}
              options={STATUS_OPTS}
              allLabel="Any status"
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

          <div className="row" style={{ gap: 8, marginBottom: 12 }}>
            <button
              className={"chip" + (!pickMode ? " on" : "")}
              onClick={() => setPickMode(false)}
            >
              Top N of {items.length} matching
            </button>
            <button
              className={"chip" + (pickMode ? " on" : "")}
              onClick={() => setPickMode(true)}
            >
              Hand-pick
            </button>
            {!pickMode && (
              <input
                type="number"
                min={0}
                max={items.length}
                style={{ ...inputStyle, width: 90 }}
                value={topN}
                onChange={(e) =>
                  setTopN(Math.max(0, Number(e.target.value) || 0))
                }
              />
            )}
          </div>

          <SimsSurface
            className="card"
            style={{ maxHeight: 300, overflow: "auto" }}
          >
            {isLoading ? (
              <p
                className="faint"
                style={{ fontSize: 13, padding: 14, margin: 0 }}
              >
                Loading…
              </p>
            ) : items.length === 0 ? (
              <p
                className="faint"
                style={{ fontSize: 13, padding: 14, margin: 0 }}
              >
                No one on the waitlist matches these filters.
              </p>
            ) : (
              items.map((w, i) => {
                const inScope = pickMode ? picked.has(w.id) : i < topN;
                return (
                  <label
                    key={w.id}
                    className="row"
                    style={{
                      gap: 10,
                      padding: "9px 14px",
                      borderTop:
                        i === 0 ? "none" : "1px solid var(--line-soft)",
                      cursor: pickMode ? "pointer" : "default",
                      opacity: inScope ? 1 : 0.45,
                    }}
                  >
                    {pickMode ? (
                      <input
                        type="checkbox"
                        checked={picked.has(w.id)}
                        onChange={() => togglePick(w.id)}
                        style={{ accentColor: "var(--indigo-600)" }}
                      />
                    ) : (
                      <span
                        className="tnum faint"
                        style={{ width: 16, textAlign: "center" }}
                      >
                        {inScope ? "✓" : ""}
                      </span>
                    )}
                    <span className="tnum faint" style={{ width: 26 }}>
                      {w.position ?? "—"}
                    </span>
                    <Avatar
                      name={fullName(w.first_name, w.last_name)}
                      size={26}
                      src={fileUrl(w.photo_url)}
                    />
                    <span
                      style={{
                        fontSize: 13.5,
                        fontWeight: 600,
                        color: "var(--ink)",
                      }}
                    >
                      {fullName(w.first_name, w.last_name)}
                    </span>
                    <GenderTag g={w.gender} />
                    {w.suburb && (
                      <span className="faint" style={{ fontSize: 12 }}>
                        {w.suburb}
                      </span>
                    )}
                    {w.allocation && (
                      <Badge kind="indigo" style={{ fontSize: 10 }}>
                        <span
                          title={`${w.allocation.cycle_status} · ${w.allocation.cycle_name}`}
                        >
                          Already in {w.allocation.cycle_name}
                        </span>
                      </Badge>
                    )}
                  </label>
                );
              })
            )}
          </SimsSurface>
        </div>

        <div
          className="card-pad"
          style={{ borderTop: "1px solid var(--line)" }}
        >
          <div className="row" style={{ justifyContent: "flex-end", gap: 10 }}>
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </SimsActionButton>
            <SimsActionButton
              className="btn btn-primary"
              disabled={idsToSubmit.length === 0 || intake.isPending}
              onClick={onSubmit}
            >
              {intake.isPending ? "Adding…" : `Bring in ${idsToSubmit.length}`}{" "}
              <Icon name="chevRight" />
            </SimsActionButton>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
