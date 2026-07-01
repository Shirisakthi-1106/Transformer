"""
transformer.py

CLI entry point — wires together all 9 pipeline stages (design doc §1):
  Detect -> Validate In -> Extract -> Normalize/Canonicalize ->
  Merge & Resolve -> Confidence -> Project -> Validate Out

Usage:
    python transformer.py --csv sample_inputs/candidates.csv \\
                           --resume sample_inputs/resume.pdf \\
                           --github https://github.com/octocat \\
                           --notes sample_inputs/notes.txt \\
                           --config sample_inputs/recruiter_config.json

If --config is omitted, the full default schema is printed for every
resolved candidate.
"""

import argparse
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from extractors.csv_extractor import extract_csv
from extractors.github_extractor import extract_github
from extractors.resume_extractor import extract_resume
from extractors.notes_extractor import extract_notes
from pipeline.merge import resolve_entities, build_profile
from pipeline.project import project, MissingRequiredFieldError
from pipeline.validate import validate_output


def parse_args():
    parser = argparse.ArgumentParser(
        description="Multi-Source Candidate Data Transformer"
    )
    parser.add_argument("--csv", help="Path to recruiter CSV export")
    parser.add_argument("--resume", help="Path to resume PDF")
    parser.add_argument("--github", help="GitHub profile URL")
    parser.add_argument("--notes", help="Path to recruiter notes .txt")
    parser.add_argument("--config", help="Path to runtime projection config JSON")
    parser.add_argument("--out", help="Path to write output JSON (default: stdout)")
    return parser.parse_args()


def detect_and_extract(args) -> dict:
    """
    Stage 1 (Detect) + Stage 3 (Extract) combined at the CLI boundary:
    detection here is just "which flag did the user pass" since the
    CLI already tells us the source type explicitly. (A drag-and-drop
    UI version would need filename/URL sniffing — see github_extractor's
    _username_from_url for an example of URL-based detection.)
    """
    source_records = {"csv_rows": [], "resume": None, "github": None, "notes": None}

    if args.csv:
        print(f"[detect] CSV source -> {args.csv}")
        source_records["csv_rows"] = extract_csv(args.csv)

    if args.resume:
        print(f"[detect] Resume PDF source -> {args.resume}")
        source_records["resume"] = extract_resume(args.resume)

    if args.github:
        print(f"[detect] GitHub source -> {args.github}")
        source_records["github"] = extract_github(args.github)

    if args.notes:
        print(f"[detect] Recruiter notes source -> {args.notes}")
        source_records["notes"] = extract_notes(args.notes)

    return source_records


def load_config(config_path: str):
    if not config_path:
        return None
    try:
        with open(config_path) as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"[validate_input] WARNING: Config file not found: {config_path} — using default schema.")
        return None
    except json.JSONDecodeError as e:
        print(f"[validate_input] WARNING: Config file is invalid JSON ({e}) — using default schema.")
        return None


def run_pipeline(args) -> list:
    """Runs all 9 stages and returns a list of projected output dicts
    (one per resolved candidate)."""

    # Stages 1-3: Detect + Validate-In (inside extractors) + Extract
    source_records = detect_and_extract(args)

    # Stage 5 (part 1): entity resolution — figure out who's who
    clusters = resolve_entities(source_records)

    if not clusters:
        print("[pipeline] No candidate data could be extracted from any source.")
        return []

    config = load_config(args.config)

    results = []
    for cluster in clusters:
        # Stages 4+5+6: Normalize/Canonicalize happen inside build_profile
        # via pipeline/normalize.py calls; Merge & Resolve + Confidence
        # also happen inside build_profile (pipeline/merge.py).
        profile = build_profile(cluster)

        # Stage 8: Project
        try:
            projected = project(profile, config)
        except MissingRequiredFieldError as e:
            print(f"[validate_output] ERROR: {e}")
            continue

        # Stage 9: Validate Out
        problems = validate_output(projected, config)
        for p in problems:
            print(f"[validate_output] WARNING: {p}")

        results.append(projected)

    return results


def main():
    args = parse_args()

    if not any([args.csv, args.resume, args.github, args.notes]):
        print("Error: provide at least one source (--csv, --resume, --github, --notes).")
        sys.exit(1)

    results = run_pipeline(args)

    output_json = json.dumps(results, indent=2, default=str)

    if args.out:
        with open(args.out, "w") as f:
            f.write(output_json)
        print(f"\n[output] Wrote {len(results)} candidate profile(s) to {args.out}")
    else:
        print("\n" + output_json)


if __name__ == "__main__":
    main()
