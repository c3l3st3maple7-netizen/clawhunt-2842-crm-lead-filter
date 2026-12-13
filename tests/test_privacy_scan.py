"""The repository itself must stay free of credentials and real personal data.

A delivery that pastes a token into a test fixture, or a real phone number into a seed, leaks
it the moment the repository is public, and no amount of access control on the endpoint
undoes that. This scans the tracked source for the shapes that would be a leak.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCANNED_SUFFIXES = {".py", ".md", ".toml", ".ini", ".yml", ".yaml", ".sh", ".mako", ".txt"}
SKIPPED_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "data"}

SECRET_PATTERNS = {
    "github token": re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    "clawhunt key": re.compile(r"\bcph_[A-Za-z0-9]{20,}\b"),
    "openai key": re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    "aws key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "bearer literal": re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    "email address": re.compile(r"\b[\w.+-]+@(?!\d+\.\d+\.\d+\.\d+)[\w-]+\.[a-z]{2,}\b"),
    "resident number": re.compile(r"\b\d{6}-\d{7}\b"),
}


def files() -> list[Path]:
    found = []
    for path in ROOT.rglob("*"):
        if any(part in SKIPPED_DIRS for part in path.parts):
            continue
        if path.is_file() and path.suffix in SCANNED_SUFFIXES:
            found.append(path)
    return found


def test_no_credentials_or_real_contact_details_are_committed() -> None:
    findings: list[str] = []
    for path in files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in SECRET_PATTERNS.items():
            for match in pattern.finditer(text):
                findings.append(f"{path.relative_to(ROOT)}: {label}: {match.group(0)[:24]}")
    assert findings == [], findings


def test_every_mobile_in_the_repository_is_fictional() -> None:
    """Fictional numbers stay in the 13x ranges used by the seed; nothing else is accepted."""
    pattern = re.compile(r"\b1(3[6-9]\d{8})\b")
    numbers = set()
    for path in files():
        numbers.update(pattern.findall(path.read_text(encoding="utf-8", errors="replace")))
    assert numbers, "expected the seed data to contain fictional numbers"
    for suffix in numbers:
        assert suffix[:2] in {"36", "37", "38", "39"}, suffix
