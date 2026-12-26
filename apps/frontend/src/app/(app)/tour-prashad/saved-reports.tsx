import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { ActionButton as Button } from "@/components/ui/material-controls";
import api from "@/lib/api";
import {
  initialReport,
  type SavedReport,
  type ReportConfig,
} from "./report-data";
import { errorText } from "./shared";
import styles from "./prashad.module.css";

export type SavedReportProps = {
  saved: SavedReport[];
  url: string;
  archived: boolean;
  config: ReportConfig;
  onChange: (value: ReportConfig) => void;
  refresh: () => Promise<unknown>;
};

type Action = "new" | "update" | "delete";
const titles = {
  new: "Save new report",
  update: "Update report",
  delete: "Delete report",
};

export function SavedReports({
  saved,
  url,
  archived,
  config,
  onChange,
  refresh,
}: SavedReportProps) {
  const [current, setCurrent] = useState<SavedReport | null>(null);
  const [action, setAction] = useState<Action | null>(null);
  const [name, setName] = useState("");
  const [notice, setNotice] = useState("");
  const latest = saved.find((r) => r.id === current?.id);
  const stale = !!current && current.version !== latest?.version;
  const dirty =
    current &&
    Object.keys(config).some(
      (k) =>
        config[k as keyof ReportConfig] !==
        current.settings[k as keyof ReportConfig],
    );
  function open(report: SavedReport | null) {
    setCurrent(report);
    onChange(report?.settings ?? initialReport);
    setNotice("");
  }
  const save = useMutation({
    mutationFn: async (mode: Action) => {
      if (mode === "delete" && current) {
        await api.delete(url + "/reports/" + current.id, {
          params: { version: current.version },
        });
        return null;
      }
      return (
        await api.post<SavedReport>(url + "/reports", {
          ...(mode === "update" && current
            ? { id: current.id, version: current.version }
            : {}),
          name: name.trim(),
          settings: config,
        })
      ).data;
    },
    onSuccess: async (report) => {
      await refresh();
      open(report);
      setAction(null);
      setNotice(
        report ? "Report saved for event planners." : "Report deleted.",
      );
    },
    onError: () => void refresh(),
  });
  function edit(mode: Action) {
    save.reset();
    setName(mode === "new" ? "" : (current?.name ?? ""));
    setAction(mode);
  }
  return (
    <>
      <div className={styles.reportHeading}>
        <h2>Report builder</h2>
        <Button className="btn btn-soft" onClick={() => open(null)}>
          New report
        </Button>
        {!archived && current && (
          <>
            <Button
              className="btn btn-soft"
              disabled={stale}
              onClick={() => edit("delete")}
            >
              Delete
            </Button>
            <Button
              className="btn btn-outline"
              disabled={stale}
              onClick={() => edit("update")}
            >
              Update report
            </Button>
          </>
        )}
        {!archived && (
          <Button className="btn btn-primary" onClick={() => edit("new")}>
            {current ? "Save as new" : "Save report"}
          </Button>
        )}
      </div>
      {saved.length > 0 && (
        <div
          className={styles.actions}
          role="group"
          aria-label="Shared reports"
        >
          <strong>Saved reports</strong>
          {saved.map((report) => (
            <Button
              key={report.id}
              aria-pressed={report.id === current?.id}
              className={
                report.id === current?.id ? "btn btn-soft" : "btn btn-outline"
              }
              onClick={() => open(report)}
            >
              {report.name}
            </Button>
          ))}
        </div>
      )}
      <small>
        Shared with all planners for this event. Reports use live roster data
        and respect each planner’s access.
      </small>
      {stale ? (
        <p role="alert">
          This report changed or was deleted. Reopen a saved report or save a
          new one.
        </p>
      ) : dirty ? (
        <small>Unsaved changes to {current.name}</small>
      ) : (
        notice && <small role="status">{notice}</small>
      )}
      {action && (
        <Dialog
          open
          onOpenChange={(isOpen) => {
            if (!isOpen && !save.isPending) setAction(null);
          }}
        >
          <DialogContent className={styles.modal}>
            <DialogTitle>{titles[action]}</DialogTitle>
            <form
              className={styles.form}
              onSubmit={(e) => {
                e.preventDefault();
                if (!save.isPending && name.trim()) save.mutate(action);
              }}
            >
              {action === "delete" ? (
                <p>
                  Delete “{current?.name}” for all planners of this event?
                  Registrations won’t change.
                </p>
              ) : (
                <>
                  <label>
                    Report name
                    <input
                      required
                      maxLength={80}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </label>
                  <small>
                    {action === "update"
                      ? "This replaces the shared report. "
                      : ""}
                    All event planners can see this name and the report
                    settings. Name searches are not saved.
                  </small>
                </>
              )}
              {save.isError && <p role="alert">{errorText(save.error)}</p>}
              <div className={styles.actions}>
                <Button
                  type="button"
                  disabled={save.isPending}
                  onClick={() => setAction(null)}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  className={
                    action === "delete" ? "btn btn-danger" : "btn btn-primary"
                  }
                  disabled={!name.trim() || save.isPending}
                >
                  {titles[action]}
                </Button>
              </div>
            </form>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
