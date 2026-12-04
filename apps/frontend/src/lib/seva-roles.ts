import type { SevaRole } from "@/lib/api-types";

export const sevaRoleLabels = {
  SEVADAR: "Sevadar",
  HEAD_SEVADAR: "Head Sevadar",
  SECOND_INCHARGE: "Second Incharge",
  RELIEF_SEVADAR: "Relief Sevadar",
  ASSISTANT_SECRETARY: "Assistant Secretary",
  TREASURER: "Treasurer",
  CONVENOR: "Convenor",
  SECRETARY: "Secretary",
  NATIONAL_TREASURER: "National Treasurer",
  CHAIRMAN: "Chairman",
  REPRESENTATIVE: "Representative",
  THIRD_INCHARGE: "Third Incharge",
  SECONDARY: "Secondary",
  SECONDARY_BEFORE: "Secondary (Before)",
  SECONDARY_AFTER: "Secondary (After)",
} as const satisfies Record<SevaRole, string>;
