import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { cropRectFor, HeadshotEditor } from "./headshot-editor";

describe("cropRectFor", () => {
  it("keeps the canonical 4:5 crop inside a wide source", () => {
    expect(cropRectFor(1600, 900, 0.5, 0.5)).toEqual({
      x: 440,
      y: 0,
      width: 720,
      height: 900,
    });
  });

  it("clamps crop positions", () => {
    expect(cropRectFor(800, 1200, -1, 2)).toEqual({
      x: 0,
      y: 200,
      width: 800,
      height: 1000,
    });
  });
});

describe("HeadshotEditor", () => {
  it("opens crop controls and submits source plus crop positions", async () => {
    const user = userEvent.setup();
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
    expect(uploaded.x).toBe(0.2);
    expect(uploaded.y).toBe(0);
    expect(uploaded.width).toBe(0.6);
    expect(uploaded.height).toBe(1);
  });
});
