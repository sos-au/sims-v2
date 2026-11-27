import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { UserCreateDialog } from "./user-create-dialog";
import api from "@/lib/api";

const success = vi.fn();
const mutate = vi.fn();

vi.mock("@/lib/feedback", () => ({
  feedback: { success: (m: string) => success(m), error: vi.fn() },
}));
vi.mock("@/lib/user-management-api", () => ({
  useCreateUser: () => ({ mutate, isPending: false }),
}));
vi.mock("@tanstack/react-query", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-query")>()),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("UserCreateDialog", () => {
  it("requires a specific host when creating a Tour Coordinator, including for a national admin", async () => {
    const post = vi.spyOn(api, "post").mockResolvedValue({ data: {} });
    mutate.mockImplementation(
      (
        _body: unknown,
        callbacks: { onSuccess: (r: unknown) => Promise<void> },
      ) => callbacks.onSuccess({ id: "new-user" }),
    );
    const user = userEvent.setup();
    render(
      <UserCreateDialog
        open
        onOpenChange={vi.fn()}
        centres={[
          { id: "syd", name: "Sydney" },
          { id: "adl", name: "Adelaide" },
        ]}
        isNational
        centreSearch=""
        onCentreSearch={vi.fn()}
        assignableRoles={[
          {
            id: "tour",
            name: "TOUR_COORDINATOR",
            label: "Tour Coordinator",
          } as never,
        ]}
        tourHostCentreIds={["syd"]}
      />,
    );
    await user.selectOptions(screen.getByLabelText(/Initial role/), "tour");
    const host = screen.getByLabelText("Assigned tour host");
    expect(host).toHaveValue("");
    expect(screen.queryByRole("option", { name: "Adelaide" })).toBeNull();
    await user.selectOptions(host, "syd");
    await user.type(screen.getByLabelText("Username"), "tour.person");
    await user.type(
      screen.getByLabelText("Temporary password"),
      "a long passphrase 123",
    );
    await user.type(
      screen.getByLabelText("Confirm password"),
      "a long passphrase 123",
    );
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(post).toHaveBeenCalledWith(
      "/api/v1/users/new-user/roles",
      expect.objectContaining({ role_id: "tour", centre_id: "syd" }),
    );
    post.mockRestore();
  });
  it("tells the admin the new account needs a role and names no default", async () => {
    mutate.mockImplementation(
      (_body: unknown, options: { onSuccess: (r: unknown) => Promise<void> }) =>
        options.onSuccess({ id: "u1", default_role: null }),
    );
    const user = userEvent.setup();
    render(
      <UserCreateDialog
        open
        onOpenChange={vi.fn()}
        centres={[]}
        isNational
        centreSearch=""
        onCentreSearch={vi.fn()}
      />,
    );
    await user.type(screen.getByLabelText("Username"), "new.person");
    await user.type(
      screen.getByLabelText("Temporary password"),
      "a long passphrase 123",
    );
    await user.type(
      screen.getByLabelText("Confirm password"),
      "a long passphrase 123",
    );
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(success).toHaveBeenCalledWith(
      "Account created. Give it a role before the person signs in.",
    );
  });
});
