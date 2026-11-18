import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SevadarPhoto } from "./sevadar-photo";

afterEach(cleanup);

describe("SevadarPhoto", () => {
  it("falls back to the initials when the photo fails to load", () => {
    const { container } = render(
      <SevadarPhoto
        name="Rajesh Kumar"
        photoUrl="/api/v1/files/f-1?variant=thumbnail"
        size="choice"
      />,
    );
    const photo = container.querySelector(".import-photo")!;
    const img = photo.querySelector("img")!;
    expect(img).toBeInTheDocument();
    expect(photo).not.toHaveTextContent("RK");

    fireEvent.error(img);

    expect(photo.querySelector("img")).toBeNull();
    expect(photo).toHaveTextContent("RK");
  });
});
