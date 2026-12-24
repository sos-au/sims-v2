"use client";

import * as React from "react";
import { Field } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { PageNotFound } from "@/components/page-not-found";
import { TemporarySubjectRow } from "@/components/temporary-cards/temporary-subject-row";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useTemporarySubjects } from "@/lib/temporary-subjects-api";

const TEMPORARY_PROFILE_VIEW = [
  "temporary_profile.read",
  "temporary_profile.write",
];
const NO_DATABASE_CENTRE_TEXT =
  "Temporary cards are not available: this database's centre is not set. Ask the system administrator to set it.";

export default function TemporaryCardsPage() {
  const { user, can, canInCentre, isLoading } = useCurrentUser();
  if (isLoading) return <div className="page fade-in empty">Loading…</div>;
  const centreId = user?.database_centre_id ?? null;
  if (centreId === null && user && can(TEMPORARY_PROFILE_VIEW)) {
    return (
      <div className="page fade-in field-sheet attendance-import-page">
        <p role="alert" className="import-message">
          {NO_DATABASE_CENTRE_TEXT}
        </p>
      </div>
    );
  }
  if (centreId === null || !canInCentre(TEMPORARY_PROFILE_VIEW, centreId)) {
    return <PageNotFound />;
  }
  return <TemporaryCardsScreen centreId={centreId} />;
}

function TemporaryCardsScreen({ centreId }: { centreId: string }) {
  const { centres } = useCentre();
  const centre = centres.find((item) => item.id === centreId);
  const [temporaryEventId, setTemporaryEventId] = React.useState("");
  const [temporarySessionKey, setTemporarySessionKey] = React.useState("");
  const { data: temporarySubjects } = useTemporarySubjects(centreId);

  return (
    <div className="page fade-in field-sheet attendance-import-page">
      <div className="attendance-titlebar">
        <div>
          <h1>Temporary cards</h1>
          <p>
            Provisional cards remain centre-scoped and can be returned or
            revoked.
          </p>
        </div>
        {centre && (
          <div className="attendance-title-meta">
            <span>Centre</span>
            <strong>{centre.name}</strong>
          </div>
        )}
      </div>
      <section className="temporary-cards-panel">
        <div className="import-stage-fields">
          <Field label="Temporary event ID">
            <input
              value={temporaryEventId}
              onChange={(event) => setTemporaryEventId(event.target.value)}
            />
          </Field>
          <Field label="Temporary session key">
            <input
              value={temporarySessionKey}
              onChange={(event) => setTemporarySessionKey(event.target.value)}
            />
          </Field>
        </div>
        <div className="import-support-list">
          {(temporarySubjects?.items ?? []).slice(0, 6).map((subject) => (
            <TemporarySubjectRow
              key={subject.id}
              centreId={centreId}
              subject={subject}
              eventId={temporaryEventId}
              sessionKey={temporarySessionKey}
            />
          ))}
          {!temporarySubjects?.items?.length && (
            <span className="faint">No temporary subjects.</span>
          )}
        </div>
      </section>
    </div>
  );
}
