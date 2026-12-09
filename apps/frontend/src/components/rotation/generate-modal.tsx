"use client";

/**
 * Generate feedback forms — Dialog listing each Satsang area with a download
 * button + "generate all". Each per-area button downloads that area's pre-filled
 * Excel form (via `seva_area_id`); the footer button downloads the whole-cycle
 * form. Areas come from the cycle's proposals (distinct current sub-areas).
 */
import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { Icon } from "@/components/icon";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { downloadFeedbackForm } from "@/lib/rotation-api";
import type { AreaOption } from "@/lib/areas-api";
import { feedback } from "@/lib/feedback";

type DownloadState = "idle" | "loading" | "done";

export function GenerateModal({
  open,
  onOpenChange,
  cycleId,
  cycleYear,
  areas,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  cycleId: string;
  cycleYear: number | null;
  areas: AreaOption[];
}) {
  // Keyed by area id; the whole-cycle button uses the '__all__' key.
  const [state, setState] = React.useState<Record<string, DownloadState>>({});

  const run = React.useCallback(
    async (key: string, name: string, sevaAreaId?: string) => {
      setState((s) => ({ ...s, [key]: "loading" }));
      try {
        await downloadFeedbackForm(cycleId, sevaAreaId, name, cycleYear);
        setState((s) => ({ ...s, [key]: "done" }));
        feedback.success(`Downloaded ${name} form`);
      } catch (error: unknown) {
        setState((s) => ({ ...s, [key]: "idle" }));
        feedback.errorFrom(error, {
          title: `Could not download ${name} form`,
          description: "Try again.",
        });
      }
    },
    [cycleId, cycleYear],
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        showCloseButton={false}
        className="p-0 sm:max-w-[560px] overflow-hidden gap-0"
      >
        <div
          className="card-pad"
          style={{ borderBottom: "1px solid var(--line)" }}
        >
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div>
              <h2 className="sec" style={{ fontSize: 17 }}>
                Generate lead feedback forms
              </h2>
              <div className="sec-sub" style={{ marginTop: 3 }}>
                One pre-filled Excel form per Satsang area
              </div>
            </div>
            <button className="icon-btn" onClick={() => onOpenChange(false)}>
              <Icon name="x" />
            </button>
          </div>
        </div>
        <div
          className="card-pad"
          style={{ maxHeight: "60vh", overflowY: "auto" }}
        >
          <p
            className="muted"
            style={{ fontSize: 13.5, margin: "0 0 14px", lineHeight: 1.55 }}
          >
            Each form is pre-filled with the area&apos;s current sevadars and
            the six rating criteria. Download and send to the relevant team
            lead.
          </p>
          <div className="col" style={{ gap: 8 }}>
            {areas.map((a) => {
              const st = state[a.id] ?? "idle";
              return (
                <div
                  key={a.id}
                  className="row"
                  style={{
                    gap: 12,
                    padding: "11px 14px",
                    border: "1px solid var(--line)",
                    borderRadius: 10,
                    background: "var(--surface-2)",
                  }}
                >
                  <span
                    style={{
                      width: 34,
                      height: 34,
                      borderRadius: 9,
                      background: "oklch(0.95 0.04 158)",
                      color: "var(--ok)",
                      display: "grid",
                      placeItems: "center",
                    }}
                  >
                    <Icon name="reports" />
                  </span>
                  <div className="grow" style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                      {a.name}
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      feedback_{a.name.replace(/[^a-z0-9]+/gi, "_")}_
                      {cycleYear ?? "year"}.xlsx
                    </div>
                  </div>
                  <button
                    className={
                      "btn btn-sm " + (st === "done" ? "btn-soft" : "btn-ghost")
                    }
                    disabled={st === "loading"}
                    onClick={() => run(a.id, a.name, a.id)}
                  >
                    {st === "loading" ? (
                      <>Downloading…</>
                    ) : st === "done" ? (
                      <>
                        <Icon name="check" /> Downloaded
                      </>
                    ) : (
                      <>
                        <Icon name="download" /> Generate
                      </>
                    )}
                  </button>
                </div>
              );
            })}
            {areas.length === 0 && (
              <div
                className="faint"
                style={{
                  fontSize: 12.5,
                  textAlign: "center",
                  padding: "16px 0",
                }}
              >
                No areas with current sevadars
              </div>
            )}
          </div>
        </div>
        <div
          className="card-pad"
          style={{ borderTop: "1px solid var(--line)" }}
        >
          <SimsActionButton
            className="btn btn-primary"
            style={{ width: "100%" }}
            disabled={state["__all__"] === "loading"}
            onClick={() => run("__all__", "all areas", undefined)}
          >
            {state["__all__"] === "loading" ? (
              <>Downloading…</>
            ) : (
              <>
                <Icon name="download" /> Generate all {areas.length} forms
              </>
            )}
          </SimsActionButton>
        </div>
      </DialogContent>
    </Dialog>
  );
}
