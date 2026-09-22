"use client";

import { toast } from "sonner";
import {
  normalizeApiError,
  type ApiErrorContext,
  type UserFeedbackError,
} from "@/lib/api-error";

type FeedbackKind = "success" | "info" | "warning" | "error";

type FeedbackAction = {
  label: string;
  onClick: () => void | Promise<void>;
};

export type FeedbackOptions = {
  id?: string | number;
  title: string;
  description?: string;
  action?: FeedbackAction;
  duration?: number;
  persistent?: boolean;
};

export type FeedbackInput = string | FeedbackOptions;

export type FeedbackErrorOptions = ApiErrorContext & {
  id?: string | number;
  action?: FeedbackAction;
  persistent?: boolean;
};

const SUCCESS_DURATION = 6_000;

function durationFor(kind: FeedbackKind, options: FeedbackOptions): number {
  if (options.duration != null) return options.duration;
  if (options.persistent) return Infinity;
  return kind === "warning" || kind === "error" ? Infinity : SUCCESS_DURATION;
}

function toToastOptions(kind: FeedbackKind, options: FeedbackOptions) {
  return {
    id: options.id,
    description: options.description,
    duration: durationFor(kind, options),
    closeButton: true,
    action: options.action
      ? {
          label: options.action.label,
          onClick: () => void options.action?.onClick(),
        }
      : undefined,
  };
}

function emit(kind: FeedbackKind, input: FeedbackInput) {
  const options =
    typeof input === "string"
      ? ({ title: input } satisfies FeedbackOptions)
      : input;
  return toast[kind](options.title, toToastOptions(kind, options));
}

function defaultAction(
  normalized: UserFeedbackError,
): FeedbackAction | undefined {
  if (!normalized.action || normalized.action === "retry") return undefined;
  if (normalized.action === "refresh") {
    return {
      label: "Refresh",
      onClick: () => window.location.reload(),
    };
  }
  if (normalized.action === "sign-in") {
    return {
      label: "Sign in",
      onClick: () => {
        // This adapter runs outside React component scope and must navigate when invoked.
        // eslint-disable-next-line @next/next/no-location-assign-relative-destination
        globalThis.location.href = `/sign-in?redirect_url=${encodeURIComponent(globalThis.location.pathname)}`;
      },
    };
  }
  return {
    label: "Request access",
    onClick: () => {
      // This adapter runs outside React component scope and must navigate when invoked.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      globalThis.location.href = "/settings/users";
    },
  };
}

export const feedback = {
  success(input: FeedbackInput) {
    return emit("success", input);
  },
  info(input: FeedbackInput) {
    return emit("info", input);
  },
  warning(input: FeedbackInput) {
    return emit("warning", input);
  },
  error(input: FeedbackInput) {
    return emit("error", input);
  },
  message(input: FeedbackInput) {
    return emit("info", input);
  },
  errorFrom(error: unknown, options: FeedbackErrorOptions): UserFeedbackError {
    const normalized = normalizeApiError(error, options);
    emit("error", {
      id: options.id,
      title: normalized.title,
      description: normalized.description,
      action: options.action ?? defaultAction(normalized),
      persistent: options.persistent ?? true,
    });
    return normalized;
  },
  dismiss(id?: string | number) {
    return toast.dismiss(id);
  },
};

export type { FeedbackAction };
