import type { IdCardRead } from "@/lib/api-types";
import { handoverLabel } from "@/lib/id-card-labels";
import { formatDisplayDate } from "@/lib/utils";

type DetailsCard = Pick<
  IdCardRead,
  "issued_at" | "handed_to" | "handover_details" | "handed_over_at" | "comments"
>;

function collectedBy(card: DetailsCard, timeZone: string | undefined): string {
  if (!card.handed_to) return "Not recorded";
  const details = card.handover_details?.trim();
  const who =
    card.handed_to === "OTHER" && details
      ? `${handoverLabel("OTHER")} (${details})`
      : handoverLabel(card.handed_to);
  const when = formatDisplayDate(card.handed_over_at, timeZone);
  return when ? `${who} · ${when}` : who;
}

/** Who collected the card and when, and the card's comments. */
export function CardDetails({
  card,
  timeZone,
}: {
  card: DetailsCard;
  /** The database centre's zone from the card history; the app zone until it loads. */
  timeZone: string | undefined;
}) {
  return (
    <dl className="id-card-details">
      <div>
        <dt>Issued</dt>
        <dd>{formatDisplayDate(card.issued_at, timeZone) ?? "Not recorded"}</dd>
      </div>
      <div>
        <dt>Collected by</dt>
        <dd>{collectedBy(card, timeZone)}</dd>
      </div>
      <div>
        <dt>Comments</dt>
        <dd>{card.comments?.trim() || "No comments"}</dd>
      </div>
    </dl>
  );
}
