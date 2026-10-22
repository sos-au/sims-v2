"use client";

import * as React from "react";

/**
 * SQL editor block: line-number gutter + mono textarea (Field Sheet spec).
 * ⌘/Ctrl+Enter runs. The textarea auto-grows with its content (min 10 lines)
 * and scrolls horizontally; the gutter scrolls with it.
 */
export function SqlEditor({
  value,
  onChange,
  onRun,
  minLines = 10,
  autoFocus = false,
  ariaLabel = "SQL query",
}: {
  value: string;
  onChange: (value: string) => void;
  onRun?: () => void;
  minLines?: number;
  autoFocus?: boolean;
  ariaLabel?: string;
}) {
  const gutterRef = React.useRef<HTMLPreElement>(null);
  const lineCount = Math.max(value.split("\n").length, minLines);
  const height = lineCount * 20 + 26;
  const numbers = Array.from({ length: lineCount }, (_, i) => i + 1).join("\n");

  return (
    <div className="rpt-sql">
      <pre
        ref={gutterRef}
        className="rpt-sql-gutter"
        style={{ height }}
        aria-hidden="true"
      >
        {numbers}
      </pre>
      <textarea
        className="rpt-sql-textarea"
        style={{ height }}
        value={value}
        wrap="off"
        spellCheck={false}
        autoFocus={autoFocus}
        aria-label={ariaLabel}
        onChange={(e) => onChange(e.target.value)}
        onScroll={(e) => {
          if (gutterRef.current)
            gutterRef.current.scrollTop = e.currentTarget.scrollTop;
        }}
        onKeyDown={(e) => {
          if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
            e.preventDefault();
            onRun?.();
          }
        }}
      />
    </div>
  );
}
