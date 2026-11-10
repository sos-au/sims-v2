import * as React from "react";
import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useActiveTabInView } from "./use-active-tab-in-view";

const scrollIntoView = vi.fn();
const original = Element.prototype.scrollIntoView;

function Strip({ active, ready = true }: { active: string; ready?: boolean }) {
  const listRef = React.useRef<HTMLDivElement>(null);
  useActiveTabInView(listRef, ready ? active : null);
  if (!ready) return <p>Loading</p>;
  return (
    <div ref={listRef} role="tablist">
      {["Overview", "Documents", "ID Card"].map((name) => (
        <button
          key={name}
          type="button"
          role="tab"
          aria-selected={name === active}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

function scrolledTabs() {
  return scrollIntoView.mock.contexts.map(
    (tab) => (tab as HTMLElement).textContent,
  );
}

describe("useActiveTabInView", () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = scrollIntoView;
  });
  afterEach(() => {
    cleanup();
    scrollIntoView.mockReset();
    Element.prototype.scrollIntoView = original;
  });

  it("brings the selected tab into view when the list first shows", () => {
    render(<Strip active="ID Card" />);
    expect(scrolledTabs()).toEqual(["ID Card"]);
    expect(scrollIntoView).toHaveBeenCalledWith({
      block: "nearest",
      inline: "nearest",
    });
  });

  it("waits until the tab list is shown", () => {
    const { rerender } = render(<Strip active="ID Card" ready={false} />);
    expect(scrollIntoView).not.toHaveBeenCalled();
    rerender(<Strip active="ID Card" />);
    expect(scrolledTabs()).toEqual(["ID Card"]);
  });

  it("follows a change of tab", () => {
    const { rerender } = render(<Strip active="ID Card" />);
    rerender(<Strip active="Overview" />);
    expect(scrolledTabs()).toEqual(["ID Card", "Overview"]);
  });
});
