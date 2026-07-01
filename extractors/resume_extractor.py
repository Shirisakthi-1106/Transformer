"""
extractors/resume_extractor.py

Extracts candidate fields from a PDF resume.

This is unstructured prose, so extraction relies on regex / heuristic
patterns rather than fixed fields. We deliberately keep this conservative:
if a pattern doesn't confidently match, we return null for that field
rather than guess (design doc philosophy — "honestly empty").

Scope cuts (design doc §7):
  - Only PDF is handled, not DOCX.
  - Only single-column resume layouts are reliably parsed. Multi-column
    templates (a sidebar with Skills/Education next to a main column
    with Objective/Experience) cause pdfplumber's linear text extraction
    to interleave the two columns line-by-line, which can corrupt
    section-heading-dependent heuristics (name, skills). We considered
    a coordinate-based column-detection fix (using word x0/x1/top
    positions to reconstruct columns before parsing) and prototyped it,
    but every resume template breaks differently — the prototype that
    fixed one real-world two-column resume produced new artifacts on a
    different one, with the fix's complexity growing faster than its
    reliability. Given the assignment's time-boxed, one-page-design-doc
    scope, true layout-aware parsing (e.g. via a dedicated PDF layout
    library or a vision-based approach) is the right tool for this and
    is left as a documented future improvement, not bolted on here.
"""

import re
import pdfplumber
from schema import FieldValue, SOURCE_RESUME


EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
# Matches common phone formats: +91 98765 43210, (987) 654-3210, 9876543210 etc.
PHONE_RE = re.compile(r"(\+?\d{1,3}[\s-]?)?\(?\d{3,5}\)?[\s-]?\d{3,4}[\s-]?\d{3,4}")


def _extract_text(filepath: str) -> str:
    try:
        text = ""
        with pdfplumber.open(filepath) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
        return text
    except Exception as e:
        print(f"[validate_input] WARNING: Could not read resume PDF {filepath} ({e}) — skipping source.")
        return ""


def _looks_like_name(line: str) -> bool:
    """
    A name-like line should be mostly alphabetic words, no digits,
    and not contain '@' (email) or look like a phone number / icon.
    This guards against picking up a "📞 +91 ..." contact line that
    happens to be short and email-free but is clearly not a name.
    """
    if not line:
        return False
    if EMAIL_RE.search(line):
        return False
    if any(ch.isdigit() for ch in line):
        return False
    # Strip common icon/symbol characters before checking word shape
    cleaned = re.sub(r"[^\w\s]", "", line, flags=re.UNICODE).strip()
    if not cleaned:
        return False
    words = cleaned.split()
    if not (1 <= len(words) <= 5):
        return False
    # Every "word" should be alphabetic (allows hyphens/apostrophes in names)
    return all(re.fullmatch(r"[A-Za-z'.-]+", w) for w in words)


def _guess_name(text: str) -> str:
    """
    Heuristic: the candidate's name is very likely the first non-empty
    line of the resume that actually LOOKS like a name (most templates
    put it at the top, larger font) — not just the first short line,
    since contact-icon lines (e.g. a phone-icon glyph + number) can
    also be short and email-free.

    This is a deliberately simple heuristic — documented as an edge
    case we'd improve with more time (NER model) in the design doc.
    """
    for line in text.splitlines():
        line = line.strip()
        if _looks_like_name(line):
            return line
    return None


def _strip_category_prefix(tok: str) -> str:
    """
    Some resumes group skills under inline category labels on the same
    line as the values, e.g. "Programming: Python" or "Core Areas:
    Machine Learning" (as opposed to the category being its own
    heading line). When our comma/newline split lands on a chunk that
    still has "Category: " stuck to the front of the first value, this
    strips it — keeping only the part after the last colon.

    We only strip up to the LAST colon (not greedily remove everything
    before any colon) in case a skill name itself legitimately contains
    one — unlikely in practice, but keeps the function honest about
    what it's doing rather than being maximally aggressive.

    Found via real-world testing: a resume with "Programming: Python,
    R, C, SQL" was producing the skill token "Programming: Python"
    instead of just "Python" before this fix.
    """
    if ":" in tok:
        tok = tok.rsplit(":", 1)[-1]
    return tok.strip()


def _is_valid_skill_token(tok: str) -> bool:
    """
    Rejects tokens that look like prose fragments rather than a skill
    name: sentences end with '.', contain stopwords like 'and'/'where'
    in a sentence-like position, or are simply too long to be a single
    skill name. This guards against grabbing a tagline/summary sentence
    that happens to sit near the word 'Skills' in the resume.
    """
    if not tok:
        return False
    if tok.endswith("."):
        return False
    words = tok.split()
    if not (1 <= len(words) <= 4):
        return False
    # Reject if it contains common sentence-connective words — a real
    # skill name ("Power BI", "Data Analysis") doesn't normally contain
    # these, but a stray sentence fragment often does.
    sentence_connectives = {"where", "and", "the", "intersect", "with", "for", "of"}
    lowered_words = {w.lower().strip(".,") for w in words}
    if lowered_words & sentence_connectives:
        return False
    return True


def _guess_skills(text: str) -> list:
    """
    Looks for a 'Skills' section header and extracts comma/bullet
    separated tokens beneath it. If no such section is found, returns
    an empty list rather than scanning the whole document (which would
    risk false positives — e.g. picking up company names as skills).

    Only matches a "Skills" line that looks like an actual section
    heading (short line, optionally followed by a colon) — not just
    any occurrence of the word "skills" inside a sentence, which could
    otherwise anchor the window inside an unrelated paragraph (e.g. a
    tagline like "...where software, data, and engineering systems
    intersect, with strong analytical skills.").
    """
    # Match a line that is JUST the word "skills" (optionally with a
    # trailing colon and surrounding whitespace) — a real section
    # heading. We allow trailing/leading whitespace and optional
    # leading bullet/dash characters that PDF extraction sometimes
    # leaves behind, and we tolerate the heading being immediately
    # followed by content on the same line in some templates
    # (e.g. "Skills: Python, SQL, ...").
    heading_match = re.search(
        r"(?im)^[ \t\-•]*skills[ \t]*:?[ \t]*$",
        text
    )

    if not heading_match:
        # Fallback: "Skills:" followed by content on the SAME line
        # (common in single-line-per-section templates).
        same_line_match = re.search(r"(?im)^[ \t\-•]*skills[ \t]*:[ \t]*(\S.*)$", text)
        if same_line_match:
            idx = same_line_match.start(1)
        else:
            return []
    else:
        idx = heading_match.end()

    # Take a window of text after the "Skills" heading up to the next
    # likely section heading or end of document.
    window = text[idx: idx + 600]
    next_heading = re.search(
        r"\n(experience|education|projects|certifications|summary|profile)\b",
        window, re.IGNORECASE
    )
    if next_heading:
        window = window[:next_heading.start()]

    # Split on commas, bullets, or newlines
    raw_tokens = re.split(r"[,•\n]", window)
    skills = []
    for tok in raw_tokens:
        tok = tok.strip(" -:\t")
        tok = _strip_category_prefix(tok)
        if tok and tok.lower() != "skills" and _is_valid_skill_token(tok):
            skills.append(tok)
    return skills


def extract_resume(filepath: str) -> dict:
    text = _extract_text(filepath)
    if not text.strip():
        return {}

    record = {}

    name = _guess_name(text)
    if name:
        record["full_name"] = FieldValue(name, SOURCE_RESUME, "heuristic:first_line")

    emails = EMAIL_RE.findall(text)
    record["emails"] = [FieldValue(e, SOURCE_RESUME, "regex:email") for e in dict.fromkeys(emails)]

    phones = [m.group().strip() for m in PHONE_RE.finditer(text) if len(re.sub(r"\D", "", m.group())) >= 10]
    record["phones"] = [FieldValue(p, SOURCE_RESUME, "regex:phone") for p in dict.fromkeys(phones)]

    skills = _guess_skills(text)
    record["skills"] = [FieldValue(s, SOURCE_RESUME, "heuristic:skills_section") for s in skills]

    record["_raw_text"] = text  # kept for experience/education parsing if extended later

    return record
