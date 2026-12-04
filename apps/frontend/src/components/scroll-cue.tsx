"use client";

/**
 * A sideways scroll area for a wide table. A soft shade shows on the edge with
 * more columns past it, so a phone user can see the table goes on (globals.css).
 */
import * as React from "react";

type Edges = { start: boolean; end: boolean };

// Rounding on zoomed screens can leave a fraction of a pixel to scroll.
const SLACK_PX = 1;

function readEdges(node: HTMLElement): Edges {
  const room = node.scrollWidth - node.clientWidth;
  return {
    start: node.scrollLeft > SLACK_PX,
    end: node.scrollLeft < room - SLACK_PX,
  };
}

export function ScrollCue({ children }: { children: React.ReactNode }) {
  const ref = React.useRef<HTMLDivElement>(null);
  const [edges, setEdges] = React.useState<Edges>({ start: false, end: false });

  React.useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const update = () => {
      const next = readEdges(node);
      setEdges((prev) =>
        prev.start === next.start && prev.end === next.end ? prev : next,
      );
    };
    update();
    node.addEventListener("scroll", update, { passive: true });
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(node);
    if (node.firstElementChild) observer?.observe(node.firstElementChild);
    return () => {
      node.removeEventListener("scroll", update);
      observer?.disconnect();
    };
  }, []);

  return (
    <div
      className="scroll-cue"
      data-more-start={edges.start ? "true" : undefined}
      data-more-end={edges.end ? "true" : undefined}
    >
      <div ref={ref} className="scroll-cue__viewport">
        {children}
      </div>
    </div>
  );
}
