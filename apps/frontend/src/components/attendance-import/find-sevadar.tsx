"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import {
  SEVADAR_SEARCH_MIN_CHARS,
  type SevadarCandidate,
  useSevadarSearch,
} from "@/lib/attendance-intake-api";
import { NO_CONTACT, SEARCH_MORE_TEXT } from "./import-copy";
import { ProfileLink } from "./profile-link";
import { MissingContact } from "./reason-words";
import { SevadarCentre, SevadarName } from "./sevadar-name";
import { NoPhotoNote, SevadarPhoto, usePhoto } from "./sevadar-photo";
import { SevadarStatus } from "./sevadar-status";

type Props = {
  /** A "View profile" link beside each result. */
  profiles?: boolean;
  onChoose: (sevadar: SevadarCandidate) => void;
  onClose: () => void;
};

function ResultButton({
  sevadar,
  onChoose,
}: {
  sevadar: SevadarCandidate;
  onChoose: (sevadar: SevadarCandidate) => void;
}) {
  const photo = usePhoto(sevadar.photo_url);
  return (
    <button type="button" onClick={() => onChoose(sevadar)}>
      <SevadarPhoto photo={photo} size="listed" />
      <span className="import-find__text">
        <span className="import-choice__name">
          <SevadarName
            name={sevadar.display_name}
            reference={sevadar.human_ref}
          />
          <SevadarStatus status={sevadar.status} />
        </span>
        <SevadarCentre name={sevadar.centre_name} />
        <span className="import-choice__contact">
          {[sevadar.mobile, sevadar.email].filter(Boolean).join(" · ") || (
            <MissingContact text={NO_CONTACT} />
          )}
        </span>
        <NoPhotoNote photo={photo} />
      </span>
    </button>
  );
}

function SearchMessage({
  term,
  searching,
  failed,
  empty,
}: {
  term: string;
  searching: boolean;
  failed: boolean;
  empty: boolean;
}) {
  if (term.length < SEVADAR_SEARCH_MIN_CHARS) {
    return <p>Type at least 2 letters or digits.</p>;
  }
  if (failed) {
    return (
      <p>The search did not finish. Check the connection, then type again.</p>
    );
  }
  if (searching) return <p>Searching…</p>;
  if (empty) {
    return (
      <p>
        No sevadar found for “{term}”. Check the spelling, or search by mobile.
      </p>
    );
  }
  return null;
}

export function FindSevadar({ profiles = false, onChoose, onClose }: Props) {
  const inputId = React.useId();
  const [query, setQuery] = React.useState("");
  const term = React.useDeferredValue(query.trim());
  const search = useSevadarSearch(term);
  const results = search.data?.items ?? [];
  const settled = !search.isFetching && search.data !== undefined;

  return (
    <div className="import-find">
      <label htmlFor={inputId}>Search all sevadars by name or mobile</label>
      <div className="import-find__row">
        <input
          id={inputId}
          type="search"
          autoComplete="off"
          // The panel opens on request, so the search box takes focus.
          autoFocus
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") onClose();
          }}
        />
        <SimsActionButton
          type="button"
          className="btn btn-ghost"
          onClick={onClose}
        >
          Cancel
        </SimsActionButton>
      </div>
      <div className="import-find__message" aria-live="polite">
        <SearchMessage
          term={term}
          searching={search.isFetching}
          failed={search.isError}
          empty={settled && results.length === 0}
        />
      </div>
      {results.length > 0 && (
        <ul className="import-find__results">
          {results.map((sevadar) => (
            <li key={sevadar.target_id}>
              <ResultButton sevadar={sevadar} onChoose={onChoose} />
              {profiles && sevadar.profile_viewable && (
                <ProfileLink
                  id={sevadar.target_id}
                  name={sevadar.display_name}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {settled && search.data?.more && (
        <p className="import-find__more">{SEARCH_MORE_TEXT}</p>
      )}
    </div>
  );
}
