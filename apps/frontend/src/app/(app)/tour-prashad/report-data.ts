import type { PrashadPerson, PrashadRoster } from "@/lib/api-types";
import { status } from "./shared";

export const groups = {
  age: "Age band",
  area: "Seva area",
  gender: "Gender",
  kind: "Attendee type",
  centre: "Source centre",
  relationship: "Relationship",
  status: "Status",
} as const;
export type Group = keyof typeof groups;
export const bands = [
  "Under 18",
  "18–24",
  "25–29",
  "30–39",
  "40–49",
  "50–59",
  "60+",
  "Unknown",
];
export const populations = [
  "Registered",
  "Full roster",
  "Not registered",
  "Yet to arrive",
  "All checked in",
  "Awaiting Prashad",
  "Received",
  "Needs review",
] as const;
export type SavedReport = PrashadRoster["reports"][number];
export type ReportConfig = SavedReport["settings"];
export const initialReport: ReportConfig = {
  group: "age",
  split: "",
  population: "Registered",
  area: "",
  age: "",
  gender: "",
  kind: "",
  centre: "",
};

function ageBand(age: PrashadPerson["age"]) {
  if (age == null) return "Unknown";
  return bands[
    [18, 25, 30, 40, 50, 60, Infinity].findIndex((upper) => age < upper)
  ];
}

export function reportPerson(p: PrashadPerson, areas: string[]) {
  const family = !!p.sponsor && !p.areas.length;
  return {
    person: p,
    age: ageBand(p.age),
    area: areas.length ? areas : ["No area"],
    gender: p.gender === "F" ? "Female" : p.gender === "M" ? "Male" : "Unknown",
    kind: family ? "Family member" : "Sevadar",
    centre: p.source_centre || "Unknown",
    relationship: p.relationship || (p.sponsor ? "Family" : "Not linked"),
    status: status(p),
  };
}
type Entry = ReturnType<typeof reportPerson>;

function inPopulation(
  p: PrashadPerson,
  population: ReportConfig["population"],
) {
  switch (population) {
    case "Full roster":
      return true;
    case "Registered":
      return !!p.registration_id;
    case "Not registered":
      return !p.registration_id;
    case "Yet to arrive":
      return !!p.registration_id && !p.checked_in_at;
    case "All checked in":
      return !!p.checked_in_at;
    case "Awaiting Prashad":
      return !!p.checked_in_at && !p.received_at;
    case "Received":
      return !!p.received_at;
    case "Needs review":
      return !!p.review;
  }
}

export function reportMatches(entries: Entry[], config: ReportConfig) {
  return entries.filter(
    (e) =>
      inPopulation(e.person, config.population) &&
      (!config.area || e.area.includes(config.area)) &&
      (!config.age || e.age === config.age) &&
      (!config.kind || e.kind === config.kind) &&
      (!config.gender || e.gender === config.gender) &&
      (!config.centre || e.centre === config.centre),
  );
}

export function totals(entries: Entry[]) {
  let registered = 0,
    checked = 0,
    received = 0;
  for (const { person } of entries) {
    if (person.registration_id) registered++;
    if (person.checked_in_at) checked++;
    if (person.received_at) received++;
  }
  return { people: entries.length, registered, checked, received };
}

export function breakdown(entries: Entry[], config: ReportConfig) {
  const buckets = new Map<
    string,
    { label: string; detail: string; rows: Entry[] }
  >();
  function labels(e: Entry, field: Group | "") {
    if (!field) return [""];
    if (field === "area")
      return config.area ? [config.area] : [...new Set(e.area)];
    return [e[field]];
  }
  for (const entry of entries) {
    for (const label of labels(entry, config.group)) {
      for (const detail of labels(entry, config.split)) {
        const key = JSON.stringify([label, detail]);
        const bucket = buckets.get(key) ?? { label, detail, rows: [] };
        bucket.rows.push(entry);
        buckets.set(key, bucket);
      }
    }
  }
  function compare(a: string, b: string, field: Group | "") {
    if (field === "age") return bands.indexOf(a) - bands.indexOf(b);
    return a.localeCompare(b, "en-AU", { numeric: true });
  }
  return [...buckets.values()].sort(
    (a, b) =>
      compare(a.label, b.label, config.group) ||
      compare(a.detail, b.detail, config.split),
  );
}
