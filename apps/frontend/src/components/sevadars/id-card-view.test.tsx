import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IdCardStatus } from "@/lib/api-types";
import { cardStatusTag, type CardStatusTag } from "@/lib/id-card-labels";
import { IdCardView } from "./id-card-view";

const useIdCardQrImage = vi.fn();

vi.mock("@/lib/id-cards-api", () => ({
  useIdCardQrImage: (...args: unknown[]) => useIdCardQrImage(...args),
}));

vi.mock("@/lib/api", () => ({
  default: {},
  fileUrl: (path: string | null | undefined) => path ?? undefined,
}));

const NO_QR =
  "Show QR code cannot be completed because no QR code has been printed for Jane Smith's card (card 336914). Print the card first, then try again.";
const RETURN_LABEL = "If lost/found, please return to:";
const ADDRESS = [RETURN_LABEL, "1 Main Street", "Carlton VIC 3053"];
const PRINTED = {
  sos_label: "SOS",
  centre_name: "Melbourne",
  return_address: ADDRESS,
};

function idle() {
  return { data: undefined, isLoading: false, isError: false, error: null };
}

type ShowOptions = {
  tag?: CardStatusTag | null;
  canShowQr?: boolean;
  photoUrl?: string | null;
  qrCard?: { id: string; card_id?: string | null } | null;
  lastUsed?: { at: string | null; timeZone: string };
};

function show({
  tag = cardStatusTag("ACTIVE"),
  canShowQr = true,
  photoUrl = null,
  qrCard = { id: "row-1", card_id: "336914" },
  lastUsed,
}: ShowOptions = {}) {
  render(
    <IdCardView
      name="Jane Smith"
      cardId="336914"
      photoUrl={photoUrl}
      printed={PRINTED}
      tag={tag}
      lastUsed={lastUsed}
      qrCard={qrCard}
      canShowQr={canShowQr}
    />,
  );
}

function front() {
  return screen.getByRole("figure", { name: "Front" });
}

function back() {
  return screen.getByRole("figure", { name: "Back" });
}

function view() {
  const node = front().closest(".id-card-view");
  if (!node) throw new Error("no card view");
  return node;
}

describe("IdCardView card face", () => {
  beforeEach(() => {
    useIdCardQrImage.mockReturnValue(idle());
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("draws the front like the printed card", () => {
    show({ photoUrl: "/photo.jpg" });
    const face = within(front());
    expect(face.getByText("SOS")).toBeInTheDocument();
    expect(face.getByText("Melbourne")).toBeInTheDocument();
    expect(face.getByText("Jane Smith")).toBeInTheDocument();
    expect(
      face
        .getByRole("img", { name: "Photo of Jane Smith" })
        .getAttribute("src"),
    ).toMatch(/\/photo\.jpg$/);
    expect(face.getByText("QR code hidden")).toBeInTheDocument();
    expect(face.queryByText("336914")).not.toBeInTheDocument();
  });

  it("draws the back with the card ID and the return address", () => {
    show();
    const face = within(back());
    expect(face.getByText("336914")).toBeInTheDocument();
    for (const line of ADDRESS) {
      expect(face.getByText(line)).toBeInTheDocument();
    }
    expect(face.queryByText("Jane Smith")).not.toBeInTheDocument();
  });

  it("shows the no photo look when there is no photo", () => {
    show({ photoUrl: null });
    expect(within(front()).getByText("No photo")).toBeInTheDocument();
    expect(within(front()).queryByRole("img")).not.toBeInTheDocument();
  });

  it.each<IdCardStatus>([
    "DRAFT",
    "PRINTED",
    "ACTIVE",
    "DAMAGED",
    "REVOKED",
    "LOST",
    "DAMAGED_RETURNED",
    "REPLACED",
    "CANCELLED",
    "RETURNED",
  ])("tags a %s card under the card with its colour", (status) => {
    const tag = cardStatusTag(status);
    show({ tag });
    expect(screen.getByText(tag.text)).toHaveClass(
      "id-card-tag",
      `id-card-tag--${tag.tone}`,
    );
  });

  it.each<IdCardStatus>([
    "REVOKED",
    "LOST",
    "DAMAGED_RETURNED",
    "REPLACED",
    "CANCELLED",
    "RETURNED",
  ])("greys the card view for a %s card", (status) => {
    show({ tag: cardStatusTag(status) });
    expect(view()).toHaveClass("id-card-view--out-of-use");
  });

  it.each<IdCardStatus>(["DRAFT", "PRINTED", "ACTIVE", "DAMAGED"])(
    "keeps a %s card in full colour",
    (status) => {
      show({ tag: cardStatusTag(status) });
      expect(view()).not.toHaveClass("id-card-view--out-of-use");
    },
  );
});

describe("IdCardView last used", () => {
  beforeEach(() => {
    useIdCardQrImage.mockReturnValue(idle());
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("says when the card's QR code was last used, in the centre's time", () => {
    show({
      lastUsed: { at: "2026-11-08T07:42:00Z", timeZone: "Australia/Melbourne" },
    });
    expect(screen.getByText("Last used: 08 Nov 2026, 06:42 pm")).toBeVisible();
    expect(
      screen.getByText("Last check-in or check-out with this card."),
    ).toBeVisible();
  });

  it("says the card is not used yet", () => {
    show({ lastUsed: { at: null, timeZone: "Australia/Melbourne" } });
    expect(screen.getByText("Not used yet")).toBeInTheDocument();
  });

  it("leaves the line out when it is not known", () => {
    show();
    expect(
      screen.queryByText(/Last used|Not used yet/),
    ).not.toBeInTheDocument();
  });
});

describe("IdCardView QR code", () => {
  beforeEach(() => {
    useIdCardQrImage.mockReturnValue(idle());
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("covers the QR code and asks for nothing until Show QR code", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    expect(within(front()).getByText("QR code hidden")).toBeInTheDocument();
    expect(useIdCardQrImage).toHaveBeenCalled();
    expect(useIdCardQrImage.mock.calls.every((call) => call[1] === false)).toBe(
      true,
    );

    useIdCardQrImage.mockReturnValue({
      ...idle(),
      data: new Blob(["png"], { type: "image/png" }),
    });
    await user.click(screen.getByRole("button", { name: "Show QR code" }));
    expect(useIdCardQrImage).toHaveBeenLastCalledWith("row-1", true);
    const image = await within(front()).findByRole("img", {
      name: "Check-in QR code for Jane Smith (card 336914)",
    });
    expect(image.getAttribute("src")).toMatch(/^data:image\/png;base64,/);

    await user.click(screen.getByRole("button", { name: "Hide QR code" }));
    expect(
      within(front()).queryByRole("img", { name: /Check-in QR code/ }),
    ).not.toBeInTheDocument();
    expect(within(front()).getByText("QR code hidden")).toBeInTheDocument();
  });

  it("offers no Show QR code without the permission", () => {
    show({ canShowQr: false });
    expect(
      screen.queryByRole("button", { name: "Show QR code" }),
    ).not.toBeInTheDocument();
    expect(within(front()).getByText("QR code hidden")).toBeInTheDocument();
    expect(useIdCardQrImage.mock.calls.every((call) => call[1] === false)).toBe(
      true,
    );
  });

  it("offers no Show QR code when there is no card", () => {
    show({ qrCard: null, tag: null });
    expect(
      screen.queryByRole("button", { name: "Show QR code" }),
    ).not.toBeInTheDocument();
  });

  it("says in plain words when no QR code was printed yet", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    useIdCardQrImage.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error(NO_QR),
    });
    await user.click(screen.getByRole("button", { name: "Show QR code" }));
    expect(screen.getByText(NO_QR)).toBeInTheDocument();
    expect(
      within(front()).queryByRole("img", { name: /Check-in QR code/ }),
    ).not.toBeInTheDocument();
  });
});
