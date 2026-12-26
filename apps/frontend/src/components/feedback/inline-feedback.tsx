import {
  CheckCircle2Icon,
  InfoIcon,
  TriangleAlertIcon,
  XCircleIcon,
  XIcon,
} from "lucide-react";

export type InlineFeedbackVariant = "success" | "info" | "warning" | "error";

export type InlineFeedbackAction = {
  label: string;
  onClick: () => void;
};

type Props = {
  id?: string;
  className?: string;
  variant?: InlineFeedbackVariant;
  title?: string;
  description: string;
  action?: InlineFeedbackAction;
  onDismiss?: () => void;
  fieldErrors?: Record<string, string>;
  /** Overrides the variant role, for a warning that changes with each edit. */
  role?: "alert" | "status";
};

const variantConfig = {
  success: { Icon: CheckCircle2Icon, role: "status" as const },
  info: { Icon: InfoIcon, role: "status" as const },
  warning: { Icon: TriangleAlertIcon, role: "alert" as const },
  error: { Icon: XCircleIcon, role: "alert" as const },
};

export function InlineFeedback({
  id,
  className,
  variant = "error",
  title,
  description,
  action,
  onDismiss,
  fieldErrors,
  role: roleOverride,
}: Props) {
  const { Icon, role: variantRole } = variantConfig[variant];
  const role = roleOverride ?? variantRole;
  const fieldEntries = Object.entries(fieldErrors ?? {});

  return (
    <div
      id={id}
      className={`feedback-inline feedback-inline--${variant}${className ? ` ${className}` : ""}`}
      role={role}
      aria-live={role === "alert" ? "assertive" : "polite"}
      aria-atomic="true"
    >
      <Icon className="feedback-inline__icon" aria-hidden="true" />
      <div className="feedback-inline__body">
        {title && <p className="feedback-inline__title">{title}</p>}
        <p className="feedback-inline__description">{description}</p>
        {fieldEntries.length > 0 && (
          <ul className="feedback-inline__field-list">
            {fieldEntries.map(([field, message]) => (
              <li key={field}>
                <strong>{field}:</strong> {message}
              </li>
            ))}
          </ul>
        )}
        {(action || onDismiss) && (
          <div className="feedback-inline__actions">
            {action && (
              <button
                type="button"
                className="feedback-inline__action"
                onClick={action.onClick}
              >
                {action.label}
              </button>
            )}
            {onDismiss && (
              <button
                type="button"
                className="feedback-inline__dismiss"
                aria-label="Dismiss message"
                onClick={onDismiss}
              >
                <XIcon aria-hidden="true" />
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
