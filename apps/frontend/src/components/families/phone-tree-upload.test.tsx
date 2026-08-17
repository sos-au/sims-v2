import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PhoneTreeUpload } from "./phone-tree-upload";

const mocks = vi.hoisted(() => ({
  upload: vi.fn(),
  remove: vi.fn(),
}));

vi.mock("@/lib/sangat-api", () => ({
  useUploadFamilyPhoneTree: () => ({ isPending: false, mutate: mocks.upload }),
  useDeleteFamilyPhoneTree: () => ({ isPending: false, mutate: mocks.remove }),
}));

vi.mock("@/components/can", () => ({
  Can: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

vi.mock("@/lib/api", () => ({
  fileUrl: (url: string) => url,
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

describe("PhoneTreeUpload", () => {
  beforeEach(() => {
    mocks.upload.mockReset();
    mocks.remove.mockReset();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("uploads selected file", async () => {
    const user = userEvent.setup();
    render(
      <PhoneTreeUpload
        familyId="family-1"
        sangatId="sangat-1"
        centreId="centre-1"
      />,
    );

    await user.click(screen.getByRole("button", { name: "Upload form" }));
    const input = document.querySelector('input[type="file"]');
    expect(input).not.toBeNull();
    await user.upload(
      input as HTMLInputElement,
      new File(["phone tree"], "phone-tree.pdf", { type: "application/pdf" }),
    );

    expect(mocks.upload).toHaveBeenCalledWith(
      expect.objectContaining({ name: "phone-tree.pdf" }),
      expect.any(Object),
    );
    const uploadOptions = mocks.upload.mock.calls[0][1] as {
      onSuccess: () => void;
      onError: () => void;
    };
    uploadOptions.onSuccess();
    uploadOptions.onError();
  });

  it("removes current file after confirmation", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(
      <PhoneTreeUpload
        familyId="family-1"
        sangatId="sangat-1"
        centreId="centre-1"
        current={{
          file_id: "file-1",
          original_filename: "phone-tree.pdf",
          size_bytes: 1024,
          uploaded_at: "2026-08-18T00:00:00Z",
          url: "/api/v1/files/file-1",
        }}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Remove" }));

    expect(mocks.remove).toHaveBeenCalledWith(undefined, expect.any(Object));
    const removeOptions = mocks.remove.mock.calls[0][1] as {
      onSuccess: () => void;
      onError: () => void;
    };
    removeOptions.onSuccess();
    removeOptions.onError();
  });
});
