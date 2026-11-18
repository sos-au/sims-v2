import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SevadarPhoto } from "./sevadar-photo";

afterEach(cleanup);

describe("SevadarPhoto", () => {
  it("shows the no-photo frame, without initials, when there is no photo", () => {
    const { container } = render(
      <SevadarPhoto photoUrl={null} size="choice" />,
    );
    const photo = container.querySelector(".import-photo")!;
    expect(photo).toHaveClass("import-photo--empty");
    expect(photo).toHaveTextContent(/^No photo$/);
    expect(photo).not.toHaveTextContent("RK");
    expect(photo.querySelector("img")).toBeNull();
    expect(photo).not.toHaveAttribute("aria-hidden");
    expect(photo.querySelectorAll("[aria-label], [role]")).toHaveLength(0);
  });

  it("shows the same frame when the photo fails to load", () => {
    const { container } = render(
      <SevadarPhoto
        photoUrl="/api/v1/files/f-1?variant=thumbnail"
        size="choice"
      />,
    );
    const photo = container.querySelector(".import-photo")!;
    const img = photo.querySelector("img")!;
    expect(img).toBeInTheDocument();
    expect(photo).toHaveAttribute("aria-hidden", "true");
    expect(photo).not.toHaveTextContent("No photo");

    fireEvent.error(img);

    expect(photo.querySelector("img")).toBeNull();
    expect(photo).toHaveClass("import-photo--empty");
    expect(photo).toHaveTextContent(/^No photo$/);
    expect(photo).not.toHaveTextContent("RK");
  });
});
