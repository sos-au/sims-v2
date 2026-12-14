"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { TourHostAccess } from "@/components/tour-host-access";
import { ActionButton as Button } from "@/components/ui/material-controls";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import api from "@/lib/api";
import type { PrashadEvent, TourAllocationSetup } from "@/lib/api-types";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  mayAllocateTour,
  tourAccessKey,
  tourHosts,
  type TourHost,
} from "@/lib/tour-allocation";
import { useTourAllocationSetup } from "@/lib/tour-allocation-api";
import { Roster } from "./roster";
import { Exclusions } from "./exclusions";
import { dayLabel, errorText, modes } from "./shared";
import styles from "./prashad.module.css";

export default function PrashadPage() {
  const { user, isLoading } = useCurrentUser();
  if (isLoading) return <p className="page">Loading…</p>;
  if (!user || !mayAllocateTour(user))
    return <p className="page">Tour planning access is required.</p>;
  const scope = tourAccessKey(user);
  return (
    <main className="page page-wide">
      <div className="eyebrow">Tour</div>
      <h1 className="title">Sevadar Prashad</h1>
      <TourHostAccess accessKey={scope}>
        {(hosts) => <Tours key={scope} hosts={hosts} scope={scope} />}
      </TourHostAccess>
    </main>
  );
}

function Tours({ hosts, scope }: { hosts: TourHost[]; scope: string }) {
  const [selected, setSelected] = useState<TourHost>(hosts[0]);
  const host = hosts.includes(selected) ? selected : hosts[0];
  const query = useTourAllocationSetup(host);
  const events = query.data?.events ?? [];
  const [chosen, setChosen] = useState("");
  const event =
    events.find((e) => e.id === chosen) ??
    events.find((e) => !e.archived) ??
    events[0];
  return (
    <>
      <div className={styles.controls}>
        <label>
          Host centre
          <select
            value={host}
            onChange={(e) => {
              setSelected(e.target.value as TourHost);
              setChosen("");
            }}
          >
            {hosts.map((h) => (
              <option value={h} key={h}>
                {tourHosts[h].name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Master Tour
          <select
            value={event?.id ?? ""}
            disabled={!events.length}
            onChange={(e) => setChosen(e.target.value)}
          >
            {events.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
                {t.archived ? " · Archived" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>
      {query.isError ? (
        <p role="alert">{errorText(query.error)}</p>
      ) : query.isPending ? (
        <p>Loading tours…</p>
      ) : event ? (
        <Sessions
          key={host + event.id}
          tour={event}
          base={"/api/v1/tour-prashad/" + host + "/" + event.id}
          scope={scope}
        />
      ) : (
        <p>No Master Tour events for this centre.</p>
      )}
    </>
  );
}

type Tour = TourAllocationSetup["events"][number];
function Sessions({
  tour,
  base,
  scope,
}: {
  tour: Tour;
  base: string;
  scope: string;
}) {
  const [chosen, setChosen] = useState("");
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<PrashadEvent | null>(null);
  const [excluded, setExcluded] = useState<string[]>([]);
  const client = useQueryClient();
  const [mode, setMode] = useState<PrashadEvent["mode"]>("sevadars_only");
  const events = useQuery({
    queryKey: ["prashad", scope, base],
    queryFn: async ({ signal }) =>
      (await api.get<PrashadEvent[]>(base, { signal })).data,
  });
  const save = useMutation({
    mutationFn: async (form: FormData) =>
      editing
        ? (
            await api.put<PrashadEvent>(
              base + "/" + editing.id + "/exclusions",
              {
                version: editing.version,
                excluded_area_ids: excluded,
              },
            )
          ).data
        : (
            await api.post<PrashadEvent>(base, {
              excluded_area_ids: excluded,
              name: form.get("name"),
              day: form.get("day"),
              mode,
            })
          ).data,
    onSuccess: async (row) => {
      setOpen(false);
      setChosen(row.id);
      await client.invalidateQueries({
        queryKey: ["prashad", scope, base + "/" + row.id],
      });
      await events.refetch();
    },
  });
  if (events.isError) return <p role="alert">{errorText(events.error)}</p>;
  if (!events.data) return <p>Loading Prashad events…</p>;
  const current = events.data.find((e) => e.id === chosen) ?? events.data[0];
  return (
    <>
      <section className={styles.event}>
        {current ? (
          <>
            <label>
              Prashad event
              <select
                value={current.id}
                onChange={(e) => setChosen(e.target.value)}
              >
                {events.data.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name} · {dayLabel(e.day)}
                  </option>
                ))}
              </select>
            </label>
            <span className={styles.tag}>{modes[current.mode]}</span>
            <Button
              className="btn btn-outline"
              disabled={tour.archived}
              onClick={() => {
                save.reset();
                setEditing(current);
                setExcluded(current.excluded_area_ids ?? []);
                setOpen(true);
              }}
            >
              Excluded areas ({current.excluded_area_ids?.length ?? 0})
            </Button>
          </>
        ) : (
          <div>
            <h2 className="sec">No Prashad events yet</h2>
            <p className="subtitle">
              Create an event to start registration from eligible tour
              allocations.
            </p>
          </div>
        )}
        {!tour.archived && (
          <Button
            className="btn btn-primary"
            onClick={() => {
              save.reset();
              setEditing(null);
              setExcluded([]);
              setMode("sevadars_only");
              setOpen(true);
            }}
          >
            <Plus size={16} />
            New event
          </Button>
        )}
      </section>
      <Dialog
        open={open}
        onOpenChange={(value) => {
          if (!save.isPending) setOpen(value);
        }}
      >
        <DialogContent className={styles.modal}>
          <DialogTitle>
            {editing
              ? "Area exclusions · " + editing.name
              : "New Prashad event"}
          </DialogTitle>
          <form
            className={styles.form}
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate(new FormData(e.currentTarget));
            }}
          >
            {!editing && (
              <>
                <label>
                  Event name
                  <input
                    name="name"
                    required
                    maxLength={100}
                    placeholder="e.g. Sunday lunch"
                  />
                </label>
                <label>
                  Date
                  <input
                    name="day"
                    required
                    type="date"
                    min={tour.start_date ?? undefined}
                    max={tour.end_date ?? undefined}
                    defaultValue={tour.start_date ?? ""}
                  />
                </label>
                <fieldset>
                  <legend>Who can attend?</legend>
                  {(Object.keys(modes) as PrashadEvent["mode"][]).map((m) => (
                    <label key={m} className={styles.choice}>
                      <input
                        type="radio"
                        name="mode"
                        checked={mode === m}
                        onChange={() => setMode(m)}
                      />
                      <span>
                        <strong>{modes[m]}</strong>
                        <small>
                          {m === "sevadars_only"
                            ? "Eligible sevadars, including children who are sevadars."
                            : "Eligible sevadars and their registered family members."}
                        </small>
                      </span>
                    </label>
                  ))}
                </fieldset>
                <small>
                  Each event has its own passes and attendance list. The
                  eligibility mode is fixed once created.
                </small>
              </>
            )}
            {open && (
              <Exclusions
                base={base}
                scope={scope}
                excluded={excluded}
                change={setExcluded}
              />
            )}
            {editing && (
              <small>
                Existing registrations that no longer qualify will need review.
                Their history is kept.
              </small>
            )}
            {save.isError && <p role="alert">{errorText(save.error)}</p>}
            <Button
              disabled={save.isPending}
              type="submit"
              className="btn btn-primary"
            >
              {editing ? "Save exclusions" : "Create event"}
            </Button>
          </form>
        </DialogContent>
      </Dialog>
      {current && (
        <Roster
          key={current.id}
          url={base + "/" + current.id}
          scope={scope}
          archived={tour.archived}
          tour={tour.name}
        />
      )}
    </>
  );
}
