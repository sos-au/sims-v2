import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RoleAssignmentDialog } from "./role-assignment-dialog";

const success = vi.fn();
const grantMutate = vi.fn();
let assignments: unknown[] = [];
let loading = false;
let currentUser = {
  isNational: true,
  user: { national_permissions: ["role.assign"] },
};

vi.mock("@/lib/feedback", () => ({
  feedback: { success: (m: string) => success(m), error: vi.fn() },
}));
vi.mock("@/components/centre-context", () => ({
  useDisplayTimeZone: () => "Australia/Melbourne",
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => currentUser,
}));
vi.mock("@/lib/roles-api", () => ({
  useUserRoles: () => ({
    data: assignments,
    isLoading: loading,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useSetRoleCentres: () => ({ mutate: grantMutate, isPending: false }),
  useRevokeRole: () => ({ mutate: vi.fn(), isPending: false }),
}));

const names = ["Melbourne", "Sydney", "Geelong", "Perth", "Hobart", "Darwin"];
const centres = names.map((name, i) => ({ id: `c${i}`, name }));
const allIds = centres.map((c) => c.id);
const role = (over: Record<string, unknown>) => ({
  id: "r1",
  name: "VIEWER",
  label: "Viewer",
  description: "",
  version: 3,
  is_system: true,
  is_national: false,
  owner_centre_id: null,
  ...over,
});
const roles = [
  role({}),
  role({
    id: "r2",
    name: "NATIONAL_ADMIN",
    label: "National admin",
    is_national: true,
  }),
  role({
    id: "r3",
    name: "MEL_LEAD",
    label: "Melbourne lead",
    is_system: false,
    owner_centre_id: "c0",
  }),
];

function renderDialog(ids = allIds, roleList: unknown[] = roles) {
  return render(
    <RoleAssignmentDialog
      open
      onOpenChange={vi.fn()}
      user={{ id: "u1", name: "Asha" } as never}
      roles={roleList as never}
      assignableRoles={roleList as never}
      centres={centres as never}
      assignableCentreIds={ids}
      tourHostCentreIds={["c0", "c3"]}
    />,
  );
}

async function pick(roleLabel: string) {
  const user = userEvent.setup();
  await user.selectOptions(screen.getByLabelText("Role"), roleLabel);
  return user;
}

const ALL_BOX = "All centres, including centres added later";

beforeEach(() => {
  assignments = [];
  loading = false;
  currentUser = {
    isNational: true,
    user: { national_permissions: ["role.assign"] },
  };
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("RoleAssignmentDialog centres", () => {
  it("requires explicit tour hosts and never offers unrelated centres or all-centres grants", async () => {
    renderDialog(allIds, [
      role({ name: "TOUR_COORDINATOR", label: "Tour Coordinator" }),
    ]);
    const user = await pick("Tour Coordinator");
    expect(screen.queryByLabelText(ALL_BOX)).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Geelong" })).toBeNull();
    expect(
      screen.getByRole("checkbox", { name: "Melbourne" }),
    ).not.toBeChecked();
    const perth = screen.getByRole("checkbox", { name: "Perth" });
    expect(perth).not.toBeChecked();
    await user.click(perth);
    await user.type(
      screen.getByLabelText("Reason for access change"),
      "Coordinate Perth tour",
    );
    await user.click(
      screen.getByRole("button", { name: "Give role at 1 centre" }),
    );
    expect(grantMutate).toHaveBeenCalledWith(
      expect.objectContaining({ all_centres: false, centre_ids: ["c3"] }),
      expect.anything(),
    );
  });
  it("ticks all centres and disables the list for a built-in role", async () => {
    renderDialog();
    await pick("Viewer");
    expect(screen.getByLabelText(ALL_BOX)).toBeChecked();
    for (const name of names) {
      const box = screen.getByRole("checkbox", { name });
      expect(box).toBeChecked();
      expect(box).toBeDisabled();
    }
    expect(
      screen.getByRole("button", { name: "Give role at all centres" }),
    ).toBeInTheDocument();
  });

  it("states the centre count and blocks zero centres", async () => {
    renderDialog();
    const user = await pick("Viewer");
    await user.click(screen.getByLabelText(ALL_BOX));
    expect(screen.getByRole("checkbox", { name: "Perth" })).toBeEnabled();
    for (const n of ["Perth", "Hobart", "Darwin"]) {
      await user.click(screen.getByRole("checkbox", { name: n }));
    }
    expect(
      screen.getByRole("button", { name: "Give role at 3 centres" }),
    ).toBeInTheDocument();
    for (const n of ["Melbourne", "Sydney"]) {
      await user.click(screen.getByRole("checkbox", { name: n }));
    }
    expect(
      screen.getByRole("button", { name: "Give role at 1 centre" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Geelong" }));
    expect(screen.getByRole("button", { name: /Give role at/ })).toBeDisabled();
    expect(screen.getByText("Tick at least one centre.")).toBeInTheDocument();
  });

  it("keeps the ticks when switching between roles not held", async () => {
    renderDialog(allIds, [
      ...roles,
      role({ id: "r4", name: "COORDINATOR", label: "Coordinator" }),
    ]);
    const user = await pick("Viewer");
    await user.click(screen.getByLabelText(ALL_BOX));
    await user.click(screen.getByRole("checkbox", { name: "Perth" }));
    await user.click(screen.getByRole("checkbox", { name: "Hobart" }));
    await user.selectOptions(screen.getByLabelText("Role"), "National admin");
    await user.selectOptions(screen.getByLabelText("Role"), "Coordinator");
    expect(screen.getByLabelText(ALL_BOX)).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Perth" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Hobart" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Sydney" })).toBeChecked();
  });

  it("shows fixed centre text for a centre-owned role", async () => {
    renderDialog();
    await pick("Melbourne lead");
    expect(
      screen.getByText(
        "This role belongs to Melbourne, so it can only be given at Melbourne.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(ALL_BOX)).not.toBeInTheDocument();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Reason for access change"), "Cover");
    await user.click(screen.getByRole("button", { name: /Give role at/ }));
    expect(grantMutate.mock.calls[0][0]).toMatchObject({
      all_centres: false,
      centre_ids: ["c0"],
    });
  });

  it("shows no centre section for a national role", async () => {
    renderDialog();
    await pick("National admin");
    expect(screen.queryByLabelText(ALL_BOX)).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Centres" })).toBeNull();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Reason for access change"), "Cover");
    await user.click(screen.getByRole("button", { name: "Assign role" }));
    expect(grantMutate.mock.calls[0][0]).toMatchObject({
      all_centres: false,
      centre_ids: [],
    });
  });

  it("hides the all-centres box without national role.assign", async () => {
    currentUser = { isNational: false, user: { national_permissions: [] } };
    renderDialog(["c1", "c2"]);
    await pick("Viewer");
    expect(screen.queryByLabelText(ALL_BOX)).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Melbourne" })).toBeNull();
    expect(screen.getByRole("checkbox", { name: "Sydney" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Sydney" })).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Give role at 2 centres" }),
    ).toBeInTheDocument();
  });

  it("sends all_centres true with no centre ids", async () => {
    renderDialog();
    const user = await pick("Viewer");
    await user.type(screen.getByLabelText("Reason for access change"), "Cover");
    await user.click(
      screen.getByRole("button", { name: "Give role at all centres" }),
    );
    expect(grantMutate.mock.calls[0][0]).toMatchObject({
      roleId: "r1",
      all_centres: true,
      centre_ids: [],
    });
  });

  it("sends the ticked centre ids", async () => {
    renderDialog();
    const user = await pick("Viewer");
    await user.click(screen.getByLabelText(ALL_BOX));
    await user.click(screen.getByRole("checkbox", { name: "Melbourne" }));
    await user.type(screen.getByLabelText("Reason for access change"), "Cover");
    await user.click(
      screen.getByRole("button", { name: "Give role at 5 centres" }),
    );
    expect(grantMutate.mock.calls[0][0]).toMatchObject({
      all_centres: false,
      centre_ids: ["c1", "c2", "c3", "c4", "c5"],
    });
  });

  it("names added and removed centres in the success message", async () => {
    grantMutate.mockImplementation(
      (_b: unknown, o: { onSuccess: (r: unknown) => void }) =>
        o.onSuccess({
          granted: [
            { id: "a1", centre_name: "Geelong" },
            { id: "a2", centre_name: "Perth" },
          ],
          revoked: [{ id: "a3", centre_name: "Hobart" }],
          unchanged: [],
        }),
    );
    renderDialog();
    const user = await pick("Viewer");
    await user.type(screen.getByLabelText("Reason for access change"), "Cover");
    await user.click(
      screen.getByRole("button", { name: "Give role at all centres" }),
    );
    const message = success.mock.calls[0][0];
    expect(message).toContain("Added: Geelong, Perth.");
    expect(message).toContain("Removed: Hobart.");
  });

  it("shows All centres for an all-centres grant", () => {
    assignments = [
      {
        id: "a1",
        role_name: "VIEWER",
        is_national: false,
        all_centres: true,
        centre_name: null,
        valid_from: "2020-01-01T00:00:00",
        expires_at: null,
      },
    ];
    renderDialog();
    const list = screen.getByRole("region", { name: "Current access" });
    expect(within(list).getByText("All centres")).toBeInTheDocument();
  });
});

const held = (over: Record<string, unknown>) => ({
  id: "h1",
  role_id: "r1",
  role_name: "VIEWER",
  is_national: false,
  all_centres: false,
  centre_id: "c1",
  centre_name: "Sydney",
  valid_from: "2020-01-01T00:00:00",
  expires_at: null,
  revoked_at: null,
  ...over,
});

describe("RoleAssignmentDialog edit mode", () => {
  it("shows an all-centres grant as the top box ticked with markers", async () => {
    assignments = [held({ all_centres: true, centre_id: null })];
    renderDialog();
    await pick("Viewer");
    expect(screen.getByLabelText(ALL_BOX)).toBeChecked();
    expect(screen.getAllByText("Has it now")).toHaveLength(names.length);
    expect(screen.getByRole("button", { name: "No changes" })).toBeDisabled();
  });

  it("shows per-centre grants ticked and the rest unticked", async () => {
    assignments = [
      held({}),
      held({ id: "h2", centre_id: "c2", centre_name: "Geelong" }),
      held({ id: "h3", centre_id: "c3", expires_at: "2001-01-01T00:00:00" }),
      held({ id: "h4", centre_id: "c4", revoked_at: "2024-01-01T00:00:00" }),
    ];
    renderDialog();
    await pick("Viewer");
    expect(screen.getByLabelText(ALL_BOX)).not.toBeChecked();
    for (const [name, ticked] of [
      ["Sydney", true],
      ["Geelong", true],
      ["Melbourne", false],
      ["Perth", false],
      ["Hobart", false],
    ] as const) {
      const box = screen.getByRole("checkbox", { name });
      if (ticked) expect(box).toBeChecked();
      else expect(box).not.toBeChecked();
    }
    expect(screen.getAllByText("Has it now")).toHaveLength(2);
  });

  it("labels additions, removals and mixed saves", async () => {
    assignments = [
      held({}),
      held({ id: "h2", centre_id: "c2", centre_name: "Geelong" }),
    ];
    renderDialog();
    const user = await pick("Viewer");
    await user.click(screen.getByRole("checkbox", { name: "Perth" }));
    expect(screen.getByText("New")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Give role at 1 centre" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Sydney" }));
    expect(screen.getByText("Will be removed")).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: "Save: add 1 centre, remove 1 centre",
      }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Perth" }));
    expect(
      screen.getByRole("button", { name: "Remove role at 1 centre" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Sydney" }));
    expect(screen.getByRole("button", { name: "No changes" })).toBeDisabled();
  });

  it("counts several centres in the labels", async () => {
    assignments = [held({})];
    renderDialog();
    const user = await pick("Viewer");
    for (const n of ["Perth", "Hobart"]) {
      await user.click(screen.getByRole("checkbox", { name: n }));
    }
    expect(
      screen.getByRole("button", { name: "Give role at 2 centres" }),
    ).toBeInTheDocument();
  });

  it("sends the set request with the ticked centres", async () => {
    assignments = [
      held({}),
      held({ id: "h2", centre_id: "c2", centre_name: "Geelong" }),
    ];
    renderDialog();
    const user = await pick("Viewer");
    await user.click(screen.getByRole("checkbox", { name: "Perth" }));
    await user.click(screen.getByRole("checkbox", { name: "Sydney" }));
    await user.type(screen.getByLabelText("Reason for access change"), "Cover");
    await user.click(screen.getByRole("button", { name: /^Save: add/ }));
    expect(grantMutate.mock.calls[0][0]).toMatchObject({
      roleId: "r1",
      role_version: 3,
      all_centres: false,
      centre_ids: ["c2", "c3"],
      reason: "Cover",
    });
  });

  it("disables the role select while access loads", () => {
    loading = true;
    renderDialog();
    expect(screen.getByLabelText("Role")).toBeDisabled();
  });

  it("counts a scheduled grant as held", async () => {
    assignments = [held({ valid_from: "2999-01-01T00:00:00" })];
    renderDialog();
    await pick("Viewer");
    expect(screen.getByLabelText(ALL_BOX)).not.toBeChecked();
    expect(screen.getByText("Has it now")).toBeInTheDocument();
  });

  it("resets to all ticked when leaving a held role for an unheld one", async () => {
    assignments = [held({})];
    const list = [
      ...roles,
      role({ id: "r4", name: "COORDINATOR", label: "Coordinator" }),
    ];
    renderDialog(allIds, list);
    const user = await pick("Viewer");
    expect(screen.getByRole("checkbox", { name: "Perth" })).not.toBeChecked();
    await user.selectOptions(screen.getByLabelText("Role"), "Coordinator");
    expect(screen.getByLabelText(ALL_BOX)).toBeChecked();
    expect(screen.queryByText("Has it now")).toBeNull();
  });

  it("names removal of an all-centres grant in the label", async () => {
    assignments = [held({ all_centres: true, centre_id: null })];
    renderDialog();
    const user = await pick("Viewer");
    await user.click(screen.getByLabelText(ALL_BOX));
    for (const n of ["Perth", "Hobart", "Darwin"]) {
      await user.click(screen.getByRole("checkbox", { name: n }));
    }
    expect(screen.getAllByText("New")).toHaveLength(3);
    expect(screen.getAllByText("Will be removed")).toHaveLength(3);
    expect(
      screen.getByRole("button", {
        name: "Save: add 3 centres, remove all-centres access",
      }),
    ).toBeInTheDocument();
    grantMutate.mockImplementation(
      (_b: unknown, o: { onSuccess: (r: unknown) => void }) =>
        o.onSuccess({
          granted: [{ id: "n1", centre_name: "Perth" }],
          revoked: [{ id: "n2", all_centres: true }],
          unchanged: [],
        }),
    );
    await user.type(screen.getByLabelText("Reason for access change"), "Cover");
    await user.click(screen.getByRole("button", { name: /^Save: add 3/ }));
    expect(grantMutate.mock.calls[0][0]).toMatchObject({
      all_centres: false,
      centre_ids: ["c0", "c1", "c2"],
    });
    expect(success.mock.calls[0][0]).toContain("Removed: all-centres access.");
  });
});
