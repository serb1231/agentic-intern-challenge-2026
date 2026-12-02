import json
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from loader import DataValidationError, load_data  # noqa: E402

ROOT = Path(__file__).resolve().parent

MENTORS = [
    {"id": "m1", "name": "Elin Aström", "expertise": "go-to-market", "monthlyCapacity": 2},
    {"id": "m2", "name": "Marcus Bly", "expertise": "hardware ops", "monthlyCapacity": 1},
    {"id": "m3", "name": "Priya Nandakumar", "expertise": "fundraising", "monthlyCapacity": 1},
]
STARTUPS = [
    {"id": "s1", "name": "Voltbrew", "preferredMentorIds": ["m1", "m3", "m2"]},
    {"id": "s2", "name": "Nordlys", "preferredMentorIds": ["m1", "m2", "m3"]},
]


def write(tmp_path, mentors, startups):
    m, s = tmp_path / "mentors.json", tmp_path / "startups.json"
    m.write_text(json.dumps(mentors), encoding="utf-8")
    s.write_text(json.dumps(startups), encoding="utf-8")
    return m, s


def load(tmp_path, mentors=MENTORS, startups=STARTUPS):
    return load_data(*write(tmp_path, mentors, startups))


def errors_of(tmp_path, mentors=MENTORS, startups=STARTUPS):
    with pytest.raises(DataValidationError) as exc:
        load(tmp_path, mentors, startups)
    return exc.value.errors


# --------------------------------------------------------------------------- happy path

def test_sample_files_load():
    mentors, startups = load_data(ROOT / "mentors.json", ROOT / "startups.json")
    assert [m.id for m in mentors] == ["m1", "m2", "m3"]
    assert [s.id for s in startups] == ["s1", "s2", "s3", "s4", "s5"]
    assert mentors[0].monthly_capacity == 2
    assert startups[0].preferred_mentor_ids == ("m1", "m3", "m2")


# --------------------------------------------------------------------------- startups

def test_unknown_mentor_is_error(tmp_path):
    bad = [{"id": "s1", "name": "Voltbrew", "preferredMentorIds": ["m1", "m9", "m2"]}]
    errs = errors_of(tmp_path, startups=bad)
    assert len(errs) == 1 and "unknown mentor" in errs[0] and "m9" in errs[0]


@pytest.mark.parametrize("prefs", [["m1", "m2"], ["m1", "m2", "m3", "m1"], []])
def test_wrong_number_of_preferences_is_error(tmp_path, prefs):
    bad = [{"id": "s1", "name": "Voltbrew", "preferredMentorIds": prefs}]
    assert any("exactly 3" in e for e in errors_of(tmp_path, startups=bad))


def test_same_mentor_twice_is_error(tmp_path):
    bad = [{"id": "s1", "name": "Voltbrew", "preferredMentorIds": ["m1", "m1", "m2"]}]
    assert any("more than once" in e for e in errors_of(tmp_path, startups=bad))


def test_missing_preferences_is_error(tmp_path):
    bad = [{"id": "s1", "name": "Voltbrew"}]
    assert any("preferredMentorIds" in e for e in errors_of(tmp_path, startups=bad))


def test_duplicate_startup_id_warns_and_keeps_first(tmp_path, caplog):
    dup = STARTUPS + [{"id": "s1", "name": "Other", "preferredMentorIds": ["m2", "m1", "m3"]}]
    with caplog.at_level(logging.WARNING):
        _, startups = load(tmp_path, startups=dup)
    assert [s.id for s in startups] == ["s1", "s2"]
    assert startups[0].name == "Voltbrew"
    assert "duplicate startup id" in caplog.text


def test_duplicate_startup_name_warns_and_keeps_both(tmp_path, caplog):
    dup = STARTUPS + [{"id": "s9", "name": "  voltbrew ", "preferredMentorIds": ["m2", "m1", "m3"]}]
    with caplog.at_level(logging.WARNING):
        _, startups = load(tmp_path, startups=dup)
    assert [s.id for s in startups] == ["s1", "s2", "s9"]
    assert "duplicate startup name" in caplog.text


# --------------------------------------------------------------------------- mentors

def test_duplicate_mentor_id_is_error(tmp_path):
    bad = MENTORS + [{"id": "m1", "name": "Someone Else", "expertise": "x", "monthlyCapacity": 1}]
    assert any("duplicate mentor id" in e for e in errors_of(tmp_path, mentors=bad))


def test_duplicate_mentor_name_is_error(tmp_path):
    bad = MENTORS + [{"id": "m4", "name": "ELIN  Aström", "expertise": "x", "monthlyCapacity": 1}]
    assert any("duplicate mentor name" in e for e in errors_of(tmp_path, mentors=bad))


def test_negative_capacity_is_error(tmp_path):
    bad = [dict(MENTORS[0], monthlyCapacity=-1)] + MENTORS[1:]
    assert any("must not be negative" in e for e in errors_of(tmp_path, mentors=bad))


@pytest.mark.parametrize("cap", ["2", 1.5, True, None])
def test_non_integer_capacity_is_error(tmp_path, cap):
    bad = [dict(MENTORS[0], monthlyCapacity=cap)] + MENTORS[1:]
    assert any("must be an integer" in e for e in errors_of(tmp_path, mentors=bad))


def test_zero_capacity_is_allowed(tmp_path):
    ok = [dict(MENTORS[0], monthlyCapacity=0)] + MENTORS[1:]
    mentors, _ = load(tmp_path, mentors=ok)
    assert mentors[0].monthly_capacity == 0


def test_invalid_mentor_does_not_cascade_into_unknown_mentor(tmp_path):
    bad = [dict(MENTORS[0], monthlyCapacity=-1)] + MENTORS[1:]
    errs = errors_of(tmp_path, mentors=bad)
    assert len(errs) == 1  # only the capacity error, no "unknown mentor m1" noise


# --------------------------------------------------------------------------- files / reporting

def test_all_errors_reported_together(tmp_path):
    mentors = [dict(MENTORS[0], monthlyCapacity=-3)] + MENTORS[1:]
    startups = [
        {"id": "s1", "name": "Voltbrew", "preferredMentorIds": ["m1", "m2"]},
        {"id": "s2", "name": "Nordlys", "preferredMentorIds": ["m1", "m2", "m7"]},
    ]
    assert len(errors_of(tmp_path, mentors, startups)) == 3


def test_missing_file_is_error(tmp_path):
    with pytest.raises(DataValidationError, match="file not found"):
        load_data(tmp_path / "nope.json", ROOT / "startups.json")


def test_invalid_json_is_error(tmp_path):
    m = tmp_path / "mentors.json"
    m.write_text("[{ not json", encoding="utf-8")
    with pytest.raises(DataValidationError, match="not valid JSON"):
        load_data(m, ROOT / "startups.json")