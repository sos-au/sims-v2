"""Seed the clean language catalog and migrate sevadar languages.

The legacy system had ENG/HIN/PUN checkboxes + a messy ``other_languages``
free-text. This builds ONE clean catalog and migrates:
  - the structured sevamgmt_sevadar_languages links (ENG/HIN/PUN), and
  - the free-text other_languages, normalised (typos fixed, combos split,
    noise dropped) into the same structured links.

Idempotent. Run inside the app container:  python -m scripts.migrate_languages
"""

import re
import sqlite3

from sqlmodel import Session, text

from app.core.database import engine
from app.models.base import new_uuid

# (code, name) — the clean catalog: English/Hindi/Punjabi + the real languages
# that appeared in the legacy free-text, de-duplicated.
CATALOG = [
    ("ENG", "English"),
    ("HIN", "Hindi"),
    ("PUN", "Punjabi"),
    ("GUJ", "Gujarati"),
    ("SIN", "Sindhi"),
    ("MAR", "Marathi"),
    ("URD", "Urdu"),
    ("TGL", "Tagalog"),
    ("NEP", "Nepali"),
    ("TAM", "Tamil"),
    ("BEN", "Bengali"),
    ("TEL", "Telugu"),
    ("SAN", "Sanskrit"),
    ("HAR", "Haryanvi"),
    ("DOG", "Dogri"),
    ("ODI", "Odia"),
    ("GER", "German"),
    ("SPA", "Spanish"),
    ("MAL", "Malay"),
    ("IND", "Indonesian"),
    ("JPN", "Japanese"),
    ("FRE", "French"),
    ("KOR", "Korean"),
    ("GRE", "Greek"),
    ("MAC", "Macedonian"),
    ("CEB", "Cebuano"),
    ("BHO", "Bhojpuri"),
    ("SWA", "Swahili"),
    ("ARA", "Arabic"),
    ("CHI", "Chinese"),
    ("ITA", "Italian"),
    ("POL", "Polish"),
    ("MWR", "Marwari"),
    ("ZUL", "Zulu"),
    ("PAH", "Pahari"),
]

CODE_NAME = {"ENG": "English", "HIN": "Hindi", "PUN": "Punjabi"}

# normalised free-text token -> canonical catalog name
NORMALIZE = {
    "english": "English",
    "hindi": "Hindi",
    "punjabi": "Punjabi",
    "gujarati": "Gujarati",
    "gujrati": "Gujarati",
    "sindhi": "Sindhi",
    "marathi": "Marathi",
    "urdu": "Urdu",
    "tagalog": "Tagalog",
    "nepali": "Nepali",
    "tamil": "Tamil",
    "bengali": "Bengali",
    "bangla": "Bengali",
    "telugu": "Telugu",
    "telegu": "Telugu",
    "telgu": "Telugu",
    "sanskrit": "Sanskrit",
    "haryanvi": "Haryanvi",
    "dogri": "Dogri",
    "odia": "Odia",
    "odiya": "Odia",
    "german": "German",
    "spanish": "Spanish",
    "malay": "Malay",
    "malaysian": "Malay",
    "indonesian": "Indonesian",
    "bahasa indonesia": "Indonesian",
    "bahasa": "Indonesian",
    "japanese": "Japanese",
    "french": "French",
    "korean": "Korean",
    "greek": "Greek",
    "macedonian": "Macedonian",
    "cebuano": "Cebuano",
    "bhojpuri": "Bhojpuri",
    "swahili": "Swahili",
    "swaheri": "Swahili",
    "arabic": "Arabic",
    "chinese": "Chinese",
    "italian": "Italian",
    "polish": "Polish",
    "marwadi": "Marwari",
    "marwari": "Marwari",
    "zulu": "Zulu",
    "himachali": "Pahari",
    "pahari": "Pahari",
    "filipino": "Tagalog",
    "phillipines": "Tagalog",
    "nepalese": "Nepali",
    "telagu": "Telugu",
}

# qualifier words stripped from a token before matching ("conversational french")
_QUALIFIER = re.compile(r"^(a bit of|conversational|basic|can understand|understand|some)\s+")


def free_text_names(raw: str) -> list[str]:
    """Cleaned canonical names from a messy other_languages value."""
    s = (raw or "").lower()
    s = re.sub(r"\(.*?\)", " ", s)  # drop "(basic)" etc.
    out, unknown = [], []
    for tok in re.split(r"[,/&]| and ", s):
        tok = _QUALIFIER.sub("", tok.strip()).strip()
        if not tok or "learning" in tok:  # skip "learning spanish"
            continue
        name = NORMALIZE.get(tok)
        if name:
            out.append(name)
        else:
            unknown.append(tok)
    free_text_names.unknown.update(unknown)  # type: ignore[attr-defined]
    return out


free_text_names.unknown = set()  # type: ignore[attr-defined]

lite = sqlite3.connect("legacy_db.sqlite3")
lite.row_factory = sqlite3.Row

with Session(engine) as s:
    # --- 1. seed the catalog (FK-safe re-seed) ---
    s.execute(text("DELETE FROM sevadar_language"))
    s.execute(text("DELETE FROM language"))
    name_to_id: dict[str, str] = {}
    for code, name in CATALOG:
        lid = new_uuid()
        name_to_id[name] = lid
        s.execute(
            text(
                "INSERT INTO language (id, code, name, is_active, created_at, updated_at) "
                "VALUES (:id, :code, :name, 1, NOW(), NOW())"
            ),
            {"id": lid, "code": code, "name": name},
        )
    s.commit()

    # --- 2. (first_name, mobile) -> new sevadar id ---
    sevadar_by_key: dict[tuple, str] = {}
    for r in s.execute(
        text(
            "SELECT sv.id AS sid, m.first_name AS fn, m.mobile AS mob "
            "FROM sevadar sv JOIN member m ON m.id = sv.member_id"
        )
    ):
        sevadar_by_key[(r.fn, r.mob)] = r.sid

    seen: set[tuple[str, str]] = set()
    inserted = unmatched = 0

    def link(sid: str, name: str) -> None:
        global inserted
        lid = name_to_id.get(name)
        if not lid or (sid, lid) in seen:
            return
        seen.add((sid, lid))
        s.execute(
            text(
                "INSERT INTO sevadar_language "
                "(id, sevadar_id, language_id, created_at, updated_at) "
                "VALUES (:id, :sid, :lid, NOW(), NOW())"
            ),
            {"id": new_uuid(), "sid": sid, "lid": lid},
        )
        inserted += 1

    # --- 3. structured ENG/HIN/PUN links ---
    for r in lite.execute(
        "SELECT p.first_name AS fn, p.mobile AS mob, sl.codes_id AS code "
        "FROM sevamgmt_sevadar_languages sl "
        "JOIN sevamgmt_sevadar sv ON sv.id = sl.sevadar_id "
        "JOIN sangat_person p ON p.id = sv.person_id"
    ):
        sid = sevadar_by_key.get((r["fn"], r["mob"]))
        if not sid:
            unmatched += 1
            continue
        name = CODE_NAME.get(r["code"])
        if name:
            link(sid, name)

    # --- 4. cleaned free-text ---
    ft_added = 0
    for r in lite.execute(
        "SELECT p.first_name AS fn, p.mobile AS mob, sv.other_languages AS other "
        "FROM sevamgmt_sevadar sv JOIN sangat_person p ON p.id = sv.person_id "
        "WHERE sv.other_languages IS NOT NULL AND TRIM(sv.other_languages) <> ''"
    ):
        sid = sevadar_by_key.get((r["fn"], r["mob"]))
        if not sid:
            continue
        for name in free_text_names(r["other"]):
            before = inserted
            link(sid, name)
            ft_added += inserted - before

    s.commit()

print(f"catalog languages:        {len(CATALOG)}")
print(f"sevadar_language links:   {inserted}  (incl. {ft_added} from cleaned free-text)")
print(f"unmatched sevadars:       {unmatched}")
print(f"dropped unknown tokens:   {sorted(free_text_names.unknown)}")  # type: ignore[attr-defined]
