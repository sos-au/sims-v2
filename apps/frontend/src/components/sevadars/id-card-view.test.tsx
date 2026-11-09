import { readFileSync } from "node:fs";
import path from "node:path";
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
    expect(
      face.getByRole("button", { name: "Show QR code" }),
    ).toBeInTheDocument();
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

function qrBox() {
  const box = front().querySelector<HTMLElement>(".id-card-face__qr");
  if (!box) throw new Error("no QR box");
  return box;
}

function withQrImage() {
  useIdCardQrImage.mockReturnValue({
    ...idle(),
    data: new Blob(["png"], { type: "image/png" }),
  });
}

describe("IdCardView QR code", () => {
  beforeEach(() => {
    useIdCardQrImage.mockReturnValue(idle());
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("puts Show QR code inside the covered QR box and asks for nothing yet", () => {
    show();
    const box = within(qrBox());
    expect(box.getByRole("button", { name: "Show QR code" })).toHaveAttribute(
      "aria-controls",
      qrBox().id,
    );
    expect(box.getByText("Show QR code")).toBeInTheDocument();
    expect(qrBox()).toHaveAttribute("data-state", "covered");
    expect(useIdCardQrImage).toHaveBeenCalled();
    expect(useIdCardQrImage.mock.calls.every((call) => call[1] === false)).toBe(
      true,
    );
  });

  it("replaces the cover with the QR code in the box and keeps focus there", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    withQrImage();
    const button = within(qrBox()).getByRole("button", {
      name: "Show QR code",
    });
    await user.click(button);
    expect(useIdCardQrImage).toHaveBeenLastCalledWith("row-1", true);
    const image = await within(qrBox()).findByRole("img", {
      name: "Check-in QR code for Jane Smith (card 336914)",
    });
    expect(image.getAttribute("src")).toMatch(/^data:image\/png;base64,/);
    expect(qrBox()).toHaveAttribute("data-state", "shown");
    expect(button).toHaveAccessibleName("Hide QR code");
    expect(within(qrBox()).getByText("Hide")).toBeInTheDocument();
    expect(button).toHaveFocus();
    expect(within(qrBox()).getByRole("status")).toHaveTextContent(
      "QR code shown.",
    );

    await user.click(button);
    expect(
      within(qrBox()).queryByRole("img", { name: /Check-in QR code/ }),
    ).not.toBeInTheDocument();
    expect(qrBox()).toHaveAttribute("data-state", "covered");
    expect(button).toHaveAccessibleName("Show QR code");
    expect(button).toHaveFocus();
    expect(within(qrBox()).getByRole("status")).toHaveTextContent(
      "QR code hidden.",
    );
  });

  it("shows and hides the QR code from the keyboard", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    withQrImage();
    await user.tab();
    const button = within(qrBox()).getByRole("button", {
      name: "Show QR code",
    });
    expect(button).toHaveFocus();
    await user.keyboard("{Enter}");
    await within(qrBox()).findByRole("img", { name: /Check-in QR code/ });
    expect(button).toHaveFocus();
    await user.keyboard(" ");
    expect(button).toHaveAccessibleName("Show QR code");
    expect(button).toHaveFocus();
  });

  it("shows the loading state inside the box", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    useIdCardQrImage.mockReturnValue({ ...idle(), isLoading: true });
    await user.click(
      within(qrBox()).getByRole("button", { name: "Show QR code" }),
    );
    const button = within(qrBox()).getByRole("button", {
      name: "Loading QR code",
    });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(qrBox()).toHaveAttribute("data-state", "loading");
    expect(within(qrBox()).getByText("Loading")).toBeInTheDocument();
    expect(within(qrBox()).getByRole("status")).toHaveTextContent(
      "Loading QR code.",
    );
    await user.click(button);
    expect(qrBox()).toHaveAttribute("data-state", "loading");
  });

  it("offers no Show QR code without the permission", () => {
    show({ canShowQr: false });
    expect(
      screen.queryByRole("button", { name: "Show QR code" }),
    ).not.toBeInTheDocument();
    expect(within(front()).getByText("QR code hidden")).toBeInTheDocument();
    expect(qrBox()).toHaveAttribute("data-state", "locked");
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
    expect(qrBox()).toHaveAttribute("data-state", "error");
    expect(within(qrBox()).getByText("QR code not shown")).toHaveClass(
      "sr-only",
    );

    await user.click(
      within(qrBox()).getByRole("button", { name: "Hide QR code" }),
    );
    expect(screen.queryByText(NO_QR)).not.toBeInTheDocument();
    expect(qrBox()).toHaveAttribute("data-state", "covered");
  });

  it("changes the QR box at once when motion is reduced", () => {
    const css = readFileSync(
      path.resolve(process.cwd(), "src/app/globals.css"),
      "utf8",
    );
    const reduced = css
      .split("@media (prefers-reduced-motion: reduce)")
      .slice(1)
      .join("\n");
    for (const selector of [
      ".id-card-face__qr-image",
      ".id-card-face__qr-cover",
      ".id-card-face__qr-badge",
      ".id-card-face__qr-spinner",
    ]) {
      expect(css).toContain(selector);
      expect(reduced).toContain(selector);
    }
  });
});
