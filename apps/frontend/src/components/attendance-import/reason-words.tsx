import * as React from "react";
import { MATCHED_BEFORE, SIMILAR_NAME } from "./import-copy";

type Tone = "history" | "exact" | "similar";

function toneOf(word: string): Tone {
  if (word === MATCHED_BEFORE) return "history";
  return word === SIMILAR_NAME ? "similar" : "exact";
}

/** Why a sevadar is suggested; each kind of evidence has its own colour beside its words. */
export function ReasonWords({ reasons }: { reasons: readonly string[] }) {
  if (reasons.length === 0) return null;
  return (
    <span className="import-choice__reasons">
      {reasons.map((word, index) => (
        <React.Fragment key={word}>
          {index > 0 && " · "}
          <span className="import-reason" data-tone={toneOf(word)}>
            {word}
          </span>
        </React.Fragment>
      ))}
    </span>
  );
}

/** A missing mobile or email; nothing to match on is a reason to look twice. */
export function MissingContact({ text }: { text: string }) {
  return <span className="import-missing">{text}</span>;
}
