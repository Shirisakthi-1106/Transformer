"""
pipeline/normalize.py

Stage 4 of the pipeline (design doc §1): Normalize & Canonicalize.

Two distinct jobs, kept in one file because they're both "make this
value consistent" but operate on different things:

  normalize_phone()  -> reformats the SAME value into a standard shape
                         (E.164). This is about FORMAT.

  canonicalize_skill() -> maps DIFFERENT spellings of the SAME concept
                         to one name (JS -> JavaScript). This is about
                         IDENTITY.

  normalize_date()   -> dates to YYYY-MM, the format chosen in the
                         design doc because it's sortable as a string
                         and matches how most resumes report experience
                         (month-level granularity, not day-level).
"""

import re


# ── Phone normalization ────────────────────────────────────────────────────
def normalize_phone(raw: str, default_country_code: str = "91") -> str:
    """
    Converts a loosely-formatted phone number to E.164 (+<countrycode><digits>).

    We do NOT use a heavy phone-parsing library here (kept dependency-light
    per the assignment's "don't over-engineer" spirit) — instead a
    pragmatic rule:
        - strip all non-digit characters except a leading '+'
        - if it already starts with '+', trust it
        - if it's exactly 10 digits, assume the default country code
        - otherwise, return None (we'd rather omit than guess wrong —
          design doc philosophy)
    """
    if not raw:
        return None

    raw = raw.strip()
    has_plus = raw.startswith("+")
    digits = re.sub(r"\D", "", raw)

    if not digits:
        return None

    if has_plus:
        return f"+{digits}"

    if len(digits) == 10:
        return f"+{default_country_code}{digits}"

    if len(digits) > 10:
        # Already includes a country code, just missing the '+'
        return f"+{digits}"

    # Too short to be confident — honestly empty rather than wrong-but-confident
    return None


# ── Date normalization ─────────────────────────────────────────────────────
MONTHS = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
    "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}


def normalize_date(raw: str) -> str:
    """
    Converts assorted date text to YYYY-MM.

    Handles:
      "March 2020"   -> "2020-03"
      "Mar 2020"     -> "2020-03"
      "2020-03"      -> "2020-03"   (already normalized)
      "2020"         -> "2020-01"  (ambiguous — flagged by caller, see merge.py edge case)
      "present" / "current" -> "present"
      anything unparseable -> None
    """
    if not raw:
        return None
    raw = raw.strip().lower()

    if raw in ("present", "current", "ongoing", "now"):
        return "present"

    # Already YYYY-MM
    if re.fullmatch(r"\d{4}-\d{2}", raw):
        return raw

    # "March 2020" / "Mar 2020"
    m = re.fullmatch(r"([a-zA-Z]+)\.?\s+(\d{4})", raw)
    if m:
        month_str, year = m.groups()
        month_key = month_str[:3]
        if month_key in MONTHS:
            return f"{year}-{MONTHS[month_key]}"

    # Year only — ambiguous, default to January and let caller flag it
    if re.fullmatch(r"\d{4}", raw):
        return f"{raw}-01"

    return None


# ── Skill canonicalization ─────────────────────────────────────────────────
# Maps common aliases/abbreviations to one canonical display name.
# This list is intentionally small and explicit (not ML-based) so the
# mapping is deterministic and explainable — a core constraint from
# the assignment ("deterministic & explainable").
SKILL_CANONICAL_MAP = {
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "py": "Python",
    "python": "Python",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "ai": "Artificial Intelligence",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "react": "React",
    "reactjs": "React",
    "react.js": "React",
    "sql": "SQL",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "java": "Java",
    "c++": "C++",
    "cpp": "C++",
    "go": "Go",
    "golang": "Go",
    "rust": "Rust",
    "aws": "AWS",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "k8s": "Kubernetes",
    "html": "HTML",
    "css": "CSS",
}


def canonicalize_skill(raw: str) -> str:
    """
    Maps a raw skill string to its canonical display name.
    Unknown skills are title-cased and returned as-is (we don't drop
    skills just because they're not in our small known-alias map —
    only the SPELLING is standardized for known aliases).
    """
    if not raw:
        return None
    key = raw.strip().lower()
    if key in SKILL_CANONICAL_MAP:
        return SKILL_CANONICAL_MAP[key]
    return raw.strip().title()


# ── Country normalization (best-effort) ────────────────────────────────────
COUNTRY_TO_ISO = {
    "india": "IN", "in": "IN",
    "united states": "US", "usa": "US", "us": "US",
    "united kingdom": "GB", "uk": "GB",
    "canada": "CA",
    "germany": "DE",
    "australia": "AU",
    "singapore": "SG",
}


def normalize_country(raw: str) -> str:
    """
    Best-effort mapping of free-text country names to ISO-3166 alpha-2
    (design doc §2). Unknown countries return None rather than a guess.
    """
    if not raw:
        return None
    key = raw.strip().lower()
    return COUNTRY_TO_ISO.get(key)
