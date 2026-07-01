"""
extractors/notes_extractor.py

Extracts candidate fields from free-text recruiter notes (.txt).

This is the LEAST structured, lowest-trust source (design doc §3/§4 —
base confidence 0.25, "rough, intuition-based"). We only pull out
things we can find with high-precision patterns (email, phone) and
treat everything else as an unstructured "summary" blob that a human
could read but we don't try to parse further.
"""

import re
from schema import FieldValue, SOURCE_NOTES

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"(\+?\d{1,3}[\s-]?)?\(?\d{3,5}\)?[\s-]?\d{3,4}[\s-]?\d{3,4}")

# A tiny, deliberately conservative skill keyword list — recruiter notes
# are informal ("strong Python skills", "knows React") so we look for
# common tech keywords rather than a fixed "Skills:" section like resumes.
SKILL_KEYWORDS = [
    "python", "javascript", "java", "react", "node", "sql", "aws",
    "docker", "kubernetes", "go", "rust", "typescript", "c++", "machine learning",
]


def _guess_name(text: str):
    """
    Recruiter notes often start with the candidate's name
    (e.g. "Sakthi - strong Python skills, based in Chennai").
    We take the text before the first hyphen/dash/colon as a name
    candidate, but only if it looks name-like (<=4 words, no digits).
    """
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    split = re.split(r"[-:]", first_line, maxsplit=1)
    candidate = split[0].strip()
    if candidate and len(candidate.split()) <= 4 and not any(c.isdigit() for c in candidate):
        return candidate
    return None


def extract_notes(filepath: str) -> dict:
    try:
        with open(filepath, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        print(f"[validate_input] WARNING: Notes file not found: {filepath} — skipping source.")
        return {}
    except Exception as e:
        print(f"[validate_input] WARNING: Could not read notes {filepath} ({e}) — skipping source.")
        return {}

    if not text.strip():
        return {}

    record = {}

    name = _guess_name(text)
    if name:
        record["full_name"] = FieldValue(name, SOURCE_NOTES, "heuristic:leading_phrase")

    emails = EMAIL_RE.findall(text)
    record["emails"] = [FieldValue(e, SOURCE_NOTES, "regex:email") for e in dict.fromkeys(emails)]

    phones = [m.group().strip() for m in PHONE_RE.finditer(text) if len(re.sub(r"\D", "", m.group())) >= 10]
    record["phones"] = [FieldValue(p, SOURCE_NOTES, "regex:phone") for p in dict.fromkeys(phones)]

    lower = text.lower()
    found_skills = [kw for kw in SKILL_KEYWORDS if kw in lower]
    record["skills"] = [FieldValue(s, SOURCE_NOTES, "keyword_match") for s in found_skills]

    record["_raw_text"] = text.strip()

    return record
