/**
 * Normalize API failures into safe, actionable user feedback.
 *
 * FastAPI returns a string detail for explicit HTTP errors and a list of
 * objects for Pydantic validation failures. Keep parsing here so route code
 * does not invent slightly different user-facing error policies.
 */

const MAX_LISTED_ERRORS = 4;

export type UserFeedbackError = {
  title: string;
  description: string;
  fieldErrors?: Record<string, string>;
  status?: number;
  retryable: boolean;
  action?: "retry" | "sign-in" | "request-access" | "refresh";
};

export type ApiErrorContext = {
  title: string;
  description: string;
};

type ValidationItem = {
  loc?: unknown;
  msg?: unknown;
  message?: unknown;
};

type ErrorShape = {
  response?: {
    status?: unknown;
    data?: { detail?: unknown };
  };
  request?: unknown;
  code?: unknown;
  message?: unknown;
};

function errorShape(error: unknown): ErrorShape {
  return (error ?? {}) as ErrorShape;
}

function statusOf(error: unknown): number | undefined {
  const status = errorShape(error).response?.status;
  return typeof status === "number" ? status : undefined;
}

function detailOf(error: unknown): unknown {
  return errorShape(error).response?.data?.detail;
}
export function getApiErrorDetail(error: unknown): unknown {
  return detailOf(error);
}

/** "body" and array indexes are noise; the last named segment is the field. */
function fieldLabel(loc: unknown): string | null {
  if (!Array.isArray(loc)) return null;
  const named = loc.filter(
    (part): part is string => typeof part === "string" && part !== "body",
  );
  const field = named[named.length - 1];
  if (!field) return null;
  const words = field.replace(/_/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : null;
}

function fieldKey(loc: unknown): string | null {
  if (!Array.isArray(loc)) return null;
  const named = loc.filter(
    (part): part is string => typeof part === "string" && part !== "body",
  );
  return named[named.length - 1] ?? null;
}

function validationMessage(item: ValidationItem): string | null {
  const raw = item.msg ?? item.message;
  const message = typeof raw === "string" ? raw.trim() : "";
  if (!message) return null;
  const label = fieldLabel(item.loc);
  return label ? `${label}: ${message}` : message;
}

function validationErrors(detail: unknown): {
  description: string | null;
  fieldErrors: Record<string, string>;
} {
  if (!Array.isArray(detail)) {
    return { description: null, fieldErrors: {} };
  }

  const descriptions: string[] = [];
  const fieldErrors: Record<string, string> = {};
  for (const rawItem of detail) {
    const item = (rawItem ?? {}) as ValidationItem;
    const description = validationMessage(item);
    if (description) descriptions.push(description);
    const key = fieldKey(item.loc);
    const raw = item.msg ?? item.message;
    const message = typeof raw === "string" ? raw.trim() : "";
    if (key && message && !fieldErrors[key]) fieldErrors[key] = message;
  }

  if (descriptions.length === 0) {
    return { description: null, fieldErrors };
  }
  const shown = descriptions.slice(0, MAX_LISTED_ERRORS);
  const hidden = descriptions.length - shown.length;
  return {
    description:
      hidden > 0
        ? `${shown.join("; ")} (and ${hidden} more)`
        : shown.join("; "),
    fieldErrors,
  };
}

function safeStringDetail(detail: unknown): string | null {
  // Some routes answer with {code, message, ...}; the message is the text.
  const text =
    typeof detail === "object" && detail !== null && !Array.isArray(detail)
      ? (detail as { message?: unknown }).message
      : detail;
  if (typeof text !== "string") return null;
  const value = text.trim();
  if (!value) return null;
  if (
    /^(axioserror|request failed|internal server error|traceback|at\s)/i.test(
      value,
    )
  ) {
    return null;
  }
  return value;
}

function isNoActiveSeva(detail: unknown): boolean {
  return (
    typeof detail === "object" &&
    detail !== null &&
    (detail as { code?: unknown }).code === "NO_ACTIVE_SEVA"
  );
}

function isNetworkFailure(error: unknown, status?: number): boolean {
  if (status != null) return false;
  const shape = errorShape(error);
  return Boolean(
    shape.request ||
    shape.code === "ERR_NETWORK" ||
    shape.code === "ECONNABORTED",
  );
}

export function normalizeApiError(
  error: unknown,
  context: ApiErrorContext,
): UserFeedbackError {
  const status = statusOf(error);
  const detail = detailOf(error);
  const validation = validationErrors(detail);
  const explicitDetail = safeStringDetail(detail);
  const network = isNetworkFailure(error, status);

  if (status === 401) {
    return {
      title: "Sign-in required",
      description: "Sign in again, then retry this action.",
      status,
      retryable: false,
      action: "sign-in",
    };
  }
  if (status === 403) {
    return {
      title: "Access required",
      description:
        "Request access or use an account with the required permission.",
      status,
      retryable: false,
      action: "request-access",
    };
  }

  if (status === 422 && validation.description) {
    return {
      title: context.title,
      description: validation.description,
      fieldErrors: validation.fieldErrors,
      status,
      retryable: false,
    };
  }

  if (status === 409) {
    // Nothing to refresh: the sentence already says what to do.
    if (isNoActiveSeva(detail)) {
      return {
        title: context.title,
        description: explicitDetail ?? context.description,
        status,
        retryable: false,
      };
    }
    return {
      title: context.title,
      description: explicitDetail ?? "Refresh the record and try again.",
      status,
      retryable: false,
      action: "refresh",
    };
  }

  if (status === 404) {
    return {
      title: context.title,
      description: explicitDetail ?? "Refresh the record and try again.",
      status,
      retryable: false,
      action: "refresh",
    };
  }

  if (status != null && status >= 500) {
    return {
      title: context.title,
      description: explicitDetail ?? context.description,
      status,
      retryable: true,
      action: "retry",
    };
  }

  if (network) {
    return {
      title: context.title,
      description: "Check your connection, then retry.",
      retryable: true,
      action: "retry",
    };
  }

  return {
    title: context.title,
    description:
      validation.description ?? explicitDetail ?? context.description,
    ...(Object.keys(validation.fieldErrors).length > 0
      ? { fieldErrors: validation.fieldErrors }
      : {}),
    ...(status != null ? { status } : {}),
    retryable: false,
  };
}
