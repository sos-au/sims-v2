import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import EditSangatPage from "./page";

const updateMutate = vi.fn();
const uploadMutate = vi.fn();

vi.mock("next/navigation", () => ({
  useParams: () => ({ sangatId: "sangat-1" }),
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: { id: "centre-1", state: "VIC" },
    centreId: "centre-1",
  }),
}));

vi.mock("@/lib/sangat-api", () => ({
  useSangat: () => ({
    isLoading: false,
    data: {
      id: "sangat-1",
      first_name: "Aditi",
      last_name: "Shah",
      middle_name: null,
      title: null,
      gender: "F",
      mobile: "+61491570001",
      alt_phone: null,
      email: "aditi@example.invalid",
      status: "ACTIVE",
      contact_preference: "UNSPECIFIED",
      comments: null,
      birth_year: 1985,
      current_occupation: null,
      on_waitlist: false,
      household: [],
      family_id: null,
      family_label: null,
      suburb: "Glenroy",
      photo_url: null,
    },
  }),
  useUpdateSangat: () => ({ mutate: updateMutate }),
  useFamilies: () => ({ data: [] }),
  useAssignFamily: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/lib/people-api", () => ({
  useUploadSangatPhoto: () => ({ mutate: uploadMutate, isPending: false }),
}));

vi.mock("@/components/suburb-input", () => ({
  SuburbInput: (props: { placeholder?: string }) => (
    <input placeholder={props.placeholder} />
  ),
}));

vi.mock("@/components/sevadars/headshot-editor", () => ({
  HeadshotEditor: ({
    name,
    children,
    onUpload,
  }: {
    name: string;
    children: ReactNode;
    onUpload: (selection: {
      file: File;
      x: number;
      y: number;
      width: number;
      height: number;
    }) => void;
  }) => (
    <button
      type="button"
      aria-label={`Change photo for ${name}`}
      onClick={() =>
        onUpload({
          file: new File(["photo"], "photo.png", { type: "image/png" }),
          x: 0,
          y: 0,
          width: 1,
          height: 1,
        })
      }
    >
      {children}
    </button>
  ),
}));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("Sangat edit photo control", () => {
  it("exposes the crop-aware photo upload trigger in the form", () => {
    render(<EditSangatPage />);

    const trigger = screen.getByRole("button", {
      name: "Change photo for Aditi Shah",
    });
    expect(trigger).toBeInTheDocument();
    expect(screen.getByText("Profile photo")).toBeInTheDocument();
    expect(screen.getByText(/adjust the 4:5 crop/)).toBeInTheDocument();

    fireEvent.click(trigger);
    expect(uploadMutate).toHaveBeenCalledWith(
      expect.objectContaining({ file: expect.any(File), width: 1, height: 1 }),
      expect.objectContaining({
        onSuccess: expect.any(Function),
        onError: expect.any(Function),
      }),
    );
  });

  it("submits current member details from the edit form", () => {
    updateMutate.mockImplementation(
      (_form: unknown, options: { onSuccess: () => void }) =>
        options.onSuccess(),
    );
    render(<EditSangatPage />);

    fireEvent.click(screen.getByRole("button", { name: /Save changes/ }));

    expect(updateMutate).toHaveBeenCalledWith(
      expect.objectContaining({ first_name: "Aditi", last_name: "Shah" }),
      expect.objectContaining({
        onSuccess: expect.any(Function),
        onError: expect.any(Function),
      }),
    );
  });
});
