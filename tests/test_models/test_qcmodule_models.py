from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

import pytest

from models.qcmodule import CommandGroup, QCModule, Score, Tag
from models.rating import Rating


def test_score_and_tag_round_trip() -> None:
    score = Score.from_legacy_dict("1", {"label": "Quality", "num": "1-3", "num_": "1,2,3", "value": "2"})
    tag = Tag.from_legacy_dict("1", {"label": "Artifact", "value": True})

    assert score.allowed_values == ["1", "2", "3"]
    assert score.to_legacy_dict() == {"label": "Quality", "num": "1-3", "num_": "1,2,3", "value": "2"}
    assert tag.to_legacy_dict() == {"label": "Artifact", "value": True}


def test_score_parser_accepts_unique_unicode_labels() -> None:
    assert Score.parse_num("差,中,良,优") == ["差", "中", "良", "优"]
    assert Score.parse_num("差,差") is None
    assert Score.parse_num("差,\n优") is None


@pytest.mark.parametrize("value", ("False", "True", 0, 1, None))
def test_tag_rejects_non_boolean_values(value) -> None:
    with pytest.raises(ValueError, match="Boolean"):
        Tag.from_legacy_dict(
            "1",
            {"label": "Artifact", "value": value},
        )


def test_qcmodule_round_trip_from_legacy_fixture(fixtures_dir: Path) -> None:
    settings = json.loads((fixtures_dir / "sample_settings.json").read_text(encoding="utf-8"))
    legacy = settings["qcmodule"]["1"]

    module = QCModule.from_legacy_dict(legacy)
    result = module.to_legacy_dict()

    assert result["name"] == legacy["name"]
    assert result["scores"]["1"]["num_"] == "Poor,Fair,Good"
    assert result["scores"]["1"]["value"] == "Good"
    assert result["tags"]["1"]["value"] is True
    assert result["time"] == "2026-06-02 00:00:00"


def test_qcmodule_accepts_missing_optional_legacy_fields() -> None:
    module = QCModule.from_legacy_dict({"name": "example", "label": "Example"})

    assert module.name == "example"
    assert module.scores == {}
    assert module.interper == "direct"
    assert module.to_legacy_dict()["interper"] == "direct"


# The 16-key legacy schema was verified against a real project's settings
# and rating JSON. qc_filter is the one optional structured extension.
_ALL_MODULE_KEYS = {
    "name", "label", "rater", "easyqcid", "watch_mode", "interper", "code",
    "code_exe", "tags", "scores", "notes", "time", "control", "showing",
    "select_filter", "qc_filter", "button",
}


def _sixteen_key_legacy_module() -> dict:
    """Full 16-key legacy module dict matching a real project's legacy schema."""
    return {
        "name": "AnatRestAll",
        "label": "Anatomical + Rest QC",
        "rater": "rater_b",
        "easyqcid": "SUB0001_01_anat",
        "watch_mode": False,
        "interper": "shell",
        "code": "freeview ${subjects_dir}/${subid}/anat/${subid}_anat.nii.gz",
        "code_exe": None,
        "tags": {"1": {"label": "bad_quality", "value": False}},
        "scores": {"1": {"label": "overall", "num": "1-5", "num_": "1,2,3,4,5", "value": "3"}},
        "notes": None,
        "time": "2024-06-15 14:32:01",
        "control": False,
        "showing": True,
        "select_filter": None,
        "button": {},
    }


def test_qcmodule_round_trip_preserves_all_module_keys() -> None:
    """The module model must preserve the legacy keys plus qc_filter."""
    legacy = _sixteen_key_legacy_module()

    module = QCModule.from_legacy_dict(legacy)
    result = module.to_legacy_dict()

    assert set(result.keys()) == _ALL_MODULE_KEYS, (
        f"missing keys: {_ALL_MODULE_KEYS - set(result.keys())}; "
        f"extra keys: {set(result.keys()) - _ALL_MODULE_KEYS}"
    )
    assert result["watch_mode"] is False
    assert result["qc_filter"] is None


def test_qcmodule_watch_mode_field_round_trip_values() -> None:
    """watch_mode=True must survive the round-trip, not silently reset to default."""
    legacy = _sixteen_key_legacy_module()
    legacy["watch_mode"] = True

    module = QCModule.from_legacy_dict(legacy)
    assert module.watch_mode is True
    assert module.to_legacy_dict()["watch_mode"] is True


def test_qcmodule_watch_mode_defaults_false_when_absent() -> None:
    """Legacy v0 module without watch_mode key reads as False (backward-compat)."""
    legacy = _sixteen_key_legacy_module()
    del legacy["watch_mode"]

    module = QCModule.from_legacy_dict(legacy)
    assert module.watch_mode is False
    assert module.to_legacy_dict()["watch_mode"] is False


def test_qcmodule_and_rating_snapshot_preserve_structured_qc_filter() -> None:
    legacy = _sixteen_key_legacy_module()
    legacy["qc_filter"] = {
        "schema_version": 1,
        "group_join": "all",
        "groups": [
            {
                "group_id": "site-group",
                "join": "any",
                "conditions": [
                    {
                        "column": "site",
                        "operator": "==",
                        "value": "A",
                        "condition_id": "site-a",
                        "enabled": True,
                    }
                ],
            }
        ],
    }

    module = QCModule.from_legacy_dict(legacy)
    module_payload = module.to_legacy_dict()
    rating_payload = Rating.from_module(module).to_legacy_dict()

    assert module.qc_filter == legacy["qc_filter"]
    assert module_payload["qc_filter"] == legacy["qc_filter"]
    assert rating_payload["qc_filter"] == legacy["qc_filter"]


# ---- module-level interper ---------------------------------------------------
#
# The module's own ``interper`` is the execution mode of the single-template
# format (code without command groups). Every consumer decides with
# ``== "shell"``, so any other value would silently run the command in direct
# mode. Loading applies the command-group rule to it.

_ABSENT = object()


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        pytest.param("SHELL", "'SHELL'", id="upper-case"),
        pytest.param("Shell", "'Shell'", id="capitalised"),
        pytest.param("powershell", "'powershell'", id="other-shell"),
        pytest.param("bash", "'bash'", id="bash"),
        pytest.param(" shell ", "' shell '", id="padded"),
        pytest.param(True, "'True'", id="boolean"),
        pytest.param(7, "'7'", id="number"),
    ],
)
def test_qcmodule_rejects_invalid_module_level_interper_like_command_groups(
    value: object, shown: str
) -> None:
    """A hand-edited mode fails to load instead of running as direct execution.

    The rule and the message are the ones command groups already use.
    """
    legacy = _sixteen_key_legacy_module()
    legacy["interper"] = value

    with pytest.raises(ValueError) as group_error:
        CommandGroup.from_legacy_dict(
            "1", {"code": "viewer {image}", "interper": value}
        )
    with pytest.raises(ValueError) as module_error:
        QCModule.from_legacy_dict(legacy)

    expected = f"module command interper must be 'direct' or 'shell': {shown}"
    assert str(group_error.value) == expected
    assert str(module_error.value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("direct", "direct", id="direct"),
        pytest.param("shell", "shell", id="shell"),
        pytest.param(None, "direct", id="null"),
        pytest.param(_ABSENT, "direct", id="key-absent"),
    ],
)
def test_qcmodule_loads_legal_module_level_interper(value: object, expected: str) -> None:
    """``direct``, ``shell``, a missing key and ``null`` keep loading.

    A present-but-null key reads as ``direct``, as it does for command groups.
    Every legal module round-trips to the same payload.
    """
    legacy = _sixteen_key_legacy_module()
    if value is _ABSENT:
        del legacy["interper"]
    else:
        legacy["interper"] = value

    module = QCModule.from_legacy_dict(legacy)

    assert module.interper == expected
    payload = module.to_legacy_dict()
    assert payload["interper"] == expected
    assert QCModule.from_legacy_dict(payload).to_legacy_dict() == payload


def test_module_file_with_invalid_module_level_interper_is_a_catalog_error(
    tmp_path: Path,
) -> None:
    """One hand-edited module file is reported; valid siblings still load."""
    from core.module_repository import ModuleRecord, ModuleRepository

    repository = ModuleRepository(tmp_path / "modules", scope="project")
    healthy = ModuleRecord.create(
        QCModule(name="AnatQC", label="Anatomical QC"),
        scope="project",
        display_order=10,
    )
    damaged = ModuleRecord.create(
        QCModule(name="FuncQC", label="Functional QC", code="viewer {image}"),
        scope="project",
        display_order=20,
    )
    damaged_path = repository.root / f"{damaged.module_id}.json"
    damaged_payload = damaged.to_json_object()
    damaged_payload["module"]["interper"] = "SHELL"
    repository.root.mkdir(parents=True)
    (repository.root / f"{healthy.module_id}.json").write_text(
        json.dumps(healthy.to_json_object()), encoding="utf-8"
    )
    damaged_path.write_text(json.dumps(damaged_payload), encoding="utf-8")

    snapshot = repository.snapshot()

    assert [record.module.name for record in snapshot.records] == ["AnatQC"]
    assert len(snapshot.errors) == 1
    assert snapshot.errors[0].path == damaged_path
    assert snapshot.errors[0].message.startswith(
        f"模块文件 {damaged_path.name} 内容不合法："
    )
    assert (
        "module command interper must be 'direct' or 'shell': 'SHELL'"
        in snapshot.errors[0].message
    )


def test_settings_commit_rejects_invalid_module_level_interper_without_writing(
    tmp_path: Path,
) -> None:
    """The save gate refuses the candidate before anything reaches the disk."""
    from core.project_service import ProjectService

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    project = service.create("SAMPLE", tmp_path)
    candidate = deepcopy(dict(service.settings))
    candidate["qcmodule"]["1"]["interper"] = "SHELL"
    memory_before = deepcopy(dict(service.settings))
    registry_before = registry.read_bytes()
    settings_before = project.settings_path.read_bytes()
    modules_before = {
        path.name: path.read_bytes()
        for path in sorted((project.path / "modules").glob("*.json"))
    }

    with pytest.raises(
        ValueError, match="interper must be 'direct' or 'shell': 'SHELL'"
    ):
        service.commit_settings(candidate, notify=False)

    assert service.settings == memory_before
    assert registry.read_bytes() == registry_before
    assert project.settings_path.read_bytes() == settings_before
    assert {
        path.name: path.read_bytes()
        for path in sorted((project.path / "modules").glob("*.json"))
    } == modules_before


# ---- time stamps carrying a UTC designator or a UTC offset -------------------
#
# The application records ``datetime.now()``: local wall-clock time without a
# time zone (core/qc_workflow_service.py). Files written by other tools may
# carry ``Z`` or an offset instead. ``datetime.fromisoformat`` in Python 3.10
# rejects ``Z``, which made the whole file unloadable; an offset was parsed
# into ``tzinfo`` and silently dropped by the next save. Loading converts both
# to the local time the application itself writes.

# POSIX ``TZ`` spellings, so the expectations need no zoneinfo database: UTC,
# UTC+8 all year, and US Eastern with its daylight-saving rule.
_ZONE_COLUMNS = (
    pytest.param("UTC0", 0, id="UTC"),
    pytest.param("CST-8", 1, id="UTC+8"),
    pytest.param("EST5EDT,M3.2.0,M11.1.0", 2, id="US-Eastern"),
)

# (written in the file, local time expected in UTC, in UTC+8, in US Eastern)
_OFFSET_TIME_STAMPS = (
    pytest.param(
        "2026-12-17T08:00:00Z",
        ("2026-12-17 08:00:00", "2026-12-17 16:00:00", "2026-12-17 03:00:00"),
        id="Z",
    ),
    pytest.param(
        "2026-12-17T00:00:00+00:00",
        ("2026-12-17 00:00:00", "2026-12-17 08:00:00", "2026-12-16 19:00:00"),
        id="+00:00",
    ),
    pytest.param(
        "2026-12-17T08:00:00.123456+08:00",
        (
            "2026-12-17 00:00:00.123456",
            "2026-12-17 08:00:00.123456",
            "2026-12-16 19:00:00.123456",
        ),
        id="+08:00-microseconds",
    ),
)


@pytest.fixture
def pinned_local_timezone():
    """Pin this process's time zone for one test and restore it afterwards.

    ``datetime.astimezone()`` asks the C library, which reads ``TZ`` once
    ``time.tzset()`` has run, so the pinned expectations do not depend on the
    zone of the machine running the tests.
    """
    previous = os.environ.get("TZ")

    def pin(name: str) -> None:
        os.environ["TZ"] = name
        time.tzset()

    try:
        yield pin
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()


requires_tzset = pytest.mark.skipif(
    not hasattr(time, "tzset"), reason="time.tzset() is only available on POSIX"
)


@requires_tzset
@pytest.mark.parametrize(("zone", "column"), _ZONE_COLUMNS)
@pytest.mark.parametrize(("written", "local_times"), _OFFSET_TIME_STAMPS)
def test_qcmodule_loads_offset_time_as_local_time(
    pinned_local_timezone, zone: str, column: int, written: str, local_times: tuple
) -> None:
    """A ``Z`` or offset time stamp loads as the local time of that instant."""
    pinned_local_timezone(zone)
    expected = datetime.fromisoformat(local_times[column])

    module = QCModule.from_legacy_dict({"name": "example", "time": written})

    assert module.time == expected
    assert module.time.tzinfo is None
    # Saved in the existing format: local time, seconds at most.
    assert module.to_legacy_dict()["time"] == expected.replace(microsecond=0).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


@requires_tzset
def test_qcmodule_offset_time_follows_the_local_daylight_saving_rule(
    pinned_local_timezone,
) -> None:
    """Local time is wall-clock time under the zone's own rule, not a fixed offset."""
    pinned_local_timezone("EST5EDT,M3.2.0,M11.1.0")

    winter = QCModule.from_legacy_dict({"name": "example", "time": "2026-12-17T08:00:00Z"})
    summer = QCModule.from_legacy_dict({"name": "example", "time": "2026-07-17T08:00:00Z"})

    assert winter.time == datetime(2026, 12, 17, 3, 0, 0)  # EST, UTC-5
    assert summer.time == datetime(2026, 7, 17, 4, 0, 0)  # EDT, UTC-4


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("2026-12-17T00:00:00Z", id="Z"),
        pytest.param("2026-12-17T00:00:00z", id="lowercase-z"),
        pytest.param("2026-12-17 00:00:00Z", id="space-separator"),
        pytest.param("2026-12-17T00:00:00+00:00", id="+00:00"),
        pytest.param("2026-12-17T08:00:00+08:00", id="+08:00"),
        pytest.param("2026-12-16T19:00:00-05:00", id="-05:00"),
    ],
)
def test_qcmodule_offset_time_keeps_denoting_the_written_instant(written: str) -> None:
    """One instant spelled six ways loads to one value, on any machine zone.

    Read as local time, the loaded value is the written instant: the time
    ``datetime.now()`` would have recorded for it.
    """
    instant = datetime(2026, 12, 17, tzinfo=timezone.utc)

    module = QCModule.from_legacy_dict({"name": "example", "time": written})

    assert module.time.tzinfo is None
    assert module.time.astimezone() == instant


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        pytest.param(None, None, id="none"),
        pytest.param("", None, id="empty"),
        pytest.param("2026-06-15 14:32:01", datetime(2026, 6, 15, 14, 32, 1), id="space"),
        pytest.param("2026-12-17T08:00:00", datetime(2026, 12, 17, 8), id="T"),
        pytest.param(
            "2026-12-17T08:00:00.123456",
            datetime(2026, 12, 17, 8, 0, 0, 123456),
            id="microseconds",
        ),
        pytest.param("2026-06-15", datetime(2026, 6, 15), id="date-only"),
        pytest.param("2026-6-15 14:32:01", datetime(2026, 6, 15, 14, 32, 1), id="unpadded-month"),
        pytest.param(datetime(2026, 6, 15, 14, 32, 1), datetime(2026, 6, 15, 14, 32, 1), id="datetime"),
    ],
)
def test_qcmodule_loads_zone_less_time_as_before(
    written: object, expected: datetime | None
) -> None:
    """Time stamps without a zone load exactly as they did before the fix."""
    module = QCModule.from_legacy_dict({"name": "example", "time": written})

    assert module.time == expected
    assert module.to_legacy_dict()["time"] == (
        None if expected is None else expected.strftime("%Y-%m-%d %H:%M:%S")
    )


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("not a time", id="garbage"),
        pytest.param("2026/06/15 14:32:01", id="slashes"),
        pytest.param("2026-12-17Z", id="date-only-with-Z"),
        pytest.param("not a timeZ", id="garbage-with-Z"),
        pytest.param("2026-12-17T08:00:00 UTC", id="zone-name"),
        pytest.param(" 2026-12-17T08:00:00Z", id="leading-space"),
        pytest.param("2026-12-17T08:00:00Z ", id="trailing-space"),
        pytest.param("2026-12-17T08:00:00A", id="other-trailing-letter"),
        pytest.param("2026-12-17T08:00:00+0800", id="offset-without-colon"),
    ],
)
def test_qcmodule_rejects_invalid_time_as_before(written: str) -> None:
    """What failed to load before still fails the same way; nothing is guessed."""
    with pytest.raises(ValueError, match="does not match format"):
        QCModule.from_legacy_dict({"name": "example", "time": written})


@pytest.mark.parametrize("written", [123, True, [], b"2026-01-01"])
def test_qcmodule_rejects_non_string_time_as_before(written: object) -> None:
    with pytest.raises(TypeError):
        QCModule.from_legacy_dict({"name": "example", "time": written})


@requires_tzset
def test_qcmodule_time_with_no_local_date_is_a_value_error(pinned_local_timezone) -> None:
    """An instant beyond the calendar in the local zone fails like a bad value.

    Module loaders report ``KeyError``, ``TypeError`` and ``ValueError`` as an
    invalid payload (core/module_repository.py); an ``OverflowError`` raised by
    the conversion would slip past them.
    """
    pinned_local_timezone("CST-8")

    with pytest.raises(ValueError, match="out of range"):
        QCModule.from_legacy_dict(
            {"name": "example", "time": "9999-12-31T23:59:59-05:00"}
        )


@requires_tzset
@pytest.mark.parametrize(
    ("zone", "expected"),
    [
        pytest.param("UTC0", "2026-12-17 08:00:00", id="UTC"),
        pytest.param("CST-8", "2026-12-17 16:00:00", id="UTC+8"),
    ],
)
def test_qcmodule_serializes_aware_time_as_local_time(
    pinned_local_timezone, zone: str, expected: str
) -> None:
    """A ``datetime`` that carries a zone is saved as its local time.

    Formatting alone dropped the offset: the same silent loss as for offset
    strings. Loading leaves the object itself untouched.
    """
    pinned_local_timezone(zone)
    aware = datetime(2026, 12, 17, 8, tzinfo=timezone.utc)

    assert QCModule.from_legacy_dict({"name": "example", "time": aware}).time == aware

    module = QCModule(name="example", label="Example", time=aware)
    assert module.to_legacy_dict()["time"] == expected


_TIME_HELPER_INPUTS = (
    None,
    "",
    "2026-06-15 14:32:01",
    "2026-12-17T08:00:00",
    "2026-12-17T08:00:00.123456",
    "2026-06-15",
    "2026-6-15 14:32:01",
    "2026-12-17T08:00:00Z",
    "2026-12-17T00:00:00+00:00",
    "2026-12-17T08:00:00.123456+08:00",
    "not a time",
    "2026-12-17Z",
    "2026/06/15 14:32:01",
    "2026-12-17T08:00:00A",
    "9999-12-31T23:59:59-05:00",
    datetime(2026, 6, 15, 14, 32, 1),
    datetime(2026, 12, 17, 8, tzinfo=timezone.utc),
    123,
    [],
)


@pytest.mark.parametrize("value", _TIME_HELPER_INPUTS, ids=repr)
def test_module_and_rating_time_helpers_agree(value: object) -> None:
    """The ``models`` modules do not import each other, so the copies are paired.

    Both parsers return the same value, or raise the same error, for every
    input; both formatters write the same text.
    """
    from models import qcmodule, rating

    def outcome(call):
        try:
            return "value", call(value)
        except (TypeError, ValueError) as exc:
            return "error", type(exc), str(exc)

    assert outcome(qcmodule._parse_datetime) == outcome(rating._parse_datetime)

    if value is None or isinstance(value, datetime):
        assert qcmodule._format_datetime(value) == rating._format_datetime(value)


# ---- score values and the three boolean fields read from legacy dicts ---------


@pytest.mark.parametrize("value", (2, 9, 0))
def test_score_reads_an_integer_value_as_text(value: int) -> None:
    """An integer score value (a hand-edited file, an older writer) reads as
    text, which is how the GUI saves it and how the saved options are spelled.
    """
    score = Score.from_legacy_dict(
        "1", {"label": "Quality", "num": "1-3", "num_": "1,2,3", "value": value}
    )

    assert score.value == str(value)
    assert score.to_legacy_dict()["value"] == str(value)


def test_score_keeps_boolean_float_text_and_empty_values_as_written() -> None:
    """Only integers are normalised to text; everything else is left as read."""

    def read(value: object) -> object:
        return Score.from_legacy_dict(
            "1", {"label": "Quality", "num": "1-3", "num_": "1,2,3", "value": value}
        ).value

    assert read(True) is True
    assert read(False) is False
    assert type(read(2.0)) is float
    assert read(2.0) == 2.0
    assert read("2") == "2"
    assert read(None) is None


def test_qcmodule_reads_integer_score_values_as_text() -> None:
    legacy = _sixteen_key_legacy_module()
    legacy["scores"]["1"]["value"] = 2
    legacy["scores"]["2"] = {"label": "artifact", "num": "1-3", "num_": "1,2,3", "value": 9}

    module = QCModule.from_legacy_dict(legacy)

    assert module.scores["1"].value == "2"
    # Outside its saved options: still text; the save gate is what rejects it.
    assert module.scores["2"].value == "9"
    assert module.to_legacy_dict()["scores"]["1"]["value"] == "2"


_BOOL_FIELDS = ("watch_mode", "control", "showing")

_TEXT_BOOLEAN_LITERALS = (
    pytest.param("false", False, id="false"),
    pytest.param("False", False, id="False"),
    pytest.param("No", False, id="No"),
    pytest.param("0", False, id="0"),
    pytest.param("TRUE", True, id="TRUE"),
    pytest.param("yes", True, id="yes"),
    pytest.param("1", True, id="1"),
    pytest.param(True, True, id="True"),
    pytest.param(False, False, id="bool-False"),
)


@pytest.mark.parametrize("field", _BOOL_FIELDS)
@pytest.mark.parametrize(("raw", "expected"), _TEXT_BOOLEAN_LITERALS)
def test_qcmodule_reads_text_boolean_fields_by_their_literal(
    field: str, raw: object, expected: bool
) -> None:
    """watch_mode/control/showing written as text are read by what the text says.

    ``bool("false")`` is True, so a module switched off with text used to load
    switched on.
    """
    legacy = _sixteen_key_legacy_module()
    legacy[field] = raw

    module = QCModule.from_legacy_dict(legacy)

    assert getattr(module, field) is expected
    assert module.to_legacy_dict()[field] is expected


@pytest.mark.parametrize("field", _BOOL_FIELDS)
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param(None, False, id="none"),
        pytest.param("", False, id="empty-text"),
        pytest.param("off", True, id="other-text-keeps-truthiness"),
        pytest.param(0, False, id="int-0"),
        pytest.param(1, True, id="int-1"),
    ],
)
def test_qcmodule_boolean_fields_keep_the_truthiness_of_other_values(
    field: str, raw: object, expected: bool
) -> None:
    """Other values keep ``bool(value)``: unlike a Tag value they are not an
    error, so a module that opens today still opens."""
    legacy = _sixteen_key_legacy_module()
    legacy[field] = raw

    module = QCModule.from_legacy_dict(legacy)

    assert getattr(module, field) is expected


def test_qcmodule_boolean_fields_keep_their_defaults_when_absent() -> None:
    legacy = _sixteen_key_legacy_module()
    for field in _BOOL_FIELDS:
        del legacy[field]

    module = QCModule.from_legacy_dict(legacy)

    assert module.watch_mode is False
    assert module.control is False
    assert module.showing is True


@pytest.mark.parametrize(
    ("field", "value"),
    [("scores", "1,2,3"), ("scores", ["1", "2"]), ("scores", None), ("tags", "true"), ("tags", None)],
)
def test_object_fields_refuse_values_that_are_not_objects(field, value) -> None:
    """R-9: damaged scores/tags says which field is wrong instead of raising AttributeError."""
    legacy = {"name": "AnatQC", "label": "Anatomical QC", field: value}

    with pytest.raises(ValueError, match=f"模块的 {field} 必须是对象"):
        QCModule.from_legacy_dict(legacy)

    # A module that leaves the field out, or gives an empty object, loads as before.
    del legacy[field]
    assert QCModule.from_legacy_dict(legacy).scores == {}
    assert QCModule.from_legacy_dict(legacy).tags == {}
    legacy[field] = {}
    assert getattr(QCModule.from_legacy_dict(legacy), field) == {}


def test_module_file_with_string_scores_names_the_field(tmp_path) -> None:
    from core.module_repository import ModuleRecord, ModuleRepository

    repository = ModuleRepository(tmp_path / "modules", scope="project")
    saved = repository.save(
        ModuleRecord.create(
            QCModule(name="AnatQC", label="Anatomical QC"), scope="project", display_order=10
        )
    )
    path = repository.root / f"{saved.module_id}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["module"]["scores"] = "1,2,3"
    path.write_text(json.dumps(payload), encoding="utf-8")

    snapshot = repository.snapshot()

    assert snapshot.records == ()
    assert [error.path for error in snapshot.errors] == [path]
    assert "模块的 scores 必须是对象" in snapshot.errors[0].message
    assert "items" not in snapshot.errors[0].message
