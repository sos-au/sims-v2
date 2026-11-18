import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { NoPhotoNote, SevadarPhoto, usePhoto } from "./sevadar-photo";

afterEach(cleanup);

function Photo({ url }: { url: string | null }) {
  const photo = usePhoto(url);
  return <SevadarPhoto photo={photo} size="choice" />;
}

function Row({ url }: { url: string | null }) {
  const photo = usePhoto(url);
  return (
    <button type="button">
      <SevadarPhoto photo={photo} size="listed" />
      <span>SVD-MEL-000001 · Rajesh Kumar</span>
      <NoPhotoNote photo={photo} />
    </button>
  );
}

const URL_A = "/api/v1/files/f-1?variant=thumbnail";

describe("SevadarPhoto", () => {
  it("shows the no-photo frame, without initials, when there is no photo", () => {
    const { container } = render(<Photo url={null} />);
    const photo = container.querySelector(".import-photo")!;
    expect(photo).toHaveClass("import-photo--empty");
    expect(photo).toHaveTextContent(/^No photo$/);
    expect(photo).not.toHaveTextContent("RK");
    expect(photo.querySelector("img")).toBeNull();
    expect(photo).toHaveAttribute("aria-hidden", "true");
  });

  it("shows the same frame when the photo fails to load", () => {
    const { container } = render(<Photo url={URL_A} />);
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
    const { container, rerender } = render(<Row url={null} />);
    expect(container.querySelector(".sr-only")).toHaveTextContent("(no photo)");
    rerender(<Row url={URL_A} />);
    expect(container.querySelector(".sr-only")).toBeNull();
  });

  it("announces no photo after a failed load, with the name first", () => {
    const { container } = render(<Row url={URL_A} />);
    const button = screen.getByRole("button");
    expect(button).toHaveAccessibleName("SVD-MEL-000001 · Rajesh Kumar");

    fireEvent.error(container.querySelector("img")!);

    expect(button).toHaveAccessibleName(/^SVD-MEL-000001 · Rajesh Kumar/);
    expect(button).toHaveAccessibleName(/\(no photo\)$/);
  });

  it("shows the photo again on a later card after an earlier one failed", () => {
    const first = render(<Photo url={URL_A} />);
    fireEvent.error(first.container.querySelector("img")!);
    expect(first.container.querySelector("img")).toBeNull();
    first.unmount();

    const second = render(<Photo url={URL_A} />);

    expect(second.container.querySelector("img")).toBeInTheDocument();
  });

  it("tries a new photo URL after the old one failed", () => {
    const { container, rerender } = render(<Photo url={URL_A} />);
    fireEvent.error(container.querySelector("img")!);
    expect(container.querySelector("img")).toBeNull();

    rerender(<Photo url="/api/v1/files/f-2?variant=thumbnail" />);

    expect(container.querySelector("img")).toBeInTheDocument();
  });
});
