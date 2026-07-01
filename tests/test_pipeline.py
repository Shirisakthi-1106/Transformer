"""
tests/test_pipeline.py

Covers:
  - normalize.py: phone, date, skill canonicalization
  - merge.py: conflict resolution trust order, confidence formula,
    entity resolution, and the "all sources contradict" edge case
    from design doc §6.
  - project.py: config-driven projection (select/rename/normalize/on_missing)

Run with: python -m pytest tests/test_pipeline.py -v
       or: python tests/test_pipeline.py   (falls back to plain asserts)
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.normalize import normalize_phone, normalize_date, canonicalize_skill
from pipeline.merge import build_profile, resolve_entities, _resolve_single_field
from pipeline.project import project, MissingRequiredFieldError
from schema import FieldValue, SOURCE_RESUME, SOURCE_GITHUB, SOURCE_CSV, SOURCE_NOTES, CandidateProfile


# ── normalize.py ─────────────────────────────────────────────────────────
def test_normalize_phone_ten_digit():
    assert normalize_phone("9876543210") == "+919876543210"

def test_normalize_phone_already_e164():
    assert normalize_phone("+919876543210") == "+919876543210"

def test_normalize_phone_too_short_returns_none():
    # Design doc philosophy: honestly empty over wrong-but-confident
    assert normalize_phone("12345") is None

def test_normalize_date_month_year():
    assert normalize_date("March 2020") == "2020-03"

def test_normalize_date_year_only_defaults_january():
    assert normalize_date("2020") == "2020-01"

def test_normalize_date_unparseable_returns_none():
    assert normalize_date("a long time ago") is None

def test_canonicalize_skill_alias():
    assert canonicalize_skill("js") == "JavaScript"
    assert canonicalize_skill("JS") == "JavaScript"

def test_canonicalize_skill_unknown_title_cased():
    assert canonicalize_skill("graphql") == "Graphql"

def test_skills_category_prefix_stripped():
    """Real-world bug found via testing: resumes that put an inline
    category label on the same line as values (e.g. 'Programming:
    Python, R, C') were producing skill tokens like 'Programming:
    Python' instead of just 'Python'. Fixed by stripping everything
    up to the last colon in each token."""
    from extractors.resume_extractor import _strip_category_prefix
    assert _strip_category_prefix("Programming: Python") == "Python"
    assert _strip_category_prefix("Core Areas: Machine Learning") == "Machine Learning"
    assert _strip_category_prefix("Python") == "Python"  # no colon, unchanged


# ── merge.py: conflict resolution trust order ───────────────────────────
def test_conflict_resolution_resume_wins_over_csv_for_name():
    """Design doc §3: full_name trust order is Resume > GitHub > CSV > Notes."""
    cluster = {
        "resume": {"full_name": FieldValue("Sakthi Vignesh", SOURCE_RESUME)},
        "csv": {"full_name": FieldValue("Sakthi V", SOURCE_CSV)},
    }
    value, confidence, prov = _resolve_single_field("full_name", cluster)
    assert value == "Sakthi Vignesh"
    assert prov.source == SOURCE_RESUME

def test_conflict_resolution_skips_empty_winner_to_next_source():
    """If the highest-trust source has no value, fall through to the next
    (design doc §3 conflict resolution policy, locked in by the user)."""
    cluster = {
        "github": {"full_name": FieldValue("Sakthi Vignesh", SOURCE_GITHUB)},
        "csv": {"full_name": FieldValue("Sakthi V", SOURCE_CSV)},
        # no resume present at all -> resume can't win even though it's #1
    }
    value, confidence, prov = _resolve_single_field("full_name", cluster)
    assert value == "Sakthi Vignesh"
    assert prov.source == SOURCE_GITHUB


# ── merge.py: confidence formula ─────────────────────────────────────────
def test_confidence_single_source_equals_base_trust():
    cluster = {"resume": {"full_name": FieldValue("Sakthi Vignesh", SOURCE_RESUME)}}
    _, confidence, _ = _resolve_single_field("full_name", cluster)
    assert confidence == 0.80  # base trust for resume, no agree/contradict

def test_confidence_boosted_by_agreement():
    cluster = {
        "resume": {"full_name": FieldValue("Sakthi Vignesh", SOURCE_RESUME)},
        "github": {"full_name": FieldValue("Sakthi Vignesh", SOURCE_GITHUB)},
    }
    _, confidence, _ = _resolve_single_field("full_name", cluster)
    assert round(confidence, 2) == 0.85  # 0.80 + 0.05 agreement boost

def test_confidence_penalized_by_contradiction():
    cluster = {
        "resume": {"full_name": FieldValue("Sakthi Vignesh", SOURCE_RESUME)},
        "csv": {"full_name": FieldValue("Sakthi V", SOURCE_CSV)},
    }
    _, confidence, _ = _resolve_single_field("full_name", cluster)
    assert round(confidence, 2) == 0.70  # 0.80 - 0.10 contradiction penalty

def test_edge_case_all_sources_contradict_still_outputs_value():
    """Design doc §6 edge case: when all sources contradict, still output
    the highest-trust source's value, just with low confidence — never null
    when a value actually exists."""
    cluster = {
        "resume": {"full_name": FieldValue("S. Vignesh", SOURCE_RESUME)},
        "github": {"full_name": FieldValue("sakthi-dev", SOURCE_GITHUB)},
        "csv": {"full_name": FieldValue("Sakthi V", SOURCE_CSV)},
        "notes": {"full_name": FieldValue("Sakthi", SOURCE_NOTES)},
    }
    value, confidence, prov = _resolve_single_field("full_name", cluster)
    assert value == "S. Vignesh"          # resume still wins (trust order)
    assert value is not None              # never null when a value exists
    assert confidence < 0.6               # heavily penalised


# ── merge.py: entity resolution ──────────────────────────────────────────
def test_entity_resolution_merges_on_matching_email():
    source_records = {
        "csv_rows": [{
            "full_name": FieldValue("Sakthi V", SOURCE_CSV),
            "emails": [FieldValue("sakthi@gmail.com", SOURCE_CSV)],
            "phones": [],
        }],
        "resume": {
            "full_name": FieldValue("Sakthi Vignesh", SOURCE_RESUME),
            "emails": [FieldValue("sakthi@gmail.com", SOURCE_RESUME)],
            "phones": [],
        },
        "github": None,
        "notes": None,
    }
    clusters = resolve_entities(source_records)
    assert len(clusters) == 1  # merged into one candidate, not two
    assert "csv" in clusters[0] and "resume" in clusters[0]

def test_entity_resolution_keeps_separate_when_no_match():
    """Design doc §6: when there's no email/phone/name match, do NOT
    risk merging two different people."""
    source_records = {
        "csv_rows": [{
            "full_name": FieldValue("John Smith", SOURCE_CSV),
            "emails": [FieldValue("john1@gmail.com", SOURCE_CSV)],
            "phones": [],
        }],
        "resume": {
            "full_name": FieldValue("Jane Doe", SOURCE_RESUME),
            "emails": [FieldValue("jane@gmail.com", SOURCE_RESUME)],
            "phones": [],
        },
        "github": None,
        "notes": None,
    }
    clusters = resolve_entities(source_records)
    assert len(clusters) == 2  # kept separate


# ── project.py: configurable output ──────────────────────────────────────
def _sample_profile():
    profile = CandidateProfile(candidate_id="test-123")
    profile.full_name = "Sakthi Vignesh"
    profile.emails = ["sakthi@gmail.com", "sakthi2@outlook.com"]
    profile.phones = ["9876543210"]  # deliberately unnormalized to test project-time normalize
    profile.overall_confidence = 0.85
    return profile

def test_project_default_returns_full_schema():
    profile = _sample_profile()
    result = project(profile, config=None)
    assert "candidate_id" in result
    assert "provenance" in result

def test_project_select_and_rename():
    profile = _sample_profile()
    config = {
        "fields": [
            {"path": "full_name"},
            {"path": "primary_email", "from": "emails[0]"},
        ],
        "include_confidence": False,
    }
    result = project(profile, config)
    assert result == {"full_name": "Sakthi Vignesh", "primary_email": "sakthi@gmail.com"}

def test_project_normalize_e164():
    profile = _sample_profile()
    config = {
        "fields": [{"path": "phone", "from": "phones[0]", "normalize": "E164"}],
        "include_confidence": False,
    }
    result = project(profile, config)
    assert result["phone"] == "+919876543210"

def test_project_on_missing_omit():
    profile = _sample_profile()
    profile.headline = None
    config = {
        "fields": [{"path": "headline"}],
        "include_confidence": False,
        "on_missing": "omit",
    }
    result = project(profile, config)
    assert "headline" not in result

def test_project_on_missing_error_raises():
    profile = _sample_profile()
    profile.full_name = None
    config = {
        "fields": [{"path": "full_name", "required": True}],
        "on_missing": "error",
    }
    try:
        project(profile, config)
        assert False, "Expected MissingRequiredFieldError"
    except MissingRequiredFieldError:
        pass


# ── simple runner (works without pytest installed) ───────────────────────
if __name__ == "__main__":
    tests = [obj for name, obj in list(globals().items()) if name.startswith("test_")]
    passed, failed = 0, 0
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"FAIL  {t.__name__}  -- {e}")
            failed += 1
        except Exception as e:
            print(f"ERROR {t.__name__}  -- {e}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed out of {len(tests)} tests")
    sys.exit(1 if failed else 0)
