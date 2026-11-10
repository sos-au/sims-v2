import axios from "axios";
import { getApiErrorDetail, normalizeApiError } from "@/lib/api-error";

/** The operator closed the authenticator prompt; nothing failed. */
export function isCancelledPrompt(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

/**
 * The server builds every card refusal as a full plain sentence, so its
 * `detail` is shown exactly as sent, whatever the status code. The fallback
 * is only for failures that carry no sentence, such as a lost connection.
 */
export function serverMessage(error: unknown, fallback: string): string {
  const detail = getApiErrorDetail(error);
  if (typeof detail === "string" && detail.trim()) return detail;
  if (!axios.isAxiosError(error) && error instanceof Error && error.message) {
    return error.message;
  }
  return normalizeApiError(error, { title: "", description: fallback })
    .description;
}
