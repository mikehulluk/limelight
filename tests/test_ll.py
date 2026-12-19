"""``LL`` sends a subcommand to the CLI and anything else to the app."""

from __future__ import annotations

import pytest

from limelight import cli, ll


def test_a_cli_subcommand_goes_to_the_cli(monkeypatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(ll.cli, "main", lambda args: seen.append(list(args)) or 0)
    monkeypatch.setattr(ll.gui_cli, "main", lambda args: (_ for _ in ()).throw(AssertionError("gui called")))

    for command in cli.COMMANDS:
        assert ll.main([command, "pkg.limelight"]) == 0
    assert seen == [[command, "pkg.limelight"] for command in cli.COMMANDS]


def test_a_package_path_or_nothing_goes_to_the_app(monkeypatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(ll.gui_cli, "main", lambda args: seen.append(list(args)) or 0)
    monkeypatch.setattr(ll.cli, "main", lambda args: (_ for _ in ()).throw(AssertionError("cli called")))

    assert ll.main(["pkg.limelight"]) == 0
    assert ll.main(["pkg.limelight", "--debug-timing"]) == 0
    assert ll.main([]) == 0
    assert seen == [["pkg.limelight"], ["pkg.limelight", "--debug-timing"], []]


def test_help_describes_both_forms(capsys) -> None:
    assert ll.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "LL example.limelight" in out
    for command in cli.COMMANDS:
        assert command in out


def test_every_subcommand_the_cli_parses_is_one_ll_sends_it() -> None:
    # mpl-compare was once parsed but not listed, so `LL mpl-compare` opened the app.
    assert "mpl-compare" in cli.COMMANDS


def test_help_lists_every_command_with_what_it_does(capsys) -> None:
    assert ll.main(["--help"]) == 0
    lines = capsys.readouterr().out.splitlines()
    for command, summary in cli.COMMAND_HELP.items():
        assert any(line.split()[:1] == [command] and summary in line for line in lines), command
    assert list(cli.COMMAND_HELP) == list(cli.COMMANDS)


def test_bundle_help_names_only_the_suffixes_there_are(capsys) -> None:
    with pytest.raises(SystemExit):
        cli.main(["bundle", "--help"])
    out = capsys.readouterr().out
    assert ".limelight" in out
    assert ".ll " not in out and ".ll/" not in out and "/.ll" not in out


def test_a_package_that_is_not_there_is_said_to_be_missing(tmp_path, capsys) -> None:
    missing = str(tmp_path / "missing.llf")
    assert cli.main(["verify", missing]) == 1
    assert capsys.readouterr().out.strip() == f"INVALID {missing}: no such file or folder"
    assert cli.main(["summary", missing]) == 1
    assert f"error: {missing}: no such file or folder" in capsys.readouterr().err.splitlines()
