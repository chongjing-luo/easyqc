"""Result link rules: the discriminator columns and output-name suffix contract."""

import json

import pytest

from models.result_association import (
    DEFAULT_OUTPUT_SUFFIX, ResultAssociationRule, is_reserved_output,
)


_LEGACY = {
    "rule_id": "old", "name": "Old link", "source_module": "anat", "source_rater": "r1",
    "source_key": "participant", "target_key": "subject", "fields": [["score1", "a"]],
}


def _rule(**changes):
    values = dict(
        rule_id="runs", name="Runs", keys=(("subses", "subses"),),
        fields=(("RestQC.r1.score1", "rest"),),
    )
    values.update(changes)
    return ResultAssociationRule(**values)


def test_rules_without_a_discriminator_are_unchanged():
    rule = _rule()
    assert (rule.discriminator, rule.output_suffix) == ((), None)
    payload = rule.to_dict()
    assert (payload["discriminator"], payload["output_suffix"]) == (None, None)
    assert ResultAssociationRule.from_dict(payload) == rule
    # Rules saved before the two fields existed read exactly the same.
    del payload["discriminator"], payload["output_suffix"]
    assert ResultAssociationRule.from_dict(payload) == rule
    assert payload == {
        "rule_id": "runs", "name": "Runs", "keys": [["subses", "subses"]],
        "fields": [["RestQC.r1.score1", "rest"]], "source_filter": None, "target_filter": None,
        "trim": True, "ignore_case": True,
    }


def test_only_a_rule_that_is_off_says_so_in_the_settings():
    # A version that does not know the field still reads rules that are on.
    assert _rule().enabled and "enabled" not in _rule().to_dict()
    off = _rule(enabled=False)
    assert off.to_dict() == _rule().to_dict() | {"enabled": False}
    assert ResultAssociationRule.from_dict(json.loads(json.dumps(off.to_dict()))) == off
    with pytest.raises(ValueError, match="enabled"):
        _rule(enabled="no")


@pytest.mark.parametrize("suffix", ["_{value}", "_{index}", "{value}", "run-{index}"])
def test_discriminator_and_suffix_survive_a_json_round_trip(suffix):
    rule = _rule(discriminator="run", output_suffix=suffix)
    restored = ResultAssociationRule.from_dict(json.loads(json.dumps(rule.to_dict())))
    assert restored == rule
    assert (restored.discriminator, restored.output_suffix) == (("run",), suffix)


def test_a_blank_suffix_is_the_default_suffix():
    for blank in (None, "", "   "):
        rule = _rule(discriminator="run", output_suffix=blank)
        assert rule.output_suffix is None
        assert rule == _rule(discriminator="run")
    assert DEFAULT_OUTPUT_SUFFIX == "_{value}"


@pytest.mark.parametrize(("older", "stored"), [
    ("_{值}", "_{value}"), ("_{序号}", "_{index}"),
    ("s{值: session }_r{值:run}", "s{value:session}_r{value:run}"),
    ("{value}-{值:run}", "{value}-{value:run}"),
])
def test_a_rule_stored_with_chinese_placeholders_is_the_same_rule(older, stored):
    """EasyQC 1.4.0 把占位符按中文存进项目；读进来就是同一条规则，再存就是英文。"""

    columns = ["session", "run"]
    rule = _rule(discriminator=columns, output_suffix=stored)
    payload = rule.to_dict() | {"output_suffix": older}
    assert ResultAssociationRule.from_dict(payload) == rule
    assert ResultAssociationRule.from_dict(payload).to_dict()["output_suffix"] == stored


@pytest.mark.parametrize("changes", [
    {"discriminator": "easyqcid"}, {"discriminator": ""}, {"discriminator": " run "},
    {"discriminator": 5},
    {"discriminator": ["run", "run"]}, {"discriminator": ["run", ""]},
    {"discriminator": [" run "]}, {"discriminator": ["run", "easyqcid"]},
    {"discriminator": ["run", 5]},
    {"output_suffix": 5}, {"output_suffix": "_{value}"},
    {"discriminator": "run", "output_suffix": "_{foo}"},
    {"discriminator": "run", "output_suffix": "_{value}{index}"},
    {"discriminator": "run", "output_suffix": "_a b{value}"},
    {"discriminator": "run", "output_suffix": "_a.b{value}"},
    {"discriminator": "run", "output_suffix": "_{value"},
    # A suffix without a placeholder gives two sources of one target the same
    # name: refused when the rule is written, not only once data collide.
    {"discriminator": "run", "output_suffix": "_x"},
    {"discriminator": "run", "output_suffix": "_"},
])
def test_invalid_discriminator_and_suffix_are_refused(changes):
    with pytest.raises(ValueError):
        _rule(**changes)
    with pytest.raises(ValueError):
        ResultAssociationRule.from_dict({**_rule().to_dict(), **changes})


def test_the_earlier_format_carries_neither_field():
    converted = ResultAssociationRule.from_dict(_LEGACY)
    assert (converted.discriminator, converted.output_suffix) == ((), None)
    assert converted == ResultAssociationRule.from_dict(converted.to_dict())
    with pytest.raises(ValueError, match="unexpected fields"):
        ResultAssociationRule.from_dict({**_LEGACY, "discriminator": "run"})


def test_reserved_output_names_are_recognized():
    reserved = ("easyqcid", "module_name", "score1", "tag9", "M.r.score1", "master.easyqcid")
    free = ("linked.anat", "rest_1", "score", "x", "master.x")
    assert all(is_reserved_output(name) for name in reserved)
    assert not any(is_reserved_output(name) for name in free)
    for output in ("rest_1", "score"):
        assert _rule(fields=(("x", output),)).fields == (("x", output),)
    for output in ("score1", "master.easyqcid"):
        with pytest.raises(ValueError, match="保留的名字"):
            _rule(fields=(("x", output),))


# ---- several discriminator columns ------------------------------------------


def test_discriminator_columns_are_a_tuple_in_the_order_given():
    assert _rule(discriminator=["session", "run"]).discriminator == ("session", "run")
    assert _rule(discriminator=("session", "run")) == _rule(discriminator=["session", "run"])
    # One column saved as text (the earlier storage) is that one column.
    assert _rule(discriminator="run").discriminator == ("run",)
    assert _rule(discriminator="run") == _rule(discriminator=["run"])
    # No discriminator is an empty tuple; None and [] read the same.
    for none in (None, (), []):
        assert _rule(discriminator=none).discriminator == ()
        assert _rule(discriminator=none) == _rule()


def test_saved_discriminator_columns_are_a_list_or_null():
    assert _rule().to_dict()["discriminator"] is None
    assert _rule(discriminator="run").to_dict()["discriminator"] == ["run"]
    assert _rule(discriminator=["session", "run"]).to_dict()["discriminator"] == ["session", "run"]
    # Whatever the stored form, the rule read and the rule saved again agree.
    for value, columns in (
        (None, ()), ([], ()), ("run", ("run",)), (["run"], ("run",)),
        (["session", "run"], ("session", "run")),
    ):
        payload = {**_rule().to_dict(), "discriminator": value}
        restored = ResultAssociationRule.from_dict(json.loads(json.dumps(payload)))
        assert restored.discriminator == columns
        assert restored.to_dict()["discriminator"] == (list(columns) or None)
    for other in (5, {"column": "run"}):
        with pytest.raises(ValueError, match="discriminator"):
            ResultAssociationRule.from_dict({**_rule().to_dict(), "discriminator": other})


def test_a_suffix_may_write_one_discriminator_column():
    rule = _rule(
        discriminator=["session", "run"], output_suffix="s{value: session }_r{value: run }",
    )
    assert rule.output_suffix == "s{value:session}_r{value:run}"
    # {value} and {value:column} are one kind of placeholder.
    assert _rule(discriminator="run", output_suffix="{value}-{value:run}").output_suffix == "{value}-{value:run}"
    for bad in (
        "{value:session}_{index}",      # the rank cannot be written with a value
        "{value:}", "{value: }",          # no column named
        "{value:nope}",                # not a discriminator of this rule
        "_{value:run",
    ):
        with pytest.raises(ValueError):
            _rule(discriminator="run", output_suffix=bad)
    # Naming a column needs a discriminator column at all.
    with pytest.raises(ValueError, match="选了区分列才能写"):
        _rule(output_suffix="_{value:run}")
