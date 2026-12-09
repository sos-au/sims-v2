"use client";

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { useCentre } from "@/components/centre-context";
import { Icon } from "@/components/icon";
import { Badge } from "@/components/primitives";
import {
  useDeletePhoneTree,
  usePhoneTreeCampaigns,
} from "@/lib/phone-tree-api";
import { formatDisplayDate } from "@/lib/utils";

const STATUS_KIND: Record<string, "gray" | "indigo" | "warn" | "ok"> = {
  DRAFT: "gray",
  GENERATED: "indigo",
  PARTIAL: "warn",
  COMPLETE: "ok",
  ARCHIVED: "gray",
};

export default function PhoneTreePage() {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const {
    data: campaigns = [],
    isLoading,
    isError,
  } = usePhoneTreeCampaigns(centreId);
  const deleteCampaign = useDeletePhoneTree();

  function onDelete(id: string, name: string, participantCount: number) {
    if (
      !window.confirm(
        `Delete "${name}" and all ${participantCount} participant assignments and uploaded results? This cannot be undone.`,
      )
    ) {
      return;
    }
    deleteCampaign.mutate(id, {
      onSuccess: () => toast.success("Phone tree deleted"),
      onError: () => toast.error("Could not delete the phone tree"),
    });
  }

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · People</div>
          <h1 className="title">Phone tree</h1>
          <p className="subtitle">
            Create encrypted caller lists from Sangat and consolidate returned
            workbooks.
          </p>
        </div>
        <Can permission="phone_tree.write" centreId={centreId}>
          <Link className="btn btn-primary" href="/phone-tree/new">
            <Icon name="plus" /> Create phone tree
          </Link>
        </Can>
      </div>

      <SimsSurface className="card" style={{ overflow: "hidden" }}>
        <SimsRecordsTable className="tbl">
          <thead>
            <tr>
              <th>Phone tree</th>
              <th>Status</th>
              <th>Participants</th>
              <th>Completed</th>
              <th>Callers</th>
              <th>Created</th>
              <th style={{ width: 70 }}></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={7} style={{ textAlign: "center", padding: 36 }}>
                  <span className="faint">Loading phone trees…</span>
                </td>
              </tr>
            )}
            {isError && (
              <tr>
                <td colSpan={7} style={{ textAlign: "center", padding: 36 }}>
                  <span className="faint">Could not load phone trees.</span>
                </td>
              </tr>
            )}
            {!isLoading && !isError && campaigns.length === 0 && (
              <tr>
                <td colSpan={7} style={{ textAlign: "center", padding: 48 }}>
                  <div className="col" style={{ alignItems: "center", gap: 8 }}>
                    <strong>No phone trees yet</strong>
                    <span className="faint">
                      Open Sangat, choose the filters, then create the phone
                      tree.
                    </span>
                  </div>
                </td>
              </tr>
            )}
            {campaigns.map((campaign) => {
              const percentage = campaign.participant_count
                ? Math.round(
                    (campaign.completed_count / campaign.participant_count) *
                      100,
                  )
                : 0;
              return (
                <tr
                  key={campaign.id}
                  role="link"
                  tabIndex={0}
                  aria-label={`Open ${campaign.name}`}
                  onClick={() => router.push(`/phone-tree/${campaign.id}`)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      router.push(`/phone-tree/${campaign.id}`);
                    }
                  }}
                  style={{ cursor: "pointer" }}
                >
                  <td>
                    <Link
                      href={`/phone-tree/${campaign.id}`}
                      style={{ fontWeight: 750, color: "var(--ink)" }}
                    >
                      {campaign.name}
                    </Link>
                  </td>
                  <td>
                    <Badge kind={STATUS_KIND[campaign.status] ?? "gray"}>
                      {campaign.status.toLowerCase().replace(/_/g, " ")}
                    </Badge>
                  </td>
                  <td>{campaign.participant_count.toLocaleString()}</td>
                  <td>
                    {campaign.completed_count.toLocaleString()} · {percentage}%
                  </td>
                  <td>{campaign.caller_count}</td>
                  <td>{formatDisplayDate(campaign.created_at) ?? "—"}</td>
                  <td style={{ textAlign: "right" }}>
                    <div
                      className="row"
                      style={{ gap: 4, justifyContent: "flex-end" }}
                    >
                      <Can permission="phone_tree.write" centreId={centreId}>
                        <SimsActionButton
                          type="button"
                          className="btn btn-ghost btn-sm"
                          title={`Delete ${campaign.name}`}
                          aria-label={`Delete ${campaign.name}`}
                          disabled={deleteCampaign.isPending}
                          onClick={(event) => {
                            event.stopPropagation();
                            onDelete(
                              campaign.id,
                              campaign.name,
                              campaign.participant_count,
                            );
                          }}
                          style={{ color: "var(--discont)" }}
                        >
                          <Icon name="x" style={{ width: 15, height: 15 }} />
                        </SimsActionButton>
                      </Can>
                      <Icon
                        name="chevRight"
                        style={{
                          width: 17,
                          height: 17,
                          color: "var(--ink-faint)",
                        }}
                      />
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </SimsRecordsTable>
      </SimsSurface>
    </div>
  );
}
