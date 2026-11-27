import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { TourContactMatchPreview } from "@/lib/api-types";
import { queryKeys } from "@/lib/query-keys";
import type { TourHost } from "@/lib/tour-allocation";
import { ContactImportPanel } from "./contact-import";

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/lib/api", () => ({ default: http }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const base = "/api/v1/tour-eoi/allocation/melbourne/contacts/matches";
const prefix = [...queryKeys.tourEoi.all, "allocation", "melbourne"];
const reviewName = { name: "Review SIMS matches" };
const comparisonName = { name: "Contact comparisons" };
type Row = TourContactMatchPreview["rows"][number];
function row(id: number, status: Row["status"] = "ready"): Row {
  return {
    submission_id: "submission-" + id,
    reference: "EOI-" + id,
    first_name: "Applicant",
    last_name: String(id),
    phone_number: "0000001234",
    status,
    reason:
      status === "ready"
        ? "Full name and phone agree."
        : "Requires manual investigation.",
    match:
      status === "ready"
        ? {
            sevadar_id: "profile-" + id,
            display_name: "Sevadar " + id,
            centre_name: "Example Centre",
          }
        : null,
    review_token: status === "ready" ? "token-" + id : null,
  };
}
function response(rows: Row[], location = "adelaide") {
  return { data: { rows, location } };
}
async function open() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const panel = (host: TourHost, sources: string[]) => (
    <QueryClientProvider client={client}>
      <ContactImportPanel host={host} sources={sources} />
    </QueryClientProvider>
  );
  const view = render(panel("melbourne", ["adelaide", "darwin"]));
  const user = userEvent.setup();
  await user.click(
    screen.getByText("Import applicant contacts or review SIMS matches"),
  );
  await user.selectOptions(
    await screen.findByLabelText("Contact source location"),
    "adelaide",
  );
  expect(http.get).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
  const trigger = screen.getByRole("button", reviewName);
  await user.click(trigger);
  const dialog = await screen.findByRole("dialog", reviewName);
  return {
    user,
    client,
    trigger,
    dialog,
    rerender: (host: TourHost, sources: string[]) =>
      view.rerender(panel(host, sources)),
  };
}

it("previews previously imported contacts without a file and confirms only the reviewed pair", async () => {
  const blocked = [
    "linked",
    "incomplete",
    "no_match",
    "possible",
    "ambiguous",
    "sangat_only",
    "conflict",
  ] as const;
  const other = blocked.map((status, i) => row(i + 3, status));
  http.get
    .mockResolvedValueOnce(response([row(1), row(2), ...other]))
    .mockResolvedValue(response([row(1, "linked"), row(2), ...other]));
  http.post.mockResolvedValue({ data: { confirmed: 1 } });
  const { user, client, dialog } = await open();
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const table = within(
    await within(dialog).findByRole("table", comparisonName),
  );
  const exactRow = table.getByRole("row", { name: /Applicant 1\b/ });
  expect(within(exactRow).getByText("Sevadar 1")).toBeVisible();
  expect(within(exactRow).getByText("Example Centre")).toBeVisible();
  expect(within(exactRow).getByText("Exact match")).toBeVisible();
  expect(table.getAllByText("Phone ending in 1234")).toHaveLength(9);
  expect(dialog).not.toHaveTextContent("0000001234");
  expect(http.get).toHaveBeenCalledExactlyOnceWith(base, {
    params: { location: "adelaide" },
    signal: expect.anything(),
  });
  for (const reason of [
    "Already linked",
    "Missing contact details",
    "No match",
    "Partial match",
    "Ambiguous match",
    "Sangat record only",
    "Conflicting records",
  ]) {
    const item = table.getByRole("row", { name: new RegExp(reason, "i") });
    expect(
      within(item).getByText(/Requires manual investigation/),
    ).toBeVisible();
    expect(within(item).queryByRole("checkbox")).toBeNull();
  }
  expect(
    screen.getByRole("button", { name: "Confirm 0 selected matches" }),
  ).toBeDisabled();
  await user.click(
    screen.getByLabelText("Select match for Applicant 1, EOI EOI-1"),
  );
  expect(http.post).not.toHaveBeenCalled();
  await user.click(
    screen.getByRole("button", { name: "Confirm 1 selected match" }),
  );
  expect(
    await screen.findByText("1 link confirmed for Adelaide."),
  ).toBeVisible();
  expect(http.post).toHaveBeenCalledExactlyOnceWith(base + "/confirm", {
    location: "adelaide",
    pairs: [
      {
        submission_id: "submission-1",
        sevadar_id: "profile-1",
        review_token: "token-1",
      },
    ],
  });
  expect(invalidate).toHaveBeenCalledWith({ queryKey: prefix });
  expect(http.get).toHaveBeenCalledTimes(2);
  expect(
    screen.queryByLabelText("Select match for Applicant 1, EOI EOI-1"),
  ).toBeNull();
});

it.each(["Escape", "Close"])(
  "%s dismisses review without confirming, restores focus, and discards selected matches",
  async (dismissal) => {
    http.get.mockResolvedValue(response([row(1)]));
    const { user, dialog, trigger } = await open();
    const checkboxName = { name: "Select match for Applicant 1, EOI EOI-1" };
    await user.click(await within(dialog).findByRole("checkbox", checkboxName));
    expect(
      within(dialog).getByRole("button", { name: "Confirm 1 selected match" }),
    ).toBeEnabled();

    if (dismissal === "Escape") await user.keyboard("{Escape}");
    else
      await user.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(trigger).toHaveFocus());
    expect(http.post).not.toHaveBeenCalled();

    await user.click(trigger);
    const reopened = within(await screen.findByRole("dialog", reviewName));
    expect(
      await reopened.findByRole("checkbox", checkboxName),
    ).not.toBeChecked();
    expect(
      reopened.getByRole("button", { name: "Confirm 0 selected matches" }),
    ).toBeDisabled();
    expect(http.get).toHaveBeenCalledTimes(2);
    expect(http.post).not.toHaveBeenCalled();
  },
);

it("keeps the confirmation in view and prevents a second request while it is pending", async () => {
  http.get
    .mockResolvedValueOnce(response([row(1)]))
    .mockResolvedValue(response([row(1, "linked")]));
  let finish!: () => void;
  http.post.mockReturnValueOnce(
    new Promise((resolve) => {
      finish = () => resolve({ data: { confirmed: 1 } });
    }),
  );
  const { user, dialog } = await open();
  const review = within(dialog);
  await user.click(
    await review.findByLabelText("Select match for Applicant 1, EOI EOI-1"),
  );
  await user.click(
    review.getByRole("button", { name: "Confirm 1 selected match" }),
  );
  const pending = await review.findByRole("button", {
    name: "Confirming matches…",
  });
  expect(pending).toBeDisabled();
  expect(review.getByLabelText("Filter match results")).toBeDisabled();
  await user.click(pending);
  await user.keyboard("{Escape}");
  expect(screen.getByRole("dialog", reviewName)).toBeVisible();
  expect(http.post).toHaveBeenCalledTimes(1);

  await act(async () => finish());
  expect(
    await review.findByText("1 link confirmed for Adelaide."),
  ).toBeVisible();
  expect(await review.findByRole("button", { name: "Close" })).toBeEnabled();
});

it("never bulk-confirms hidden pages or stale pairs and rechecks the source after a conflict", async () => {
  const rows = Array.from({ length: 21 }, (_, i) => row(i + 1));
  http.get
    .mockResolvedValueOnce(response(rows))
    .mockResolvedValue(response([row(1, "conflict")]));
  http.post.mockRejectedValue({
    response: { status: 409, data: { detail: "Matches have changed." } },
  });
  const { user } = await open();
  await user.click(
    await screen.findByLabelText("Select all 20 exact matches on this page"),
  );
  await user.click(screen.getByRole("button", { name: "Next" }));
  expect(
    screen.getByRole("button", { name: "Confirm 0 selected matches" }),
  ).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Previous" }));
  await user.click(
    screen.getByLabelText("Select all 20 exact matches on this page"),
  );
  await user.click(
    screen.getByRole("button", { name: "Confirm 20 selected matches" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Matches have changed.",
  );
  expect(screen.getByText("Conflicting records")).toBeVisible();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(http.post.mock.calls[0][1].pairs).toHaveLength(20);
  expect(http.post.mock.calls[0][1].pairs).not.toContainEqual(
    expect.objectContaining({ submission_id: "submission-21" }),
  );
  expect(screen.queryByText(/links confirmed/)).toBeNull();
});

it("filters before paging, keeps source-wide counts and clears checked rows on a filter change", async () => {
  http.get.mockResolvedValue(
    response([
      ...Array.from({ length: 21 }, (_, i) => row(i + 1)),
      row(22, "possible"),
      row(23, "sangat_only"),
      row(24, "linked"),
    ]),
  );
  const { user } = await open();
  const filter = await screen.findByLabelText("Filter match results");
  expect(
    within(filter)
      .getAllByRole("option")
      .map((o) => o.textContent),
  ).toEqual([
    "All contacts (24)",
    "Exact matches ready to confirm (21)",
    "Needs review (2)",
    "Already linked (1)",
  ]);
  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(
    screen.getByLabelText("Select match for Applicant 21, EOI EOI-21"),
  );
  await user.selectOptions(filter, "needsReview");
  expect(
    within(screen.getByRole("table", comparisonName)).getAllByRole("row"),
  ).toHaveLength(3);
  expect(screen.getByText("Applicant 22")).toBeVisible();
  expect(screen.getByText("Applicant 23")).toBeVisible();
  expect(screen.queryByRole("checkbox")).toBeNull();
  await user.selectOptions(filter, "linked");
  expect(
    within(screen.getByRole("table", comparisonName)).getAllByRole("row"),
  ).toHaveLength(2);
  expect(screen.getByText("Applicant 24")).toBeVisible();
  await user.selectOptions(filter, "ready");
  expect(screen.getByText("Applicant 1")).toBeVisible();
  await user.click(
    screen.getByLabelText("Select match for Applicant 1, EOI EOI-1"),
  );
  await user.selectOptions(filter, "all");
  expect(
    screen.getByRole("button", { name: "Confirm 0 selected matches" }),
  ).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Next" }));
  expect(
    screen.getByLabelText("Select match for Applicant 21, EOI EOI-21"),
  ).not.toBeChecked();
  expect(http.get).toHaveBeenCalledTimes(1);
  expect(http.post).not.toHaveBeenCalled();
});

it("requires a fresh review after a preview refresh or a change of source or tour", async () => {
  http.get
    .mockResolvedValueOnce(response([row(1)]))
    .mockResolvedValueOnce(
      response([
        {
          ...row(1),
          review_token: "new-token",
          match: { ...row(1).match!, display_name: "Updated name" },
        },
      ]),
    )
    .mockResolvedValueOnce(response([], "darwin"))
    .mockResolvedValueOnce(response([row(2)], "perth"));
  const { user, client, rerender } = await open();
  await user.click(
    await screen.findByLabelText("Select match for Applicant 1, EOI EOI-1"),
  );
  await act(() => client.invalidateQueries({ queryKey: prefix }));
  expect(await screen.findByText("Updated name")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Confirm 0 selected matches" }),
  ).toBeDisabled();
  await user.click(
    screen.getByLabelText("Select match for Applicant 1, EOI EOI-1"),
  );
  await user.click(screen.getByRole("button", { name: "Close" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await user.selectOptions(
    screen.getByLabelText("Contact source location"),
    "darwin",
  );
  expect(screen.queryByText("Applicant 1")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Review SIMS matches" }));
  expect(
    await screen.findByText("No imported contacts to review for Darwin."),
  ).toBeVisible();
  rerender("perth", ["perth"]);
  expect(
    screen.queryByText("No imported contacts to review for Darwin."),
  ).toBeNull();
  await user.click(screen.getByRole("button", { name: "Review SIMS matches" }));
  expect(await screen.findByText("Applicant 2")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Confirm 0 selected matches" }),
  ).toBeDisabled();
  expect(http.get).toHaveBeenLastCalledWith(
    "/api/v1/tour-eoi/allocation/perth/contacts/matches",
    expect.objectContaining({ params: { location: "perth" } }),
  );
  expect(http.post).not.toHaveBeenCalled();
});

it("hides stale rows after a failed refetch and offers a preview retry", async () => {
  http.get
    .mockResolvedValueOnce(response([row(1)]))
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(response([row(2)]));
  const { user, client } = await open();
  await user.click(
    await screen.findByLabelText("Select match for Applicant 1, EOI EOI-1"),
  );
  await act(() => client.invalidateQueries({ queryKey: prefix }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Could not load current matches for Adelaide.",
  );
  expect(screen.queryByRole("table", comparisonName)).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Retry preview" }));
  await waitFor(() => expect(screen.getByText("Applicant 2")).toBeVisible());
  expect(
    screen.getByRole("button", { name: "Confirm 0 selected matches" }),
  ).toBeDisabled();
  expect(http.post).not.toHaveBeenCalled();
});

it("never shows a comparison returned for a different source location", async () => {
  http.get.mockResolvedValue(response([row(1)], "darwin"));
  const { dialog } = await open();
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "Could not load current matches for Adelaide.",
  );
  expect(within(dialog).queryByRole("table", comparisonName)).toBeNull();
  expect(within(dialog).queryByText("Applicant 1")).toBeNull();
  expect(within(dialog).queryByRole("checkbox")).toBeNull();
  expect(http.post).not.toHaveBeenCalled();
});

function fourPagePreview() {
  return [
    ...Array.from({ length: 63 }, (_, i) => row(i + 1)),
    row(64, "linked"),
    row(65, "ambiguous"),
    row(66, "conflict"),
    { ...row(67), review_token: null },
    { ...row(68), match: null },
    { ...row(69), status: "possible" as const },
  ];
}

const selectAcrossPages = { name: /select all 63 exact matches/i };

it("selects all eligible matches across four pages and confirms only the remaining reviewed pairs", async () => {
  http.get.mockResolvedValue(response(fourPagePreview()));
  http.post.mockResolvedValue({ data: { confirmed: 62 } });
  const { user, dialog } = await open();
  const review = within(dialog);
  await user.click(await review.findByRole("button", selectAcrossPages));
  expect(
    review.getByRole("button", { name: "Confirm 63 selected matches" }),
  ).toBeEnabled();

  for (let i = 0; i < 2; i++)
    await user.click(review.getByRole("button", { name: "Next" }));
  const excluded = { name: "Select match for Applicant 42, EOI EOI-42" };
  expect(review.getByRole("checkbox", excluded)).toBeChecked();
  await user.click(review.getByRole("checkbox", excluded));
  await user.click(review.getByRole("button", { name: "Next" }));
  expect(
    review.getByLabelText("Select match for Applicant 63, EOI EOI-63"),
  ).toBeChecked();
  for (let id = 64; id <= 69; id++) {
    const nonSelectable = review.getByText("Applicant " + id).closest("tr")!;
    expect(within(nonSelectable).queryByRole("checkbox")).toBeNull();
  }
  await user.click(review.getByRole("button", { name: "Previous" }));
  expect(review.getByRole("checkbox", excluded)).not.toBeChecked();
  expect(http.post).not.toHaveBeenCalled();

  await user.click(
    review.getByRole("button", { name: "Confirm 62 selected matches" }),
  );
  const pairs = Array.from({ length: 63 }, (_, i) => i + 1)
    .filter((id) => id !== 42)
    .map((id) => ({
      submission_id: "submission-" + id,
      sevadar_id: "profile-" + id,
      review_token: "token-" + id,
    }));
  expect(http.post).toHaveBeenCalledExactlyOnceWith(base + "/confirm", {
    location: "adelaide",
    pairs: expect.arrayContaining(pairs),
  });
  expect(http.post.mock.calls[0][1].pairs).toHaveLength(pairs.length);
});

it("clears source-wide selection explicitly and on a new filter, preview, or location", async () => {
  const rows = fourPagePreview();
  http.get
    .mockResolvedValueOnce(response(rows))
    .mockResolvedValueOnce(
      response([{ ...row(1), review_token: "fresh" }, ...rows.slice(1)]),
    )
    .mockResolvedValueOnce(response(rows, "darwin"));
  const { user, dialog, client } = await open();
  const review = within(dialog);
  const unselected = { name: "Confirm 0 selected matches" };
  const chooseAll = async () =>
    user.click(await review.findByRole("button", selectAcrossPages));
  await chooseAll();
  await user.click(review.getByRole("button", { name: "Next" }));
  await user.click(review.getByRole("button", { name: /clear selection/i }));
  expect(review.getByRole("button", unselected)).toBeDisabled();
  await user.click(review.getByRole("button", { name: "Previous" }));
  expect(
    review.getByLabelText("Select match for Applicant 1, EOI EOI-1"),
  ).not.toBeChecked();

  await chooseAll();
  const filter = review.getByLabelText("Filter match results");
  await user.selectOptions(filter, "needsReview");
  expect(review.queryByRole("button", selectAcrossPages)).toBeNull();
  await user.selectOptions(filter, "ready");
  expect(review.getByRole("button", unselected)).toBeDisabled();
  await chooseAll();
  await act(() => client.invalidateQueries({ queryKey: prefix }));
  await waitFor(() =>
    expect(review.getByRole("button", unselected)).toBeDisabled(),
  );

  await chooseAll();
  await user.click(review.getByRole("button", { name: "Close" }));
  await user.selectOptions(
    screen.getByLabelText("Contact source location"),
    "darwin",
  );
  await user.click(screen.getByRole("button", reviewName));
  const next = within(await screen.findByRole("dialog", reviewName));
  expect(await next.findByRole("button", unselected)).toBeDisabled();
  expect(
    next.getByLabelText("Select match for Applicant 1, EOI EOI-1"),
  ).not.toBeChecked();
  expect(http.get).toHaveBeenLastCalledWith(
    base,
    expect.objectContaining({ params: { location: "darwin" } }),
  );
  expect(http.post).not.toHaveBeenCalled();
});

it("requires deliberate narrowing of an over-limit selection without posting any batch automatically", async () => {
  http.get.mockResolvedValue(
    response(Array.from({ length: 5_001 }, (_, i) => row(i + 1))),
  );
  const { user, dialog } = await open();
  const review = within(dialog);
  await user.click(
    await review.findByRole("button", {
      name: /select all 5,?001 exact matches/i,
    }),
  );
  const overLimit = review.getByRole("button", {
    name: /confirm 5,?001 selected matches/i,
  });
  expect(overLimit).toBeDisabled();
  await user.click(overLimit);
  expect(http.post).not.toHaveBeenCalled();

  await user.click(
    review.getByRole("button", { name: /select the first 5,?000 instead/i }),
  );
  expect(
    review.getByRole("button", { name: /confirm 5,?000 selected matches/i }),
  ).toBeEnabled();
  expect(
    review.queryByRole("button", { name: /select the first/i }),
  ).toBeNull();
  expect(http.post).not.toHaveBeenCalled();
});
