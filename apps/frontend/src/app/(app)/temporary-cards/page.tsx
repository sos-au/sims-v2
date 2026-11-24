"use client";

import * as React from "react";
import { Field } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { TemporarySubjectRow } from "@/components/temporary-cards/temporary-subject-row";
import { useTemporarySubjects } from "@/lib/temporary-subjects-api";

export default function TemporaryCardsPage() {
  const { centreId, centre } = useCentre();
  const [temporaryEventId, setTemporaryEventId] = React.useState("");
  const [temporarySessionKey, setTemporarySessionKey] = React.useState("");
  const { data: temporarySubjects } = useTemporarySubjects(
    centreId ?? undefined,
  );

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
        <div className="attendance-title-meta">
          <span>Centre</span>
          <strong>{centre?.name ?? "No centre selected"}</strong>
        </div>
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
