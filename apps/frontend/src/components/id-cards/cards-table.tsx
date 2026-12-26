"use client";

import {
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import Link from "next/link";
import { Avatar, Badge } from "@/components/primitives";
import { ScrollCue } from "@/components/scroll-cue";
import type { IdCardRead } from "@/lib/api-types";
import { fileUrl } from "@/lib/api";
import { displayReference } from "@/lib/id-display";
import { idCardStatusLabel } from "@/lib/id-card-labels";
import { formatDisplayDate } from "@/lib/utils";
import { PlaceholderPhotoOption } from "./placeholder-photo-picker";
import { isLiveCard, type CardSelection } from "./use-card-selection";

const FORMAT_LABEL: Record<string, string> = { PDF: "PDF", BADGY: "Badgy" };

/** The sevadar's profile, opened on the ID Card tab: the one place for the card. */
function profileCardHref(sevadarId: string): string {
  return `/sevadars/${sevadarId}?tab=${encodeURIComponent("ID Card")}`;
}

function statusKind(
  status: string,
): "ok" | "warn" | "danger" | "gray" | "indigo" {
  if (status === "ACTIVE") return "ok";
  if (status === "PRINTED") return "indigo";
  if (status === "DAMAGED") return "warn";
  if (status === "REVOKED") return "danger";
  return "gray";
}

function cardName(card: IdCardRead): string {
  return (
    [card.sevadar_first_name, card.sevadar_last_name]
      .filter(Boolean)
      .join(" ") || "—"
  );
}

function CardRow({
  card,
  selection,
  canPlaceholder,
}: {
  card: IdCardRead;
  selection: CardSelection;
  canPlaceholder: boolean;
}) {
  const name = cardName(card);
  const live = isLiveCard(card);
  const offerPlaceholder = canPlaceholder && live && !card.photo_url;
  return (
    <tr style={{ cursor: "default" }}>
      <td>
        <input
          type="checkbox"
          aria-label={`Select ${name} (card ${card.card_id})`}
          title={live ? undefined : "Closed cards cannot be selected."}
          disabled={!live}
          checked={selection.has(card.id)}
          onChange={() => selection.toggle(card)}
        />
      </td>
      <td>
        <Link
          href={profileCardHref(card.sevadar_id)}
          className="id-card-person"
        >
          <Avatar name={name} size={30} square src={fileUrl(card.photo_url)} />
          <div>
            <div className="id-card-person__name">{name}</div>
            <div className="faint" style={{ fontSize: 11 }}>
              {displayReference(card.sevadar_human_ref, card.simsv1_sevadar_id)}
            </div>
          </div>
        </Link>
        {offerPlaceholder && (
          <PlaceholderPhotoOption
            name={name}
            checked={selection.placeholderIds.has(card.id)}
            onChange={() => selection.togglePlaceholder(card)}
          />
        )}
      </td>
      <td>
        <code style={{ fontSize: 12.5 }}>{card.card_id}</code>
      </td>
      <td className="faint" style={{ fontSize: 13 }}>
        {formatDisplayDate(card.issued_at) ?? "—"}
      </td>
      <td>
        <Badge kind={statusKind(card.status)}>
          {idCardStatusLabel(card.status)}
        </Badge>
        {card.download_format && (
          <div className="faint" style={{ fontSize: 11.5, marginTop: 3 }}>
            Downloaded as {FORMAT_LABEL[card.download_format] ?? "a file"}, not
            marked printed
          </div>
        )}
      </td>
    </tr>
  );
}

export function CardsTable({
  items,
  selection,
  canPlaceholder,
}: {
  items: IdCardRead[];
  selection: CardSelection;
  canPlaceholder: boolean;
}) {
  const live = items.filter(isLiveCard);
  const allOn = live.length > 0 && live.every((c) => selection.has(c.id));
  return (
    <SimsSurface className="card" style={{ overflow: "hidden" }}>
      <ScrollCue>
        <SimsRecordsTable className="tbl id-cards-tbl">
          <thead>
            <tr>
              <th style={{ width: 40 }}>
                <input
                  type="checkbox"
                  aria-label="Select every open card on this page"
                  checked={allOn}
                  disabled={live.length === 0}
                  onChange={() => selection.togglePage(items)}
                />
              </th>
              <th>Sevadar</th>
              <th>Card</th>
              <th>Issued</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {items.map((card) => (
              <CardRow
                key={card.id}
                card={card}
                selection={selection}
                canPlaceholder={canPlaceholder}
              />
            ))}
          </tbody>
        </SimsRecordsTable>
      </ScrollCue>
    </SimsSurface>
  );
}
