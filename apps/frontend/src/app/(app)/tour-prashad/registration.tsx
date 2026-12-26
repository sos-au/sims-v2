import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { ActionButton as Button } from "@/components/ui/material-controls";
import api from "@/lib/api";
import type {
  PrashadGuest,
  PrashadPerson,
  PrashadSevadar,
} from "@/lib/api-types";
import { errorText } from "./shared";
import styles from "./prashad.module.css";

const relationships = ["Spouse", "Child", "Child’s spouse", "Other"] as const;
type Selection = PrashadSevadar & {
  relationship: PrashadGuest["relationship"] | "";
};
type GuestDraft = Pick<Selection, "name" | "relationship">;
const emptyGuest: GuestDraft = { name: "", relationship: "" };

function identity(p: PrashadSevadar) {
  return [
    p.centre,
    p.number != null && "ID " + p.number,
    p.registered && !p.blocked_reason && "Registered · keeps existing pass",
  ]
    .filter(Boolean)
    .join(" · ");
}

export function Registration({
  person,
  url,
  scope,
  family,
  close,
  refresh,
  dependants,
}: {
  person: PrashadPerson;
  url: string;
  scope: string;
  family: boolean;
  close: () => void;
  refresh: () => Promise<unknown>;
  dependants: PrashadPerson[];
}) {
  const [searchMode, setSearchMode] = useState(false);
  const [drafts, setDrafts] = useState<GuestDraft[]>([emptyGuest]);
  const guests = drafts.flatMap(({ name, relationship }) =>
    name.trim() && relationship ? [{ name: name.trim(), relationship }] : [],
  );
  const incomplete = drafts.some(
    (g) => Boolean(g.name.trim()) !== Boolean(g.relationship),
  );
  const [selected, setSelected] = useState<Selection[]>([]);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const term = search.trim();
  const searchable = term.length >= 2 || /^\d$/.test(term);
  useEffect(() => {
    const timer = setTimeout(() => setQuery(term), 250);
    return () => clearTimeout(timer);
  }, [term]);
  const matches = useQuery({
    queryKey: ["prashad-sevadars", scope, url, query],
    enabled: family && searchMode && searchable && query === term,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await api.get<PrashadSevadar[]>(url + "/sevadars", {
          params: { q: query },
          signal,
        })
      ).data,
  });
  const newCount =
    Number(!person.registration_id) +
    guests.length +
    selected.filter((p) => !p.registered && p.relationship).length;
  const canSave =
    (newCount > 0 || selected.length > 0) &&
    !incomplete &&
    selected.every((p) => p.relationship);
  const save = useMutation({
    mutationFn: () =>
      api.post(url + "/register", {
        sponsor: person.key,
        guests,
        ...(selected.length
          ? {
              sevadars: selected.map(({ sevadar_id, relationship }) => ({
                sevadar_id,
                relationship,
              })),
            }
          : {}),
      }),
    onSuccess: async () => {
      await refresh();
      close();
    },
  });
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !save.isPending) close();
      }}
    >
      <DialogContent className={styles.modal}>
        <DialogTitle>
          {person.registration_id ? "Add family" : "Register for Prashad"}
        </DialogTitle>
        <form
          className={styles.form}
          onSubmit={(e) => {
            e.preventDefault();
            if (canSave && !save.isPending) save.mutate();
          }}
        >
          <div>
            <strong>{person.name}</strong>
            <small>{person.areas.join(" · ")}</small>
          </div>
          {family && (
            <>
              {dependants.length > 0 && (
                <p>
                  Already registered: {dependants.map((p) => p.name).join(", ")}
                </p>
              )}
              <fieldset>
                <legend>Who else is attending?</legend>
                <div className={styles.memberType}>
                  <button
                    type="button"
                    aria-pressed={!searchMode}
                    onClick={() => setSearchMode(false)}
                  >
                    Non-sevadar
                  </button>
                  <button
                    type="button"
                    aria-pressed={searchMode}
                    onClick={() => setSearchMode(true)}
                  >
                    Existing sevadar
                  </button>
                </div>
                {searchMode ? (
                  <>
                    <label>
                      Find a sevadar by name or ID
                      <input
                        type="search"
                        placeholder="Name or sevadar ID"
                        autoComplete="off"
                        maxLength={100}
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") e.preventDefault();
                        }}
                      />
                    </label>
                    {term &&
                      (!searchable ? (
                        <small>
                          Enter at least two letters or a numeric ID.
                        </small>
                      ) : query !== term || matches.isPending ? (
                        <small role="status">Searching…</small>
                      ) : matches.isError ? (
                        <p role="alert">{errorText(matches.error)}</p>
                      ) : !matches.data.length ? (
                        <small role="status">No matching sevadars found.</small>
                      ) : (
                        <div className={styles.results}>
                          {matches.data.map((m) => {
                            const key = "s:" + m.sevadar_id;
                            const reason =
                              key === person.key
                                ? "Family contact"
                                : selected.some(
                                      (s) => s.sevadar_id === m.sevadar_id,
                                    )
                                  ? "Already selected"
                                  : m.blocked_reason;
                            return (
                              <div key={key} className={styles.result}>
                                <div>
                                  <strong>{m.name}</strong>
                                  <small>{identity(m)}</small>
                                </div>
                                {reason ? (
                                  <small>{reason}</small>
                                ) : (
                                  <Button
                                    type="button"
                                    className="btn btn-outline"
                                    aria-label={"Select " + m.name}
                                    onClick={() => {
                                      setSelected([
                                        ...selected,
                                        { ...m, relationship: "" },
                                      ]);
                                      setSearch("");
                                    }}
                                  >
                                    Select
                                  </Button>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      ))}
                  </>
                ) : (
                  <small>
                    Enter their name and relationship. No sevadar ID needed.
                  </small>
                )}
              </fieldset>
              {selected.map((m) => (
                <div key={m.sevadar_id} className={styles.guest}>
                  <div>
                    <strong>{m.name}</strong>
                    <small>{identity(m)}</small>
                  </div>
                  <label>
                    Relationship
                    <select
                      required
                      value={m.relationship}
                      onChange={(e) =>
                        setSelected(
                          selected.map((s) =>
                            s === m
                              ? {
                                  ...s,
                                  relationship: e.target
                                    .value as Selection["relationship"],
                                }
                              : s,
                          ),
                        )
                      }
                    >
                      <option value="">Choose…</option>
                      {relationships.map((r) => (
                        <option key={r}>{r}</option>
                      ))}
                    </select>
                  </label>
                  <Button
                    type="button"
                    className="btn btn-soft"
                    aria-label={"Remove " + m.name}
                    onClick={() => setSelected(selected.filter((s) => s !== m))}
                  >
                    Remove
                  </Button>
                </div>
              ))}
              {drafts.map((g, i) =>
                searchMode && !g.name.trim() && !g.relationship ? null : (
                  <div className={styles.guest} key={i}>
                    <label>
                      Full name
                      <input
                        required={!!g.relationship}
                        maxLength={150}
                        value={g.name}
                        onChange={(e) =>
                          setDrafts(
                            drafts.map((v, n) =>
                              n === i ? { ...v, name: e.target.value } : v,
                            ),
                          )
                        }
                      />
                    </label>
                    <label>
                      Relationship
                      <select
                        required={!!g.name.trim()}
                        value={g.relationship}
                        onChange={(e) =>
                          setDrafts(
                            drafts.map((v, n) =>
                              n === i
                                ? {
                                    ...v,
                                    relationship: e.target
                                      .value as GuestDraft["relationship"],
                                  }
                                : v,
                            ),
                          )
                        }
                      >
                        <option value="">Choose…</option>
                        {relationships.map((r) => (
                          <option key={r}>{r}</option>
                        ))}
                      </select>
                    </label>
                    <Button
                      type="button"
                      className="btn btn-soft"
                      disabled={
                        drafts.length === 1 && !g.name && !g.relationship
                      }
                      onClick={() =>
                        setDrafts(
                          drafts.length === 1
                            ? [emptyGuest]
                            : drafts.filter((_, n) => n !== i),
                        )
                      }
                    >
                      {drafts.length === 1 ? "Clear" : "Remove"}
                    </Button>
                  </div>
                ),
              )}
              {!searchMode && guests.length === drafts.length && (
                <Button
                  type="button"
                  className="btn btn-outline"
                  onClick={() => setDrafts([...drafts, emptyGuest])}
                >
                  + Add another non-sevadar
                </Button>
              )}
              <small>
                Family members are added to this event only. Sangat records
                won’t change.
              </small>
            </>
          )}
          {save.isError && <p role="alert">{errorText(save.error)}</p>}
          <Button
            className="btn btn-primary"
            type="submit"
            disabled={save.isPending || !canSave}
          >
            {selected.length && !newCount && selected.every((p) => p.registered)
              ? "Confirm family link"
              : newCount
                ? "Confirm registration (" + newCount + ")"
                : "Confirm registration"}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
