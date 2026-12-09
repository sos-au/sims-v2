import { useMemo } from "react";
import Autocomplete, { createFilterOptions } from "@mui/material/Autocomplete";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { MaterialProvider } from "@/components/providers/material-provider";
import type { currentSevaGroups } from "./roster-current-seva";
import styles from "./current-seva-picker.module.css";

type Groups = ReturnType<typeof currentSevaGroups>;
type Choice = { value: string; label: string; terms?: string };
const statuses: Choice[] = [
  { value: "none", label: "None recorded" },
  { value: "unavailable", label: "Unavailable" },
  { value: "unmatched", label: "No local SIMS match" },
];
const searchChoices = createFilterOptions<Choice>({
  trim: true,
  stringify: (option) => option.terms ?? option.label,
});

function SearchPicker({
  label,
  placeholder,
  options,
  value,
  onChange,
}: {
  label: string;
  placeholder: string;
  options: Choice[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Autocomplete<Choice>
      size="small"
      fullWidth
      value={options.find((o) => o.value === value) ?? null}
      options={options}
      getOptionKey={(o) => o.value}
      isOptionEqualToValue={(a, b) => a.value === b.value}
      filterOptions={searchChoices}
      onChange={(_, choice) => onChange(choice?.value ?? "")}
      clearText={`Clear ${label.toLowerCase()}`}
      noOptionsText="No matches"
      openOnFocus
      slotProps={{
        listbox: {
          sx: {
            maxHeight: "40vh",
            "@media (min-height: 45rem)": { maxHeight: "18rem" },
          },
        },
      }}
      renderInput={(params) => (
        <TextField
          {...params}
          label={label}
          placeholder={placeholder}
          slotProps={{
            ...params.slotProps,
            inputLabel: { ...params.slotProps.inputLabel, shrink: true },
          }}
        />
      )}
    />
  );
}

export function CurrentSevaPicker({
  groups,
  value,
  onChange,
  subArea,
  onSubAreaChange,
}: {
  groups: Groups;
  value: string;
  onChange: (value: string) => void;
  subArea: string;
  onSubAreaChange: (value: string) => void;
}) {
  const choices = useMemo(
    () => [
      ...groups.map((g) => ({
        value: g.value,
        label: g.parent,
        terms: [g.parent, ...g.options.map((o) => o.label)].join(" "),
      })),
      ...statuses,
    ],
    [groups],
  );
  return (
    <div className={styles.currentArea} data-current-seva-picker="">
      <MaterialProvider>
        <SearchPicker
          label="Current seva"
          placeholder="Search areas…"
          options={choices}
          value={value}
          onChange={onChange}
        />
        <CurrentSevaRefinement
          group={groups.find((g) => g.value === value)}
          value={subArea}
          onChange={onSubAreaChange}
        />
      </MaterialProvider>
    </div>
  );
}

function CurrentSevaRefinement({
  group,
  value,
  onChange,
}: {
  group?: Groups[number];
  value: string;
  onChange: (value: string) => void;
}) {
  if (!group?.refinable) return null;
  if (group.options.length > 5) {
    return (
      <div className={styles.subAreaSearch}>
        <SearchPicker
          key={group.value}
          label="Current seva sub-area"
          placeholder="All sub-areas"
          options={group.options}
          value={value}
          onChange={onChange}
        />
      </div>
    );
  }
  return (
    <div
      className={styles.subAreas}
      role="group"
      aria-label="Current seva sub-area"
    >
      <span className={styles.subAreaLabel}>Sub-area</span>
      {[{ value: "", label: "All sub-areas" }, ...group.options].map(
        (option) => (
          <Button
            key={option.value}
            type="button"
            variant={option.value === value ? "contained" : "outlined"}
            aria-label={option.label}
            aria-pressed={option.value === value}
            onClick={() => onChange(option.value)}
          >
            {option.value ? option.label : "All"}
          </Button>
        ),
      )}
    </div>
  );
}
