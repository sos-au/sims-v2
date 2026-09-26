#!/usr/bin/env python3
"""Targeted fix: replace HMAC-SHA256 digests in qr_credential.token_digest
with the original raw QR tokens from the legacy Django database.

Background
----------
The v2 migration ran ``digest_token(token)`` which computed
``HMAC-SHA256(raw_token, SECRET_KEY)`` and stored the 64-char hex digest
in ``qr_credential.token_digest``.  The current branch removes the
SECRET_KEY dependency and stores raw tokens directly.  This script
reverses the one-way digest by matching legacy raw tokens to their
computed digests and writing the raw token back.

Usage
-----
    python fix_qr_token_digest.py

The script expects the following files in the same directory:
    - database.sqlite   (v2 database — will be MODIFIED)
    - legacy_db.sqlite3  (Django legacy database — read only)
    - SECRET_KEY         (contains SIMS_SECRET_KEY=<value>)

Safety
------
- Creates a backup of database.sqlite before any writes.
- Runs in a single transaction with rollback on any error.
- Dry-run mode available via --dry-run flag.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import shutil
import sqlite3
import sys
from pathlib import Path


def load_secret_key(path: Path) -> str:
    """Read the SECRET_KEY value from the key file."""
    text = path.read_text().strip()
    if text.startswith("SIMS_SECRET_KEY="):
        return text.split("=", 1)[1]
    return text


def compute_digest(raw_token: str, secret_key: str) -> str:
    """Reproduce the HMAC-SHA256 digest that the migration computed."""
    return hmac.new(
        secret_key.encode("utf-8"),
        raw_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Replace HMAC digests in qr_credential.token_digest with raw tokens."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute matches but do not write to the database.",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory that contains the three input files.",
    )
    args = parser.parse_args()

    base_dir: Path = args.dir
    v2_db_path = base_dir / "database.sqlite"
    legacy_db_path = base_dir / "legacy_db.sqlite3"
    secret_key_path = base_dir / "SECRET_KEY"

    for p in (v2_db_path, legacy_db_path, secret_key_path):
        if not p.exists():
            print(f"ERROR: required file not found: {p}", file=sys.stderr)
            return 1

    secret_key = load_secret_key(secret_key_path)
    if not secret_key:
        print("ERROR: SECRET_KEY is empty", file=sys.stderr)
        return 1

    # ------------------------------------------------------------------
    # Step 1: Read raw QR tokens from the legacy Django database
    # ------------------------------------------------------------------
    legacy_conn = sqlite3.connect(f"file://{legacy_db_path}?mode=ro", uri=True)
    legacy_cur = legacy_conn.cursor()
    legacy_cur.execute(
        "SELECT id, qr_code FROM sevamgmt_sevadar "
        "WHERE qr_code IS NOT NULL AND qr_code != ''"
    )
    legacy_rows = legacy_cur.fetchall()
    legacy_conn.close()
    print(f"Legacy DB: {len(legacy_rows)} sevadars with QR codes")

    # ------------------------------------------------------------------
    # Step 2: Build a digest → raw_token lookup
    # ------------------------------------------------------------------
    digest_to_raw: dict[str, str] = {}
    for _sid, raw_token in legacy_rows:
        digest = compute_digest(raw_token, secret_key)
        if digest in digest_to_raw and digest_to_raw[digest] != raw_token:
            print(
                f"WARNING: digest collision for {digest}: "
                f"{digest_to_raw[digest]!r} vs {raw_token!r}",
                file=sys.stderr,
            )
        digest_to_raw[digest] = raw_token
    print(f"Built {len(digest_to_raw)} digest→raw_token mappings")

    # ------------------------------------------------------------------
    # Step 3: Read current v2 qr_credential rows
    # ------------------------------------------------------------------
    v2_conn = sqlite3.connect(f"file://{v2_db_path}?mode=ro", uri=True)
    v2_cur = v2_conn.cursor()
    v2_cur.execute("SELECT id, token_digest, kind, status FROM qr_credential")
    v2_rows = v2_cur.fetchall()
    v2_conn.close()
    print(f"v2 DB: {len(v2_rows)} QR credentials")

    # ------------------------------------------------------------------
    # Step 4: Match and prepare updates
    # ------------------------------------------------------------------
    updates: list[tuple[str, str]] = []  # (raw_token, credential_id)
    unmatched: list[str] = []
    already_raw: list[str] = []

    for cred_id, token_digest, kind, status in v2_rows:
        if token_digest in digest_to_raw:
            raw = digest_to_raw[token_digest]
            updates.append((raw, cred_id))
        elif len(token_digest) != 64 or not all(
            c in "0123456789abcdef" for c in token_digest
        ):
            # Not a 64-char hex string — probably already a raw token
            already_raw.append(cred_id)
        else:
            unmatched.append(cred_id)

    print(f"\nResults:")
    print(f"  Matched (will update):  {len(updates)}")
    print(f"  Already raw (skip):     {len(already_raw)}")
    print(f"  Unmatched (skip):       {len(unmatched)}")

    if unmatched:
        print(f"\n  WARNING: {len(unmatched)} credentials have 64-char hex digests "
              "with no matching legacy token. These will NOT be updated.")
        for uid in unmatched[:5]:
            print(f"    - {uid}")
        if len(unmatched) > 5:
            print(f"    ... and {len(unmatched) - 5} more")

    if not updates:
        print("\nNothing to update.")
        return 0

    if args.dry_run:
        print(f"\n[DRY RUN] Would update {len(updates)} rows. No changes made.")
        # Show a few samples
        for raw, cid in updates[:3]:
            print(f"  {cid}: digest → {raw!r}")
        return 0

    # ------------------------------------------------------------------
    # Step 5: Back up and apply updates
    # ------------------------------------------------------------------
    backup_path = v2_db_path.with_suffix(".sqlite.bak")
    if backup_path.exists():
        print(f"\nBackup already exists at {backup_path}")
        print("Remove it manually if you want a fresh backup.")
    else:
        shutil.copy2(v2_db_path, backup_path)
        print(f"\nBackup created: {backup_path}")

    v2_conn = sqlite3.connect(str(v2_db_path))
    v2_cur = v2_conn.cursor()
    try:
        v2_cur.execute("BEGIN TRANSACTION")
        v2_cur.executemany(
            "UPDATE qr_credential SET token_digest = ? WHERE id = ?",
            updates,
        )
        v2_conn.commit()
        print(f"Updated {len(updates)} rows successfully.")
    except Exception as exc:
        v2_conn.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        print("Transaction rolled back. No changes applied.", file=sys.stderr)
        return 1
    finally:
        v2_conn.close()

    # ------------------------------------------------------------------
    # Step 6: Verify
    # ------------------------------------------------------------------
    v2_conn = sqlite3.connect(f"file://{v2_db_path}?mode=ro", uri=True)
    v2_cur = v2_conn.cursor()
    v2_cur.execute(
        "SELECT COUNT(*) FROM qr_credential "
        "WHERE LENGTH(token_digest) = 64 "
        "AND token_digest NOT LIKE '%=%'"
    )
    remaining_hex = v2_cur.fetchone()[0]
    v2_cur.execute("SELECT COUNT(*) FROM qr_credential")
    total = v2_cur.fetchone()[0]
    v2_conn.close()

    print(f"\nVerification:")
    print(f"  Total credentials:          {total}")
    print(f"  Still 64-char hex (digest): {remaining_hex}")
    print(f"  Converted to raw token:     {total - remaining_hex}")

    if remaining_hex > 0 and not unmatched:
        print("\nWARNING: Some rows still have digest values but were not expected.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
