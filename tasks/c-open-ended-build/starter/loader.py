"""Load and validate mentor/startup data for the mentor-matching POC.

Rules
-----
Mentors (any violation is an ERROR):
  * every mentor has a non-empty string ``id`` and ``name``
  * mentor ids are unique, mentor names are unique (case/whitespace-insensitive)
  * ``monthlyCapacity`` is an integer >= 0 (0 = mentor unavailable this month)

Startups:
  * every startup has a non-empty string ``id`` and ``name``           -> ERROR
  * ``preferredMentorIds`` lists exactly REQUIRED_PREFERENCES mentors,
    with no mentor listed twice                                         -> ERROR
  * every preferred mentor id exists in mentors.json                    -> ERROR
  * duplicate startup id   -> WARNING, the first occurrence is kept
  * duplicate startup name -> WARNING, both are kept (they have different ids)

All errors are collected and raised together as one DataValidationError,
so a single run shows everything that needs fixing.
"""
from __future__ import annotations

import json
import logging
import unicodedata
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

REQUIRED_PREFERENCES = 3


@dataclass(frozen=True)
class Mentor:
    id: str
    name: str
    expertise: str
    monthly_capacity: int


@dataclass(frozen=True)
class Startup:
    id: str
    name: str
    preferred_mentor_ids: tuple[str, ...]


class DataValidationError(Exception):
    """Raised when the input files contain one or more errors."""

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        lines = "\n".join(f"  - {e}" for e in self.errors)
        super().__init__(f"Input data has {len(self.errors)} error(s):\n{lines}")


# --------------------------------------------------------------------------- helpers

def _is_nonempty_str(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _name_key(name: str) -> str:
    """Normalise a name for duplicate detection ("Elin Aström" == " elin aström ")."""
    return " ".join(unicodedata.normalize("NFC", name).casefold().split())


def _read_json_list(path: Path, label: str, errors: list[str]) -> list:
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        errors.append(f"{label}: file not found: {path}")
        return []
    except json.JSONDecodeError as e:
        errors.append(f"{label}: {path} is not valid JSON ({e})")
        return []
    if not isinstance(data, list):
        errors.append(f"{label}: expected a JSON array at top level, got {type(data).__name__}")
        return []
    return data


# --------------------------------------------------------------------------- mentors

def parse_mentors(raw: list, errors: list[str]) -> list[Mentor]:
    mentors: list[Mentor] = []
    seen_ids: dict[str, int] = {}
    seen_names: dict[str, int] = {}

    for i, item in enumerate(raw):
        where = f"mentors[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: expected an object, got {type(item).__name__}")
            continue

        mid = item.get("id")
        name = item.get("name")
        expertise = item.get("expertise", "")
        cap = item.get("monthlyCapacity")
        label = f"{where} ({mid!r})" if isinstance(mid, str) else where

        problems = []
        if not _is_nonempty_str(mid):
            problems.append("'id' must be a non-empty string")
        if not _is_nonempty_str(name):
            problems.append("'name' must be a non-empty string")
        if not isinstance(expertise, str):
            problems.append("'expertise' must be a string")
        # bool is a subclass of int in Python, so exclude it explicitly
        if isinstance(cap, bool) or not isinstance(cap, int):
            problems.append(f"'monthlyCapacity' must be an integer, got {cap!r}")
        elif cap < 0:
            problems.append(f"'monthlyCapacity' must not be negative, got {cap}")
        if problems:
            errors.extend(f"{label}: {p}" for p in problems)
            continue

        if mid in seen_ids:
            errors.append(f"{label}: duplicate mentor id (already used by mentors[{seen_ids[mid]}])")
            continue
        key = _name_key(name)
        if key in seen_names:
            errors.append(
                f"{label}: duplicate mentor name {name!r} (already used by mentors[{seen_names[key]}])"
            )
            continue

        seen_ids[mid] = i
        seen_names[key] = i
        mentors.append(Mentor(id=mid, name=name.strip(), expertise=expertise, monthly_capacity=cap))

    return mentors


# --------------------------------------------------------------------------- startups

def parse_startups(raw: list, known_mentor_ids: set[str], errors: list[str]) -> list[Startup]:
    startups: list[Startup] = []
    seen_ids: dict[str, int] = {}
    seen_names: dict[str, int] = {}

    for i, item in enumerate(raw):
        where = f"startups[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: expected an object, got {type(item).__name__}")
            continue

        sid = item.get("id")
        name = item.get("name")
        prefs = item.get("preferredMentorIds")
        label = f"{where} ({sid!r})" if isinstance(sid, str) else where

        problems = []
        if not _is_nonempty_str(sid):
            problems.append("'id' must be a non-empty string")
        if not _is_nonempty_str(name):
            problems.append("'name' must be a non-empty string")
        if not isinstance(prefs, list) or not all(isinstance(p, str) for p in prefs):
            problems.append("'preferredMentorIds' must be a list of mentor id strings")
        else:
            if len(prefs) != REQUIRED_PREFERENCES:
                problems.append(
                    f"must list exactly {REQUIRED_PREFERENCES} preferred mentors, got {len(prefs)}"
                )
            repeated = sorted({p for p in prefs if prefs.count(p) > 1})
            if repeated:
                problems.append(f"lists the same mentor more than once: {repeated}")
            unknown = [p for p in prefs if p not in known_mentor_ids]
            if unknown:
                problems.append(f"unknown mentor id(s), not in mentors file: {unknown}")
        if problems:
            errors.extend(f"{label}: {p}" for p in problems)
            continue

        if sid in seen_ids:
            logger.warning(
                "%s: duplicate startup id (already used by startups[%d]); skipping this entry",
                label, seen_ids[sid],
            )
            continue
        key = _name_key(name)
        if key in seen_names:
            logger.warning(
                "%s: duplicate startup name %r (also startups[%d], different id); keeping both",
                label, name, seen_names[key],
            )
        else:
            seen_names[key] = i

        seen_ids[sid] = i
        startups.append(Startup(id=sid, name=name.strip(), preferred_mentor_ids=tuple(prefs)))

    return startups


# --------------------------------------------------------------------------- entry point

def load_data(mentors_path: str | Path, startups_path: str | Path) -> tuple[list[Mentor], list[Startup]]:
    """Read both files, validate them, and return (mentors, startups).

    Raises DataValidationError listing every error found. Warnings are logged.
    """
    errors: list[str] = []
    raw_mentors = _read_json_list(Path(mentors_path), "mentors", errors)
    raw_startups = _read_json_list(Path(startups_path), "startups", errors)

    mentors = parse_mentors(raw_mentors, errors)

    # Use every id that appears in the mentors file (even on an otherwise invalid
    # record) so a broken mentor doesn't cascade into "unknown mentor" errors.
    known_ids = {
        m["id"] for m in raw_mentors if isinstance(m, dict) and isinstance(m.get("id"), str)
    }
    startups = parse_startups(raw_startups, known_ids, errors)

    if errors:
        raise DataValidationError(errors)
    return mentors, startups