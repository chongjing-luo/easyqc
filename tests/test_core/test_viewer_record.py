"""What a rating says about how the item was looked at, and software versions."""

from __future__ import annotations

import json
import os
import time

import pytest

from core.code_executor import CodeExecutor, CodeExecutorError
from core.journal_text import change_lines, module_items
from core.rating_service import RatingService
from core.template_service import TemplateService, TemplateServiceError
from models.qcmodule import (
    CommandGroup,
    QCModule,
    SoftwareVersion,
    module_software,
    normalize_module_commands,
    software_from_list,
)
from models.rating import Rating
from tests.test_core.test_qc_workflow_service import _FakeExecutor, _module, _workflow
from utils import __version__

POSIX = pytest.mark.skipif(os.name == "nt", reason="uses /bin/sh")
OLD = SoftwareVersion("FSLeyes", "1.12.0")
NEW = SoftwareVersion("FSLeyes", "1.13.0")
OTHER = SoftwareVersion("FreeSurfer", "7.4.1")


def _with(code="viewer {image}", software=(NEW,), control=True, interper="direct"):
    module = _module(interper=interper)
    module.update(code=code, control=control, software=[item.to_dict() for item in software])
    return module


def _saved(workflow) -> dict:
    return json.loads(workflow.save().read_text(encoding="utf-8"))


# --- The model --------------------------------------------------------------


def test_software_follows_its_command_and_absent_is_not_written():
    plain = QCModule.from_legacy_dict(_module())
    assert "software" not in plain.to_legacy_dict()
    module = QCModule(name="M", label="M", commands={
        "1": CommandGroup("1", "a", "direct", (NEW,)),
        "2": CommandGroup("2", " ", "direct", (OLD,)),
        "3": CommandGroup("3", "b", "shell", (OTHER, NEW)),
    })
    assert module_software(module) == (NEW, OTHER)
    normalize_module_commands(module)
    stored = module.to_legacy_dict()
    assert "software" not in stored and set(stored["commands"]) == {"1", "3"}
    assert stored["commands"]["1"]["software"] == [{"name": "FSLeyes", "version": "1.13.0"}]
    assert QCModule.from_legacy_dict(json.loads(json.dumps(stored))) == module

    # One group left: its versions move to the module, as its command does.
    del module.commands["3"]
    normalize_module_commands(module)
    assert (module.code, module.software, module.commands) == ("a", (NEW,), None)
    module.code = None
    normalize_module_commands(module)
    assert module.software == ()


@pytest.mark.parametrize("value", [
    "FSLeyes", [{"name": "FSLeyes"}], [{"name": "", "version": "1"}],
    [{"name": "x" * 81, "version": "1"}], ["FSLeyes 1"],
])
def test_a_broken_software_entry_is_refused(value):
    with pytest.raises(ValueError):
        software_from_list(value)


def test_the_list_of_this_computer(tmp_path):
    library = TemplateService(tmp_path)
    assert library.software_versions() == ()
    assert library.add_software_versions((NEW, OTHER))
    written = library.software_path.stat().st_mtime_ns
    assert not library.add_software_versions((SoftwareVersion(" fsleyes ", "1.13.0"), OTHER))
    assert library.software_path.stat().st_mtime_ns == written
    assert TemplateService(tmp_path).software_versions() == (OTHER, NEW)
    assert library.remove_software_version(OTHER) and not library.remove_software_version(OTHER)
    library.software_path.write_text('{"software": "x"}', encoding="utf-8")
    with pytest.raises(TemplateServiceError):
        library.software_versions()


def test_the_operating_system_is_part_of_a_version(tmp_path):
    ubuntu = SoftwareVersion("FSLeyes", "1.13.0", " Ubuntu  22.04.4 LTS ")
    mac = SoftwareVersion("FSLeyes", "1.13.0", "macOS Sonoma (14.5)")
    assert str(ubuntu) == "FSLeyes 1.13.0 on Ubuntu 22.04.4 LTS" and str(NEW) == "FSLeyes 1.13.0"
    assert ubuntu.to_dict() == {
        "name": "FSLeyes", "version": "1.13.0", "system": "Ubuntu 22.04.4 LTS",
    }
    # Files from before have no system, and none is written for them.
    assert software_from_list([NEW.to_dict()]) == (NEW,) and "system" not in NEW.to_dict()
    assert software_from_list([ubuntu.to_dict(), mac.to_dict()]) == (ubuntu, mac)
    for broken in (22, None, "x" * 81):
        with pytest.raises(ValueError):
            software_from_list([NEW.to_dict() | {"system": broken}])

    # The same version, given with its system, takes the place of the bare one;
    # the bare one does not come back.
    library = TemplateService(tmp_path)
    library.add_software_versions((NEW, OTHER))
    assert library.add_software_versions((ubuntu,)) and not library.add_software_versions((NEW,))
    assert library.add_software_versions((mac,))
    assert TemplateService(tmp_path).software_versions() == (OTHER, mac, ubuntu)
    assert library.remove_software_version(mac)
    assert library.software_versions() == (OTHER, ubuntu)


def test_a_corrected_or_removed_version_does_not_come_back_from_a_module(tmp_path):
    library = TemplateService(tmp_path)
    typo = SoftwareVersion("FSLeyes", "1.13.o")
    library.add_software_versions((typo, OTHER))
    library.replace_software_version(typo, NEW)
    assert library.software_versions() == (OTHER, NEW)
    assert library.remove_software_version(OTHER)

    # A module still states both; opening its project does not list them again.
    library = TemplateService(tmp_path)
    assert not library.add_software_versions((typo, OTHER), found=True)
    assert library.add_software_versions((OLD, typo), found=True)
    assert library.software_versions() == (OLD, NEW)
    # Entered again by the user, it is back, and stays when it is found.
    assert library.add_software_versions((OTHER,))
    assert library.software_versions() == (OTHER, OLD, NEW)
    # Corrected to one that is listed already: one entry. Letter case counts.
    library.replace_software_version(OLD, NEW)
    library.replace_software_version(NEW, SoftwareVersion("fsleyes", "1.13.0"))
    assert [str(item) for item in library.software_versions()] == [
        "FreeSurfer 7.4.1", "fsleyes 1.13.0",
    ]


def test_the_journal_reports_a_changed_version_as_a_command_change():
    old, new = _with(software=(OLD,)), _with(software=(NEW,))
    assert change_lines(module_items(old), module_items(new)) == (
        ["Command 1 software"], [f"Command 1 software: {OLD} → {NEW}"]
    )


# --- The record of a rating -------------------------------------------------


def test_a_rating_states_command_software_and_easyqc_version(tmp_path):
    workflow = _workflow(tmp_path, module=_with(software=(NEW, OTHER)))
    workflow.launch_viewer()
    workflow.set_score("1", "Good")
    stored = _saved(workflow)
    assert stored["code_exe"] == {"0": "viewer /data/1.nii.gz"}
    assert stored["viewer_record"]["software"] == [NEW.to_dict(), OTHER.to_dict()]
    assert set(stored["viewer_record"]) == {"time", "software"}
    assert stored["easyqc_version"] == __version__
    # The module's present choice is not stored beside the one that was used.
    assert "software" not in stored


def test_correcting_a_note_keeps_what_the_scores_were_given_on(tmp_path):
    workflow = _workflow(tmp_path, module=_with("old {image}", (OLD,)))
    workflow.launch_viewer()
    workflow.set_score("1", "Good")
    first = _saved(workflow)

    later = _workflow(tmp_path, module=_with("new {image}", (NEW,)))
    later.launch_viewer()
    later.set_notes("typo")
    second = _saved(later)
    assert second["notes"] == "typo"
    for key in ("code_exe", "viewer_record", "easyqc_version"):
        assert second[key] == first[key]

    # A changed score is a new judgement; so is a changed tag.
    later.set_score("1", "Fair")
    third = _saved(later)
    assert third["code_exe"] == {"0": "new /data/1.nii.gz"}
    assert third["viewer_record"]["software"] == [NEW.to_dict()]
    again = _workflow(tmp_path, module=_with("newest {image}", (OTHER,)))
    again.launch_viewer()
    again.set_tag("1", True)
    assert _saved(again)["code_exe"] == {"0": "newest /data/1.nii.gz"}


def test_a_changed_score_without_a_viewer_keeps_the_last_view(tmp_path):
    workflow = _workflow(tmp_path, module=_with())
    workflow.launch_viewer()
    workflow.set_score("1", "Good")
    first = _saved(workflow)
    later = _workflow(tmp_path, module=_with("other {image}", (OTHER,)))
    later.set_score("1", "Poor")
    assert _saved(later)["viewer_record"] == first["viewer_record"]


def test_nothing_is_claimed_for_a_rating_given_without_a_viewer(tmp_path):
    workflow = _workflow(tmp_path, module=_with())
    workflow.set_score("1", "Good")
    stored = _saved(workflow)
    assert stored["code_exe"] is None and "viewer_record" not in stored
    # Each item has its own record.
    workflow.launch_viewer()
    workflow.navigate_to(1)
    workflow.set_score("1", "Good")
    assert "viewer_record" not in _saved(workflow)


@pytest.mark.parametrize("control", [True, False])
def test_the_command_run_in_the_debugger_is_recorded(tmp_path, control):
    workflow = _workflow(tmp_path, module=_with(control=control))
    workflow.launch_viewer()
    tried = QCModule.from_legacy_dict(_with("tried {image}", (OTHER,)))
    workflow.debug_launch("SUB002", tried)  # another entry: not this rating
    workflow.debug_launch("SUB001", tried)
    workflow.set_score("1", "Good")
    stored = _saved(workflow)
    assert stored["viewer_record"]["from_debugger"] is True
    if control:  # the first viewer was closed for it
        assert stored["code_exe"] == {"0": "tried /data/1.nii.gz"}
        assert stored["viewer_record"]["software"] == [OTHER.to_dict()]
    else:
        assert stored["code_exe"] == {"0": "viewer /data/1.nii.gz", "1": "tried /data/1.nii.gz"}
        assert stored["viewer_record"]["software"] == [NEW.to_dict(), OTHER.to_dict()]


@POSIX
@pytest.mark.parametrize("wait", [0.0, 1.5])
def test_a_viewer_that_failed_at_the_start_is_marked(tmp_path, wait):
    workflow = _workflow(
        tmp_path, module=_with("MULTICMD sleep 20;|no-such-viewer {image}", interper="shell"),
        executor=CodeExecutor(),
    )
    try:
        workflow.launch_viewer(wait_for_startup=False)
        if wait:
            time.sleep(wait)
            assert workflow.check_viewer_startup()
        else:  # rated before the check: looked at when saving
            time.sleep(0.4)
        workflow.set_score("1", "Good")
        assert _saved(workflow)["viewer_record"]["failed"] == {"1": 127}
    finally:
        workflow.close()


@POSIX
def test_a_program_that_cannot_be_started_leaves_no_record(tmp_path):
    workflow = _workflow(tmp_path, module=_with("no-such-viewer {image}"), executor=CodeExecutor())
    with pytest.raises(CodeExecutorError):
        workflow.launch_viewer()
    workflow.set_score("1", "Good")
    stored = _saved(workflow)
    assert stored["code_exe"] is None and "viewer_record" not in stored


def test_commands_saved_meanwhile_bring_their_versions(tmp_path):
    workflow = _workflow(tmp_path, module=_with(software=(OLD,)))
    workflow.replace_viewer_commands(QCModule.from_legacy_dict(_with("v2 {image}", (NEW,))))
    workflow.launch_viewer()
    workflow.set_score("1", "Good")
    assert _saved(workflow)["viewer_record"]["software"] == [NEW.to_dict()]


def test_older_rating_files_stay_as_they_are_and_the_results_get_no_column(tmp_path):
    workflow = _workflow(tmp_path, module=_with(), executor=_FakeExecutor())
    workflow.launch_viewer()
    workflow.set_score("1", "Good")
    payload = _saved(workflow)
    flat = RatingService._rating_to_flat_record(None, Rating.from_legacy_dict(payload))
    assert not {"software", "viewer_record", "easyqc_version", "commands"} & set(flat)
    for key in ("viewer_record", "easyqc_version"):
        del payload[key]
    assert Rating.from_legacy_dict(payload).to_legacy_dict() == payload
