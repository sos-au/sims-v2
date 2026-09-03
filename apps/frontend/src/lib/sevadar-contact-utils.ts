export type ContactRow = {
  key: string;
  name: string;
  phone: string;
  relationship: string;
  is_primary: boolean;
  notes: string;
};

type ContactValue = {
  name?: string | null;
  phone?: string | null;
  relationship?: string | null;
  is_primary?: boolean | null;
  notes?: string | null;
};

const PARENT_RELATIONSHIPS: Record<string, true> = {
  PARENT: true,
  GUARDIAN: true,
};
let nextContactKey = 1;

export const OTHER_CONTACT_RELATIONSHIPS = [
  ["SPOUSE", "Spouse"],
  ["SIBLING", "Sibling"],
  ["CHILD", "Child"],
  ["FAMILY", "Family"],
  ["FRIEND", "Friend"],
  ["OTHER", "Other"],
] as const;

export function newContactRow(relationship = ""): ContactRow {
  const key = `contact-${nextContactKey}`;
  nextContactKey += 1;
  return {
    key,
    name: "",
    phone: "",
    relationship,
    is_primary: false,
    notes: "",
  };
}

export function hasContactContent(
  row: Pick<ContactRow, "name" | "phone">,
): boolean {
  return Boolean(row.name.trim() || row.phone.trim());
}

export function splitParentContacts(contacts: readonly ContactValue[]): {
  parentContacts: ContactRow[];
  otherContacts: ContactRow[];
} {
  const parentContacts: ContactRow[] = [];
  const otherContacts: ContactRow[] = [];

  for (const contact of contacts) {
    const row = toContactRow(contact);
    if (PARENT_RELATIONSHIPS[row.relationship] && parentContacts.length < 2) {
      parentContacts.push(row);
    } else {
      otherContacts.push(row);
    }
  }

  while (parentContacts.length < 2) {
    parentContacts.push(newContactRow("PARENT"));
  }

  return { parentContacts, otherContacts };
}

export function parentContactError(
  row: Pick<ContactRow, "name" | "phone">,
  required: boolean,
  slot = 1,
): string | null {
  const hasName = Boolean(row.name.trim());
  const hasPhone = Boolean(row.phone.trim());
  if (!hasName && !hasPhone) {
    return required
      ? `Parent/guardian ${slot} is required for an Active Sevadar under 14.`
      : null;
  }
  if (!hasName || !hasPhone) {
    return "Enter both a name and phone number.";
  }
  return null;
}
export function buildEmergencyContactPayload(rows: readonly ContactRow[]) {
  return rows
    .filter((row) => row.name.trim())
    .map((row) => {
      const payload = {
        name: row.name.trim(),
        phone: row.phone.trim() || null,
        relationship: row.relationship || null,
        is_primary: row.is_primary,
      };
      return row.notes.trim()
        ? { ...payload, notes: row.notes.trim() }
        : payload;
    });
}

function toContactRow(contact: ContactValue): ContactRow {
  return {
    key: `saved-contact-${nextContactKey++}`,
    name: contact.name?.trim() ?? "",
    phone: contact.phone?.trim() ?? "",
    relationship: contact.relationship ?? "",
    is_primary: Boolean(contact.is_primary),
    notes: contact.notes?.trim() ?? "",
  };
}
