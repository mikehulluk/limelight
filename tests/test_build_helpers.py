"""The helpers a report's build steps use."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from limelight.build import step


def test_a_step_works_from_its_own_folder_and_writes_what_it_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    script = tmp_path / "example" / "build_report.py"
    script.parent.mkdir()
    script.write_text("")
    monkeypatch.setattr("sys.argv", ["build_report.py", "out/report.limelight", "7"])
    # The target is resolved where the step was started, before it moves.
    assert step(script) == tmp_path / "out" / "report.limelight"
    assert Path(os.getcwd()) == script.parent


def test_a_step_needs_its_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["build_report.py"])
    with pytest.raises(SystemExit, match="give the path to write"):
        step(tmp_path / "build_report.py")


def test_the_scons_steps_pass_each_script_its_target() -> None:
    environment = pytest.importorskip("SCons.Environment")

    import limelight.scons

    env = environment.Base()
    limelight.scons.generate(env, out="#_build")
    [figure] = env.Step("build_figure.py", "_build/figures/f.pfig")
    assert str(figure.get_executor()) == "$RUN ${SOURCES[0]} ${TARGET.abspath}"
    data = env.Data("build_data.py", ["a"])
    assert data["a"].path == "_build/data/a.ssrec"


def test_a_fresh_folder_is_empty(tmp_path: Path) -> None:
    from limelight.build import fresh_folder

    folder = tmp_path / "rig"
    (folder / "old").mkdir(parents=True)
    (folder / "rig-000.csv").write_text("left from the last run")
    assert fresh_folder(folder) == folder and list(folder.iterdir()) == []


def test_a_rollover_step_run_again_writes_the_same_files(tmp_path: Path) -> None:
    import numpy as np
    import seriessource as ss

    from limelight.build import fresh_folder

    def record() -> list[str]:
        folder = fresh_folder(tmp_path / "rig")
        with ss.RecordingWriter(folder, rollover=ss.EveryRows(5), name="rig-{n:03d}") as out:
            out.table("t", step="1 s", start="2026-12-18T09:00:00Z", columns=[ss.Column("x", "double")])
            out.write("t", {"x": np.arange(12.0)})
        return sorted(item.name for item in folder.iterdir())

    assert record() == record()


def _logs_template(folder: Path) -> Path:
    import seriessource as ss

    (folder / "logs").mkdir(parents=True)
    template = ss.RecordingSpecTemplate(
        files=ss.Glob(str(folder / "logs" / "run-*.csv")), updates="append", id="rig",
        tables=[ss.TableTemplate(
            "t", x="time",
            columns=[ss.Column("time", "datetime"), ss.Column("force", "double", unit="N")],
            part=ss.Part(arrays={"time": ss.Csv(ss.FILE, "Time (s)", unit="s", origin="2026-12-18T09:00:00Z"),
                                 "force": ss.Csv(ss.FILE, "Force (N)")}),
        )],
    )
    template.save(folder / "logs.sstemplate")
    return folder / "logs.sstemplate"


def _rows(path: Path) -> int:
    from limelight import read_dataset

    return len(read_dataset(path)["force"])


def test_a_template_is_scanned_whole_or_since_the_last_scan(tmp_path: Path) -> None:
    from limelight.build import scan

    template = _logs_template(tmp_path)
    log = tmp_path / "logs" / "run-1.csv"
    log.write_text("Time (s),Force (N)\n0,1.5\n1,2.5\n")
    target = tmp_path / "_build" / "logs.ssrec"
    assert scan(template, target) == target and _rows(target) == 2
    with log.open("a") as handle:
        handle.write("2,3.5\n")
    (tmp_path / "logs" / "run-2.csv").write_text("Time (s),Force (N)\n3,4.5\n")
    scan(template, target, since=True)
    assert _rows(target) == 4
    # A file rewritten, not grown: the scan since the last one is refused, so it is made whole.
    log.write_text("Time (s),Force (N)\n0,9.5\n")
    scan(template, target, since=True)
    assert _rows(target) == 2
