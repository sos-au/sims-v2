import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { NoPhotoNote, SevadarPhoto } from "./sevadar-photo";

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
    expect(photo).toHaveAttribute("aria-hidden", "true");
  });

  it("shows the same frame when the photo fails to load", () => {
    const { container } = render(
      <SevadarPhoto
        photoUrl="/api/v1/files/f-1x?variant=thumbnail"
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

  it("adds a visually hidden note only when there is no photo", () => {
    const { container, rerender } = render(<NoPhotoNote photoUrl={null} />);
    expect(container.querySelector(".sr-only")).toHaveTextContent("(no photo)");
    rerender(<NoPhotoNote photoUrl="/api/v1/files/f-ok?variant=thumbnail" />);
    expect(container).toBeEmptyDOMElement();
  });
  it("announces no photo after a failed load, with the name first", () => {
    const url = "/api/v1/files/f-broken?variant=thumbnail";
    const { container } = render(
      <button type="button">
        <SevadarPhoto photoUrl={url} size="listed" />
        <span>SVD-MEL-000001 · Rajesh Kumar</span>
        <NoPhotoNote photoUrl={url} />
      </button>,
    );
    const button = screen.getByRole("button");
    expect(button).toHaveAccessibleName("SVD-MEL-000001 · Rajesh Kumar");

    fireEvent.error(container.querySelector("img")!);

    expect(button).toHaveAccessibleName(/^SVD-MEL-000001 · Rajesh Kumar/);
    expect(button).toHaveAccessibleName(/\(no photo\)$/);
  });
});
