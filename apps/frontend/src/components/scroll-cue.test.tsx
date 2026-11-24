import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ScrollCue } from "./scroll-cue";

afterEach(cleanup);

function sizeRegion(region: HTMLElement, scrollWidth: number) {
  Object.defineProperty(region, "clientWidth", {
    configurable: true,
    value: 360,
  });
  Object.defineProperty(region, "scrollWidth", {
    configurable: true,
    value: scrollWidth,
  });
}

/** The viewport scrolls; the frame around it carries the edge state. */
function renderCue() {
  render(
    <ScrollCue>
      <table aria-label="Cards" />
    </ScrollCue>,
  );
  const table = screen.getByRole("table", { name: "Cards" });
  const region = table.parentElement as HTMLElement;
  const cue = region.parentElement as HTMLElement;
  return { region, cue };
}

describe("ScrollCue", () => {
  it("marks the edge that has more columns past it", () => {
    const { region, cue } = renderCue();
    expect(region).toHaveClass("scroll-cue__viewport");
    expect(cue).toHaveClass("scroll-cue");
    sizeRegion(region, 640);

    act(() => {
      fireEvent.scroll(region);
    });
    expect(cue).toHaveAttribute("data-more-end", "true");
    expect(cue).not.toHaveAttribute("data-more-start");

    act(() => {
      region.scrollLeft = 140;
      fireEvent.scroll(region);
    });
    expect(cue).toHaveAttribute("data-more-start", "true");
    expect(cue).toHaveAttribute("data-more-end", "true");

    act(() => {
      region.scrollLeft = 280;
      fireEvent.scroll(region);
    });
    expect(cue).toHaveAttribute("data-more-start", "true");
    expect(cue).not.toHaveAttribute("data-more-end");
  });

  it("shows no cue when everything fits", () => {
    const { region, cue } = renderCue();
    sizeRegion(region, 360);
    act(() => {
      fireEvent.scroll(region);
    });
    expect(cue).not.toHaveAttribute("data-more-start");
    expect(cue).not.toHaveAttribute("data-more-end");
  });
});
