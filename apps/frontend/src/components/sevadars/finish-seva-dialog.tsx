"use client";

/**
 * Finish (close) an active seva — a small confirm Dialog with an end-date
 * picker. Confirms => PATCH {status: 'CLOSED', end_date}. The list refreshes
 * via the mutation's query invalidation.
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { inputStyle } from "@/components/primitives";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { useUpdateSeva } from "@/lib/seva-api";
import type { SevaRecord } from "@/lib/api-types";

function todayISO(): string {
  return new Date().toISOString().slice(0, 10);
}

export function FinishSevaDialog({
  open,
  onOpenChange,
  sevadarId,
  seva,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  sevadarId: string;
  seva: SevaRecord | null;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <FinishSevaDialogBody
          onOpenChange={onOpenChange}
          sevadarId={sevadarId}
          seva={seva}
        />
      )}
    </Dialog>
  );
}

function FinishSevaDialogBody({
  onOpenChange,
  sevadarId,
  seva,
}: {
  onOpenChange: (v: boolean) => void;
  sevadarId: string;
  seva: SevaRecord | null;
}) {
  const update = useUpdateSeva(sevadarId);
  const [endDate, setEndDate] = React.useState(todayISO());

  const areaLabel = seva
    ? [seva.category, seva.sub_area ?? seva.area].filter(Boolean).join(" · ") ||
      "this seva"
    : "this seva";

  const onConfirm = () => {
    if (!seva) return;
    update.mutate(
      {
        sevaId: seva.id,
        body: { status: "CLOSED", end_date: endDate || todayISO() },
      },
      {
        onSuccess: () => {
          toast.success("Seva finished");
          onOpenChange(false);
        },
        onError: (e) =>
          toast.error(
            (e as { response?: { data?: { detail?: string } } })?.response?.data
              ?.detail ?? "Could not finish the seva",
          ),
      },
    );
  };

  return (
    <DialogContent
      showCloseButton={false}
      className="p-0 sm:max-w-[440px] overflow-hidden gap-0"
    >
      <div
        className="card-pad"
        style={{ borderBottom: "1px solid var(--line)" }}
      >
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div>
            <h2 className="sec" style={{ fontSize: 17 }}>
              Finish seva
            </h2>
            <div className="sec-sub" style={{ marginTop: 3 }}>
              Close this active seva and set its end date
            </div>
          </div>
          <button
            className="icon-btn"
            onClick={() => onOpenChange(false)}
            aria-label="Close"
          >
            <Icon name="x" />
          </button>
        </div>
      </div>

      <div className="card-pad">
        <p
          className="muted"
          style={{ fontSize: 13.5, margin: "0 0 14px", lineHeight: 1.55 }}
        >
          Marking <strong style={{ color: "var(--ink)" }}>{areaLabel}</strong>{" "}
          as closed. It will move to past seva in the history.
        </p>
        <label className="col" style={{ gap: 6 }}>
          <span
            style={{
              fontSize: 12.5,
              fontWeight: 700,
              color: "var(--ink-soft)",
            }}
          >
            End date
          </span>
          <input
            style={inputStyle}
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
          />
        </label>
      </div>

      <div className="card-pad" style={{ borderTop: "1px solid var(--line)" }}>
        <div className="row" style={{ justifyContent: "flex-end", gap: 10 }}>
          <button
            className="btn btn-ghost"
            onClick={() => onOpenChange(false)}
            disabled={update.isPending}
          >
            Cancel
          </button>
          <button
            className="btn btn-primary"
            onClick={onConfirm}
            disabled={update.isPending}
          >
            <Icon name="check" />{" "}
            {update.isPending ? "Finishing…" : "Finish seva"}
          </button>
        </div>
      </div>
    </DialogContent>
  );
}
