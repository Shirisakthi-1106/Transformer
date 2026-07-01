"""
extractors/csv_extractor.py

Extracts candidate fields from a recruiter CSV export.

Expected columns (design doc / assignment spec):
    name, email, phone, current_company, title

This is the only STRUCTURED source we handle (design doc §3 — we
deliberately excluded the ATS JSON blob, see scope cuts).
"""

import csv
from schema import FieldValue, SOURCE_CSV


def extract_csv(filepath: str) -> list:
    """
    Reads a recruiter CSV and returns a list of per-row field dicts.

    Returns a list because a CSV can contain multiple candidates.
    Each item is a dict: {"full_name": FieldValue, "emails": [FieldValue], ...}

    Validate-input philosophy (design doc §1, Stage 2): if the file is
    missing, unreadable, or empty, we return an empty list and log a
    warning — we never raise and crash the whole pipeline.
    """
    rows_out = []

    try:
        with open(filepath, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row or all(not v.strip() for v in row.values() if v):
                    continue  # skip fully blank rows

                name = (row.get("name") or "").strip() or None
                email = (row.get("email") or "").strip() or None
                phone = (row.get("phone") or "").strip() or None
                company = (row.get("current_company") or "").strip() or None
                title = (row.get("title") or "").strip() or None

                record = {
                    "full_name": FieldValue(name, SOURCE_CSV) if name else None,
                    "emails": [FieldValue(email, SOURCE_CSV)] if email else [],
                    "phones": [FieldValue(phone, SOURCE_CSV)] if phone else [],
                    "headline": FieldValue(title, SOURCE_CSV) if title else None,
                    "current_company": company,  # used only for entity-resolution hints
                }
                rows_out.append(record)

    except FileNotFoundError:
        print(f"[validate_input] WARNING: CSV file not found: {filepath} — skipping source.")
        return []
    except Exception as e:
        print(f"[validate_input] WARNING: Could not parse CSV {filepath} ({e}) — skipping source.")
        return []

    return rows_out
