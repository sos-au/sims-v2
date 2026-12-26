"use client";

/**
 * Download final rotations — Dialog listing each Satsang area with its own
 * download button (a single-sheet xlsx for just that area, to send straight
 * to its coordinator) + a footer button for the full combined workbook
 * (Heads & 2ICs, one sheet per area, and the flat All Allocations list).
 */
import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { Icon } from "@/components/icon";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import {
  downloadFinalRotations,
  downloadFinalRotationsZip,
} from "@/lib/rotation-api";
import { feedback } from "@/lib/feedback";

type DownloadState = "idle" | "loading" | "done";

export function FinalRotationsModal({
  open,
  onOpenChange,
  cycleId,
  cycleYear,
  cycleName,
  areaNames,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  cycleId: string;
  cycleYear: number | null;
  cycleName?: string;
  areaNames: string[];
}) {
  // Keyed by area name; the whole-cycle button uses the '__all__' key.
  const [state, setState] = React.useState<Record<string, DownloadState>>({});

  const run = React.useCallback(
    async (key: string, label: string, area?: string) => {
      setState((s) => ({ ...s, [key]: "loading" }));
      try {
        await downloadFinalRotations(
          cycleId,
          area,
          area ? area : cycleName,
          cycleYear,
        );
        setState((s) => ({ ...s, [key]: "done" }));
        feedback.success(`Downloaded ${label}`);
      } catch (error: unknown) {
        setState((s) => ({ ...s, [key]: "idle" }));
        feedback.errorFrom(error, {
          title: `Could not download ${label}`,
          description: "Try again.",
        });
      }
    },
    [cycleId, cycleName, cycleYear],
  );

  // The combined workbook plus every area's own file, bundled into one zip —
  // a single download instead of firing N downloads (which most browsers block
  // past a handful anyway).
  const runAll = React.useCallback(async () => {
    setState((s) => ({ ...s, __all__: "loading" }));
    try {
      await downloadFinalRotationsZip(cycleId, areaNames, cycleName, cycleYear);
      setState((s) => ({ ...s, __all__: "done" }));
      feedback.success(
        `Downloaded the combined workbook + all ${areaNames.length} area files`,
      );
    } catch (error: unknown) {
      setState((s) => ({ ...s, __all__: "idle" }));
      feedback.errorFrom(error, {
        title: "Could not download the zip",
        description: "Try again.",
      });
    }
  }, [cycleId, cycleName, cycleYear, areaNames]);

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
                Download final rotations
              </h2>
              <div className="sec-sub" style={{ marginTop: 3 }}>
                One colour-coded Excel file per area, or the full workbook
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
            Each area&apos;s file has just that area&apos;s final team —
            download and send straight to its coordinator instead of the whole
            workbook.
          </p>
          <div className="col" style={{ gap: 8 }}>
            {areaNames.map((name) => {
              const st = state[name] ?? "idle";
              return (
                <div
                  key={name}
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
                      {name}
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      final_rotation_{name.replace(/[^a-z0-9]+/gi, "_")}_
                      {cycleYear ?? "year"}.xlsx
                    </div>
                  </div>
                  <button
                    className={
                      "btn btn-sm " + (st === "done" ? "btn-soft" : "btn-ghost")
                    }
                    disabled={st === "loading"}
                    onClick={() => run(name, `${name}'s final rotation`, name)}
                  >
                    {st === "loading" ? (
                      <>Downloading…</>
                    ) : st === "done" ? (
                      <>
                        <Icon name="check" /> Downloaded
                      </>
                    ) : (
                      <>
                        <Icon name="download" /> Download
                      </>
                    )}
                  </button>
                </div>
              );
            })}
            {areaNames.length === 0 && (
              <div
                className="faint"
                style={{
                  fontSize: 12.5,
                  textAlign: "center",
                  padding: "16px 0",
                }}
              >
                No areas to show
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
            onClick={runAll}
          >
            {state["__all__"] === "loading" ? (
              <>Downloading…</>
            ) : (
              <>
                <Icon name="download" /> Download everything as one zip
                (combined + all {areaNames.length} areas)
              </>
            )}
          </SimsActionButton>
        </div>
      </DialogContent>
    </Dialog>
  );
}
