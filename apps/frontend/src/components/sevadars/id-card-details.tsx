import type { CardHistory, IdCardRead } from "@/lib/api-types";
import {
  handoverLabel,
  historyWhen,
  latestCommentEvent,
} from "@/lib/id-card-labels";
import { formatDisplayDate } from "@/lib/utils";

type DetailsCard = Pick<
  IdCardRead,
  | "card_id"
  | "issued_at"
  | "handed_to"
  | "handover_details"
  | "handed_over_at"
  | "comments"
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

function CommentValue({
  comment,
  history,
}: {
  comment: string | null | undefined;
  history: CardHistory | null | undefined;
}) {
  const text = comment?.trim();
  if (!text) return <>No comment yet</>;
  const event = latestCommentEvent(history?.items ?? [], text);
  const who = event?.actor_name?.trim();
  return (
    <>
      {text}
      {event && history && (
        <span className="id-card-details__meta">
          {who ? `Added by ${who} on ` : "Added on "}
          {historyWhen(event.occurred_at, history.time_zone)}
        </span>
      )}
    </>
  );
}

/** The card ID, who collected the card and when, and its latest comment. */
export function CardDetails({
  card,
  history,
}: {
  card: DetailsCard;
  /** The database centre's zone and the comment's author come from the card history. */
  history: CardHistory | null | undefined;
}) {
  const timeZone = history?.time_zone;
  return (
    <dl className="id-card-details">
      {/* The printed ID is small on the card drawing; here it reads at full size. */}
      <div>
        <dt>Card ID</dt>
        <dd>
          {card.card_id ? (
            <code className="id-card-details__code">{card.card_id}</code>
          ) : (
            "No card ID yet"
          )}
        </dd>
      </div>
      <div>
        <dt>Issued</dt>
        <dd>{formatDisplayDate(card.issued_at, timeZone) ?? "Not recorded"}</dd>
      </div>
      <div>
        <dt>Collected by</dt>
        <dd>{collectedBy(card, timeZone)}</dd>
      </div>
      <div>
        <dt>Comment</dt>
        <dd>
          <CommentValue comment={card.comments} history={history} />
        </dd>
      </div>
    </dl>
  );
}
