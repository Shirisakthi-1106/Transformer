"""
schema.py

Defines the canonical internal data model — the fixed shape every candidate
profile is built into, regardless of which sources were available.

Key design decision (from design doc §2):
  - The shape is ALWAYS complete (every field exists).
  - The VALUES may be null/empty if no source provided that data.
  - "null is honest, invented is dangerous."
"""

from dataclasses import dataclass, field
from typing import Optional


# ── Source identifiers ────────────────────────────────────────────────────
# Every value we extract is tagged with exactly one of these, so provenance
# and trust-ranking logic always have a fixed vocabulary to work with.
SOURCE_RESUME = "resume"
SOURCE_GITHUB = "github"
SOURCE_CSV = "recruiter_csv"
SOURCE_NOTES = "recruiter_notes"

ALL_SOURCES = [SOURCE_RESUME, SOURCE_GITHUB, SOURCE_CSV, SOURCE_NOTES]


@dataclass
class FieldValue:
    """
    A single value extracted from a single source, before merging.

    This is the atomic unit the merge stage operates on. Every extractor
    emits a list of these per field — never a raw string/number directly —
    so that provenance is captured at the point of extraction, not
    reconstructed later.
    """
    value: object          # the raw extracted value (str, list, dict, etc.)
    source: str            # one of ALL_SOURCES
    method: str = "direct" # how it was obtained, e.g. "direct", "regex", "api_field"


@dataclass
class ProvenanceEntry:
    """One row of the provenance table in the final output."""
    field: str
    source: str
    method: str


@dataclass
class SkillEntry:
    name: str
    confidence: float
    sources: list


@dataclass
class ExperienceEntry:
    company: Optional[str] = None
    title: Optional[str] = None
    start: Optional[str] = None   # YYYY-MM
    end: Optional[str] = None     # YYYY-MM or "present"
    summary: Optional[str] = None


@dataclass
class EducationEntry:
    institution: Optional[str] = None
    degree: Optional[str] = None
    field: Optional[str] = None
    end_year: Optional[int] = None


@dataclass
class Location:
    city: Optional[str] = None
    region: Optional[str] = None
    country: Optional[str] = None  # ISO-3166 alpha-2


@dataclass
class Links:
    github: Optional[str] = None
    portfolio: Optional[str] = None
    other: list = field(default_factory=list)


@dataclass
class CandidateProfile:
    """
    The canonical internal record (design doc §2).

    This is ALWAYS fully shaped — every field is present — but values
    default to None/[] when no source supplied them. This object is built
    once per candidate by the merge stage and never mutated by the
    projection layer (Stage 8 reads from it, it doesn't write back).
    """
    candidate_id: str
    full_name: Optional[str] = None
    emails: list = field(default_factory=list)
    phones: list = field(default_factory=list)
    location: Optional[Location] = None
    links: Links = field(default_factory=Links)
    headline: Optional[str] = None
    years_experience: Optional[float] = None
    skills: list = field(default_factory=list)        # list[SkillEntry]
    experience: list = field(default_factory=list)     # list[ExperienceEntry]
    education: list = field(default_factory=list)       # list[EducationEntry]
    provenance: list = field(default_factory=list)      # list[ProvenanceEntry]
    overall_confidence: float = 0.0
