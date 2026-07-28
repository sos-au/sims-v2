"use client";

/**
 * Suburb field — a searchable dropdown of all suburbs in the centre's state
 * (native <datalist>, so it suggests as you type but still allows a free-typed
 * suburb that isn't in the list).
 */
import * as React from "react";
import { useSuburbs } from "@/lib/suburbs-api";

export function SuburbInput({
  value,
  onChange,
  state,
  style,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  state: string | null | undefined;
  style?: React.CSSProperties;
  placeholder?: string;
}) {
  const { data: suburbs = [] } = useSuburbs(state);
  const listId = "sub-" + React.useId().replace(/:/g, "");
  return (
    <>
      <input
        list={listId}
        style={style}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder ?? "Start typing a suburb…"}
        autoComplete="off"
      />
      <datalist id={listId}>
        {suburbs.map((s) => (
          <option key={`${s.name}-${s.postcode ?? ""}`} value={s.name}>
            {s.postcode ?? ""}
          </option>
        ))}
      </datalist>
    </>
  );
}
