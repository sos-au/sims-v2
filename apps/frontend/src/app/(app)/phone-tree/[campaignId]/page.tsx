"use client";

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { useCentre } from "@/components/centre-context";
import { phoneTreeYesNoLabel } from "@/lib/phone-tree-values";
import { Icon } from "@/components/icon";
import { Pagination } from "@/components/pagination";
import { Badge, fullName } from "@/components/primitives";
import {
  downloadPhoneTree,
  usePhoneTreeAssignments,
  usePhoneTreeCampaign,
  useUploadPhoneTree,
} from "@/lib/phone-tree-api";

const STATUS_KIND: Record<string, "gray" | "indigo" | "warn" | "ok"> = {
  DRAFT: "gray",
  GENERATED: "indigo",
  PARTIAL: "warn",
  COMPLETE: "ok",
  ARCHIVED: "gray",
};

const PARTICIPANT_PAGE_SIZE = 50;
type DetailTab = "overview" | "participants";

export default function PhoneTreeDetailPage() {
  const params = useParams<{ campaignId: string }>();
  const { centreId } = useCentre();
  const {
    data: campaign,
    isLoading,
    isError,
    refetch,
  } = usePhoneTreeCampaign(params.campaignId);
  const upload = useUploadPhoneTree(params.campaignId);
  const [downloading, setDownloading] = React.useState(false);
  const [activeTab, setActiveTab] = React.useState<DetailTab>("overview");
  const [participantSearch, setParticipantSearch] = React.useState("");
  const [debouncedSearch, setDebouncedSearch] = React.useState("");
  const [participantPage, setParticipantPage] = React.useState(0);
  const fileInput = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(participantSearch.trim());
      setParticipantPage(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [participantSearch]);
  const {
    data: participantData,
    isLoading: participantsLoading,
    isFetching: participantsFetching,
  } = usePhoneTreeAssignments({
    campaignId: params.campaignId,
    search: debouncedSearch,
    offset: participantPage * PARTICIPANT_PAGE_SIZE,
    limit: PARTICIPANT_PAGE_SIZE,
    enabled: activeTab === "participants",
  });

  if (isLoading) {
    return (
      <div className="page page-wide fade-in">
        <SimsSurface className="empty card card-pad">
          Loading phone tree…
        </SimsSurface>
      </div>
    );
  }
  if (isError || !campaign) {
    return (
      <div className="page page-wide fade-in">
        <SimsSurface className="empty card card-pad">
          Phone tree not found.
        </SimsSurface>
      </div>
    );
  }

  const percentage = campaign.participant_count
    ? Math.round((campaign.completed_count / campaign.participant_count) * 100)
    : 0;

  async function download() {
    if (!campaign) return;
    setDownloading(true);
    try {
      await downloadPhoneTree(campaign);
      await refetch();
      toast.success("Encrypted caller package downloaded");
    } catch {
      toast.error("Could not generate the caller package");
    } finally {
      setDownloading(false);
    }
  }

  async function uploadFiles(files: FileList | null) {
    if (!files?.length) return;
    try {
      const result = await upload.mutateAsync(Array.from(files));
      const failures = result.files.filter((file) => file.error);
      if (failures.length) {
        toast.error(
          `${result.imported_rows} rows imported; ${failures.length} file${failures.length === 1 ? "" : "s"} could not be read.`,
        );
      } else {
        toast.success(`${result.imported_rows} returned rows imported`);
      }
    } catch {
      toast.error("Could not upload the returned caller files");
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-list">
      <div className="row" style={{ gap: 8, marginBottom: 16 }}>
        <Link className="btn btn-ghost btn-sm" href="/phone-tree">
          <Icon name="chevLeft" /> Phone tree
        </Link>
      </div>
      <div className="page-head">
        <div>
          <div className="eyebrow">Phone tree</div>
          <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
            <h1 className="title">{campaign.name}</h1>
            <Badge kind={STATUS_KIND[campaign.status] ?? "gray"}>
              {campaign.status.toLowerCase().replace(/_/g, " ")}
            </Badge>
          </div>
          <p className="subtitle">
            Encrypted caller files, returned-workbook upload and consolidated
            results.
          </p>
        </div>
        <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
          <Can permission="phone_tree.import" centreId={centreId}>
            <input
              ref={fileInput}
              hidden
              type="file"
              multiple
              accept=".xlsx,.zip"
              onChange={(event) => uploadFiles(event.target.files)}
            />
            <SimsActionButton
              type="button"
              className="btn btn-ghost"
              disabled={upload.isPending}
              onClick={() => fileInput.current?.click()}
            >
              <Icon name="upload" />
              {upload.isPending ? "Uploading…" : "Upload returned files"}
            </SimsActionButton>
          </Can>
          <Can permission="phone_tree.export" centreId={centreId}>
            <SimsActionButton
              type="button"
              className="btn btn-primary"
              disabled={downloading}
              onClick={download}
            >
              <Icon name="download" />
              {downloading ? "Preparing…" : "Download encrypted files"}
            </SimsActionButton>
          </Can>
        </div>
      </div>

      <div className="seg" style={{ width: "fit-content", marginBottom: 18 }}>
        <button
          type="button"
          className={activeTab === "overview" ? "on" : ""}
          onClick={() => setActiveTab("overview")}
        >
          Overview
        </button>
        <button
          type="button"
          className={activeTab === "participants" ? "on" : ""}
          onClick={() => setActiveTab("participants")}
        >
          Participants ({campaign.participant_count.toLocaleString()})
        </button>
      </div>

      {activeTab === "overview" && (
        <>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(5, minmax(150px, 1fr))",
              gap: 12,
              marginBottom: 18,
            }}
          >
            <Stat label="Participants" value={campaign.participant_count} />
            <Stat label="Completed" value={campaign.completed_count} />
            <Stat label="Outstanding" value={campaign.outstanding_count} />
            <Stat label="Completion" value={`${percentage}%`} />
            <Stat
              label="Caller files"
              value={campaign.teams.flatMap((team) => team.callers).length}
            />
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "minmax(320px, 0.8fr) minmax(480px, 1.2fr)",
              gap: 18,
              marginBottom: 18,
            }}
          >
            <SimsSurface className="card card-pad">
              <h2 style={{ marginTop: 0 }}>Outcome summary</h2>
              {Object.keys(campaign.outcome_counts).length === 0 ? (
                <span className="faint">No returned results uploaded yet.</span>
              ) : (
                <div className="col" style={{ gap: 9 }}>
                  {Object.entries(campaign.outcome_counts).map(
                    ([label, value]) => (
                      <div
                        className="row"
                        key={label}
                        style={{ justifyContent: "space-between", gap: 16 }}
                      >
                        <span>{label}</span>
                        <strong>{value}</strong>
                      </div>
                    ),
                  )}
                </div>
              )}
              <div
                className="row"
                style={{
                  gap: 22,
                  borderTop: "1px solid var(--line-soft)",
                  marginTop: 16,
                  paddingTop: 14,
                }}
              >
                <span>
                  Management response:{" "}
                  <strong>{campaign.management_response_count}</strong>
                </span>
                <span>
                  Language callback:{" "}
                  <strong>{campaign.language_callback_count}</strong>
                </span>
              </div>
            </SimsSurface>
            <SimsSurface className="card card-pad">
              <h2 style={{ marginTop: 0 }}>Teams and files</h2>
              <div className="col" style={{ gap: 12 }}>
                {campaign.teams.map((team) => (
                  <div
                    key={team.id}
                    style={{
                      borderTop: "1px solid var(--line-soft)",
                      paddingTop: 10,
                    }}
                  >
                    <div
                      className="row"
                      style={{ justifyContent: "space-between", gap: 12 }}
                    >
                      <div>
                        <strong>{team.name}</strong>
                        <div className="faint">
                          Team leader: {team.team_leader_name}
                        </div>
                      </div>
                      <span className="faint">
                        {team.completed_count}/{team.assigned_count} complete
                      </span>
                    </div>
                    <div className="col" style={{ gap: 5, marginTop: 8 }}>
                      {team.callers.map((caller) => (
                        <div
                          className="row"
                          key={caller.id}
                          style={{ gap: 10 }}
                        >
                          <span style={{ minWidth: 180 }}>{caller.name}</span>
                          <code style={{ fontSize: 12 }}>
                            {caller.file_name}
                          </code>
                          <span
                            className="faint"
                            style={{ marginLeft: "auto" }}
                          >
                            {caller.completed_count}/{caller.assigned_count}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </SimsSurface>
          </div>
        </>
      )}

      {activeTab === "participants" && (
        <div className="col" style={{ gap: 12 }}>
          <SimsSurface className="card card-pad">
            <div className="searchbar" style={{ maxWidth: 520 }}>
              <Icon name="search" />
              <input
                value={participantSearch}
                onChange={(event) => setParticipantSearch(event.target.value)}
                placeholder="Search participant, phone, suburb, team or caller…"
                aria-label="Search phone tree participants"
              />
            </div>
          </SimsSurface>
          <Pagination
            page={participantPage}
            pageSize={PARTICIPANT_PAGE_SIZE}
            total={participantData?.total ?? campaign.participant_count}
            isFetching={participantsFetching}
            onPage={setParticipantPage}
          />
          <SimsSurface className="card" style={{ overflow: "auto" }}>
            <SimsRecordsTable className="tbl">
              <thead>
                <tr>
                  <th>Participant</th>
                  <th>Suburb</th>
                  <th>Team</th>
                  <th>Team leader</th>
                  <th>Caller</th>
                  <th>Phone call status</th>
                  <th>Management</th>
                  <th>Language callback</th>
                  <th>Comments</th>
                </tr>
              </thead>
              <tbody>
                {participantsLoading && (
                  <tr>
                    <td
                      colSpan={9}
                      style={{ textAlign: "center", padding: 32 }}
                    >
                      <span className="faint">Loading participants…</span>
                    </td>
                  </tr>
                )}
                {!participantsLoading &&
                  participantData?.items.length === 0 && (
                    <tr>
                      <td
                        colSpan={9}
                        style={{ textAlign: "center", padding: 32 }}
                      >
                        <span className="faint">
                          No participants match this search.
                        </span>
                      </td>
                    </tr>
                  )}
                {participantData?.items.map((assignment) => (
                  <tr key={assignment.id}>
                    <td>
                      <strong>
                        {fullName(assignment.first_name, assignment.last_name)}
                      </strong>
                      <div className="faint">
                        {assignment.mobile || "No phone"}
                      </div>
                    </td>
                    <td>{assignment.suburb || "—"}</td>
                    <td>{assignment.team_name}</td>
                    <td>{assignment.team_leader_name}</td>
                    <td>
                      {assignment.caller_name}
                      <div className="faint" style={{ fontSize: 11 }}>
                        {assignment.caller_file_name}
                      </div>
                    </td>
                    <td>
                      {assignment.phone_call_status ? (
                        <Badge kind="indigo">
                          {assignment.phone_call_status}
                        </Badge>
                      ) : (
                        <span className="faint">Outstanding</span>
                      )}
                    </td>
                    <td>
                      {phoneTreeYesNoLabel(
                        assignment.management_response_required,
                      )}
                    </td>
                    <td>
                      {phoneTreeYesNoLabel(
                        assignment.language_callback_required,
                      )}
                    </td>
                    <td>{assignment.additional_comments || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </SimsRecordsTable>
          </SimsSurface>
        </div>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <SimsSurface className="card card-pad">
      <div
        className="faint"
        style={{ fontSize: 12, textTransform: "uppercase" }}
      >
        {label}
      </div>
      <div style={{ fontSize: 28, fontWeight: 800, marginTop: 4 }}>{value}</div>
    </SimsSurface>
  );
}
