"""
extractors/github_extractor.py

Extracts candidate fields from a public GitHub profile, using GitHub's
public REST API (no auth needed for public data — design doc §3).

Fields pulled:
    full_name  <- user.name
    headline   <- user.bio
    location   <- user.location (best-effort string parse)
    skills     <- inferred from the languages used across public repos

Design decision: skills win the trust order (GitHub > Resume > Notes)
because they're PROVEN by actual code, not just claimed (design doc §3).
"""

import requests
from schema import FieldValue, SOURCE_GITHUB


GITHUB_API = "https://api.github.com"


def _safe_get(url: str, timeout: int = 8):
    """Wrapper that never raises — returns None on any failure.

    This is the Validate-Input philosophy applied to network calls:
    a 404, timeout, or rate-limit must not crash the pipeline.
    """
    try:
        resp = requests.get(url, timeout=timeout,
                             headers={"Accept": "application/vnd.github+json"})
        if resp.status_code != 200:
            print(f"[validate_input] WARNING: GitHub API {url} returned "
                  f"{resp.status_code} — skipping this part of GitHub source.")
            return None
        return resp.json()
    except requests.RequestException as e:
        print(f"[validate_input] WARNING: GitHub API request failed ({e}) — skipping.")
        return None


def _username_from_url(github_url: str) -> str:
    return github_url.rstrip("/").split("/")[-1]


def _parse_location(raw_location: str):
    """
    Best-effort split of GitHub's free-text location field into
    city / region / country. GitHub does not structure this field,
    so we only populate what we can confidently parse — the rest
    stays null rather than guessed (design doc philosophy).
    """
    if not raw_location:
        return None
    parts = [p.strip() for p in raw_location.split(",") if p.strip()]
    if len(parts) == 1:
        return {"city": parts[0], "region": None, "country": None}
    if len(parts) == 2:
        return {"city": parts[0], "region": None, "country": parts[1]}
    return {"city": parts[0], "region": parts[1], "country": parts[-1]}


def extract_github(github_url: str) -> dict:
    """
    Returns a single candidate-shaped dict of FieldValues (GitHub is
    always exactly one profile per call, unlike CSV which can have many).
    """
    username = _username_from_url(github_url)
    profile = _safe_get(f"{GITHUB_API}/users/{username}")

    if profile is None:
        return {}  # entire source unavailable — caller treats as missing

    record = {}

    if profile.get("name"):
        record["full_name"] = FieldValue(profile["name"], SOURCE_GITHUB, "api_field:name")

    if profile.get("bio"):
        record["headline"] = FieldValue(profile["bio"], SOURCE_GITHUB, "api_field:bio")

    if profile.get("email"):
        record["emails"] = [FieldValue(profile["email"], SOURCE_GITHUB, "api_field:email")]
    else:
        record["emails"] = []

    loc = _parse_location(profile.get("location"))
    if loc:
        record["location"] = FieldValue(loc, SOURCE_GITHUB, "parsed:location")

    record["links"] = FieldValue(profile.get("html_url", github_url), SOURCE_GITHUB, "direct")

    # ── Skills: inferred from languages used in public repos ──────────────
    repos = _safe_get(f"{GITHUB_API}/users/{username}/repos?per_page=100&sort=updated")
    skills = []
    if repos:
        lang_count = {}
        for repo in repos:
            lang = repo.get("language")
            if lang:
                lang_count[lang] = lang_count.get(lang, 0) + 1
        # Sort by frequency — more repos in a language = stronger signal
        skills = [
            FieldValue(lang, SOURCE_GITHUB, "inferred:repo_language")
            for lang, _ in sorted(lang_count.items(), key=lambda kv: -kv[1])
        ]
    record["skills"] = skills

    return record
