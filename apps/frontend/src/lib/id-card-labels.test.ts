import { describe, expect, it } from "vitest";
import {
  cardStatusTag,
  handoverLabel,
  historyRow,
  historySentence,
  historySummary,
  idCardStatusLabel,
} from "@/lib/id-card-labels";
import type { CardHistory } from "@/lib/api-types";

type Item = CardHistory["items"][number];

function item(overrides: Partial<Item>): Item {
  return {
    occurred_at: "2026-10-12T03:14:00Z",
    event_type: "MARKED_PRINTED",
    actor_name: "Jane Smith",
    print_format: null,
    same_qr_code: null,
    reason_code: null,
    reason: null,
    card_status: "PRINTED",
    ...overrides,
  };
}

const ZERO = {
  printed: 0,
  reprinted: 0,
  qr_reset: 0,
  revoked: 0,
  reinstated: 0,
  new_card_issued: 0,
};

describe("idCardStatusLabel", () => {
  it("uses the plain label for every status", () => {
    expect(idCardStatusLabel("DRAFT")).toBe("Not printed");
    expect(idCardStatusLabel("ACTIVE")).toBe("Given to sevadar");
    expect(idCardStatusLabel("DAMAGED_RETURNED")).toBe(
      "Card damaged and returned",
    );
    expect(idCardStatusLabel("CANCELLED")).toBe("Cancelled");
  });

  it("never shows a raw code for an unknown status", () => {
    expect(idCardStatusLabel("SOMETHING_NEW")).toBe("Status not known");
  });
});

describe("historySentence", () => {
  it("names the print format, or says it is not known", () => {
    expect(historySentence(item({ print_format: "PDF" }))).toBe(
      "Printed (PDF) by Jane Smith.",
    );
    expect(historySentence(item({ print_format: "BADGY" }))).toBe(
      "Printed (Badgy) by Jane Smith.",
    );
    expect(
      historySentence(item({ print_format: "UNKNOWN", actor_name: null })),
    ).toBe("Printed (format not known).");
  });

  it("says whether a reprint kept the QR code and why", () => {
    expect(
      historySentence(
        item({
          event_type: "REPRINTED",
          print_format: "BADGY",
          same_qr_code: true,
          reason_code: "DAMAGED",
        }),
      ),
    ).toBe(
      "Reprinted (Badgy) using the same QR code by Jane Smith. Reason: Damaged.",
    );
    expect(
      historySentence(
        item({
          event_type: "REPRINTED",
          print_format: "PDF",
          same_qr_code: false,
          reason_code: "OTHER",
          reason: "Photo was out of date",
        }),
      ),
    ).toBe(
      "Reprinted (PDF) using a new QR code by Jane Smith. Reason: Photo was out of date.",
    );
  });

  it("shows the reason SIMS recorded for the first print after a reset", () => {
    const reprint = { event_type: "REPRINTED", print_format: "PDF" } as const;
    expect(
      historySentence(
        item({
          ...reprint,
          same_qr_code: false,
          reason_code: "OTHER",
          reason: "Card lost",
        }),
      ),
    ).toBe(
      "Reprinted (PDF) using a new QR code by Jane Smith. Reason: Card lost.",
    );
    expect(
      historySentence(
        item({
          ...reprint,
          same_qr_code: false,
          reason_code: "DAMAGED",
          reason: "Card damaged and returned",
        }),
      ),
    ).toBe(
      "Reprinted (PDF) using a new QR code by Jane Smith. Reason: Card damaged and returned.",
    );
  });

  it("uses the reset reason label, or the typed reason for Other", () => {
    expect(
      historySentence(
        item({ event_type: "QR_RESET", reason_code: "CARD_LOST" }),
      ),
    ).toBe("QR code reset by Jane Smith. Reason: Card lost.");
    expect(
      historySentence(
        item({
          event_type: "QR_RESET",
          reason_code: "CARD_DAMAGED_RETURNED",
        }),
      ),
    ).toBe("QR code reset by Jane Smith. Reason: Card damaged and returned.");
    expect(
      historySentence(
        item({
          event_type: "QR_RESET",
          reason_code: "OTHER",
          reason: "Left the old card at home.",
        }),
      ),
    ).toBe("QR code reset by Jane Smith. Reason: Left the old card at home.");
  });

  it("writes the lifecycle and handover rows in plain words", () => {
    expect(historySentence(item({ event_type: "QR_RESET_UNDONE" }))).toBe(
      "QR code reset undone by Jane Smith.",
    );
    expect(
      historySentence(item({ event_type: "REVOKED", reason: "Moved away" })),
    ).toBe("Card revoked by Jane Smith. Reason: Moved away.");
    expect(
      historySentence(item({ event_type: "REINSTATED", reason: "Came back" })),
    ).toBe("Card reinstated by Jane Smith. Reason: Came back.");
    expect(
      historySentence(
        item({ event_type: "NEW_CARD_ISSUED", reason: "Old card lost" }),
      ),
    ).toBe("New card issued by Jane Smith. Reason: Old card lost.");
    expect(historySentence(item({ event_type: "HANDED_OVER" }))).toBe(
      "Given to sevadar by Jane Smith.",
    );
  });

  it("says a card was created for an issued row", () => {
    expect(
      historySentence(item({ event_type: "ISSUED", actor_name: null })),
    ).toBe("Card created.");
    expect(historySentence(item({ event_type: "ISSUED" }))).toBe(
      "Card created by Jane Smith.",
    );
  });

  it("gives any other row a plain status label", () => {
    expect(historySentence(item({ event_type: "RETURNED" }))).toBe(
      "Status set to Returned by Jane Smith.",
    );
    expect(
      historySentence(item({ event_type: "DAMAGED", card_status: "LOST" })),
    ).toBe("Status set to Damaged by Jane Smith.");
  });
});

describe("historyRow", () => {
  it("starts with the date and time in the centre time zone", () => {
    expect(
      historyRow(item({ print_format: "PDF" }), "Australia/Melbourne"),
    ).toBe("12 Oct 2026, 02:14 pm. Printed (PDF) by Jane Smith.");
    expect(historyRow(item({ print_format: "PDF" }), "Australia/Perth")).toBe(
      "12 Oct 2026, 11:14 am. Printed (PDF) by Jane Smith.",
    );
  });
});

describe("historySummary", () => {
  it("lists only the counts above zero with time or times", () => {
    expect(
      historySummary({ ...ZERO, printed: 1, reprinted: 2, qr_reset: 1 }),
    ).toBe("Printed 1 time. Reprinted 2 times. QR code reset 1 time.");
    expect(
      historySummary({
        ...ZERO,
        revoked: 2,
        reinstated: 1,
        new_card_issued: 1,
      }),
    ).toBe(
      "Card revoked 2 times. Card reinstated 1 time. New card issued 1 time.",
    );
  });

  it("says the card is not printed yet when every count is zero", () => {
    expect(historySummary(ZERO)).toBe("This card has not been printed yet.");
  });
});

describe("cardStatusTag", () => {
  it.each([
    ["DRAFT", "Not printed yet", "grey", false],
    ["PRINTED", "Printed, not given yet", "blue", false],
    ["ACTIVE", "In use", "green", false],
    ["DAMAGED", "Damaged", "amber", false],
    ["REVOKED", "Revoked", "red", true],
    ["LOST", "No longer in use: Lost", "amber", true],
    [
      "DAMAGED_RETURNED",
      "No longer in use: Card damaged and returned",
      "amber",
      true,
    ],
    ["REPLACED", "No longer in use: Replaced", "amber", true],
    ["CANCELLED", "No longer in use: Cancelled", "amber", true],
    ["RETURNED", "No longer in use: Returned", "amber", true],
  ] as const)("tags %s in plain words", (status, text, tone, outOfUse) => {
    expect(cardStatusTag(status)).toEqual({ text, tone, outOfUse });
  });
});

describe("handoverLabel", () => {
  it("names who collected the card in plain words", () => {
    expect(handoverLabel("SELF")).toBe("The sevadar");
    expect(handoverLabel("OTHER")).toBe("Someone else");
  });
});

describe("comment rows", () => {
  it("names who added the comment and quotes the text", () => {
    expect(
      historySentence(
        item({
          event_type: "COMMENT",
          reason: "Photo is old",
          card_status: "ACTIVE",
        }),
      ),
    ).toBe("Comment added by Jane Smith: Photo is old.");
  });

  it("does not double the full stop and copes with no name", () => {
    expect(
      historySentence(
        item({
          event_type: "COMMENT",
          actor_name: null,
          reason: "Done.",
          card_status: "ACTIVE",
        }),
      ),
    ).toBe("Comment added: Done.");
  });
});
