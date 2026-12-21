"""Writing why a failing workflow step failed into GitHub annotations.

A step shows ten error annotations and drops the rest, so the installer
workflow used to lose every failed test past the tenth.  The report packs the
lines whole into as few annotations as fit and names what it had to leave out.
"""

from __future__ import annotations

import io

import pytest

from scripts import ci_annotations

TITLE = "Contract test failed"


def _failed_lines(count: int) -> list[str]:
    return [
        f"FAILED tests/test_packaging_tools/test_candidate_build.py::test_number_{number:03d}"
        " - AssertionError: assert False"
        for number in range(count)
    ]


def _shown(annotations: list[str]) -> list[str]:
    """The lines of every annotation after its title command, in order."""

    lines: list[str] = []
    for annotation in annotations:
        _, command, message = annotation.split("::", 2)
        assert command.startswith("error title=")
        lines.extend(message.split("%0A"))
    return lines


def test_report_packs_the_lines_whole_into_as_few_annotations_as_fit() -> None:
    lines = _failed_lines(60)

    annotations = ci_annotations.report(lines, title=TITLE, what="failed tests")

    assert 1 <= len(annotations) <= ci_annotations.MAX_ANNOTATIONS
    assert all(len(annotation) <= 4000 for annotation in annotations)
    shown = _shown(annotations)
    assert shown[0] == "60 failed tests"
    assert shown[1:] == lines


def test_report_shows_ten_annotations_at_most_and_names_what_it_leaves_out() -> None:
    lines = _failed_lines(500)

    annotations = ci_annotations.report(lines, title=TITLE, what="failed tests")

    assert len(annotations) == 10
    assert all(len(annotation) <= 4000 for annotation in annotations)
    shown = _shown(annotations)
    assert shown[0] == "500 failed tests"
    assert shown[-1] == f"[{500 - (len(shown) - 2)} more failed tests are in the job log only]"
    assert shown[1:-1] == lines[: len(shown) - 2]
    assert "more failed tests" not in "".join(shown[1:-1])


def test_report_of_nothing_is_nothing() -> None:
    assert ci_annotations.report([], title=TITLE, what="failed tests") == []


def test_annotation_escapes_percent_signs_and_drops_carriage_returns() -> None:
    annotations = ci_annotations.report(
        ["100% done\r", "second line"], title=TITLE, what="log lines"
    )

    assert annotations == [
        "::error title=Contract test failed::2 log lines%0A100%25 done%0Asecond line"
    ]


def test_a_title_with_a_comma_is_refused() -> None:
    """A comma ends a workflow command's property: the message would be cut."""

    with pytest.raises(ValueError):
        ci_annotations.report(["line"], title="Freeze failed, really", what="log lines")


def test_one_line_longer_than_an_annotation_is_cut_to_fit() -> None:
    long_line = "x" * 9000

    (annotation,) = ci_annotations.report([long_line], title=TITLE, what="log lines")

    assert len(annotation) <= ci_annotations.MESSAGE_CHARS + len("::error title=Contract test failed::")
    assert annotation.endswith("…")
    assert "x" * 1000 in annotation


def test_main_shows_the_failed_tests_and_otherwise_the_tail(tmp_path, capsys) -> None:
    log = tmp_path / "contract-tests.log"
    log.write_text(
        "collected 260 items\n\x1b[32m.\x1b[0m\nFAILED tests/a.py::test_one - AssertionError: x\n"
        "FAILED tests/b.py::test_two - AssertionError: y\n1 failed\n",
        encoding="utf-8",
    )

    assert ci_annotations.main(
        [
            "--log", str(log), "--title", TITLE, "--what", "failed tests", "--failed-tests",
            "--otherwise-title", "Contract tests did not run", "--tail", "12",
        ]
    ) == 0

    out = capsys.readouterr().out
    assert out == (
        "::error title=Contract test failed::2 failed tests"
        "%0AFAILED tests/a.py::test_one - AssertionError: x"
        "%0AFAILED tests/b.py::test_two - AssertionError: y\n"
    )

    log.write_text("collected 0 items\nno tests ran\n", encoding="utf-8")
    assert ci_annotations.main(
        [
            "--log", str(log), "--title", TITLE, "--what", "failed tests", "--failed-tests",
            "--otherwise-title", "Contract tests did not run", "--tail", "12",
        ]
    ) == 0
    assert capsys.readouterr().out == (
        "::error title=Contract tests did not run::2 log lines"
        "%0Acollected 0 items%0Ano tests ran\n"
    )


def test_main_writes_the_annotations_as_utf8_whatever_the_console(
    tmp_path, monkeypatch
) -> None:
    """A step's console may be cp1252 (the Windows runner): the lines still go
    out whole, as UTF-8 bytes."""

    log = tmp_path / "freeze.log"
    log.write_text("开始冻结\n失败\n", encoding="utf-8")

    class Console:
        encoding = "ascii"

        def __init__(self) -> None:
            self.buffer = io.BytesIO()

        def write(self, text: str) -> None:
            raise AssertionError("the annotations must go out as UTF-8 bytes")

        def flush(self) -> None:
            pass

    console = Console()
    monkeypatch.setattr(ci_annotations.sys, "stdout", console)

    assert ci_annotations.main(["--log", str(log), "--title", "Freeze failed"]) == 0

    assert console.buffer.getvalue() == (
        "::error title=Freeze failed::2 log lines%0A开始冻结%0A失败\n".encode("utf-8")
    )


def test_main_says_so_when_the_log_cannot_be_read(tmp_path, capsys) -> None:
    missing = tmp_path / "missing.log"

    assert ci_annotations.main(["--log", str(missing), "--title", TITLE]) == 1

    assert f"cannot read {missing}" in capsys.readouterr().err


def test_main_shows_the_lines_it_is_given_first_and_needs_no_log(tmp_path, capsys) -> None:
    """The PowerShell step hands over its exception message and a log written
    by a Windows program: a byte-order mark and CRLF line ends."""

    log = tmp_path / "setup.log"
    log.write_bytes(b"\xef\xbb\xbfInno Setup log line\r\nsecond\r\n")

    assert ci_annotations.main(
        ["--line", "EasyQC setup failed: 1", "--log", str(log),
         "--title", "Windows setup failed", "--tail", "60"]
    ) == 0

    assert capsys.readouterr().out == (
        "::error title=Windows setup failed::3 log lines"
        "%0AEasyQC setup failed: 1%0AInno Setup log line%0Asecond\n"
    )

    assert ci_annotations.main(["--line", "only line", "--title", TITLE]) == 0
    assert capsys.readouterr().out == f"::error title={TITLE}::1 log lines%0Aonly line\n"


def test_main_refuses_to_report_without_a_log_or_a_line(capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        ci_annotations.main(["--title", TITLE])

    assert stop.value.code == 2
    assert "--log or --line is required" in capsys.readouterr().err
