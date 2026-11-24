"use client";

export const REASON_MAX_LENGTH = 500;

export function ReasonField({
  id,
  value,
  onChange,
  disabled,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
}) {
  const hintId = `${id}-hint`;
  return (
    <div className="grid gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        Reason
      </label>
      <textarea
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        maxLength={REASON_MAX_LENGTH}
        rows={3}
        aria-describedby={hintId}
        className="min-h-20 rounded-lg border border-input bg-background px-3 py-2 text-base font-normal outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm"
      />
      <p id={hintId} className="m-0 text-xs text-[var(--ink-soft)]">
        Up to {REASON_MAX_LENGTH} characters.
      </p>
    </div>
  );
}
