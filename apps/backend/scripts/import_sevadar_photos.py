"""Bulk-import sevadar profile photos into the file-storage system.

Source files are named ``{number}_{Centre}_{First}_{Last}.jpg`` (Django re-upload
suffixes like ``_8jCYk9O`` are tolerated). The number maps to a sevadar via the
qr_code, which base64-encodes ``{number}:{timestamp}`` — so decode(qr_code) gives
the number, and we attach the photo to that sevadar's SANGAT (sangat.photo_file_id).

Each photo goes through the normal ingest path (validate + EXIF-strip + downscale
+ re-encode + checksum + store + File row), so imported photos are identical to
ones uploaded through the UI.

Safety:
  * duplicate filenames for one number  -> newest by mtime wins
  * tiny files (< --min-bytes)          -> skipped as placeholders
  * filename name vs sangat name disagree (no token overlap) -> skipped + flagged
  * sangat person already has a photo     -> skipped unless --no-skip-existing
  * --dry-run reports what *would* happen, touching nothing

Run inside the app container (has deps + DB), with the photos mounted:
  docker compose run --rm -v "/host/photos:/import:ro" app \
      python scripts/import_sevadar_photos.py /import --dry-run
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import sys
from collections import defaultdict

from sqlalchemy import text
from sqlmodel import Session

# Make the repo root importable whether run as `python scripts/...` or `-m`.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.models  # noqa: E402, F401 — register metadata / resolve FKs
from app.core.database import engine
from app.services.files import set_sangat_photo

FILENAME_RE = re.compile(
    r"^(?P<num>\d+)_(?P<centre>[A-Za-z]+)_(?P<name>.+?)(?:_[A-Za-z0-9]{7})?\.(?:jpg|jpeg|png)$",
    re.IGNORECASE,
)


def _decode_qr_number(qr: str) -> int | None:
    try:
        dec = base64.b64decode(qr).decode("utf-8", "replace")
        return int(dec.split(":")[0])
    except Exception:
        return None


# Tokens so ubiquitous in this (Punjabi/Sikh) population that a match on one of
# them alone is meaningless — names sharing ONLY these don't count as agreeing.
_NAME_STOPLIST = {
    "singh",
    "kaur",
    "devi",
    "lal",
    "ram",
    "kumar",
    "kumari",
    "bai",
    "das",
}


def _name_tokens(s: str) -> set[str]:
    return {t for t in re.split(r"[\s_]+", s.lower()) if t}


def _names_agree(a: str, b: str) -> bool:
    """True if the filename name and the DB name plausibly refer to one person.

    A shared token counts only if it's NOT a ubiquitous stoplist word (so two
    different 'X Singh' don't match on 'Singh' alone — that would attach a wrong
    face when a qr-number has drifted). Otherwise fall back to space-stripped
    containment (catches 'Aman Deep' vs 'Amandeep Singh') with a length guard.
    Genuine drift ('Joe' vs 'Maya Viranna') still fails and is skipped + flagged.
    """
    overlap = _name_tokens(a) & _name_tokens(b)
    if overlap - _NAME_STOPLIST:  # shared a meaningful (non-ubiquitous) token
        return True
    ca = re.sub(r"[\s_]+", "", a.lower())
    cb = re.sub(r"[\s_]+", "", b.lower())
    shorter = min(ca, cb, key=len)
    return len(shorter) >= 5 and (ca in cb or cb in ca)


def build_number_to_sangat(db: Session) -> tuple[dict[int, tuple[str, str]], set[int]]:
    """qr-number -> (sangat_id, "first last"), plus the set of COLLIDING numbers.

    The DB UNIQUE is on the qr_code string, not the decoded number — two sevadars
    can decode to the same number. Such numbers are ambiguous, so we EXCLUDE them
    from the map (and report them) rather than silently attaching to whichever row
    won the dict write.
    """
    rows = db.execute(
        text(
            "SELECT s.qr_code, s.sangat_id, m.first_name, m.last_name "
            "FROM sevadar s JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.qr_code IS NOT NULL AND s.deleted_at IS NULL"
        )
    ).all()
    out: dict[int, tuple[str, str]] = {}
    collisions: set[int] = set()
    for qr, sangat_id, fn, ln in rows:
        n = _decode_qr_number(qr)
        if n is None:
            continue
        if n in out or n in collisions:
            collisions.add(n)
            out.pop(n, None)
            continue
        out[n] = (sangat_id, f"{fn or ''} {ln or ''}".strip())
    return out, collisions


def choose_best_files(photo_dir: str, min_bytes: int) -> dict[int, tuple[str, str]]:
    """number -> (path, name-from-filename); newest non-placeholder file wins."""
    best: dict[int, tuple[float, str, str]] = {}  # num -> (mtime, path, name)
    for fname in os.listdir(photo_dir):
        m = FILENAME_RE.match(fname)
        if not m:
            continue
        path = os.path.join(photo_dir, fname)
        try:
            st = os.stat(path)
        except OSError:
            continue
        if st.st_size < min_bytes:
            continue  # placeholder / blank
        num = int(m.group("num"))
        name = m.group("name").replace("_", " ")
        if num not in best or st.st_mtime > best[num][0]:
            best[num] = (st.st_mtime, path, name)
    return {num: (path, name) for num, (_mt, path, name) in best.items()}


def sangat_has_photo(db: Session, sangat_id: str) -> bool:
    row = db.execute(
        text("SELECT photo_file_id FROM sangat WHERE id = :sid"), {"sid": sangat_id}
    ).first()
    return bool(row and row[0])


def main() -> int:
    ap = argparse.ArgumentParser(description="Import sevadar profile photos.")
    ap.add_argument("photo_dir", help="Directory of {number}_{Centre}_{Name}.jpg files")
    ap.add_argument("--dry-run", action="store_true", help="Report only; change nothing")
    ap.add_argument(
        "--limit", type=int, default=0, help="Process at most N matched photos (0 = all)"
    )
    ap.add_argument(
        "--min-bytes", type=int, default=6000, help="Skip files smaller than this (placeholders)"
    )
    ap.add_argument(
        "--no-skip-existing", action="store_true", help="Re-import even if a photo exists"
    )
    args = ap.parse_args()

    if not os.path.isdir(args.photo_dir):
        print(f"ERROR: not a directory: {args.photo_dir}", file=sys.stderr)
        return 2

    with Session(engine) as db:
        num_to_sangat, collisions = build_number_to_sangat(db)
        chosen = choose_best_files(args.photo_dir, args.min_bytes)

        print(
            f"photos (best per number): {len(chosen)} | "
            f"sevadars with qr-number: {len(num_to_sangat)} "
            f"| ambiguous (colliding) numbers excluded: {len(collisions)}",
            flush=True,
        )

        stats: defaultdict[str, int] = defaultdict(int)
        mismatches: list[str] = []
        no_sangat: list[int] = []
        done = 0

        for num in sorted(chosen):
            path, fname_name = chosen[num]
            if num in collisions:
                stats["skipped_collision"] += 1  # number maps to >1 sevadar — ambiguous
                continue
            match = num_to_sangat.get(num)
            if match is None:
                stats["unmatched_no_sangat"] += 1
                no_sangat.append(num)
                continue
            sangat_id, sangat_name = match

            # Name sanity check — guard against number drift attaching the wrong face.
            if not _names_agree(fname_name, sangat_name):
                stats["skipped_name_mismatch"] += 1
                mismatches.append(f"{num}: file='{fname_name}' db='{sangat_name}'")
                continue

            if not args.no_skip_existing and sangat_has_photo(db, sangat_id):
                stats["skipped_existing"] += 1
                continue

            if args.dry_run:
                stats["would_import"] += 1
                done += 1
            else:
                try:
                    with open(path, "rb") as fh:
                        raw = fh.read()
                    set_sangat_photo(db, sangat_id, raw, os.path.basename(path), "photo-import")
                    stats["imported"] += 1
                    done += 1
                except Exception as exc:  # noqa: BLE001
                    stats["errors"] += 1
                    print(f"  ERROR num={num} {sangat_id}: {exc}", flush=True)

            if done and done % 200 == 0:
                print(f"  ...{done} processed", flush=True)
            if args.limit and done >= args.limit:
                break

        print("\n=== summary ===", flush=True)
        for k in sorted(stats):
            print(f"  {k}: {stats[k]}")
        if mismatches:
            print(f"\nname mismatches (skipped) — first 15 of {len(mismatches)}:")
            for line in mismatches[:15]:
                print(f"  {line}")
        if no_sangat:
            print(f"\nphoto numbers with no sevadar: {len(no_sangat)} (e.g. {no_sangat[:10]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
