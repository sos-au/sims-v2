"use client";

import { SectionSurface as SimsSectionSurface } from "@/components/ui/material-controls";
import * as React from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { feedback } from "@/lib/feedback";
import {
  reviewErrorMessage,
  useReviewSettings,
  useSaveReviewSettings,
} from "@/lib/attendance-review-api";
import type { AttendanceReviewSettingsBody } from "@/lib/api-types";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

const RANGE_ERROR = "Enter a whole number from 0 to 100.";

function parseLimit(text: string): number | null {
  if (!/^\d{1,3}$/.test(text.trim())) return null;
  const value = Number(text);
  return value >= 0 && value <= 100 ? value : null;
}

type Values = AttendanceReviewSettingsBody;
type Limit = { text: string; unlimited: boolean };

function LimitField({
  label,
  help,
  limit,
  error,
  onChange,
}: {
  label: string;
  help: string;
  limit: Limit;
  error: boolean;
  onChange: (limit: Limit) => void;
}) {
  const id = React.useId();
  return (
    <div className="grid gap-1.5">
      <Label id={`${id}-label`} htmlFor={id}>
        {label}
      </Label>
      <Input
        id={id}
        type="number"
        inputMode="numeric"
        min={0}
        max={100}
        step={1}
        value={limit.text}
        disabled={limit.unlimited}
        onChange={(e) => onChange({ ...limit, text: e.target.value })}
        aria-invalid={error || undefined}
        aria-describedby={`${id}-help`}
        className="max-w-30"
      />
      <label className="row gap-2 text-sm tap-label">
        <input
          type="checkbox"
          className="shrink-0"
          aria-describedby={`${id}-label`}
          checked={limit.unlimited}
          onChange={(e) => onChange({ ...limit, unlimited: e.target.checked })}
        />
        No limit
      </label>
      <p id={`${id}-help`} className="settings-help m-0">
        {help}
      </p>
      {error && (
        <p role="alert" className="m-0 text-sm font-medium text-destructive">
          {RANGE_ERROR}
        </p>
      )}
    </div>
  );
}

const DAYS_LABEL = "Days back before approval is needed";
const DAYS_HELP =
  "A manual record older than this many days goes to an approver.";
const PER_DAY_LABEL = "Manual records per day before approval is needed";
const PER_DAY_HELP =
  "Each person can add this many manual records a day. Further records go to an approver.";
const BOTH_OFF =
  "Both limits are off, so manual records never wait for approval.";

function ReadOnly({ values }: { values: Values }) {
  const days = values.max_days_back_enabled ? values.max_days_back : "No limit";
  const perDay = values.max_entries_per_day_enabled
    ? values.max_entries_per_day
    : "No limit";
  return (
    <div className="grid gap-4">
      <dl className="m-0 grid gap-4">
        <div>
          <dt className="font-semibold">{DAYS_LABEL}</dt>
          <dd className="m-0">{days}</dd>
          <dd className="settings-help m-0">{DAYS_HELP}</dd>
        </div>
        <div>
          <dt className="font-semibold">{PER_DAY_LABEL}</dt>
          <dd className="m-0">{perDay}</dd>
          <dd className="settings-help m-0">{PER_DAY_HELP}</dd>
        </div>
      </dl>
      {!values.max_days_back_enabled && !values.max_entries_per_day_enabled && (
        <p className="settings-help m-0">{BOTH_OFF}</p>
      )}
      <p className="settings-help m-0">
        Only a national role manager can change these limits.
      </p>
    </div>
  );
}

// A greyed-out box may hold text that is not a number; keep the stored one.
function resolveLimit(limit: Limit, stored: number): number | null {
  const parsed = parseLimit(limit.text);
  if (parsed !== null) return parsed;
  return limit.unlimited ? stored : null;
}

const SAVE_FEEDBACK = {
  onSuccess: () => feedback.success("Attendance approval limits saved."),
  onError: (error: unknown) =>
    feedback.error({
      title: "Could not save the limits",
      description: reviewErrorMessage(error, "Try again."),
    }),
};

function EditForm({ values }: { values: Values }) {
  const save = useSaveReviewSettings();
  const [days, setDays] = React.useState<Limit>({
    text: String(values.max_days_back),
    unlimited: !values.max_days_back_enabled,
  });
  const [perDay, setPerDay] = React.useState<Limit>({
    text: String(values.max_entries_per_day),
    unlimited: !values.max_entries_per_day_enabled,
  });
  const [touched, setTouched] = React.useState(false);
  const daysValue = resolveLimit(days, values.max_days_back);
  const perDayValue = resolveLimit(perDay, values.max_entries_per_day);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (daysValue === null || perDayValue === null) return;
    save.mutate(
      {
        max_days_back: daysValue,
        max_days_back_enabled: !days.unlimited,
        max_entries_per_day: perDayValue,
        max_entries_per_day_enabled: !perDay.unlimited,
      },
      SAVE_FEEDBACK,
    );
  };

  return (
    <form onSubmit={submit} className="grid gap-5" noValidate>
      <LimitField
        label={DAYS_LABEL}
        help={DAYS_HELP}
        limit={days}
        error={touched && daysValue === null}
        onChange={setDays}
      />
      <LimitField
        label={PER_DAY_LABEL}
        help={PER_DAY_HELP}
        limit={perDay}
        error={touched && perDayValue === null}
        onChange={setPerDay}
      />
      {days.unlimited && perDay.unlimited && (
        <p className="settings-help m-0">{BOTH_OFF}</p>
      )}
      <div>
        <Button type="submit" disabled={save.isPending}>
          Save
        </Button>
      </div>
    </form>
  );
}

export default function AttendanceApprovalsSettingsPage() {
  const { isNational, user, isLoading, can } = useCurrentUser();
  const canManage =
    isNational && (user?.national_permissions ?? []).includes("role.manage");
  const canView = canManage || can("attendance.approve");
  const settings = useReviewSettings(!isLoading && canView);

  if (isLoading || (canView && settings.isLoading)) return null;
  return (
    <div className="page fade-in field-sheet field-sheet-list settings-detail-page">
      <div className="page-head">
        <div>
          <h1 className="title">Attendance approvals</h1>
          <p className="subtitle settings-detail-intro">
            Set when a manual attendance record needs an approver.
          </p>
        </div>
      </div>
      <SimsSectionSurface className="settings-detail-card card card-pad max-w-[760px]">
        {!canView ? (
          <p role="alert" className="settings-help m-0">
            You cannot view the approval limits because your role does not
            include approving attendance. Ask a national administrator if you
            need them.
          </p>
        ) : settings.isError || !settings.data ? (
          <p className="settings-help m-0">
            Could not load the limits. Refresh the page to try again.
          </p>
        ) : canManage ? (
          <EditForm values={settings.data} />
        ) : (
          <ReadOnly values={settings.data} />
        )}
      </SimsSectionSurface>
    </div>
  );
}
