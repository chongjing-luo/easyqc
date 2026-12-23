"""Constants built on other constants and on the project folder."""

from __future__ import annotations

import os

import pytest

from core.constant_values import (
    PROJECT_DIR,
    constants_using,
    find_circle,
    rename_reference,
    resolve_constants,
)


def _values(constants, project_dir="/data/demo/easyqc_ISYB"):
    values = resolve_constants(constants, project_dir)
    values.pop(PROJECT_DIR, None)
    return values


def _path(text: str) -> str:
    return os.path.abspath(text)


def test_constants_use_the_project_folder_and_each_other_in_any_order():
    values = _values(
        {
            "t1": "${subjects_dir}/001/T1.mgz",
            "subjects_dir": "{data_dir}/SUBJECTS_DIR",
            "data_dir": "{project_dir}/../data",
            "threads": 4,
        }
    )

    data = _path("/data/demo/data")
    assert values == {
        "t1": f"{data}/SUBJECTS_DIR/001/T1.mgz",
        "subjects_dir": f"{data}/SUBJECTS_DIR",
        "data_dir": data,
        "threads": 4,
    }
    # The order the person gave them stays.
    assert list(values) == ["t1", "subjects_dir", "data_dir", "threads"]


@pytest.mark.parametrize("spelling", ["{data_dir}", "${data_dir}", "$data_dir"])
def test_the_three_spellings_of_commands_work(spelling):
    assert _values({"data_dir": "/d", "x": f"{spelling}/x"})["x"] == "/d/x"


def test_plain_constants_and_unknown_names_are_not_touched():
    constants = {
        "subjects_dir": "/data/../data/SUBJECTS_DIR",
        "options": "-zoom 1.5 --home $HOME/{unknown}",
        "PATH": "/opt/bin:$PATH",
        "number": 0.5,
        "nothing": None,
    }

    assert _values(constants) == constants


def test_only_the_path_after_the_project_folder_is_tidied():
    values = _values({"setup": 'source "{project_dir}/../env.sh"; cd ./a/../b'})

    assert values["setup"] == f'source "{_path("/data/demo/env.sh")}"; cd ./a/../b'


def test_a_project_folder_with_spaces_and_a_dollar_stays_one_value():
    folder = "/data/my $x study/easyqc_A"

    assert _values({"x": "/never", "d": "{project_dir}/T1"}, folder)["d"] == _path(folder) + os.sep + "T1"


def test_a_project_constant_named_project_dir_wins():
    values = resolve_constants({PROJECT_DIR: "/mine", "x": "{project_dir}/a/../b"}, "/data/easyqc_A")

    assert values == {PROJECT_DIR: "/mine", "x": "/mine/a/../b"}


def test_without_a_project_the_name_stays():
    assert resolve_constants({"x": "{project_dir}/a"}, None) == {"x": "{project_dir}/a"}


@pytest.mark.parametrize(
    ("constants", "circle"),
    [
        ({"a": "{b}", "b": "x/{c}", "c": "$a"}, {"a", "b", "c"}),
        ({"a": "{a}/x"}, {"a"}),
        ({"ok": "/x", "d": "{a}", "a": "{b}", "b": "{a}"}, {"a", "b"}),
    ],
)
def test_circles_are_found_and_leave_the_others_alone(constants, circle):
    found = find_circle(constants)

    assert set(found) == circle and found[0] == found[-1]
    values = _values(constants)
    assert {name: values[name] for name in circle} == {name: constants[name] for name in circle}


def test_a_name_used_twice_or_along_two_ways_is_no_circle():
    constants = {"a": "{b}{c}{b}", "b": "{d}", "c": "{d}", "d": "x"}

    assert find_circle(constants) == ()
    assert _values(constants)["a"] == "xxx"


def test_a_long_chain_does_not_reach_the_recursion_limit():
    chain = {f"c{i}": f"{{c{i + 1}}}" for i in range(3000)} | {"c3000": "end"}

    assert find_circle(chain) == ()
    assert find_circle(chain | {"c3000": "{c0}"})


def test_users_of_a_constant_and_renaming():
    constants = {"data": "/d", "a": "{data}/a", "b": "$data/b {database}", "database": "/db"}

    assert constants_using("data", constants) == ("a", "b")
    assert rename_reference("{data} ${data} $data {database}", "data", "root") == (
        "{root} ${root} $root {database}"
    )
    assert rename_reference(3, "data", "root") == 3
