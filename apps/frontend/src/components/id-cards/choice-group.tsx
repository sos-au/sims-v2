"use client";

export function ChoiceGroup<T extends string>({
  name,
  legend,
  note,
  options,
  value,
  onChange,
  disabled,
}: {
  name: string;
  legend: string;
  note?: string;
  options: ReadonlyArray<{ value: T; label: string }>;
  value: T | null;
  onChange: (value: T) => void;
  disabled: boolean;
}) {
  return (
    <fieldset className="m-0 grid gap-1 border-0 p-0" disabled={disabled}>
      <legend className="mb-1.5 text-sm font-medium">{legend}</legend>
      {note && <p className="m-0 text-xs text-[var(--ink-soft)]">{note}</p>}
      {options.map((option) => (
        <label
          key={option.value}
          className="flex min-h-9 cursor-pointer items-center gap-2.5 text-sm"
        >
          <input
            type="radio"
            name={name}
            value={option.value}
            checked={value === option.value}
            onChange={() => onChange(option.value)}
            className="size-4 accent-primary"
          />
          {option.label}
        </label>
      ))}
    </fieldset>
  );
}
