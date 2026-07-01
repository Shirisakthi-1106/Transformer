# Multi-Source Candidate Data Transformer

Eightfold Engineering Intern Assignment — Shiri Sakthi P N
(shirisakthi2310127@ssn.edu.in)

See the one-page design doc (`ShiriSakthiPN_shirisakthi2310127@ssn.edu.in_Eightfold.pdf`)
for the full reasoning behind every decision below. This README is just the
"how to run it" reference.

## What this does

Takes candidate data from multiple messy sources — a recruiter CSV, a resume
PDF, a GitHub profile, and free-text recruiter notes — and merges them into
one canonical, confidence-scored JSON profile per candidate, with full
provenance for every field.

## Sources handled

| Source | Type | How |
|---|---|---|
| Recruiter CSV | structured | `csv.DictReader`, columns: name, email, phone, current_company, title |
| Resume PDF | unstructured | `pdfplumber` text extraction + regex/heuristics |
| GitHub profile URL | unstructured | GitHub public REST API (no auth) |
| Recruiter notes .txt | unstructured | regex + keyword matching |

Deliberately **not** handled (see design doc §7 for reasoning): ATS JSON,
LinkedIn URLs, DOCX resumes, non-English resumes, scalability hardening.

## Setup

```bash
pip install pdfplumber requests
```

(`requests` is only needed if you pass `--github`; everything else runs with
just `pdfplumber` and the standard library.)

## Run it

```bash
cd transformer

# Full default schema, all sources
python transformer.py \
  --csv sample_inputs/candidates.csv \
  --resume sample_inputs/resume.pdf \
  --notes sample_inputs/notes.txt \
  --github https://github.com/octocat

# With a custom runtime config (projection layer)
python transformer.py \
  --csv sample_inputs/candidates.csv \
  --resume sample_inputs/resume.pdf \
  --notes sample_inputs/notes.txt \
  --config sample_inputs/recruiter_config.json

# Write to a file instead of stdout
python transformer.py --csv sample_inputs/candidates.csv --out output/result.json
```

Any combination of `--csv`, `--resume`, `--github`, `--notes` is valid — you
need at least one source from the structured group (CSV) and one from the
unstructured group (resume/GitHub/notes) to exercise the full pipeline, but
the code will run with just one source too (output will simply be sparser,
with lower confidence).

## Sample outputs (already generated, in `output/`)

- `output/default_output.json` — full canonical schema, no config
- `output/recruiter_config_output.json` — same candidate, projected through
  `sample_inputs/recruiter_config.json` (only name/email/phone/skills, renamed
  and normalized)

## Runtime config format

```json
{
  "fields": [
    {"path": "full_name", "type": "string", "required": true},
    {"path": "primary_email", "from": "emails[0]", "type": "string", "required": true},
    {"path": "phone", "from": "phones[0]", "type": "string", "normalize": "E164"},
    {"path": "skills", "from": "skills[].name", "type": "string[]", "normalize": "canonical"}
  ],
  "include_confidence": true,
  "on_missing": "null"
}
```

- `path` — the field name in the **output**
- `from` — where to read it from the internal canonical record (defaults to
  `path` if omitted). Supports `field`, `field.subfield`, `field[0]`, and
  `field[].subfield` (projects a sub-field out of every list item)
- `normalize` — `"E164"` for phones, `"canonical"` for skills
- `on_missing` — `"null"` (default), `"omit"`, or `"error"`

If `--config` is omitted, the full canonical schema is returned with
provenance and confidence included.

## Pipeline stages

```
Detect → Validate Input → Extract → Normalize/Canonicalize →
Merge & Resolve → Confidence → Project → Validate Output
```

Full description of each stage, the field-level trust order, and the
confidence formula are in the design doc.

## Tests

```bash
python tests/test_pipeline.py
```

Covers: phone/date normalization, skill canonicalization, conflict
resolution trust order, the confidence formula (base + agreement boost −
contradiction penalty), entity resolution (merge vs. keep-separate), the
"all sources contradict" edge case, and the projection layer (select,
rename, normalize, all three `on_missing` modes).

21 tests, all passing.

## Known limitations / scope cuts

See design doc §7. Briefly: no ATS JSON, no LinkedIn, PDF-only resumes,
English-only, and no specific performance optimization for scale (the
pipeline is correct and deterministic, just not parallelized).

`years_experience`, `experience`, and `education` are defined in the schema
but not populated by the current resume parser — deeper section-detection
in `resume_extractor.py` would be the next thing to build with more time.

**Known resume-parsing limitations (found via real-world testing on actual
candidate resumes, not just synthetic samples):**

- *Multi-column layouts.* Templates with a sidebar (Skills/Education) next
  to a main column (Objective/Experience) cause pdfplumber's linear text
  extraction to interleave the two columns line-by-line, which can corrupt
  section-heading-dependent heuristics (name, skills). A coordinate-based
  column-detection fix (using word x0/x1/top positions to reconstruct
  columns before parsing) was prototyped and tested against real resumes —
  it fixed one template but produced new artifacts on a different one, with
  fix complexity growing faster than reliability. Given the assignment's
  time-boxed scope, this was deliberately cut rather than shipped as an
  unreliable patch. True layout-aware parsing would need a dedicated
  approach (e.g. a PDF layout library or vision-based extraction).
- *Skills extraction can be over-conservative.* The skills extractor
  rejects any token containing common sentence-connective words ("and",
  "where", "with", etc.) to avoid picking up prose sentences near the word
  "Skills". This correctly filters out tagline fragments but also drops a
  genuine skill phrase like "Git and GitHub". A production version would
  need a smarter classifier rather than this conservative heuristic.

Use `debug_resume_text.py <path_to_resume.pdf>` to inspect exactly what
pdfplumber extracts from any resume — useful for diagnosing why a
particular field didn't extract as expected.
