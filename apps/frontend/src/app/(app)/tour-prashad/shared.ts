import { isAxiosError } from "axios";
import type { PrashadPerson } from "@/lib/api-types";
export const modes = {
  sevadars_only: "Sevadars only",
  sevadars_and_family: "Sevadars and family",
};
export function dayLabel(day: string) {
  return new Date(day + "T12:00:00").toLocaleDateString("en-AU", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}
export function errorText(error: unknown) {
  const detail = isAxiosError(error) ? error.response?.data?.detail : undefined;
  return typeof detail === "string"
    ? detail
    : "Could not complete the request. Check the details and try again.";
}
export function status(p: PrashadPerson) {
  return p.review
    ? "Needs review"
    : p.received_at
      ? "Received"
      : p.checked_in_at
        ? "Checked in"
        : p.registration_id
          ? "Registered"
          : "Not registered";
}
