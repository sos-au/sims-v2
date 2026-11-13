"use client";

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
import { useCurrentUser } from "@/lib/hooks/use-current-user";

const RANGE_ERROR = "Enter a whole number from 0 to 100.";

function parseLimit(text: string): number | null {
  if (!/^\d{1,3}$/.test(text.trim())) return null;
  const value = Number(text);
  return value >= 0 && value <= 100 ? value : null;
}

type Values = { max_days_back: number; max_entries_per_day: number };

function LimitField({
  label,
  help,
  value,
  error,
  onChange,
}: {
  label: string;
  help: string;
  value: string;
  error: boolean;
  onChange: (value: string) => void;
}) {
  const id = React.useId();
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type="number"
        inputMode="numeric"
        min={0}
        max={100}
        step={1}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={error || undefined}
        aria-describedby={`${id}-help`}
        className="max-w-30"
      />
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

function ReadOnly({ values }: { values: Values }) {
  return (
    <div className="grid gap-4">
      <dl className="m-0 grid gap-4">
        <div>
          <dt className="font-semibold">{DAYS_LABEL}</dt>
          <dd className="m-0">{values.max_days_back}</dd>
          <dd className="settings-help m-0">{DAYS_HELP}</dd>
        </div>
        <div>
          <dt className="font-semibold">{PER_DAY_LABEL}</dt>
          <dd className="m-0">{values.max_entries_per_day}</dd>
          <dd className="settings-help m-0">{PER_DAY_HELP}</dd>
        </div>
      </dl>
      <p className="settings-help m-0">
        Only a national role manager can change these numbers.
      </p>
    </div>
  );
}

function EditForm({ values }: { values: Values }) {
  const save = useSaveReviewSettings();
  const [days, setDays] = React.useState(String(values.max_days_back));
  const [perDay, setPerDay] = React.useState(
    String(values.max_entries_per_day),
  );
  const [touched, setTouched] = React.useState(false);
  const parsedDays = parseLimit(days);
  const parsedPerDay = parseLimit(perDay);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (parsedDays === null || parsedPerDay === null) return;
    save.mutate(
      { max_days_back: parsedDays, max_entries_per_day: parsedPerDay },
      {
        onSuccess: () => feedback.success("Attendance approval limits saved."),
        onError: (error) =>
          feedback.error({
            title: "Could not save the limits",
            description: reviewErrorMessage(error, "Try again."),
          }),
      },
    );
  };

  return (
    <form onSubmit={submit} className="grid gap-5" noValidate>
      <LimitField
        label={DAYS_LABEL}
        help={DAYS_HELP}
        value={days}
        error={touched && parsedDays === null}
        onChange={setDays}
      />
      <LimitField
        label={PER_DAY_LABEL}
        help={PER_DAY_HELP}
        value={perDay}
        error={touched && parsedPerDay === null}
        onChange={setPerDay}
      />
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
      <section className="settings-detail-card card card-pad max-w-[760px]">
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
      </section>
    </div>
  );
}
