"use client";

/**
 * Finish (close) an active seva — a small confirm Dialog with an end-date
 * picker and an optional comment. Confirms => PATCH {status: 'CLOSED',
 * end_date, comments}. The list refreshes via the mutation's query invalidation.
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { inputStyle } from "@/components/primitives";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { useUpdateSeva } from "@/lib/seva-api";
import type { SevaRecord } from "@/lib/api-types";
import { useCentre } from "@/components/centre-context";
import { getTodayIsoDate } from "@/lib/utils";

function todayISO(timeZone?: string): string {
  return getTodayIsoDate(timeZone);
}

/** Mirrors COMMENTS_MAX_LENGTH in app/services/seva_service.py. */
const COMMENTS_MAX_LENGTH = 500;

function errorDetail(error: unknown, fallback: string): string {
  if (typeof error !== "object" || error === null || !("response" in error)) {
    return fallback;
  }
  const response = error.response;
  if (
    typeof response !== "object" ||
    response === null ||
    !("data" in response)
  ) {
    return fallback;
  }
  const data = response.data;
  if (typeof data !== "object" || data === null || !("detail" in data)) {
    return fallback;
  }
  return typeof data.detail === "string" ? data.detail : fallback;
}

export function FinishSevaDialog({
  open,
  onOpenChange,
  sevadarId,
  seva,
  timeZone,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  sevadarId: string;
  seva: SevaRecord | null;
  timeZone?: string;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <FinishSevaDialogBody
          onOpenChange={onOpenChange}
          sevadarId={sevadarId}
          seva={seva}
          timeZone={timeZone}
        />
      )}
    </Dialog>
  );
}

function FinishSevaDialogBody({
  onOpenChange,
  sevadarId,
  seva,
  timeZone,
}: {
  onOpenChange: (v: boolean) => void;
  sevadarId: string;
  seva: SevaRecord | null;
  timeZone?: string;
}) {
  const { centre } = useCentre();
  const update = useUpdateSeva(sevadarId);
  const today = todayISO(timeZone ?? centre?.timezone);
  const [endDate, setEndDate] = React.useState(() => today);
  const [dateTouched, setDateTouched] = React.useState(false);
  const [comments, setComments] = React.useState(seva?.comments ?? "");
  const effectiveEndDate = dateTouched ? endDate : today;

  const areaLabel = seva
    ? [seva.category, seva.sub_area ?? seva.area].filter(Boolean).join(" · ") ||
      "this seva"
    : "this seva";

  const onConfirm = () => {
    if (!seva) return;
    if (!effectiveEndDate) {
      toast.error("End date is required");
      return;
    }
    if (seva.start_date && effectiveEndDate < seva.start_date) {
      toast.error("End date must be on or after start date");
      return;
    }
    update.mutate(
      {
        sevaId: seva.id,
        body: {
          status: "CLOSED",
          end_date: effectiveEndDate,
          comments: comments.trim() || null,
        },
      },
      {
        onSuccess: () => {
          toast.success("Seva finished");
          onOpenChange(false);
        },
        onError: (error) =>
          toast.error(errorDetail(error, "Could not finish the seva")),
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
            value={effectiveEndDate}
            min={seva?.start_date ?? undefined}
            required
            onChange={(e) => {
              setDateTouched(true);
              setEndDate(e.target.value);
            }}
          />
        </label>

        <label className="col" style={{ gap: 6, marginTop: 14 }}>
          <span
            style={{
              fontSize: 12.5,
              fontWeight: 700,
              color: "var(--ink-soft)",
            }}
          >
            Comments
          </span>
          <textarea
            aria-label="Comments"
            style={{ ...inputStyle, minHeight: 72, resize: "vertical" }}
            value={comments}
            maxLength={COMMENTS_MAX_LENGTH}
            placeholder="Optional note about why this seva is closing"
            onChange={(e) => setComments(e.target.value)}
          />
          <span
            className="muted"
            aria-hidden="true"
            style={{
              fontSize: 12,
              color: "var(--ink-soft)",
              alignSelf: "flex-end",
            }}
          >
            {comments.length}/{COMMENTS_MAX_LENGTH}
          </span>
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
