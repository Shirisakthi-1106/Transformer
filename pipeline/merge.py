"""
pipeline/merge.py

Stages 5 & 6 of the pipeline (design doc §1): Merge & Resolve, Confidence.

This is the heart of the assignment — three responsibilities:

  1. ENTITY RESOLUTION  — given records from multiple sources, figure out
     which ones describe the SAME candidate, so we merge the right things
     together. Priority: email > phone > fuzzy name (design doc §6,
     edge case "Duplicate candidate / no email").

  2. CONFLICT RESOLUTION — for a single field where sources disagree,
     pick a winner using the field-level trust order from design doc §3.

  3. CONFIDENCE SCORING — score how sure we are about each winning value,
     using the formula from design doc §4:
         confidence = base_trust(winning_source)
                      + 0.05 * (agreeing sources)
                      - 0.10 * (contradicting sources)
                      clamped to [0.0, 1.0]
"""

import uuid
import difflib

from schema import (
    CandidateProfile, Location, Links, SkillEntry, ProvenanceEntry,
    SOURCE_RESUME, SOURCE_GITHUB, SOURCE_CSV, SOURCE_NOTES,
)
from pipeline.normalize import normalize_phone, normalize_date, canonicalize_skill, normalize_country


# ── Design doc §3: field-level trust order (LinkedIn removed — scope cut) ──
TRUST_ORDER = {
    "full_name":  [SOURCE_RESUME, SOURCE_GITHUB, SOURCE_CSV, SOURCE_NOTES],
    "emails":     [SOURCE_RESUME, SOURCE_CSV, SOURCE_NOTES, SOURCE_GITHUB],
    "phones":     [SOURCE_RESUME, SOURCE_CSV, SOURCE_NOTES],
    "location":   [SOURCE_RESUME, SOURCE_GITHUB],
    "headline":   [SOURCE_RESUME, SOURCE_GITHUB],
    "skills":     [SOURCE_GITHUB, SOURCE_RESUME, SOURCE_NOTES],
    "experience": [SOURCE_RESUME, SOURCE_NOTES],
    "education":  [SOURCE_RESUME],
}

# ── Design doc §4: base confidence per source ───────────────────────────────
BASE_CONFIDENCE = {
    SOURCE_RESUME: 0.80,
    SOURCE_GITHUB: 0.60,
    SOURCE_CSV: 0.55,
    SOURCE_NOTES: 0.25,
}

AGREEMENT_BOOST = 0.05
CONTRADICTION_PENALTY = 0.10


# ── Entity resolution ────────────────────────────────────────────────────────
def _name_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def resolve_entities(source_records: dict) -> list:
    """
    Groups per-source records into candidate clusters.

    source_records: {"resume": {...} or [...], "github": {...}, "recruiter_csv": [...], "recruiter_notes": {...}}
    CSV is the only source that can yield multiple candidates per file;
    the rest yield at most one record per pipeline run (one resume, one
    GitHub URL, one notes file — per the assignment's per-candidate CLI
    invocation model).

    Matching priority (design doc §6): exact email -> exact phone ->
    fuzzy name. If nothing matches confidently, records are NOT merged
    — we'd rather keep two separate low-confidence profiles than risk
    silently merging two different people.

    Returns: list of clusters, each cluster = {"resume": rec, "github": rec, "csv_row": rec, "notes": rec}
    """
    clusters = []

    def find_cluster(record, source_key):
        emails = {fv.value.lower() for fv in record.get("emails", []) if fv}
        phones = {fv.value for fv in record.get("phones", []) if fv}
        name_fv = record.get("full_name")
        name = name_fv.value if name_fv else None

        for cluster in clusters:
            cluster_emails = set()
            cluster_phones = set()
            cluster_name = None
            for rec in cluster.values():
                if not rec:
                    continue
                cluster_emails |= {fv.value.lower() for fv in rec.get("emails", []) if fv}
                cluster_phones |= {fv.value for fv in rec.get("phones", []) if fv}
                nm = rec.get("full_name")
                if nm and not cluster_name:
                    cluster_name = nm.value

            if emails & cluster_emails:
                return cluster
            if phones & cluster_phones:
                return cluster
            if name and cluster_name and _name_similarity(name, cluster_name) >= 0.6:
                return cluster
        return None

    # Single-record sources first (resume, github, notes)
    for source_key in ("resume", "github", "notes"):
        record = source_records.get(source_key)
        if not record:
            continue
        cluster = find_cluster(record, source_key)
        if cluster is None:
            cluster = {}
            clusters.append(cluster)
        cluster[source_key] = record

    # CSV can have multiple rows — each row tries to join an existing
    # cluster or starts a new one.
    for row in source_records.get("csv_rows", []):
        cluster = find_cluster(row, "csv")
        if cluster is None:
            cluster = {}
            clusters.append(cluster)
        cluster["csv"] = row

    return clusters


# ── Conflict resolution + confidence (single-value fields) ────────────────
def _resolve_single_field(field_name: str, cluster: dict, value_key: str = None):
    """
    Resolves a scalar field (full_name, headline, location) across sources
    using TRUST_ORDER, and computes its confidence.

    value_key lets us pull a field stored under a different key in the
    source record than the canonical field name (not currently needed
    here but kept for flexibility).

    Returns (winning_value, confidence, provenance_entry) or (None, 0.0, None)
    """
    key = value_key or field_name
    order = TRUST_ORDER.get(field_name, [])

    # Collect every source's value for this field, preserving order priority
    candidates = {}  # source -> FieldValue
    for source_name, record in cluster.items():
        if not record:
            continue
        fv = record.get(key)
        if fv is not None:
            source = fv.source
            candidates[source] = fv

    if not candidates:
        return None, 0.0, None

    # Pick winner: first non-empty source in trust order
    winner_source = None
    for source in order:
        if source in candidates:
            winner_source = source
            break
    if winner_source is None:
        # Source not in our known trust order (shouldn't normally happen) —
        # fall back to whichever source we have.
        winner_source = next(iter(candidates))

    winner_fv = candidates[winner_source]
    winner_value = winner_fv.value

    # Count agreement / contradiction among the OTHER sources
    agreements = 0
    contradictions = 0
    for source, fv in candidates.items():
        if source == winner_source:
            continue
        if isinstance(fv.value, str) and isinstance(winner_value, str):
            same = _name_similarity(fv.value, winner_value) >= 0.85
        else:
            same = fv.value == winner_value
        if same:
            agreements += 1
        else:
            contradictions += 1

    confidence = BASE_CONFIDENCE.get(winner_source, 0.3)
    confidence += AGREEMENT_BOOST * agreements
    confidence -= CONTRADICTION_PENALTY * contradictions
    confidence = round(max(0.0, min(1.0, confidence)), 2)

    provenance = ProvenanceEntry(field=field_name, source=winner_source, method=winner_fv.method)

    return winner_value, confidence, provenance


# ── List-valued fields (emails, phones, skills) ─────────────────────────────
def _merge_list_field(field_name: str, cluster: dict, normalizer=None):
    """
    For list-valued fields (emails, phones, skills) we don't pick ONE
    winner — we take the UNION across sources (design doc schema: these
    are arrays specifically so multiple valid values can coexist, e.g.
    a candidate can have two real emails).

    Each item still gets a provenance entry and a confidence based on
    how many sources independently provided it.
    """
    order = TRUST_ORDER.get(field_name, [])
    seen = {}  # normalized_value -> {"value":..., "sources": set(), "method":...}

    for source_name, record in cluster.items():
        if not record:
            continue
        for fv in record.get(field_name, []):
            raw_value = fv.value
            norm_value = normalizer(raw_value) if normalizer else raw_value
            if not norm_value:
                continue
            key = norm_value.lower() if isinstance(norm_value, str) else norm_value
            if key not in seen:
                seen[key] = {"value": norm_value, "sources": [], "method": fv.method}
            seen[key]["sources"].append(fv.source)

    results = []
    provenance_entries = []
    for key, info in seen.items():
        sources = info["sources"]
        # Confidence: base trust of the highest-trust source that gave this value,
        # boosted by how many total sources agree.
        best_source = next((s for s in order if s in sources), sources[0])
        agreements = len(sources) - 1
        confidence = BASE_CONFIDENCE.get(best_source, 0.3) + AGREEMENT_BOOST * agreements
        confidence = round(max(0.0, min(1.0, confidence)), 2)

        results.append({"value": info["value"], "confidence": confidence, "sources": sources})
        provenance_entries.append(
            ProvenanceEntry(field=field_name, source=best_source, method=info["method"])
        )

    return results, provenance_entries


def _merge_skills(cluster: dict):
    """
    Skills get their own merge function (rather than reusing
    _merge_list_field generically) because the output shape is
    [{name, confidence, sources}] — confidence per skill — which is
    richer than a plain list of strings (design doc §2 schema).
    """
    order = TRUST_ORDER["skills"]
    seen = {}

    for source_name, record in cluster.items():
        if not record:
            continue
        for fv in record.get("skills", []):
            canon = canonicalize_skill(fv.value)
            if not canon:
                continue
            key = canon.lower()
            if key not in seen:
                seen[key] = {"name": canon, "sources": []}
            seen[key]["sources"].append(fv.source)

    skills = []
    provenance_entries = []
    for key, info in seen.items():
        sources = info["sources"]
        best_source = next((s for s in order if s in sources), sources[0])
        agreements = len(sources) - 1
        confidence = BASE_CONFIDENCE.get(best_source, 0.3) + AGREEMENT_BOOST * agreements
        confidence = round(max(0.0, min(1.0, confidence)), 2)

        skills.append(SkillEntry(name=info["name"], confidence=round(confidence, 2), sources=sources))
        provenance_entries.append(ProvenanceEntry(field="skills", source=best_source, method="merged"))

    return skills, provenance_entries


# ── Top-level merge entrypoint ──────────────────────────────────────────────
def build_profile(cluster: dict) -> CandidateProfile:
    """
    Builds one complete CandidateProfile from a cluster of per-source
    records (output of resolve_entities). This is Stage 5+6+7 combined
    for a single candidate.
    """
    profile = CandidateProfile(candidate_id=str(uuid.uuid4()))
    provenance = []
    field_confidences = []

    # ── full_name ──
    name, conf, prov = _resolve_single_field("full_name", cluster)
    profile.full_name = name
    if prov:
        provenance.append(prov)
        field_confidences.append(("full_name", conf, True))  # required field -> weighted higher

    # ── headline ──
    headline, conf, prov = _resolve_single_field("headline", cluster)
    profile.headline = headline
    if prov:
        provenance.append(prov)
        field_confidences.append(("headline", conf, False))

    # ── location ── (value is a dict already, normalize country code)
    loc_value, conf, prov = _resolve_single_field("location", cluster)
    if loc_value:
        profile.location = Location(
            city=loc_value.get("city"),
            region=loc_value.get("region"),
            country=normalize_country(loc_value.get("country")) or loc_value.get("country"),
        )
        provenance.append(prov)
        field_confidences.append(("location", conf, False))

    # ── emails (union, no normalization needed beyond lowercase-dedupe) ──
    emails, email_prov = _merge_list_field("emails", cluster)
    profile.emails = [e["value"] for e in emails]
    provenance.extend(email_prov)
    if emails:
        avg_conf = sum(e["confidence"] for e in emails) / len(emails)
        field_confidences.append(("emails", avg_conf, True))  # required

    # ── phones (union, normalized to E.164) ──
    phones, phone_prov = _merge_list_field("phones", cluster, normalizer=normalize_phone)
    profile.phones = [p["value"] for p in phones]
    provenance.extend(phone_prov)
    if phones:
        avg_conf = sum(p["confidence"] for p in phones) / len(phones)
        field_confidences.append(("phones", avg_conf, False))

    # ── skills ──
    skills, skill_prov = _merge_skills(cluster)
    profile.skills = skills
    provenance.extend(skill_prov)
    if skills:
        avg_conf = sum(s.confidence for s in skills) / len(skills)
        field_confidences.append(("skills", avg_conf, False))

    # ── links ──
    for source_name, record in cluster.items():
        if record and record.get("links"):
            profile.links = Links(github=record["links"].value)
            provenance.append(ProvenanceEntry("links.github", record["links"].source, "direct"))
            break

    # years_experience, experience, education are left as None/[] —
    # not implemented in this submission (would require deeper resume
    # section parsing); documented as a scope cut / future extension.

    profile.provenance = provenance

    # ── overall_confidence: weighted average (required fields count double) ──
    if field_confidences:
        total_weight = 0
        weighted_sum = 0
        for _, conf, is_required in field_confidences:
            weight = 2 if is_required else 1
            weighted_sum += conf * weight
            total_weight += weight
        profile.overall_confidence = round(weighted_sum / total_weight, 2)
    else:
        profile.overall_confidence = 0.0

    return profile
