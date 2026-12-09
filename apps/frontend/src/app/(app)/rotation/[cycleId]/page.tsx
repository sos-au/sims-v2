"use client";

/**
 * Rotation board — the planner for ONE cycle (reached from the /rotation index).
 * Kanban / Table / Split layouts; moving a card optimistically updates the
 * summary; clicking a card opens the feedback Dialog (no drawers).
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { useCentre } from "@/components/centre-context";
import { auditLogHref } from "@/lib/audit-display";
import {
  useRotationCycle,
  useProposals,
  useConfirmCycle,
  useDeleteCycle,
  useUploadFeedback,
  useFinaliseAllProposals,
} from "@/lib/rotation-api";
import { useAreaNames, type AreaOption } from "@/lib/areas-api";
import { useBulkRemoveWaitlist } from "@/lib/waitlist-api";
import { computeStats, SummaryBar } from "@/components/rotation/summary-bar";
import { Kanban, TableView, SplitView } from "@/components/rotation/board";
import { FeedbackPanel } from "@/components/rotation/feedback-dialog";
import { GenerateModal } from "@/components/rotation/generate-modal";
import { FinalRotationsModal } from "@/components/rotation/final-rotations-modal";
import { WaitlistIntakeModal } from "@/components/rotation/waitlist-intake-modal";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { feedback } from "@/lib/feedback";
import { normalizeApiError } from "@/lib/api-error";
import type { RotationProposal } from "@/lib/api-types";
import { formatDisplayDate } from "@/lib/utils";

type Layout = "kanban" | "table" | "split";

export default function RotationBoardPage() {
  const params = useParams<{ cycleId: string }>();
  const cycleId = params.cycleId;
  const { centre } = useCentre();
  const { data: cycle, isLoading: cycleLoading } = useRotationCycle(cycleId);
  const { data: proposals = [], isLoading: propsLoading } =
    useProposals(cycleId);
  const areaNames = useAreaNames("Satsang", cycle?.centre_id ?? centre?.id);
  const confirmCycle = useConfirmCycle(cycleId);
  const finaliseAll = useFinaliseAllProposals(cycleId);
  const removeAllocated = useBulkRemoveWaitlist();
  const deleteCycle = useDeleteCycle();
  const uploadFeedback = useUploadFeedback(cycleId);
  const router = useRouter();
  const searchParams = useSearchParams();
  const fileInputRef = React.useRef<HTMLInputElement>(null);

  // Layout/area/leads-filter are seeded from the URL (?view=&area=&leads=) so a
  // sevadar-profile "back" link — or a bookmark/refresh — restores the exact view
  // the user had selected, not just the cycle at its default board layout.
  const [layout, setLayout] = React.useState<Layout>(() => {
    const v = searchParams.get("view");
    return v === "table" || v === "split" ? v : "kanban";
  });
  const [area, setArea] = React.useState(
    () => searchParams.get("area") || "All areas",
  );
  const [leadersOnly, setLeadersOnly] = React.useState(
    () => searchParams.get("leads") === "1",
  );
  const [newOnly, setNewOnly] = React.useState(
    () => searchParams.get("new") === "1",
  );
  const [unallocatedOnly, setUnallocatedOnly] = React.useState(
    () => searchParams.get("unallocated") === "1",
  );
  const [openId, setOpenId] = React.useState<string | null>(null);
  const [genOpen, setGenOpen] = React.useState(false);
  const [finalRotationsOpen, setFinalRotationsOpen] = React.useState(false);
  const [waitlistOpen, setWaitlistOpen] = React.useState(false);
  const [finaliseOpen, setFinaliseOpen] = React.useState(false);
  const [removeWaitlistOpen, setRemoveWaitlistOpen] = React.useState(false);
  const [deleteOpen, setDeleteOpen] = React.useState(false);

  const areas = ["All areas", ...areaNames];

  // Full path (layout/area/leads-filter as query) — the canonical URL for this view,
  // and what sevadar-profile links hand back via `?from=` so "back" restores it exactly.
  const backHref = React.useMemo(() => {
    const q = new URLSearchParams();
    if (layout !== "kanban") q.set("view", layout);
    if (area !== "All areas") q.set("area", area);
    if (leadersOnly) q.set("leads", "1");
    if (newOnly) q.set("new", "1");
    if (unallocatedOnly) q.set("unallocated", "1");
    const qs = q.toString();
    return `/rotation/${cycleId}${qs ? "?" + qs : ""}`;
  }, [layout, area, leadersOnly, newOnly, unallocatedOnly, cycleId]);

  // Mirror the current selection into the URL (replace, so it doesn't grow history).
  React.useEffect(() => {
    router.replace(backHref, { scroll: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backHref]);

  // Distinct current sub-areas across the proposals — the {id, name} list the
  // generate-forms modal downloads a per-area form for.
  const formAreas: AreaOption[] = React.useMemo(() => {
    const byId = new Map<string, string>();
    for (const p of proposals) {
      const id = p.current_seva_area_id;
      if (!id) continue;
      const name =
        p.current_area?.sub_area ?? p.current_area?.area ?? "Unavailable";
      if (!byId.has(id)) byId.set(id, name);
    }
    return [...byId.entries()]
      .map(([id, name]) => ({ id, name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [proposals]);

  const onUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow re-picking the same file
    if (!file) return;
    uploadFeedback.mutate(file, {
      onSuccess: (r) => {
        const hint =
          r.unmatched_names.length > 0
            ? ` Unmatched: ${r.unmatched_names.slice(0, 3).join(", ")}${
                r.unmatched_names.length > 3
                  ? `, +${r.unmatched_names.length - 3} more`
                  : ""
              }.`
            : "";
        feedback.success(
          `Imported feedback — ${r.matched} matched, ${r.created} new, ${r.updated} updated, ${r.unmatched} unmatched.${hint}`,
        );
      },
      onError: (error: unknown) =>
        feedback.errorFrom(error, {
          title: "Could not import feedback",
          description: "Check the workbook and try again.",
        }),
    });
  };

  // Matches the filter chips/toggles against the CURRENT field values — used
  // to (re)derive the frozen view below, not read directly for rendering.
  const freshView = proposals.filter((p) => {
    // Chips are usually a parent area name ("Parking"), but Ushering/Crowd
    // Control splits into its sub-areas ("Inside Ushering" etc.) — match
    // whichever level the chip refers to.
    const inArea =
      area === "All areas" ||
      p.proposed_area?.area === area ||
      p.proposed_area?.sub_area === area ||
      p.current_area?.area === area ||
      p.current_area?.sub_area === area;
    // "New (from waitlist)" alone (no area picked) narrows down to just the
    // waitlist arrivals; combined with a specific area it ADDS them on top —
    // e.g. "Cleaning" + "New" shows Cleaning's sevadars plus every waitlist
    // arrival, not the (usually empty) intersection of the two. "New ·
    // unallocated" behaves the same way, then narrows further to arrivals
    // with no proposed area yet.
    const included =
      newOnly || unallocatedOnly
        ? area === "All areas"
          ? p.action === "NEW"
          : inArea || p.action === "NEW"
        : inArea;
    if (!included) return false;
    // Only narrow NEW arrivals by "unallocated" — the existing team always has
    // a proposed_seva_area_id (e.g. KEEP mirrors their current area), so this
    // must not filter them out too.
    if (unallocatedOnly && p.action === "NEW" && p.proposed_seva_area_id)
      return false;
    if (leadersOnly) {
      const role = p.proposed_role ?? p.role; // effective role for the proposed team
      return (
        role === "HEAD_SEVADAR" ||
        role === "SECOND_INCHARGE" ||
        role === "THIRD_INCHARGE"
      );
    }
    return true;
  });
  // The visible SET is frozen the same way TableView freezes row order: once
  // shown under "New · unallocated", assigning that person an area shouldn't
  // make their row vanish mid-click — they should stay until the filters are
  // (re)applied on refresh, not disappear the instant the edit lands.
  const filterKey =
    proposals
      .map((p) => p.id)
      .sort()
      .join(",") +
    "|" +
    area +
    "|" +
    leadersOnly +
    "|" +
    newOnly +
    "|" +
    unallocatedOnly;
  const [frozenView, setFrozenView] = React.useState<{
    key: string;
    ids: string[];
  } | null>(null);
  if (!frozenView || frozenView.key !== filterKey) {
    setFrozenView({ key: filterKey, ids: freshView.map((p) => p.id) });
  }
  const proposalById = new Map(proposals.map((p) => [p.id, p]));
  const viewIds =
    frozenView && frozenView.key === filterKey
      ? frozenView.ids
      : freshView.map((p) => p.id);
  const view = viewIds
    .map((id) => proposalById.get(id))
    .filter((p): p is RotationProposal => !!p);

  const finalised = proposals.filter((p) => p.status === "CONFIRMED").length;
  const total = proposals.length;
  const stats = React.useMemo(
    () => computeStats(proposals, area),
    [proposals, area],
  );
  const allFinalised = total > 0 && finalised === total;

  const openProposal: RotationProposal | null = openId
    ? (proposals.find((p) => p.id === openId) ?? null)
    : null;

  const handleConfirm = () => {
    confirmCycle.mutate(undefined, {
      onSuccess: () => feedback.success("Rotation cycle confirmed"),
      onError: (error: unknown) =>
        feedback.errorFrom(error, {
          title: "Could not confirm cycle",
          description: "Try again.",
        }),
    });
  };

  const draftCount = total - finalised;
  const handleFinaliseAll = () => {
    setFinaliseOpen(true);
  };

  async function confirmFinaliseAll() {
    try {
      const result = await finaliseAll.mutateAsync(undefined);
      feedback.success(result.message);
      setFinaliseOpen(false);
    } catch (error: unknown) {
      throw normalizeApiError(error, {
        title: "Could not finalise proposals",
        description: "Try again.",
      });
    }
  }
  async function confirmDeleteCycle() {
    try {
      await deleteCycle.mutateAsync(cycleId);
      feedback.success("Rotation deleted");
      setDeleteOpen(false);
      router.push("/rotation");
    } catch (error: unknown) {
      throw normalizeApiError(error, {
        title: "Could not delete rotation",
        description: "Try again.",
      });
    }
  }

  // Waitlist entries behind this cycle's from-waitlist proposals, once the
  // whole rotation is confirmed — the "safe to remove from the waitlist"
  // set, since they've now actually been given seva. Proposal data doesn't
  // change when we remove them, so `removedWaitlistIds` tracks what this
  // session already removed so the button's count (and its own visibility)
  // reflects reality instead of staying stuck at the original total.
  const [removedWaitlistIds, setRemovedWaitlistIds] = React.useState<
    Set<string>
  >(new Set());
  const allocatedWaitlistIds =
    cycle?.status === "CONFIRMED"
      ? [
          ...new Set(
            proposals
              .filter(
                (p) =>
                  p.from_waitlist &&
                  p.waitlist_entry_id &&
                  p.action !== "DISCONTINUE",
              )
              .map((p) => p.waitlist_entry_id as string),
          ),
        ].filter((id) => !removedWaitlistIds.has(id))
      : [];
  const handleRemoveAllocated = () => {
    if (allocatedWaitlistIds.length === 0 || removeAllocated.isPending) return;
    setRemoveWaitlistOpen(true);
  };

  async function confirmRemoveAllocated() {
    const ids = allocatedWaitlistIds;
    try {
      await removeAllocated.mutateAsync(ids);
      feedback.success(`Removed ${ids.length} from the waitlist`);
      setRemovedWaitlistIds((prev) => new Set([...prev, ...ids]));
      setRemoveWaitlistOpen(false);
    } catch (error: unknown) {
      throw normalizeApiError(error, {
        title: "Could not remove waitlist entries",
        description: "Try again.",
      });
    }
  }

  const back = (
    <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
      <Link className="btn btn-ghost btn-sm" href="/rotation">
        <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> All rotations
      </Link>
    </div>
  );

  if (cycleLoading) {
    return (
      <div className="page page-wide fade-in field-sheet field-sheet-list">
        {back}
        <SimsSurface
          className="empty card card-pad"
          style={{ padding: "70px 30px" }}
        >
          <span className="faint">Loading rotation…</span>
        </SimsSurface>
      </div>
    );
  }

  if (!cycle) {
    return (
      <div className="page page-wide fade-in field-sheet field-sheet-list">
        {back}
        <SimsSurface
          className="empty card card-pad"
          style={{ padding: "70px 30px" }}
        >
          <h1 className="title" style={{ marginBottom: 8 }}>
            Rotation not found
          </h1>
          <p className="subtitle" style={{ margin: "0 auto" }}>
            This rotation cycle no longer exists.
          </p>
        </SimsSurface>
      </div>
    );
  }

  return (
    <div
      className="page page-wide fade-in field-sheet field-sheet-list"
      style={{ paddingBottom: 40 }}
    >
      {back}
      {/* header */}
      <div className="page-head" style={{ marginBottom: 18 }}>
        <div>
          <div className="eyebrow">{centre?.name} · Rotation cycle</div>
          <h1 className="title">{cycle.name}</h1>
          <p className="subtitle">
            {cycle.status} · opened {formatDisplayDate(cycle.opens_at) ?? "—"} ·
            closes {formatDisplayDate(cycle.target_close_at) ?? "—"}.
          </p>
        </div>
        <div
          className="row"
          style={{ gap: 10, flexWrap: "wrap", justifyContent: "flex-end" }}
        >
          <Can permission="audit.read" centreId={cycle?.centre_id}>
            <Link
              className="btn btn-ghost"
              href={auditLogHref("rotation_cycle", cycle.name)}
            >
              <Icon name="history" /> History
            </Link>
          </Can>
          <SimsActionButton
            className="btn btn-ghost"
            disabled={deleteCycle.isPending}
            style={{ color: "var(--discont)" }}
            onClick={() => setDeleteOpen(true)}
          >
            <Icon name="x" /> Delete
          </SimsActionButton>
          <Can permission="rotation.export" centreId={cycle?.centre_id}>
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => setGenOpen(true)}
            >
              <Icon name="download" /> Feedback forms
            </SimsActionButton>
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => setFinalRotationsOpen(true)}
            >
              <Icon name="download" /> Download final rotations
            </SimsActionButton>
          </Can>
          {cycle.status !== "CONFIRMED" && cycle.status !== "COMPLETE" && (
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => setWaitlistOpen(true)}
            >
              <Icon name="plus" /> Bring in from waitlist
            </SimsActionButton>
          )}
          <input
            ref={fileInputRef}
            type="file"
            accept=".xlsx,.xls"
            style={{ display: "none" }}
            onChange={onUpload}
          />
          <SimsActionButton
            className="btn btn-ghost"
            disabled={uploadFeedback.isPending}
            onClick={() => fileInputRef.current?.click()}
          >
            <Icon name="upload" />{" "}
            {uploadFeedback.isPending ? "Uploading…" : "Upload feedback"}
          </SimsActionButton>
          {!allFinalised && (
            <SimsActionButton
              className="btn btn-ghost"
              disabled={finaliseAll.isPending}
              onClick={handleFinaliseAll}
              title={`Mark all ${draftCount} remaining proposal(s) as finalised`}
            >
              <Icon name="check" />{" "}
              {finaliseAll.isPending ? "Finalising…" : "Finalise all"}
            </SimsActionButton>
          )}
          <SimsActionButton
            className="btn btn-primary"
            disabled={!allFinalised || confirmCycle.isPending}
            onClick={handleConfirm}
          >
            <Icon name="check" /> Confirm rotation
          </SimsActionButton>
          {allocatedWaitlistIds.length > 0 && (
            <SimsActionButton
              className="btn btn-ghost"
              disabled={removeAllocated.isPending}
              onClick={handleRemoveAllocated}
              title="Remove everyone allocated seva in this rotation from the active waitlist"
            >
              <Icon name="x" />{" "}
              {removeAllocated.isPending
                ? "Removing…"
                : `Remove allocated (${allocatedWaitlistIds.length})`}
            </SimsActionButton>
          )}
        </div>
      </div>

      {/* summary bar + toolbar: sticky so the current->new count stays visible
          while scrolling a long list during allocation */}
      <div
        style={{
          position: "sticky",
          top: 0,
          zIndex: 5,
          background: "var(--paper)",
          paddingTop: 4,
          marginBottom: -4,
        }}
      >
        <SummaryBar stats={stats} finalised={finalised} total={total} />

        {/* toolbar */}
        <div
          className="row"
          style={{
            justifyContent: "space-between",
            margin: "20px 0 14px",
            flexWrap: "wrap",
            gap: 12,
          }}
        >
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {areas.map((a) => (
              <button
                key={a}
                onClick={() => setArea(a)}
                className={"chip" + (area === a ? " on" : "")}
              >
                {a}
              </button>
            ))}
            <button
              onClick={() => setLeadersOnly((v) => !v)}
              className={"chip" + (leadersOnly ? " on" : "")}
              title="Show only Head Sevadars and Second Incharges in the proposed team"
            >
              <Icon name="star" style={{ width: 13, height: 13 }} /> Leads &amp;
              2nd incharge
            </button>
            <button
              onClick={() => setNewOnly((v) => !v)}
              className={"chip" + (newOnly ? " on" : "")}
              title="Show everyone from the waitlist this cycle, added on top of the selected area"
            >
              <Icon name="plus" style={{ width: 13, height: 13 }} /> New (from
              waitlist)
            </button>
            <button
              onClick={() => setUnallocatedOnly((v) => !v)}
              className={"chip" + (unallocatedOnly ? " on" : "")}
              title="Show only new arrivals who don't have an area yet"
            >
              <Icon name="plus" style={{ width: 13, height: 13 }} /> New ·
              unallocated
            </button>
          </div>
          <div className="seg">
            {(
              [
                ["kanban", "grid", "Board"],
                ["table", "list", "Table"],
                ["split", "split", "Split"],
              ] as const
            ).map(([k, ic, lbl]) => (
              <button
                key={k}
                className={layout === k ? "on" : ""}
                onClick={() => setLayout(k)}
              >
                <span className="row" style={{ gap: 6 }}>
                  <Icon name={ic} style={{ width: 14, height: 14 }} />
                  {lbl}
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>

      {propsLoading && (
        <SimsSurface
          className="empty card card-pad"
          style={{ padding: "50px 30px" }}
        >
          <span className="faint">
            Loading {cycle.total_proposals} proposals…
          </span>
        </SimsSurface>
      )}

      {!propsLoading && layout === "kanban" && (
        <Kanban
          proposals={view}
          cycleId={cycleId}
          backHref={backHref}
          onOpen={(p) => setOpenId(p.id)}
          onBringInWaitlist={() => setWaitlistOpen(true)}
        />
      )}
      {!propsLoading && layout === "table" && (
        <TableView
          proposals={view}
          cycleId={cycleId}
          backHref={backHref}
          onOpen={(p) => setOpenId(p.id)}
          area={area}
        />
      )}
      {!propsLoading && layout === "split" && (
        <SplitView
          proposals={view}
          cycleId={cycleId}
          backHref={backHref}
          onOpen={(p) => setOpenId(p.id)}
          areaNames={areaNames}
        />
      )}

      {/* feedback dialog (replaces the prototype's drawer) */}
      <Dialog open={!!openId} onOpenChange={(v) => !v && setOpenId(null)}>
        <DialogContent
          showCloseButton={false}
          className="p-0 sm:max-w-[560px] overflow-hidden gap-0"
        >
          {openProposal && (
            <FeedbackPanel
              p={openProposal}
              cycleId={cycleId}
              onClose={() => setOpenId(null)}
            />
          )}
        </DialogContent>
      </Dialog>

      <GenerateModal
        open={genOpen}
        onOpenChange={setGenOpen}
        cycleId={cycleId}
        cycleYear={cycle?.cycle_year ?? null}
        areas={formAreas}
      />
      <ConfirmDialog
        open={finaliseOpen}
        onOpenChange={setFinaliseOpen}
        title="Finalise all proposals?"
        description={`Mark all ${draftCount} remaining proposal(s) as finalised.`}
        consequences={["This bulk action cannot be undone."]}
        confirmLabel="Finalise all"
        destructive
        pending={finaliseAll.isPending}
        onConfirm={confirmFinaliseAll}
      />
      <ConfirmDialog
        open={removeWaitlistOpen}
        onOpenChange={setRemoveWaitlistOpen}
        title="Remove allocated people from waitlist?"
        description={`Remove ${allocatedWaitlistIds.length} ${allocatedWaitlistIds.length === 1 ? "person" : "people"} from the active waitlist.`}
        consequences={[
          "They remain on record but will drop off the active waitlist.",
        ]}
        confirmLabel="Remove from waitlist"
        destructive
        pending={removeAllocated.isPending}
        onConfirm={confirmRemoveAllocated}
      />
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title="Delete rotation?"
        description={`Delete "${cycle.name}" and all ${cycle.total_proposals} proposals?`}
        consequences={["This cannot be undone."]}
        confirmLabel="Delete rotation"
        destructive
        pending={deleteCycle.isPending}
        onConfirm={confirmDeleteCycle}
      />
      <FinalRotationsModal
        open={finalRotationsOpen}
        onOpenChange={setFinalRotationsOpen}
        cycleId={cycleId}
        cycleYear={cycle?.cycle_year ?? null}
        cycleName={cycle?.name}
        areaNames={areaNames}
      />
      <WaitlistIntakeModal
        open={waitlistOpen}
        onOpenChange={setWaitlistOpen}
        cycleId={cycleId}
        centreId={cycle.centre_id}
      />
    </div>
  );
}
