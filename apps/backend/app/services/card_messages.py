"""Plain-words refusal text for the card and QR workflows.

Every refusal reads: what failed, why, and what to do next.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

STATUS_LABELS: dict[str, str] = {
    "DRAFT": "Not printed",
    "PRINTED": "Printed",
    "ACTIVE": "Given to sevadar",
    "DAMAGED": "Damaged",
    "RETURNED": "Returned",
    "REVOKED": "Revoked",
    "DAMAGED_RETURNED": "Card damaged and returned",
    "LOST": "Lost",
    "REPLACED": "Replaced",
    "CANCELLED": "Cancelled",
}
HANDOVER_LABELS: dict[str, str] = {"SELF": "The sevadar", "OTHER": "Someone else"}
MAX_LISTED_CARDS = 10
TRY_AGAIN = "then try again"
NOTHING_CHANGED = "No cards were changed."
NOTHING_PRINTED = "No cards were printed."


def status_label(code: str) -> str:
    return STATUS_LABELS.get(code, "Closed")


def refusal(action: str, reason: str, fix: str) -> str:
    """`fix` is a full sentence, for example "Add a photo, then try again."."""
    return f"{action} cannot be completed because {reason}. {fix}"


def sevadar_label(first_name: str | None, last_name: str | None, card_id: str | None) -> str:
    name = full_name(first_name, last_name)
    return f"{name} (card {card_id})" if card_id else f"{name} (no card ID yet)"


def full_name(first_name: str | None, last_name: str | None) -> str:
    return f"{(first_name or '').strip()} {(last_name or '').strip()}".strip() or "This sevadar"


@dataclass(frozen=True)
class CardSubject:
    """The sevadar a refusal is about, as the user knows them."""

    first_name: str | None
    last_name: str | None
    card_id: str | None

    @property
    def name(self) -> str:
        return full_name(self.first_name, self.last_name)

    @property
    def possessive(self) -> str:
        return f"{self.name}'s" if self.name != "This sevadar" else "This sevadar's"

    @property
    def label(self) -> str:
        return sevadar_label(self.first_name, self.last_name, self.card_id)

    @property
    def card_suffix(self) -> str:
        return f" (card {self.card_id})" if self.card_id else ""

    @property
    def card(self) -> str:
        return f"{self.possessive} card{self.card_suffix}"


def bulk_refusal(
    action: str,
    problems: list[tuple[str, str]],
    total: int,
    fix: str,
    outcome: str = NOTHING_CHANGED,
) -> str:
    """List each failing card (at most ten); `problems` holds (label, short reason) pairs."""
    noun = "selected card" if total == 1 else "selected cards"
    listed = " ".join(f"{label}: {reason}." for label, reason in problems[:MAX_LISTED_CARDS])
    extra = len(problems) - MAX_LISTED_CARDS
    if extra == 1:
        more = " 1 more selected card also has a problem."
    else:
        more = f" {extra} more selected cards also have problems." if extra > 1 else ""
    return (
        f"{action} cannot be completed for {len(problems)} of the {total} {noun}. "
        f"{listed}{more} {outcome} {fix}"
    )


class CardProblem(Exception):
    """One reason a card or sevadar is refused; it knows its single and bulk wording."""

    def __init__(
        self,
        *,
        status_code: int,
        subject: CardSubject,
        reason: str,
        fix: str,
        short: str,
        bulk_fix: str,
    ) -> None:
        super().__init__(reason)
        self.status_code = status_code
        self.subject = subject
        self.reason = reason
        self.fix = fix
        self.short = short
        self.bulk_fix = bulk_fix

    def single_text(self, action: str) -> str:
        return refusal(action, self.reason, self.fix)


def active_problem(
    subject: CardSubject, member_status: str | None, sevadar_status: str | None
) -> CardProblem | None:
    """Printing and Mark printed both need an Active member and an Active sevadar."""
    if member_status == "ACTIVE" and sevadar_status == "Active":
        return None
    return CardProblem(
        status_code=409,
        subject=subject,
        reason=f"{subject.label} is not Active",
        fix=f"Change {subject.possessive} status to Active on the profile, then try again.",
        short="not Active",
        bulk_fix="Remove these cards from your selection.",
    )


def problems_text(
    action: str, problems: list[CardProblem], total: int, outcome: str = NOTHING_CHANGED
) -> str:
    """List wording for several problems; each distinct fix is its own sentence."""
    fixes = list(dict.fromkeys(problem.bulk_fix for problem in problems))
    fix = f"{' '.join(fixes)} Then try again."
    return bulk_refusal(
        action,
        [(problem.subject.label, problem.short) for problem in problems],
        total,
        fix,
        outcome,
    )


def render_problem(action: str, detail: str) -> str:
    """Wrap a drawing or packaging error so it follows the standard."""
    if "Latin characters" in detail:
        return refusal(
            action,
            "a name or address on the cards uses characters that PDF printing cannot draw",
            "Use Print for Badgy for these cards, or change the name to Latin letters "
            "on the profile, then try again.",
        )
    logger.warning("%s failed while making the file: %s", action, detail.strip())
    return refusal(
        action,
        "SIMS could not make the file",
        "Ask the system administrator to check the server log, then try again.",
    )
