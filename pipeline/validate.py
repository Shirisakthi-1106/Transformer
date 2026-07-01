"""
pipeline/validate.py

Stages 2 & 9 of the pipeline (design doc §1): Validate Input, Validate Output.

VALIDATE INPUT happens inside each extractor already (try/except around
file reads and API calls — see extractors/*.py). This module focuses on
VALIDATE OUTPUT: checking that whatever we're about to hand back to the
user actually satisfies the contract they asked for via config.

This is the last line of defense against "wrong-but-confident" output.
"""


def validate_output(output: dict, config: dict = None) -> list:
    """
    Checks the projected output against the config's requirements.
    Returns a list of warning/error strings (empty list = fully valid).

    Does NOT raise — Stage 8 (project.py) already raises
    MissingRequiredFieldError at the right point if on_missing == "error".
    This function is a secondary sanity check, e.g. for catching type
    mismatches that slipped through.
    """
    problems = []

    if not config:
        # Default schema — just sanity check the basic shape exists.
        expected_keys = {
            "candidate_id", "full_name", "emails", "phones", "location",
            "links", "headline", "years_experience", "skills", "experience",
            "education", "provenance", "overall_confidence",
        }
        missing_keys = expected_keys - set(output.keys())
        if missing_keys:
            problems.append(f"Default schema missing expected keys: {missing_keys}")
        return problems

    fields_spec = config.get("fields", [])
    for field_spec in fields_spec:
        path = field_spec["path"]
        required = field_spec.get("required", False)
        field_type = field_spec.get("type")

        if path not in output:
            if required and config.get("on_missing") != "omit":
                problems.append(f"Required field '{path}' is absent from output.")
            continue

        value = output[path]

        if field_type and value is not None:
            if field_type == "string" and not isinstance(value, str):
                problems.append(f"Field '{path}' expected type string, got {type(value).__name__}.")
            elif field_type == "string[]" and not (isinstance(value, list) and all(isinstance(v, (str, type(None))) for v in value)):
                problems.append(f"Field '{path}' expected type string[], got {type(value).__name__}.")
            elif field_type == "number" and not isinstance(value, (int, float)):
                problems.append(f"Field '{path}' expected type number, got {type(value).__name__}.")

    return problems
