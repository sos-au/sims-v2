import { ActionButton as Button } from "@/components/ui/material-controls";
import {
  bands,
  breakdown,
  groups,
  initialReport,
  populations,
  totals,
  type Group,
  type ReportConfig,
  type reportPerson,
} from "./report-data";
import styles from "./prashad.module.css";
import { SavedReports, type SavedReportProps } from "./saved-reports";

type Entry = ReturnType<typeof reportPerson>;
type Props = SavedReportProps & {
  year: string;
  entries: Entry[];
  result: Entry[];
};

function counts(rows: Entry[]) {
  const t = totals(rows);
  return (
    <>
      <td>{t.people}</td>
      <td>{t.registered}</td>
      <td>{t.checked}</td>
      <td>{t.checked - t.received}</td>
      <td>{t.received}</td>
    </>
  );
}

export function Reports({ year, entries, result, ...props }: Props) {
  const { config, onChange } = props;
  const dimensions = Object.keys(groups) as Group[];
  const rows = breakdown(result, config);
  const byArea = config.group === "area" || config.split === "area";
  function filter(
    key: "area" | "kind" | "gender" | "age" | "centre",
    label: string,
    all: string,
    options: string[],
  ) {
    return (
      <label>
        {label}
        <select
          value={config[key]}
          onChange={(e) => onChange({ ...config, [key]: e.target.value })}
        >
          <option value="">{all}</option>
          {config[key] && !options.includes(config[key]) && (
            <option value={config[key]}>{config[key]} (unavailable)</option>
          )}
          {options.map((option) => (
            <option key={option}>{option}</option>
          ))}
        </select>
      </label>
    );
  }
  return (
    <section className={styles.reports} aria-label="Report builder">
      <SavedReports {...props} />
      <div className={styles.reportFields}>
        <label>
          Group by
          <select
            value={config.group}
            onChange={(e) => {
              const group = e.target.value as Group;
              onChange({
                ...config,
                group,
                split: config.split === group ? "" : config.split,
              });
            }}
          >
            {dimensions.map((k) => (
              <option key={k} value={k}>
                {groups[k]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Then by
          <select
            value={config.split}
            onChange={(e) =>
              onChange({
                ...config,
                split: e.target.value as ReportConfig["split"],
              })
            }
          >
            <option value="">No second group</option>
            {dimensions
              .filter((k) => k !== config.group)
              .map((k) => (
                <option key={k} value={k}>
                  {groups[k]}
                </option>
              ))}
          </select>
        </label>
        <label>
          Include
          <select
            value={config.population}
            onChange={(e) =>
              onChange({
                ...config,
                population: e.target.value as ReportConfig["population"],
              })
            }
          >
            {populations.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
      </div>
      <div className={styles.reportFields}>
        {filter(
          "area",
          "Seva area",
          "All areas",
          [...new Set(entries.flatMap((e) => e.area))].sort(),
        )}
        {filter("age", "Age", "All ages", bands)}
        {filter("gender", "Gender", "All genders", [
          "Female",
          "Male",
          "Unknown",
        ])}
        {filter("kind", "Attendee type", "Everyone", [
          "Sevadar",
          "Family member",
        ])}
        {filter(
          "centre",
          "Source centre",
          "All centres",
          [...new Set(entries.map((e) => e.centre))].sort(),
        )}
        <Button
          className="btn btn-soft"
          onClick={() =>
            onChange({
              ...initialReport,
              group: config.group,
              split: config.split,
            })
          }
        >
          Clear filters
        </Button>
      </div>
      <div
        className={styles.reportTable}
        tabIndex={0}
        role="region"
        aria-label="Report results"
      >
        <table>
          <thead>
            <tr>
              <th scope="col">{groups[config.group]}</th>
              {config.split && <th scope="col">{groups[config.split]}</th>}
              {[
                "People",
                "Registered",
                "Checked in",
                "Awaiting Prashad",
                "Received",
              ].map((label) => (
                <th key={label} scope="col">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={JSON.stringify([row.label, row.detail])}>
                <th scope="row">{row.label}</th>
                {config.split && <th scope="row">{row.detail}</th>}
                {counts(row.rows)}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" colSpan={config.split ? 2 : 1}>
                Unique people
              </th>
              {counts(result)}
            </tr>
          </tfoot>
        </table>
      </div>
      <small>
        Age is the age reached in {year}. Missing or restricted details appear
        as Unknown.
        {byArea &&
          " Each person appears in each matching area, but only once in the total. Family members without their own area use their family contact’s areas."}
      </small>
    </section>
  );
}
