import { AGE_BAND_LABELS, type TeamBreakdown } from "./team-breakdown";
import styles from "./team-summary.module.css";

const percent = new Intl.NumberFormat("en-AU", {
  style: "percent",
  maximumFractionDigits: 1,
});

export function TeamSummary({
  stats,
  areaLabel,
}: {
  stats: TeamBreakdown;
  areaLabel: string | null;
}) {
  const knownGender = stats.female + stats.male;
  return (
    <section aria-label="Allocated team" className={styles.card}>
      <header className={styles.header}>
        <h2>Allocated team</h2>
        <span className={styles.scope}>{areaLabel || "All areas"}</span>
      </header>
      {stats.people === 0 ? (
        <p className={styles.hint}>
          {areaLabel
            ? "No one is allocated to this area yet."
            : "No one is allocated to this event yet."}
        </p>
      ) : (
        <>
          <div className={styles.metrics}>
            <div>
              <h3>People allocated</h3>
              <strong className={styles.count}>
                {stats.people.toLocaleString("en-AU")}
              </strong>
              <p className={styles.hint}>Each person counted once.</p>
            </div>
            <div>
              <h3>Gender split</h3>
              {knownGender > 0 ? (
                <div aria-hidden="true" className={styles.bar}>
                  <span
                    className={styles.female}
                    style={{ flexGrow: stats.female }}
                  />
                  <span
                    className={styles.male}
                    style={{ flexGrow: stats.male }}
                  />
                </div>
              ) : (
                <p className={styles.hint}>No recorded genders.</p>
              )}
              <dl className={styles.breakdown}>
                {(["Female", "Male"] as const).map((label) => {
                  const count = label === "Female" ? stats.female : stats.male;
                  return (
                    <div key={label}>
                      <dt>{label}</dt>
                      <dd>
                        {count}
                        {knownGender > 0 &&
                          ` (${percent.format(count / knownGender)})`}
                      </dd>
                    </div>
                  );
                })}
                <div>
                  <dt>Unknown gender</dt>
                  <dd>{stats.unknownGender}</dd>
                </div>
              </dl>
              {knownGender > 0 && (
                <p className={styles.hint}>
                  Percentages exclude unknown gender.
                </p>
              )}
            </div>
            <div>
              <h3>Age bands</h3>
              <dl className={styles.breakdown}>
                {AGE_BAND_LABELS.map((label, i) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{stats.ages[i]}</dd>
                  </div>
                ))}
                <div>
                  <dt>Unknown age</dt>
                  <dd>{stats.unknownAge}</dd>
                </div>
              </dl>
            </div>
          </div>
          <p className={styles.hint}>
            Only the area filter changes this summary.
          </p>
        </>
      )}
    </section>
  );
}
