import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { queryKeys } from "@/lib/query-keys";
import { ContactImportPanel } from "./contact-import";

const http = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("@/lib/api", () => ({ default: http }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

async function open(sources = ["melbourne", "adelaide"]) {
  const client = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  });
  const invalidations = vi.spyOn(client, "invalidateQueries");
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={client}>
      <ContactImportPanel host="melbourne" sources={sources} />
    </QueryClientProvider>,
  );
  await user.click(
    screen.getByText("Import applicant contacts or review SIMS matches"),
  );
  const source = await screen.findByLabelText("Contact source location");
  const input = screen.getByLabelText<HTMLInputElement>("Contact spreadsheet");
  const submit = screen.getByRole("button", { name: "Import contacts" });
  return { user, source, input, submit, invalidations };
}

it("posts only the explicitly selected file and source, reports skips and refreshes the host's allocation rosters", async () => {
  const { user, source, input, submit, invalidations } = await open();
  expect(
    within(source)
      .getAllByRole("option")
      .map((el) => el.textContent),
  ).toEqual(["Choose a location", "Melbourne", "Adelaide"]);
  expect(input).toBeDisabled();
  expect(submit).toBeDisabled();
  await user.selectOptions(source, "adelaide");
  const file = new File(["example"], "contacts.xlsx", {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  await user.upload(input, file);
  expect(http.post).not.toHaveBeenCalled();
  expect(submit).toBeEnabled();
  await user.selectOptions(source, "melbourne");
  expect(input.files).toHaveLength(0);
  expect(submit).toBeDisabled();
  await user.selectOptions(source, "adelaide");
  await user.upload(input, file);
  http.post.mockResolvedValueOnce({
    data: {
      created: 2,
      updated: 1,
      unchanged: 3,
      skipped: 1,
      issues: [{ row: 8, reason: "No EOI matches this ID at this location" }],
    },
  });
  await user.click(submit);
  expect(await screen.findByRole("status")).toHaveTextContent(
    "Adelaide: 2 added, 1 updated, 3 unchanged, 1 skipped.",
  );
  await user.click(screen.getByText("Review skipped rows"));
  expect(
    screen.getByText("Row 8: No EOI matches this ID at this location"),
  ).toBeVisible();
  expect(http.post).toHaveBeenCalledTimes(1);
  const [url, body, config] = http.post.mock.calls[0];
  expect(url).toBe("/api/v1/tour-eoi/allocation/melbourne/contacts/upload");
  expect(body).toBeInstanceOf(FormData);
  expect(body.get("location")).toBe("adelaide");
  expect(body.get("file")).toBe(file);
  expect(config.headers["Content-Type"]).toBe("multipart/form-data");
  expect(invalidations).toHaveBeenCalledWith({
    queryKey: [...queryKeys.tourEoi.all, "allocation", "melbourne"],
  });
  expect(input.files).toHaveLength(0);
  expect(submit).toBeDisabled();
});

it("blocks oversized files locally and reports server errors without claiming an import", async () => {
  const { user, source, input, submit } = await open(["melbourne"]);
  expect(source).toHaveValue("melbourne");
  const large = new File([], "large.csv");
  Object.defineProperty(large, "size", { value: 2 * 1024 * 1024 + 1 });
  await user.upload(input, large);
  expect(screen.getByRole("alert")).toHaveTextContent("The file is too large");
  expect(submit).toBeDisabled();
  expect(http.post).not.toHaveBeenCalled();
  await user.upload(
    input,
    new File(["id"], "incomplete.csv", { type: "text/csv" }),
  );
  expect(screen.queryByRole("alert")).toBeNull();
  http.post.mockRejectedValueOnce({
    response: { status: 400, data: { detail: "Missing contact headers." } },
  });
  await user.click(submit);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Missing contact headers.",
  );
  expect(screen.queryByRole("status")).toBeNull();
  expect(submit).toBeEnabled();
});
