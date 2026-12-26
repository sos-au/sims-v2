"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { InfoIcon } from "lucide-react";

export type GuardedAction = {
  key: string;
  label: string;
  /**
   * Why the action cannot run now: the server's refusal text, or a short
   * note while the screen waits for it. Null when the action is possible.
   */
  blockedReason: string | null | undefined;
  /** The action is running; the button shows aria-busy. */
  busy?: boolean;
  /** Visible group label; actions with the same label sit together. */
  group?: string;
  /** A destructive action gets a quiet danger outline. */
  tone?: "danger";
  onAction: () => void;
};

type Section = { label: string | undefined; actions: GuardedAction[] };

function groupActions(actions: GuardedAction[]): Section[] {
  const sections: Section[] = [];
  for (const action of actions) {
    const last = sections.at(-1);
    // Consecutive actions with the same label, or with none, share one row.
    if (last && last.label === action.group) {
      last.actions.push(action);
    } else {
      sections.push({ label: action.group, actions: [action] });
    }
  }
  return sections;
}

function GroupSection({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  const labelId = React.useId();
  return (
    <div
      className="guarded-actions__group"
      role="group"
      aria-labelledby={labelId}
    >
      <span id={labelId} className="guarded-actions__group-label">
        {label}
      </span>
      <div className="guarded-actions__group-buttons">{children}</div>
    </div>
  );
}

/**
 * Action buttons that stay visible and focusable when the server says no.
 * A blocked button is greyed with aria-disabled; pressing it shows the
 * server's reason under the row instead of calling the server.
 */
export function GuardedActions({ actions }: { actions: GuardedAction[] }) {
  const baseId = React.useId();
  const [revealed, setRevealed] = React.useState<ReadonlySet<string>>(
    () => new Set(),
  );
  const reasonId = (key: string) => `${baseId}-${key}-reason`;
  const blocked = actions.filter((action) => Boolean(action.blockedReason));
  const stale = Array.from(revealed).filter(
    (key) => !blocked.some((action) => action.key === key),
  );
  if (stale.length > 0) {
    setRevealed((previous) => {
      const next = new Set(previous);
      stale.forEach((key) => next.delete(key));
      return next;
    });
  }

  function press(action: GuardedAction) {
    if (!action.blockedReason) {
      action.onAction();
      return;
    }
    setRevealed((previous) => new Set(previous).add(action.key));
  }

  function renderButton(action: GuardedAction) {
    const isBlocked = Boolean(action.blockedReason);
    const shown = isBlocked && revealed.has(action.key);
    return (
      <SimsActionButton
        key={action.key}
        type="button"
        className={`btn btn-ghost btn-sm${action.tone === "danger" ? " btn-quiet-danger" : ""}`}
        aria-disabled={isBlocked ? "true" : undefined}
        aria-busy={action.busy ? "true" : undefined}
        aria-describedby={shown ? reasonId(action.key) : undefined}
        onClick={() => press(action)}
      >
        {action.label}
        {isBlocked && <InfoIcon aria-hidden="true" />}
      </SimsActionButton>
    );
  }

  return (
    <div className="guarded-actions">
      <div className="guarded-actions__buttons">
        {groupActions(actions).map((section, index) =>
          section.label ? (
            <GroupSection key={section.label} label={section.label}>
              {section.actions.map(renderButton)}
            </GroupSection>
          ) : (
            <div
              key={`row-${index}`}
              className="guarded-actions__group-buttons"
            >
              {section.actions.map(renderButton)}
            </div>
          ),
        )}
      </div>
      {blocked.map((action) => (
        <div
          key={action.key}
          id={reasonId(action.key)}
          role="status"
          aria-live="polite"
          className="guarded-actions__reason"
        >
          {revealed.has(action.key) && (
            <p className="feedback-inline feedback-inline--info">
              <InfoIcon className="feedback-inline__icon" aria-hidden="true" />
              <span className="feedback-inline__description">
                {action.blockedReason}
              </span>
            </p>
          )}
        </div>
      ))}
    </div>
  );
}
