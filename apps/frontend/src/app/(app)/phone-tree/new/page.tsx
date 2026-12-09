"use client";

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { useCentre } from "@/components/centre-context";
import { Icon } from "@/components/icon";
import { FilterCombobox } from "@/components/filter-combobox";
import { FilterSelect } from "@/components/filter-select";
import { Pagination } from "@/components/pagination";
import {
  Avatar,
  GenderTag,
  fullName,
  inputStyle,
} from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import {
  useCreatePhoneTree,
  type PhoneTreeSourceFilters,
  type PhoneTreeTeamInput,
} from "@/lib/phone-tree-api";
import {
  SANGAT_STATUS_OPTIONS,
  useFamilySuburbs,
  useSangats,
  type SangatFilter,
  type SangatStatus,
} from "@/lib/sangat-api";

type TeamDraft = PhoneTreeTeamInput & { key: string };
type WizardStep = 1 | 2 | 3;

const PAGE_SIZE = 50;
const CONTACTABLE_OPTIONS = [
  { value: "true", label: "Contactable only" },
  { value: "false", label: "Missing phone number" },
];
const SEVADAR_OPTIONS = [
  { value: "sevadars", label: "Sevadars" },
  { value: "non_sevadars", label: "Non-sevadars" },
];
const GENDER_OPTIONS = [
  { value: "M", label: "Male" },
  { value: "F", label: "Female" },
  { value: "O", label: "Other" },
  { value: "U", label: "Unspecified" },
];
const WAITLIST_OPTIONS = [
  { value: "true", label: "On waitlist" },
  { value: "false", label: "Not on waitlist" },
];

function newTeam(index: number): TeamDraft {
  return {
    key: crypto.randomUUID(),
    name: `Team ${index}`,
    team_leader_name: "",
    callers: [{ name: "" }],
  };
}

export default function NewPhoneTreePage() {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const [step, setStep] = React.useState<WizardStep>(1);
  const [name, setName] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [debouncedSearch, setDebouncedSearch] = React.useState("");
  const [filter, setFilter] = React.useState<SangatFilter>("all");
  const [contactable, setContactable] = React.useState("true");
  const [gender, setGender] = React.useState("");
  const [status, setStatus] = React.useState<SangatStatus | "">("");
  const [onWaitlist, setOnWaitlist] = React.useState("");
  const [suburb, setSuburb] = React.useState("");
  const [onePerFamily, setOnePerFamily] = React.useState(false);
  const [showFilters, setShowFilters] = React.useState(false);
  const [page, setPage] = React.useState(0);
  const [selected, setSelected] = React.useState<Set<string>>(() => new Set());
  const [teams, setTeams] = React.useState<TeamDraft[]>(() => [newTeam(1)]);
  const create = useCreatePhoneTree();
  const { data: centreSuburbs } = useFamilySuburbs(centreId);
  const suburbOptions = React.useMemo(
    () => (centreSuburbs ?? []).map((value) => ({ value, label: value })),
    [centreSuburbs],
  );
  const activeSuburb = suburb && centreSuburbs?.includes(suburb) ? suburb : "";
  const activeFilterCount =
    (contactable ? 1 : 0) +
    (filter !== "all" ? 1 : 0) +
    (gender ? 1 : 0) +
    (status ? 1 : 0) +
    (onWaitlist ? 1 : 0) +
    (activeSuburb ? 1 : 0) +
    (onePerFamily ? 1 : 0);

  React.useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search.trim());
      setPage(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [search]);

  const {
    data: people,
    isLoading,
    isFetching,
  } = useSangats({
    centreId,
    search: debouncedSearch,
    filter,
    contactable: contactable === "" ? null : contactable === "true",
    gender: gender || undefined,
    status: status || undefined,
    suburb: activeSuburb || undefined,
    onWaitlist: onWaitlist === "" ? null : onWaitlist === "true",
    onePerFamily,
    offset: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });

  const sourceFilters: PhoneTreeSourceFilters = {
    search: debouncedSearch || undefined,
    filter,
    contactable: contactable === "" ? undefined : contactable === "true",
    gender: gender || undefined,
    status: status || undefined,
    suburb: activeSuburb || undefined,
    on_waitlist: onWaitlist === "" ? undefined : onWaitlist === "true",
    one_per_family: onePerFamily || undefined,
  };
  const pageItems = people?.items ?? [];
  const pageSelected =
    pageItems.length > 0 &&
    pageItems.every((person) => selected.has(person.id));

  function togglePerson(id: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function togglePage() {
    setSelected((current) => {
      const next = new Set(current);
      const remove =
        pageItems.length > 0 &&
        pageItems.every((person) => next.has(person.id));
      pageItems.forEach((person) =>
        remove ? next.delete(person.id) : next.add(person.id),
      );
      return next;
    });
  }

  function updateTeam(index: number, patch: Partial<TeamDraft>) {
    setTeams((current) =>
      current.map((team, i) => (i === index ? { ...team, ...patch } : team)),
    );
  }

  function updateCaller(teamIndex: number, callerIndex: number, value: string) {
    setTeams((current) =>
      current.map((team, i) =>
        i === teamIndex
          ? {
              ...team,
              callers: team.callers.map((caller, j) =>
                j === callerIndex ? { name: value } : caller,
              ),
            }
          : team,
      ),
    );
  }

  function continueFromName() {
    if (!name.trim()) {
      toast.error("Enter a phone tree name.");
      return;
    }
    setStep(2);
  }

  function continueFromPeople() {
    if (selected.size === 0) {
      toast.error("Select at least one person.");
      return;
    }
    setStep(3);
  }

  async function submit() {
    if (!centreId) return;
    const cleanTeams = teams.map((team) => ({
      name: team.name.trim(),
      team_leader_name: team.team_leader_name.trim(),
      callers: team.callers
        .map((caller) => ({ name: caller.name.trim() }))
        .filter((caller) => caller.name),
    }));
    if (
      cleanTeams.some(
        (team) =>
          !team.name || !team.team_leader_name || team.callers.length === 0,
      )
    ) {
      toast.error("Add a team leader and at least one caller for every team.");
      return;
    }
    try {
      const campaign = await create.mutateAsync({
        centre_id: centreId,
        name: name.trim(),
        sangat_ids: Array.from(selected),
        source_filters: sourceFilters,
        teams: cleanTeams,
      });
      toast.success("Phone tree created. It is ready to download.");
      router.push(`/phone-tree/${campaign.id}`);
    } catch {
      toast.error("Could not create the phone tree.");
    }
  }

  return (
    <div className="page page-wide fade-in field-sheet">
      <div className="row" style={{ gap: 8, marginBottom: 16 }}>
        <Link className="btn btn-ghost btn-sm" href="/phone-tree">
          <Icon name="chevLeft" /> Phone tree
        </Link>
      </div>
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Phone tree</div>
          <h1 className="title">Create phone tree</h1>
          <p className="subtitle">
            Name the phone tree, select the people to call, then define the
            teams and callers.
          </p>
        </div>
      </div>

      <WizardSteps
        current={step}
        onStep={setStep}
        canOpenPeople={Boolean(name.trim())}
        canOpenTeams={selected.size > 0}
      />

      {step === 1 && (
        <SimsSurface className="card card-pad" style={{ maxWidth: 760 }}>
          <h2 style={{ marginTop: 0 }}>Name the phone tree</h2>
          <p className="faint">
            Use a clear name so this calling round is easy to find later.
          </p>
          <label className="field-label" htmlFor="phone-tree-name">
            Phone tree name
          </label>
          <input
            id="phone-tree-name"
            autoFocus
            style={inputStyle}
            value={name}
            maxLength={200}
            onChange={(event) => setName(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") continueFromName();
            }}
            placeholder="For example, Melbourne Tour phone tree"
          />
          <div
            className="row"
            style={{ justifyContent: "flex-end", marginTop: 20 }}
          >
            <SimsActionButton
              type="button"
              className="btn btn-primary"
              onClick={continueFromName}
            >
              Select people <Icon name="chevRight" />
            </SimsActionButton>
          </div>
        </SimsSurface>
      )}

      {step === 2 && (
        <div className="col" style={{ gap: 14 }}>
          <SimsSurface className="card card-pad">
            <div className="row" style={{ gap: 12, flexWrap: "wrap" }}>
              <input
                style={{ ...inputStyle, flex: "1 1 360px" }}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search by name or phone number"
                aria-label="Search Sangat people"
              />
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                onClick={() => setShowFilters((current) => !current)}
                aria-expanded={showFilters}
              >
                <Icon name="filter" /> Filters
                {activeFilterCount > 0 && (
                  <span className="filter-count">{activeFilterCount}</span>
                )}
              </SimsActionButton>
              <strong style={{ marginLeft: "auto" }}>
                {selected.size} selected
              </strong>
            </div>
            {showFilters && (
              <div className="filter-panel" style={{ marginTop: 16 }}>
                <label
                  className="row"
                  style={{ gap: 9, cursor: "pointer", marginBottom: 14 }}
                >
                  <input
                    type="checkbox"
                    checked={onePerFamily}
                    onChange={(event) => {
                      setOnePerFamily(event.target.checked);
                      setPage(0);
                    }}
                  />
                  <span>
                    <strong>One call per family</strong>
                    <span className="faint" style={{ marginLeft: 8 }}>
                      Show one representative per household; people without a
                      household remain separate.
                    </span>
                  </span>
                </label>
                <div className="filter-panel-grid">
                  <FilterSelect
                    label="Contactable"
                    value={contactable}
                    onChange={(value) => {
                      setContactable(value);
                      setPage(0);
                    }}
                    options={CONTACTABLE_OPTIONS}
                    allLabel="All contactability"
                  />
                  <FilterSelect
                    label="Sevadar"
                    value={filter}
                    onChange={(value) => {
                      setFilter(value as SangatFilter);
                      setPage(0);
                    }}
                    options={SEVADAR_OPTIONS}
                    allLabel="All Sangat"
                  />
                  <FilterSelect
                    label="Status"
                    value={status}
                    onChange={(value) => {
                      setStatus(value as SangatStatus | "");
                      setPage(0);
                    }}
                    options={SANGAT_STATUS_OPTIONS}
                  />
                  <FilterSelect
                    label="Gender"
                    value={gender}
                    onChange={(value) => {
                      setGender(value);
                      setPage(0);
                    }}
                    options={GENDER_OPTIONS}
                  />
                  <FilterSelect
                    label="Waitlist"
                    value={onWaitlist}
                    onChange={(value) => {
                      setOnWaitlist(value);
                      setPage(0);
                    }}
                    options={WAITLIST_OPTIONS}
                  />
                  <FilterCombobox
                    label="Suburb"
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
                  {people?.total ?? 0} matching people · Contactable means a
                  mobile or alternate phone number is recorded.
                </span>
              </div>
            )}
          </SimsSurface>

          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={people?.total ?? 0}
            isFetching={isFetching}
            onPage={setPage}
          />

          <SimsSurface className="card" style={{ overflow: "hidden" }}>
            <SimsRecordsTable className="tbl">
              <thead>
                <tr>
                  <th style={{ width: 48 }}>
                    <input
                      type="checkbox"
                      aria-label="Select everyone on this page"
                      checked={pageSelected}
                      onChange={togglePage}
                    />
                  </th>
                  <th>Person</th>
                  <th>Suburb</th>
                  <th>Phone</th>
                  <th>Sevadar</th>
                </tr>
              </thead>
              <tbody>
                {isLoading && (
                  <tr>
                    <td
                      colSpan={5}
                      style={{ textAlign: "center", padding: 34 }}
                    >
                      <span className="faint">Loading people…</span>
                    </td>
                  </tr>
                )}
                {!isLoading && pageItems.length === 0 && (
                  <tr>
                    <td
                      colSpan={5}
                      style={{ textAlign: "center", padding: 34 }}
                    >
                      <span className="faint">
                        No people match this search.
                      </span>
                    </td>
                  </tr>
                )}
                {pageItems.map((person) => {
                  const personName = fullName(
                    person.first_name,
                    person.last_name,
                  );
                  return (
                    <tr
                      key={person.id}
                      onClick={() => togglePerson(person.id)}
                      style={{ cursor: "pointer" }}
                    >
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Select ${personName}`}
                          checked={selected.has(person.id)}
                          onChange={() => togglePerson(person.id)}
                          onClick={(event) => event.stopPropagation()}
                        />
                      </td>
                      <td>
                        <div className="row" style={{ gap: 10 }}>
                          <Avatar
                            name={personName}
                            size={34}
                            src={fileUrl(person.photo_url)}
                          />
                          <div>
                            <div className="row" style={{ gap: 6 }}>
                              <strong>{personName}</strong>
                              <GenderTag g={person.gender} />
                            </div>
                            <span className="faint">
                              {person.human_ref ?? ""}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td>{person.suburb || "—"}</td>
                      <td>{person.mobile || "—"}</td>
                      <td>{person.is_sevadar ? "Yes" : "No"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </SimsRecordsTable>
          </SimsSurface>

          <div className="row" style={{ justifyContent: "space-between" }}>
            <SimsActionButton
              type="button"
              className="btn btn-ghost"
              onClick={() => setStep(1)}
            >
              <Icon name="chevLeft" /> Back
            </SimsActionButton>
            <SimsActionButton
              type="button"
              className="btn btn-primary"
              disabled={selected.size === 0}
              onClick={continueFromPeople}
            >
              Set up teams <Icon name="chevRight" />
            </SimsActionButton>
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="col" style={{ gap: 18 }}>
          <SimsSurface className="card card-pad">
            <strong>
              {selected.size} {selected.size === 1 ? "person" : "people"}{" "}
              selected
            </strong>
            <span className="faint" style={{ marginLeft: 10 }}>
              They will be divided as evenly as possible across all callers.
            </span>
          </SimsSurface>

          {teams.map((team, teamIndex) => (
            <SimsSurface key={team.key} className="card card-pad">
              <div className="row" style={{ gap: 12, marginBottom: 14 }}>
                <strong style={{ flex: 1 }}>Team {teamIndex + 1}</strong>
                {teams.length > 1 && (
                  <SimsActionButton
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() =>
                      setTeams((current) =>
                        current.filter((_, index) => index !== teamIndex),
                      )
                    }
                  >
                    Remove team
                  </SimsActionButton>
                )}
              </div>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
                  gap: 14,
                }}
              >
                <label>
                  <span className="field-label">Team name</span>
                  <input
                    style={inputStyle}
                    value={team.name}
                    onChange={(event) =>
                      updateTeam(teamIndex, { name: event.target.value })
                    }
                  />
                </label>
                <label>
                  <span className="field-label">Team leader</span>
                  <input
                    style={inputStyle}
                    value={team.team_leader_name}
                    onChange={(event) =>
                      updateTeam(teamIndex, {
                        team_leader_name: event.target.value,
                      })
                    }
                    placeholder="Team leader name"
                  />
                </label>
              </div>
              <div className="col" style={{ gap: 9, marginTop: 18 }}>
                <span className="field-label">Callers</span>
                {team.callers.map((caller, callerIndex) => (
                  <div className="row" key={callerIndex} style={{ gap: 8 }}>
                    <input
                      style={{ ...inputStyle, flex: 1 }}
                      value={caller.name}
                      onChange={(event) =>
                        updateCaller(teamIndex, callerIndex, event.target.value)
                      }
                      placeholder={`Caller ${callerIndex + 1} name`}
                    />
                    {team.callers.length > 1 && (
                      <SimsActionButton
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() =>
                          updateTeam(teamIndex, {
                            callers: team.callers.filter(
                              (_, index) => index !== callerIndex,
                            ),
                          })
                        }
                      >
                        Remove
                      </SimsActionButton>
                    )}
                  </div>
                ))}
                <SimsActionButton
                  type="button"
                  className="btn btn-ghost btn-sm"
                  style={{ alignSelf: "flex-start" }}
                  onClick={() =>
                    updateTeam(teamIndex, {
                      callers: [...team.callers, { name: "" }],
                    })
                  }
                >
                  <Icon name="plus" /> Add caller
                </SimsActionButton>
              </div>
            </SimsSurface>
          ))}

          <div
            className="row"
            style={{ justifyContent: "space-between", gap: 12 }}
          >
            <div className="row" style={{ gap: 8 }}>
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                onClick={() => setStep(2)}
              >
                <Icon name="chevLeft" /> Back
              </SimsActionButton>
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                onClick={() =>
                  setTeams((current) => [
                    ...current,
                    newTeam(current.length + 1),
                  ])
                }
              >
                <Icon name="plus" /> Add team
              </SimsActionButton>
            </div>
            <SimsActionButton
              type="button"
              className="btn btn-primary"
              disabled={create.isPending}
              onClick={submit}
            >
              {create.isPending ? "Creating…" : "Create phone tree"}
            </SimsActionButton>
          </div>
        </div>
      )}
    </div>
  );
}

function WizardSteps({
  current,
  onStep,
  canOpenPeople,
  canOpenTeams,
}: {
  current: WizardStep;
  onStep: (step: WizardStep) => void;
  canOpenPeople: boolean;
  canOpenTeams: boolean;
}) {
  const steps: { number: WizardStep; label: string; enabled: boolean }[] = [
    { number: 1, label: "Name", enabled: true },
    { number: 2, label: "Select people", enabled: canOpenPeople },
    { number: 3, label: "Teams and callers", enabled: canOpenTeams },
  ];
  return (
    <SimsSurface className="card card-pad" style={{ marginBottom: 18 }}>
      <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
        {steps.map((item) => (
          <button
            key={item.number}
            type="button"
            className={
              current === item.number ? "btn btn-primary" : "btn btn-ghost"
            }
            disabled={!item.enabled}
            onClick={() => onStep(item.number)}
          >
            <span className="tnum">{item.number}</span> {item.label}
          </button>
        ))}
      </div>
    </SimsSurface>
  );
}
