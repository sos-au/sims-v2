import { readFileSync } from "node:fs";
import path from "node:path";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IdCardStatus } from "@/lib/api-types";
import { cardStatusTag, type CardStatusTag } from "@/lib/id-card-labels";
import { QrImageError } from "@/lib/qr-image-error";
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

const refetch = vi.fn();

function idle() {
  return {
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    error: null,
    refetch,
  };
}

type ShowOptions = {
  tag?: CardStatusTag | null;
  canShowQr?: boolean;
  photoUrl?: string | null;
  qrCard?: {
    id: string;
    card_id?: string | null;
    status?: IdCardStatus;
    qr_credential_id?: string | null;
  } | null;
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
    expect(screen.getByText("Last used: not yet")).toBeInTheDocument();
    expect(screen.queryByText("Not used yet")).not.toBeInTheDocument();
  });

  it("leaves the line out when it is not known", () => {
    show();
    expect(screen.queryByText(/Last used/)).not.toBeInTheDocument();
  });
});

function qrBox() {
  const box = front().querySelector<HTMLElement>(".id-card-face__qr");
  if (!box) throw new Error("no QR box");
  return box;
}

function boxButton() {
  const button = qrBox().querySelector<HTMLButtonElement>("button");
  if (!button) throw new Error("no button in the QR box");
  return button;
}

function captionHide() {
  return (
    screen
      .queryAllByRole("button", { name: "Hide QR code" })
      .find((button) => !qrBox().contains(button)) ?? null
  );
}

function withQrImage() {
  useIdCardQrImage.mockReturnValue({
    ...idle(),
    data: new Blob(["png"], { type: "image/png" }),
  });
}

function never(enabled: boolean) {
  return useIdCardQrImage.mock.calls.every((call) => call[1] === enabled);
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
    expect(boxButton()).toHaveAccessibleName("Show QR code");
    expect(boxButton()).toHaveAttribute("aria-controls", qrBox().id);
    expect(qrBox()).toHaveTextContent("Show");
    expect(qrBox()).toHaveAttribute("data-state", "covered");
    expect(useIdCardQrImage).toHaveBeenCalled();
    expect(never(false)).toBe(true);
  });

  it("shows the code with nothing over it and hides it from the caption line", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    withQrImage();
    const button = boxButton();
    await user.click(button);
    expect(useIdCardQrImage).toHaveBeenLastCalledWith("row-1", true);
    const image = await within(qrBox()).findByRole("img", {
      name: "Check-in QR code for Jane Smith (card 336914)",
    });
    expect(image.getAttribute("src")).toMatch(/^data:image\/png;base64,/);
    expect(qrBox()).toHaveAttribute("data-state", "shown");
    expect(button).toHaveAccessibleName("Hide QR code");
    expect(button).toBeEmptyDOMElement();
    expect(button).toHaveFocus();
    expect(qrBox().querySelector(".id-card-face__qr-badge")).toBeNull();
    expect(within(qrBox()).getByRole("status")).toHaveTextContent(
      "QR code shown.",
    );

    const hide = captionHide();
    expect(hide).not.toBeNull();
    expect(qrBox()).not.toContainElement(hide);
    expect(hide).toHaveTextContent("Hide QR code");
    expect(hide?.closest(".id-card-view__under")).toHaveTextContent("Front");

    await user.click(hide as HTMLElement);
    expect(qrBox()).toHaveAttribute("data-state", "covered");
    expect(boxButton()).toHaveAccessibleName("Show QR code");
    expect(boxButton()).toHaveFocus();
    expect(captionHide()).toBeNull();
    expect(within(qrBox()).getByRole("status")).toHaveTextContent(
      "QR code hidden.",
    );
  });

  it("shows and hides the QR code from the keyboard", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    withQrImage();
    await user.tab();
    const button = boxButton();
    expect(button).toHaveFocus();
    await user.keyboard("{Enter}");
    await within(qrBox()).findByRole("img", { name: /Check-in QR code/ });
    expect(button).toHaveFocus();
    await user.tab();
    expect(captionHide()).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(boxButton()).toHaveAccessibleName("Show QR code");
    expect(boxButton()).toHaveFocus();
  });

  it("shows the loading state inside the box", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    useIdCardQrImage.mockReturnValue({ ...idle(), isLoading: true });
    await user.click(boxButton());
    const button = boxButton();
    expect(button).toHaveAccessibleName("Loading QR code");
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(qrBox()).toHaveAttribute("data-state", "loading");
    expect(qrBox()).toHaveTextContent("Loading");
    expect(within(qrBox()).getByRole("status")).toHaveTextContent(
      "Loading QR code.",
    );
    await user.click(button);
    expect(qrBox()).toHaveAttribute("data-state", "loading");
    expect(captionHide()).toBeNull();
  });

  it("offers Show QR code for a card that is not printed", () => {
    show({
      tag: cardStatusTag("DRAFT"),
      qrCard: {
        id: "row-1",
        card_id: "336914",
        status: "DRAFT",
        qr_credential_id: "code-1",
      },
    });
    expect(qrBox()).toHaveAttribute("data-state", "covered");
    expect(boxButton()).toHaveAccessibleName("Show QR code");
    expect(qrBox()).not.toHaveTextContent("Not printed");
  });

  it("says No QR code yet, with the reason, for a card with no code", () => {
    show({
      qrCard: { id: "row-1", card_id: "336914", qr_credential_id: null },
    });
    expect(qrBox()).toHaveAttribute("data-state", "none");
    expect(qrBox().querySelector("button")).toBeNull();
    expect(
      within(front()).getByRole("img", {
        name: /^No QR code yet because this card has no QR code\. Ask the system administrator/,
      }),
    ).toBeInTheDocument();
    expect(qrBox()).toHaveTextContent("No QR code yet");
    expect(never(false)).toBe(true);
  });

  it("gives only a Not printed card the draft look", () => {
    const cases: [IdCardStatus, boolean][] = [
      ["DRAFT", true],
      ["PRINTED", false],
      ["ACTIVE", false],
      ["REVOKED", false],
    ];
    for (const [status, draft] of cases) {
      const { container, unmount } = render(
        <IdCardView
          name="Jane Smith"
          cardId="336914"
          photoUrl={null}
          printed={PRINTED}
          tag={cardStatusTag(status)}
          qrCard={{ id: "row-1", card_id: "336914", status }}
          canShowQr
        />,
      );
      const view = container.querySelector(".id-card-view");
      expect(view?.classList.contains("id-card-view--draft")).toBe(draft);
      unmount();
    }
  });

  it("says in plain words when the server has no printed QR code", async () => {
    const user = userEvent.setup({ delay: null });
    show();
    useIdCardQrImage.mockReturnValue({
      ...idle(),
      isError: true,
      error: new QrImageError(NO_QR, 404),
    });
    await user.click(boxButton());
    expect(screen.getByText(NO_QR).closest(".feedback-inline")).toHaveClass(
      "feedback-inline--info",
    );
    expect(qrBox()).toHaveAttribute("data-state", "none");
    expect(qrBox().querySelector("button")).toBeNull();
    expect(
      within(front()).queryByRole("img", { name: /Check-in QR code/ }),
    ).not.toBeInTheDocument();
  });

  it("offers Try again in the box when the code could not be loaded", async () => {
    const user = userEvent.setup({ delay: null });
    const failure =
      "Show QR code cannot be completed because the server did not answer. Check the connection, then try again.";
    show();
    useIdCardQrImage.mockReturnValue({
      ...idle(),
      isError: true,
      error: new Error(failure),
    });
    await user.click(boxButton());
    expect(qrBox()).toHaveAttribute("data-state", "error");
    // The small box says Retry; a large face (a phone) says Try again.
    expect(qrBox()).toHaveTextContent("Retry");
    expect(qrBox()).toHaveTextContent("Try again");
    expect(boxButton()).toHaveAccessibleName("Try again to show the QR code");
    expect(screen.getByText(failure).closest(".feedback-inline")).toHaveClass(
      "feedback-inline--error",
    );
    expect(captionHide()).toBeNull();
    await user.click(boxButton());
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("offers no Show QR code without the permission", () => {
    show({ canShowQr: false });
    expect(
      screen.queryByRole("button", { name: "Show QR code" }),
    ).not.toBeInTheDocument();
    expect(
      within(front()).getByRole("img", { name: "QR code hidden" }),
    ).toBeInTheDocument();
    expect(qrBox()).toHaveAttribute("data-state", "locked");
    expect(never(false)).toBe(true);
  });

  it("offers no Show QR code when there is no card", () => {
    show({ qrCard: null, tag: null });
    expect(
      screen.queryByRole("button", { name: "Show QR code" }),
    ).not.toBeInTheDocument();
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
      ".id-card-face__qr-spinner",
    ]) {
      expect(css).toContain(selector);
      expect(reduced).toContain(selector);
    }
    expect(css).not.toContain(".id-card-face__qr-badge");
  });

  it("drops the icon from No QR code yet in the small box only", () => {
    const css = readFileSync(
      path.resolve(process.cwd(), "src/app/globals.css"),
      "utf8",
    );
    const hide = css.indexOf(
      '.id-card-face__qr[data-state="none"] svg {\n  display: none;',
    );
    const wide = css.indexOf("@container (min-width: 300px)", hide);
    expect(hide).toBeGreaterThan(-1);
    expect(css.slice(wide, css.indexOf("\n}\n", wide))).toContain(
      '.id-card-face__qr[data-state="none"] svg',
    );
  });
});
