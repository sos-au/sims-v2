import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, expect, it, vi } from "vitest";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { AreaAssignDialog } from "./area-assign-dialog";

type Props = ComponentProps<typeof AreaAssignDialog>;
const makePerson = (
  id: string,
  name: string,
  centre: string,
): TourAllocationWorkspace["candidates"][number] => ({
  submission_id: "eoi-" + id,
  display_name: name,
  source_centre_name: centre,
  source_centre_id: centre,
  identity_mode: "verified",
  external_reference_id: id,
  sevadar_id: "s-" + id,
  availability: "yes",
  unavailable_dates: [],
});
const first = makePerson("101", "Sam Example", "Melbourne");
const second = makePerson("102", "Sam Example", "Adelaide");
const other = makePerson("103", "Casey Example", "Darwin");
const target = {
  id: "t1",
  label: "Master Tour / Audio / Speakers",
  required_count: 5,
  assigned_count: 3,
};
function setup(overrides: Partial<Props> = {}) {
  const onSave = vi.fn<Props["onSave"]>().mockResolvedValue(undefined);
  const props: Props = {
    host: "melbourne",
    candidates: [first, second, other],
    target,
    pending: false,
    onSave,
    onClose: vi.fn(),
    onUseRoster: vi.fn(),
    ...overrides,
  };
  const view = render(<AreaAssignDialog {...props} />);
  return {
    ...view,
    props,
    onSave,
    update: (changes: Partial<Props>) =>
      view.rerender(<AreaAssignDialog {...props} {...changes} />),
  };
}
const setSearch = (value: string) =>
  fireEvent.change(
    screen.getByRole("searchbox", { name: "Search applicants" }),
    { target: { value } },
  );
const checkbox = (name: RegExp) => screen.getByRole("checkbox", { name });
const confirm = (n: number) =>
  screen.getByRole("button", {
    name: `Assign ${n} ${n === 1 ? "person" : "people"}`,
  });
afterEach(cleanup);

it("keeps selections across searches and confirms the exact people, host role and optional note", async () => {
  const { onSave } = setup();
  expect(
    screen.getByRole("dialog", { name: "Assign people to Speakers" }),
  ).toBeInTheDocument();
  expect(screen.getByText("2 places left")).toBeInTheDocument();
  expect(confirm(0)).toBeDisabled();
  setSearch("melbourne sam");
  fireEvent.click(checkbox(/Sam Example.*Melbourne.*All dates/));
  setSearch("102");
  fireEvent.click(checkbox(/Sam Example.*Adelaide.*All dates/));
  setSearch("not found");
  expect(
    screen.getByText("No applicants match this search."),
  ).toBeInTheDocument();
  expect(
    screen.getByText("0 places left after allocation"),
  ).toBeInTheDocument();
  expect(
    within(
      screen.getByRole("region", { name: "Selected applicants" }),
    ).getAllByRole("button", { name: /^Remove Sam/ }),
  ).toHaveLength(2);
  expect(
    screen.queryByRole("button", { name: "Use roster filters" }),
  ).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Seva role"), {
    target: { value: "THIRD_INCHARGE" },
  });
  fireEvent.change(screen.getByLabelText("Allocation notes (optional)"), {
    target: { value: "Welcome desk" },
  });
  fireEvent.keyDown(screen.getByRole("searchbox"), { key: "Enter" });
  expect(onSave).not.toHaveBeenCalled();
  fireEvent.click(confirm(2));
  await waitFor(() =>
    expect(onSave).toHaveBeenCalledExactlyOnceWith(
      ["eoi-101", "eoi-102"],
      "THIRD_INCHARGE",
      "Welcome desk",
    ),
  );
});

it("warns on excess demand but still blocks stale selections", () => {
  const { update, onSave } = setup();
  fireEvent.click(checkbox(/Sam Example.*Melbourne/));
  fireEvent.click(checkbox(/Sam Example.*Adelaide/));
  expect(checkbox(/Casey Example.*Darwin/)).toBeEnabled();
  expect(screen.queryByRole("alert")).toBeNull();
  update({ target: { ...target, assigned_count: 4 } });
  // A polite status: an assertive alert would interrupt every checkbox change.
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent(
    "Over demand by 1: 6 allocated after saving, 5 requested. To stay within demand, remove 1 person.",
  );
  expect(confirm(2)).toBeEnabled();
  update({
    candidates: [first, other],
    target: { ...target, assigned_count: 4 },
  });
  expect(screen.getByRole("alert")).toHaveTextContent("no longer eligible");
  expect(confirm(2)).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: /Remove Sam Example · Adelaide/ }),
  );
  expect(confirm(1)).toBeEnabled();
  update({ candidates: [{ ...first, sevadar_id: "changed" }, other] });
  expect(confirm(1)).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
  expect(confirm(0)).toBeDisabled();
  expect(onSave).not.toHaveBeenCalled();
});

it("preserves choices after failure and prevents duplicate clicks while a save is in flight", async () => {
  let reject!: (reason: unknown) => void;
  const slowSave = vi.fn(
    () =>
      new Promise<void>((_, r) => {
        reject = r;
      }),
  );
  setup({ onSave: slowSave });
  fireEvent.click(checkbox(/Sam Example.*Melbourne/));
  fireEvent.change(screen.getByLabelText("Allocation notes (optional)"), {
    target: { value: "Keep this note" },
  });
  fireEvent.click(confirm(1));
  const busy = screen.getByRole("button", { name: "Assigning…" });
  expect(busy).toBeDisabled();
  expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  fireEvent.click(busy);
  reject(new Error("private implementation detail"));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Allocation not saved",
  );
  expect(screen.queryByText(/private implementation/)).toBeNull();
  expect(screen.getByLabelText("Allocation notes (optional)")).toHaveValue(
    "Keep this note",
  );
  expect(confirm(1)).toBeEnabled();
  expect(slowSave).toHaveBeenCalledTimes(1);
});

it("handles an empty area, a full area, switching to filters and cancellation without mutation", () => {
  const { props, update, onSave } = setup({ candidates: [] });
  expect(
    screen.getByText("No eligible applicants left to add to this area."),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Use roster filters" }));
  expect(props.onUseRoster).toHaveBeenCalledOnce();
  update({ target: { ...target, assigned_count: 5 }, candidates: [first] });
  expect(screen.getByText("Demand met")).toBeInTheDocument();
  expect(checkbox(/Sam/)).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(props.onClose).toHaveBeenCalledOnce();
  expect(onSave).not.toHaveBeenCalled();
});

it("includes existing excess in the warning and saves only on confirmation", async () => {
  const { onSave } = setup({ target: { ...target, assigned_count: 6 } });
  expect(screen.getByText("1 over demand")).toBeInTheDocument();
  fireEvent.click(checkbox(/Sam Example.*Melbourne/));
  fireEvent.click(checkbox(/Casey Example/));
  expect(screen.getByRole("status")).toHaveTextContent(
    "Over demand by 3: 8 allocated after saving, 5 requested. To stay within demand, remove 3 people.",
  );
  expect(onSave).not.toHaveBeenCalled();
  fireEvent.click(confirm(2));
  await waitFor(() =>
    expect(onSave).toHaveBeenCalledExactlyOnceWith(
      ["eoi-101", "eoi-103"],
      "SEVADAR",
      "",
    ),
  );
});

it("uses availability and centre for context; only adds IDs for applicants who would otherwise look identical", () => {
  const guest = {
    ...other,
    identity_mode: "guest" as const,
    external_reference_id: null,
    sevadar_id: null,
    availability: "unknown",
    submission_id: "fixture-guest-uuid-000000001",
  };
  setup({
    candidates: [
      first,
      { ...second, source_centre_name: "Melbourne", availability: "partial" },
      guest,
    ],
  });
  expect(
    checkbox(/Sam Example.*Melbourne · ID 101 · All dates/),
  ).toBeInTheDocument();
  expect(
    checkbox(/Sam Example.*Melbourne · ID 102 · Partial/),
  ).toBeInTheDocument();
  expect(checkbox(/Casey Example.*Darwin · Not recorded/)).toBeInTheDocument();
  expect(screen.queryByText(/fixture-guest-uuid/)).toBeNull();
  setSearch("fixture-guest-uuid-000000001");
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
});

it("shows only one page of choices at a time and limits even a high-capacity area to 100 per save", () => {
  const candidates = Array.from({ length: 101 }, (_, i) =>
    makePerson(String(i), `Applicant ${i}`, "Melbourne"),
  );
  setup({
    candidates,
    target: { ...target, assigned_count: 0, required_count: 250 },
  });
  for (let page = 0; page < 5; page++) {
    const group = screen.getByRole("group", { name: "Eligible applicants" });
    const boxes = Array.from(
      group.querySelectorAll<HTMLInputElement>("input[type=checkbox]"),
    );
    expect(boxes).toHaveLength(20);
    for (const box of boxes) fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
  }
  expect(checkbox(/Applicant 100/)).toBeDisabled();
  expect(confirm(100)).toBeEnabled();
  expect(
    screen.getByText("You can assign up to 100 people at once."),
  ).toBeInTheDocument();
});
