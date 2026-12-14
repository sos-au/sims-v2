import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { PrashadArea } from "@/lib/api-types";
import { errorText } from "./shared";
import styles from "./prashad.module.css";

export function Exclusions({
  base,
  scope,
  excluded,
  change,
}: {
  base: string;
  scope: string;
  excluded: string[];
  change: (ids: string[]) => void;
}) {
  const [search, setSearch] = useState("");
  const query = useQuery({
    queryKey: ["prashad-areas", scope, base],
    queryFn: async ({ signal }) =>
      (await api.get<PrashadArea[]>(base + "/areas", { signal })).data,
  });
  const areas = query.data ?? [];
  const filter = search.trim().toLowerCase();
  const matches = (a: PrashadArea) => a.name.toLowerCase().includes(filter);
  function choice(area: PrashadArea, children: PrashadArea[] = []) {
    const inherited = !!area.parent_id && excluded.includes(area.parent_id);
    const selected = excluded.includes(area.id);
    const toggle = () => {
      const ids = excluded.filter(
        (id) => id !== area.id && !children.some((c) => c.id === id),
      );
      change(selected ? ids : [...ids, area.id]);
    };
    return (
      <label key={area.id} className={styles.choice}>
        <input
          type="checkbox"
          checked={selected || inherited}
          disabled={inherited}
          onChange={toggle}
        />
        <span>
          {area.name}
          {children.length > 0 && <small>All sub-areas</small>}
        </span>
      </label>
    );
  }
  const groups = areas
    .filter((a) => !a.parent_id)
    .map((a) => {
      const children = areas.filter((c) => c.parent_id === a.id);
      const visible = matches(a) ? children : children.filter(matches);
      if (!matches(a) && !visible.length) return null;
      return (
        <div key={a.id}>
          {choice(a, children)}
          <div className={styles.children}>{visible.map((c) => choice(c))}</div>
        </div>
      );
    })
    .filter(Boolean);
  return (
    <fieldset>
      <legend>Excluded seva areas ({excluded.length})</legend>
      <small>
        Leave all unchecked to include every area. A sevadar with another
        included allocation still qualifies.
      </small>
      {query.isError ? (
        <p role="alert">{errorText(query.error)}</p>
      ) : query.isPending ? (
        <small>Loading areas…</small>
      ) : (
        <>
          <input
            type="search"
            aria-label="Search seva areas"
            placeholder="Search areas and sub-areas"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault();
            }}
          />
          <div className={styles.areaList}>
            {groups.length ? (
              groups
            ) : (
              <small>
                {filter
                  ? "No matching areas."
                  : "No areas set up for this tour."}
              </small>
            )}
          </div>
          {excluded.length > 0 && (
            <button
              type="button"
              className="btn btn-soft btn-sm"
              onClick={() => change([])}
            >
              Clear exclusions
            </button>
          )}
        </>
      )}
    </fieldset>
  );
}
