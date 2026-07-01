"""
pipeline/project.py

Stage 8 of the pipeline (design doc §1 & §5): Project.

Takes the full internal CandidateProfile (built once, always complete)
and reshapes it according to a runtime config — WITHOUT touching the
internal record itself. This is the "two separate stages" idea from
the design doc: build once, project many ways.

Config shape (design doc §5):
{
  "fields": [
    {"path": "full_name", "required": true},
    {"path": "primary_email", "from": "emails[0]", "required": true},
    {"path": "phone", "from": "phones[0]", "normalize": "E164"},
    {"path": "skills", "from": "skills[].name", "normalize": "canonical"}
  ],
  "include_confidence": true,
  "on_missing": "null"   # "null" | "omit" | "error"
}

If no config is given, the full default schema is returned with
provenance and confidence included (design doc default behavior).
"""

from dataclasses import asdict
from pipeline.normalize import normalize_phone, canonicalize_skill


class MissingRequiredFieldError(Exception):
    """Raised when on_missing == 'error' and a required field has no value."""
    pass


def _profile_to_dict(profile) -> dict:
    """Converts the dataclass-based CandidateProfile into a plain dict
    so the rest of this module can do simple path lookups."""
    d = asdict(profile)
    return d


def _get_path(data: dict, path: str):
    """
    Resolves a dotted/bracketed path like:
        "emails[0]"        -> data["emails"][0]
        "location.city"    -> data["location"]["city"]
        "skills[].name"    -> [s["name"] for s in data["skills"]]

    Returns the resolved value, or None if any part of the path is
    missing/out of range — this is what makes on_missing handling
    possible upstream.
    """
    # Handle the "list[].field" pattern (project a field out of every list item)
    if "[]." in path:
        list_part, sub_field = path.split("[].", 1)
        lst = data.get(list_part)
        if not isinstance(lst, list):
            return None
        return [item.get(sub_field) for item in lst if isinstance(item, dict)]

    # Handle "list[n]" indexing
    if "[" in path and path.endswith("]"):
        list_part, idx_part = path[:-1].split("[")
        lst = data.get(list_part)
        if not isinstance(lst, list):
            return None
        try:
            idx = int(idx_part)
            return lst[idx]
        except (ValueError, IndexError):
            return None

    # Handle dotted nested access
    if "." in path:
        parts = path.split(".")
        cur = data
        for p in parts:
            if isinstance(cur, dict):
                cur = cur.get(p)
            else:
                return None
        return cur

    # Plain top-level field
    return data.get(path)


def _apply_normalize(value, normalize_kind: str):
    if value is None:
        return None
    if normalize_kind == "E164":
        if isinstance(value, list):
            return [normalize_phone(v) for v in value]
        return normalize_phone(value)
    if normalize_kind == "canonical":
        if isinstance(value, list):
            return [canonicalize_skill(v) for v in value]
        return canonicalize_skill(value)
    return value


def project(profile, config: dict = None) -> dict:
    """
    Main entrypoint for Stage 8. Pure function: same profile + same
    config always produces the same output (design doc constraint:
    "deterministic & explainable").
    """
    data = _profile_to_dict(profile)

    if not config:
        # Default: return the full canonical record as-is, confidence
        # and provenance included (design doc §5 default behavior).
        return data

    fields_spec = config.get("fields", [])
    include_confidence = config.get("include_confidence", True)
    on_missing = config.get("on_missing", "null")

    output = {}

    for field_spec in fields_spec:
        out_path = field_spec["path"]
        source_path = field_spec.get("from", out_path)
        required = field_spec.get("required", False)
        normalize_kind = field_spec.get("normalize")

        value = _get_path(data, source_path)

        if normalize_kind:
            value = _apply_normalize(value, normalize_kind)

        is_missing = value is None or value == [] or value == ""

        if is_missing:
            if required and on_missing == "error":
                raise MissingRequiredFieldError(
                    f"Required field '{out_path}' (from '{source_path}') is missing."
                )
            if on_missing == "omit":
                continue
            # default: "null"
            output[out_path] = None
        else:
            output[out_path] = value

    if include_confidence:
        output["overall_confidence"] = data.get("overall_confidence")

    return output
