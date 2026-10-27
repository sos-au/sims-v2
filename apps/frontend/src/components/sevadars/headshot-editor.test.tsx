import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  cropRectFor,
  HeadshotEditor,
  previewPlacementFor,
} from "./headshot-editor";

describe("cropRectFor", () => {
  it("keeps a 4:5 crop inside a wide source with pan room on both axes", () => {
    const crop = cropRectFor(1600, 900, 0.5, 0.5);
    expect(crop.width).toBeCloseTo(662.4);
    expect(crop.height).toBeCloseTo(828);
    expect(crop.x).toBeCloseTo(468.8);
    expect(crop.y).toBeCloseTo(36);
  });

  it("clamps crop positions and still leaves horizontal pan on tall sources", () => {
    const crop = cropRectFor(800, 1200, -1, 2);
    expect(crop.width).toBeCloseTo(736);
    expect(crop.height).toBeCloseTo(920);
    expect(crop.x).toBe(0);
    expect(crop.y).toBeCloseTo(280);
    expect(crop.width).toBeLessThan(800);
  });
});

describe("previewPlacementFor", () => {
  it("shifts left when horizontal crop moves on a wide image", () => {
    const left = cropRectFor(1600, 900, 0, 0.5);
    const right = cropRectFor(1600, 900, 1, 0.5);
    expect(previewPlacementFor(1600, 900, left).left).toBe("0%");
    expect(previewPlacementFor(1600, 900, right).left).not.toBe(
      previewPlacementFor(1600, 900, left).left,
    );
  });

  it("shifts left on tall portrait sources too", () => {
    const left = cropRectFor(800, 1200, 0, 0.5);
    const right = cropRectFor(800, 1200, 1, 0.5);
    expect(previewPlacementFor(800, 1200, left).left).toBe("0%");
    expect(previewPlacementFor(800, 1200, right).left).not.toBe("0%");
  });
});

describe("HeadshotEditor", () => {
  it("opens crop controls and submits source plus crop positions", async () => {
    const user = userEvent.setup({ delay: null });
    const onUpload = vi.fn();
    if (!URL.createObjectURL) {
      Object.defineProperty(URL, "createObjectURL", {
        configurable: true,
        value: () => "blob:headshot",
      });
    }
    if (!URL.revokeObjectURL) {
      Object.defineProperty(URL, "revokeObjectURL", {
        configurable: true,
        value: () => undefined,
      });
    }
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:headshot");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    render(
      <HeadshotEditor name="Test Sangat" onUpload={onUpload}>
        <span>Open photo</span>
      </HeadshotEditor>,
    );

    await user.click(
      screen.getByRole("button", { name: "Change photo for Test Sangat" }),
    );
    const input = screen.getByLabelText("Choose headshot");
    await user.upload(
      input,
      new File(["source"], "source.png", { type: "image/png" }),
    );
    expect(document.querySelector('[role="dialog"]')).toBeInTheDocument();

    const preview = screen.getByAltText("Headshot preview");
    Object.defineProperty(preview, "naturalWidth", { value: 1600 });
    Object.defineProperty(preview, "naturalHeight", { value: 1200 });
    fireEvent.load(preview);

    const horizontal = screen.getByLabelText("Horizontal position");
    expect(horizontal).not.toBeDisabled();
    fireEvent.change(horizontal, { target: { value: "0" } });
    expect(preview.style.left).toBe("0%");
    fireEvent.change(horizontal, { target: { value: "1" } });
    expect(preview.style.left).not.toBe("0%");
    fireEvent.change(horizontal, { target: { value: "0.5" } });

    await user.click(screen.getByText("Use this crop"));

    await waitFor(() => expect(onUpload).toHaveBeenCalledOnce());
    const uploaded = onUpload.mock.calls[0][0] as {
      file: File;
      x: number;
      y: number;
      width: number;
      height: number;
    };
    expect(uploaded.file.name).toBe("source.png");
    expect(uploaded.x).toBeCloseTo(0.224);
    expect(uploaded.y).toBeCloseTo(0.04);
    expect(uploaded.width).toBeCloseTo(0.552);
    expect(uploaded.height).toBeCloseTo(0.92);
  });
});
