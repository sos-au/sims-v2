"use client";

/**
 * Household detail — FULL PAGE (per design rule: edit forms are pages, not
 * drawers). The address, the members and the phone-tree form all belong to the
 * household rather than to any one person, so they are managed here instead of
 * through whichever member an operator happened to open.
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import {
  Avatar,
  Badge,
  Field,
  fullName,
  inputStyle,
} from "@/components/primitives";
import { SuburbInput } from "@/components/suburb-input";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { PhoneTreeUpload } from "@/components/families/phone-tree-upload";
import { feedback } from "@/lib/feedback";
import { fileUrl } from "@/lib/api";
import { getApiErrorDetail } from "@/lib/api-error";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import {
  FAMILY_PHONE_TREE_ATTACHED,
  useDeleteFamily,
  useFamily,
  useUpdateFamilyAddress,
} from "@/lib/sangat-api";
import { familyFriendlyName, surnamesFromMembers } from "@/lib/family-utils";

const HOUSEHOLDS_HREF = "/sangat?view=households";

export default function HouseholdDetailPage() {
  const params = useParams<{ familyId: string }>();
  const familyId = params?.familyId ?? "";
  const router = useRouter();
  const { data: family, isLoading, isError, refetch } = useFamily(familyId);

  if (isLoading) {
    return (
      <div className="page fade-in">
        <p className="faint">Loading household…</p>
      </div>
    );
  }
  if (isError || !family) {
    return (
      <div className="page fade-in">
        <InlineFeedback
          variant="error"
          title="Could not load this household"
          description="The household could not be loaded."
          action={{ label: "Retry", onClick: () => void refetch() }}
        />
      </div>
    );
  }

  const title = familyFriendlyName(surnamesFromMembers(family.sangats));

  return (
    <div className="page fade-in">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href={HOUSEHOLDS_HREF}>
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Back to
          households
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">Household</div>
          <h1 className="title">{title}</h1>
          <div className="faint" style={{ fontSize: 13, marginTop: 4 }}>
            {family.human_ref ? `${family.human_ref} · ` : ""}
            {family.sangat_count} sangat person
            {family.sangat_count === 1 ? "" : "s"}
            {family.sevadar_count > 0
              ? ` · ${family.sevadar_count} sevadar${family.sevadar_count === 1 ? "" : "s"}`
              : ""}
          </div>
        </div>
      </div>

      <AddressCard family={family} />
      <MembersCard family={family} />

      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Phone-tree form
        </h2>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          One form per household. Replacing it keeps the previous version in
          audit history.
        </p>
        <PhoneTreeUpload
          familyId={family.id}
          centreId={family.centre_id}
          current={family.phone_tree}
        />
      </SimsSurface>

      <DeleteCard
        family={family}
        onDeleted={() => router.push(HOUSEHOLDS_HREF)}
      />
    </div>
  );
}

type Family = NonNullable<ReturnType<typeof useFamily>["data"]>;

function AddressCard({ family }: { family: Family }) {
  const update = useUpdateFamilyAddress();
  const [suburb, setSuburb] = React.useState(family.suburb ?? "");
  const [comments, setComments] = React.useState(family.comments ?? "");
  const dirty =
    suburb.trim() !== (family.suburb ?? "") ||
    comments !== (family.comments ?? "");

  const save = async () => {
    try {
      await update.mutateAsync({
        familyId: family.id,
        body: { suburb: suburb.trim(), comments: comments || null },
      });
      feedback.success("Household address updated");
    } catch (error) {
      feedback.errorFrom(error, {
        title: "Could not update the address",
        description: "Check the suburb and try again.",
      });
    }
  };

  return (
    <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
      <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
        Address
      </h2>
      <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
        The address belongs to the household, so a change here applies to every
        member. The postcode follows the suburb catalogue and is not typed.
      </p>
      <div className="task8-form-grid">
        {/* Row 1: what the household has now. Row 2: the suburb it would change
            to, with the postcode the catalogue pairs with that choice —
            SuburbInput derives it, so it is never typed. Row 3: the state,
            which follows the suburb and is not editable here. */}
        <Field label="Existing suburb">
          <input
            readOnly
            tabIndex={-1}
            style={{ ...inputStyle, background: "var(--paper-2)" }}
            value={family.suburb ?? ""}
            aria-label="Existing suburb"
          />
        </Field>
        <Field label="Existing postcode">
          <input
            readOnly
            tabIndex={-1}
            style={{ ...inputStyle, background: "var(--paper-2)" }}
            value={family.postcode ?? ""}
            aria-label="Existing postcode"
          />
        </Field>
        <div style={{ gridColumn: "1 / -1" }}>
          <Field label="Change suburb">
            <SuburbInput
              value={suburb}
              onChange={setSuburb}
              state={family.state ?? null}
              style={inputStyle}
              inline
            />
          </Field>
        </div>
        <Field label="State">
          <input
            readOnly
            tabIndex={-1}
            style={{ ...inputStyle, background: "var(--paper-2)" }}
            value={family.state ?? ""}
            aria-label="State"
          />
        </Field>
        <div style={{ gridColumn: "1 / -1" }}>
          <Field label="Comments">
            <textarea
              style={{ ...inputStyle, minHeight: 96, resize: "vertical" }}
              value={comments}
              maxLength={2000}
              rows={4}
              placeholder="Optional note about this household"
              onChange={(event) => setComments(event.target.value)}
            />
          </Field>
        </div>
      </div>
      <Can permission="sangat.write" centreId={family.centre_id}>
        <div className="row" style={{ gap: 8, marginTop: 14 }}>
          <SimsActionButton
            type="button"
            className="btn btn-primary btn-sm"
            disabled={!dirty || !suburb.trim() || update.isPending}
            onClick={() => void save()}
          >
            {update.isPending ? "Saving…" : "Save address"}
          </SimsActionButton>
        </div>
      </Can>
    </SimsSurface>
  );
}

function MembersCard({ family }: { family: Family }) {
  return (
    <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
      <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
        Members
      </h2>
      <p className="faint" style={{ fontSize: 12.5, marginBottom: 6 }}>
        Every sangat person belongs to exactly one household, so a member leaves
        by joining another household rather than by being removed. Open the
        person to move them.
      </p>
      <Can permission="sangat.write" centreId={family.centre_id}>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          To bring someone into this household, open their record and assign
          this household
          {family.human_ref ? ` (${family.human_ref})` : ""}.{" "}
          <Link href="/sangat">Find a sangat person</Link>
        </p>
      </Can>
      <div className="col" style={{ gap: 6 }}>
        {family.sangats.length === 0 ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            Nobody is in this household.
          </p>
        ) : (
          family.sangats.map((member) => {
            const name = fullName(member.first_name, member.last_name);
            return (
              <div
                key={member.id}
                className="row"
                style={{
                  gap: 10,
                  padding: "8px 0",
                  borderTop: "1px solid var(--line-soft)",
                  alignItems: "center",
                }}
              >
                <Avatar
                  name={name}
                  size={36}
                  square
                  src={fileUrl(member.photo_url)}
                />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <Link
                    href={`/sangat/${member.id}`}
                    style={{ fontSize: 13.5, fontWeight: 600 }}
                  >
                    {name}
                  </Link>
                  <div className="faint" style={{ fontSize: 12 }}>
                    {member.human_ref ? `${member.human_ref}` : ""}
                    {member.human_ref && member.mobile ? " · " : ""}
                    {member.mobile ?? ""}
                  </div>
                </div>
                {member.is_sevadar && <Badge kind="gray">Sevadar</Badge>}
                <Link
                  className="btn btn-ghost btn-sm"
                  href={`/sangat/${member.id}/edit`}
                >
                  Move
                </Link>
              </div>
            );
          })
        )}
      </div>
    </SimsSurface>
  );
}

function DeleteCard({
  family,
  onDeleted,
}: {
  family: Family;
  onDeleted: () => void;
}) {
  const remove = useDeleteFamily();
  const [open, setOpen] = React.useState(false);

  if (family.sangat_count > 0) return null;

  const confirm = async (phoneTreeConfirmed: boolean) => {
    try {
      await withTotpStepUp(() =>
        remove.mutateAsync({ familyId: family.id, phoneTreeConfirmed }),
      );
      setOpen(false);
      feedback.success("Household deleted");
      onDeleted();
    } catch (error) {
      if (getApiErrorDetail(error) === FAMILY_PHONE_TREE_ATTACHED) {
        setOpen(true);
        return;
      }
      setOpen(false);
      feedback.errorFrom(error, {
        title: "Could not delete the household",
        description: "Refresh and try again.",
      });
    }
  };

  return (
    <Can permission="person.delete" centreId={family.centre_id}>
      <SimsSurface className="card card-pad">
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Delete household
        </h2>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          This household holds nobody. Deleting it removes its record and its
          reference for good.
        </p>
        <SimsActionButton
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={remove.isPending}
          onClick={() => setOpen(true)}
        >
          <Icon name="trash" style={{ width: 14, height: 14 }} /> Delete
          household
        </SimsActionButton>
        <ConfirmDialog
          open={open}
          onOpenChange={setOpen}
          title="Delete this household?"
          description={`${family.human_ref ?? "This household"} holds nobody. Its record and reference are removed for good.`}
          consequences={
            family.phone_tree
              ? [
                  "The attached phone-tree form is deleted with it.",
                  "This cannot be undone.",
                ]
              : ["This cannot be undone."]
          }
          confirmLabel="Delete household"
          destructive
          pending={remove.isPending}
          onConfirm={() => void confirm(Boolean(family.phone_tree))}
        />
      </SimsSurface>
    </Can>
  );
}
