from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

import pytest

from models.qcmodule import QCModule
from models.rating import Rating


def test_rating_round_trip_preserves_module_payload_shape(fixtures_dir: Path) -> None:
    legacy = json.loads(
        (
            fixtures_dir
            / "sample_ratings"
            / "example"
            / "rater1"
            / "example-rater1-SUB001.json"
        ).read_text(encoding="utf-8")
    )

    rating = Rating.from_legacy_dict(legacy)
    result = rating.to_legacy_dict()

    assert rating.filename == "example-rater1-SUB001.json"
    assert result["name"] == "example"
    assert result["scores"]["1"]["label"] == "Overall quality"
    assert result["scores"]["1"]["value"] == "Good"
    assert result["tags"]["1"]["value"] is True
    assert result["time"] == "2026-06-02 00:00:00"


def test_rating_from_module_and_apply_to_module(fixtures_dir: Path) -> None:
    settings = json.loads((fixtures_dir / "sample_settings.json").read_text(encoding="utf-8"))
    module = QCModule.from_legacy_dict(settings["qcmodule"]["1"])
    rating = Rating.from_module(module)

    module.scores["1"].value = None
    module.tags["1"].value = False
    rating.apply_to_module(module)

    assert module.scores["1"].value == "Good"
    assert module.tags["1"].value is True


def test_rating_rejects_an_untyped_legacy_module() -> None:
    rating = Rating(
        module_name="example",
        rater="r1",
        easyqcid="SUB001",
        scores={},
        tags={},
    )

    with pytest.raises(TypeError, match="mapping or typed module"):
        rating.to_legacy_dict(object())


@pytest.mark.parametrize("value", ("False", "True", 0, 1, None))
def test_rating_rejects_non_boolean_tag_values(value) -> None:
    payload = {
        "name": "example",
        "rater": "r1",
        "easyqcid": "SUB001",
        "scores": {},
        "tags": {"1": {"label": "Review", "value": value}},
    }

    with pytest.raises(ValueError, match="Boolean"):
        Rating.from_legacy_dict(payload)


# ---- time stamps carrying a UTC designator or a UTC offset -------------------
#
# ``models`` modules do not import each other, so this file carries its own
# copy of the parser. The behaviour is the one described for QCModule in
# test_qcmodule_models.py: ``Z`` and offsets load as the local time the
# application writes (``datetime.now()``), instead of raising or losing the
# offset on the next save.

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


def _rating_payload(time: object) -> dict:
    return {
        "name": "example",
        "rater": "rater1",
        "easyqcid": "SUB001",
        "scores": {},
        "tags": {},
        "time": time,
    }


@requires_tzset
@pytest.mark.parametrize(("zone", "column"), _ZONE_COLUMNS)
@pytest.mark.parametrize(("written", "local_times"), _OFFSET_TIME_STAMPS)
def test_rating_loads_offset_time_as_local_time(
    pinned_local_timezone, zone: str, column: int, written: str, local_times: tuple
) -> None:
    """A ``Z`` or offset time stamp loads as the local time of that instant."""
    pinned_local_timezone(zone)
    expected = datetime.fromisoformat(local_times[column])

    rating = Rating.from_legacy_dict(_rating_payload(written))

    assert rating.time == expected
    assert rating.time.tzinfo is None
    # Saved in the existing format: local time, seconds at most.
    assert rating.to_legacy_dict()["time"] == expected.replace(microsecond=0).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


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
def test_rating_offset_time_keeps_denoting_the_written_instant(written: str) -> None:
    """One instant spelled six ways loads to one value, on any machine zone.

    Read as local time, the loaded value is the written instant: the time
    ``datetime.now()`` would have recorded for it.
    """
    instant = datetime(2026, 12, 17, tzinfo=timezone.utc)

    rating = Rating.from_legacy_dict(_rating_payload(written))

    assert rating.time.tzinfo is None
    assert rating.time.astimezone() == instant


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
        pytest.param(datetime(2026, 6, 15, 14, 32, 1), datetime(2026, 6, 15, 14, 32, 1), id="datetime"),
    ],
)
def test_rating_loads_zone_less_time_as_before(
    written: object, expected: datetime | None
) -> None:
    """Time stamps without a zone load exactly as they did before the fix."""
    rating = Rating.from_legacy_dict(_rating_payload(written))

    assert rating.time == expected
    assert rating.to_legacy_dict()["time"] == (
        None if expected is None else expected.strftime("%Y-%m-%d %H:%M:%S")
    )


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("not a time", id="garbage"),
        pytest.param("2026-12-17Z", id="date-only-with-Z"),
        pytest.param("not a timeZ", id="garbage-with-Z"),
        pytest.param("2026-12-17T08:00:00 UTC", id="zone-name"),
        pytest.param("2026-12-17T08:00:00A", id="other-trailing-letter"),
    ],
)
def test_rating_rejects_invalid_time_as_before(written: str) -> None:
    """What failed to load before still fails the same way; nothing is guessed."""
    with pytest.raises(ValueError, match="does not match format"):
        Rating.from_legacy_dict(_rating_payload(written))


def test_rating_rejects_non_string_time_by_name() -> None:
    with pytest.raises(ValueError, match="time"):
        Rating.from_legacy_dict(_rating_payload(123))


@requires_tzset
@pytest.mark.parametrize(
    ("zone", "expected"),
    [
        pytest.param("UTC0", "2026-12-17 08:00:00", id="UTC"),
        pytest.param("CST-8", "2026-12-17 16:00:00", id="UTC+8"),
    ],
)
def test_rating_serializes_aware_time_as_local_time(
    pinned_local_timezone, zone: str, expected: str
) -> None:
    """A ``datetime`` that carries a zone is saved as its local time.

    Formatting alone dropped the offset: the same silent loss as for offset
    strings. Loading leaves the object itself untouched.
    """
    pinned_local_timezone(zone)
    aware = datetime(2026, 12, 17, 8, tzinfo=timezone.utc)

    assert Rating.from_legacy_dict(_rating_payload(aware)).time == aware

    rating = Rating(
        module_name="example",
        rater="rater1",
        easyqcid="SUB001",
        scores={},
        tags={},
        time=aware,
    )

    assert rating.to_legacy_dict()["time"] == expected


@requires_tzset
def test_rating_service_reads_file_with_utc_designator_time(
    tmp_path: Path, fixtures_dir: Path, pinned_local_timezone
) -> None:
    """A rating file written by another tool with ``Z`` loads through the service.

    Before the fix the scan reported the file as unreadable, so
    ``load_all_ratings()`` raised instead of returning it.
    """
    from core.rating_service import RatingService
    from models.project import Project

    pinned_local_timezone("CST-8")
    source = (
        fixtures_dir / "sample_ratings" / "example" / "rater1" / "example-rater1-SUB001.json"
    )
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["time"] = "2026-12-17T08:00:00Z"
    target = tmp_path / "RatingFiles" / "example" / "rater1" / source.name
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(payload), encoding="utf-8")
    service = RatingService(Project("SAMPLE", tmp_path))

    assert service.validate_rating_file(target)

    ratings = service.load_all_ratings()

    assert len(ratings) == 1
    assert ratings[0].time == datetime(2026, 12, 17, 16)
    assert ratings[0].to_legacy_dict()["time"] == "2026-12-17 16:00:00"


def _module_with_three_scores() -> QCModule:
    return QCModule.from_legacy_dict(
        {
            "name": "example",
            "label": "Example",
            "scores": {
                key: {"label": key, "num": "1-3", "num_": "1,2,3", "value": None}
                for key in ("1", "2", "3")
            },
        }
    )


def test_apply_to_module_writes_integer_score_values_as_text() -> None:
    """A saved integer score value reaches the QC module as text.

    The QC window looks its option buttons up by the value itself, so an
    integer never matched the text options. ``Rating.scores`` keeps the value as
    it was read; booleans and floats are not integers for this purpose and pass
    through as is.
    """
    module = _module_with_three_scores()
    rating = Rating(
        module_name="example",
        rater="r1",
        easyqcid="SUB001",
        scores={"1": 2, "2": True, "3": 2.0},
        tags={},
    )

    rating.apply_to_module(module)

    assert module.scores["1"].value == "2"
    assert module.scores["2"].value is True
    assert module.scores["3"].value == 2.0
    assert type(module.scores["3"].value) is float
    assert rating.scores == {"1": 2, "2": True, "3": 2.0}


def test_to_legacy_dict_leaves_the_passed_module_dict_untouched() -> None:
    """to_legacy_dict overlays the rating's values on the nested scores/tags, so
    the dict a caller passes in must come out of the call exactly as it went in."""
    rating = Rating(
        module_name="example",
        rater="r1",
        easyqcid="SUB001",
        scores={"1": "Good"},
        tags={"1": True},
        notes="reviewed",
    )
    legacy_module = {
        "name": "example",
        "rater": "r1",
        "easyqcid": "SUB001",
        "scores": {
            "1": {
                "label": "Overall quality",
                "num": "Poor,Good",
                "num_": "Poor,Good",
                "value": "Poor",
            }
        },
        "tags": {"1": {"label": "Review", "value": False}},
        "notes": "draft",
    }
    before = deepcopy(legacy_module)

    result = rating.to_legacy_dict(legacy_module)

    assert result["scores"]["1"]["value"] == "Good"
    assert result["tags"]["1"]["value"] is True
    assert result["notes"] == "reviewed"
    assert legacy_module == before
    assert result["scores"] is not legacy_module["scores"]


def test_to_legacy_dict_leaves_the_ratings_own_module_payload_untouched() -> None:
    """Serialising a rating overlays its current values on a copy; the payload
    the rating was loaded with stays as loaded."""
    rating = Rating.from_legacy_dict(
        {
            "name": "example",
            "rater": "r1",
            "easyqcid": "SUB001",
            "scores": {
                "1": {
                    "label": "Overall quality",
                    "num": "Poor,Good",
                    "num_": "Poor,Good",
                    "value": "Poor",
                }
            },
            "tags": {"1": {"label": "Review", "value": False}},
        }
    )
    rating.scores["1"] = "Good"
    rating.tags["1"] = True
    before = deepcopy(rating.module_payload)

    result = rating.to_legacy_dict()

    assert result["scores"]["1"]["value"] == "Good"
    assert result["tags"]["1"]["value"] is True
    assert rating.module_payload == before


def test_to_legacy_dict_copies_only_what_it_writes() -> None:
    """to_legacy_dict writes into the top level and into scores/tags only.

    The rest stays shared with the caller's dict rather than deep-copied:
    loading calls this twice per rating file, and deep-copying whole modules
    (command groups included) measured more than twenty times as slow.
    """
    legacy_module = {
        "name": "example",
        "commands": [{"name": "viewer", "commands": [{"command": "freeview"}]}],
        "scores": {"1": {"label": "Overall quality", "value": "Poor"}},
        "tags": {"1": {"label": "Review", "value": False}},
    }
    rating = Rating(
        module_name="example",
        rater="r1",
        easyqcid="SUB001",
        scores={"1": "Good"},
        tags={"1": True},
    )
    before = deepcopy(legacy_module)

    result = rating.to_legacy_dict(legacy_module)

    assert legacy_module == before
    assert result is not legacy_module
    assert result["scores"] is not legacy_module["scores"]
    assert result["scores"]["1"] is not legacy_module["scores"]["1"]
    assert result["tags"]["1"] is not legacy_module["tags"]["1"]
    assert result["commands"] is legacy_module["commands"]
