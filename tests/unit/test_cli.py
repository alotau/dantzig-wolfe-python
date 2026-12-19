"""Focused unit tests for the dwsolver command-line interface."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from dwsolver.benchmarks.models import BenchmarkEnvironment, BenchmarkRun, ModelBenchmarkResult
from dwsolver.cli import _same_path, main


def _benchmark_run(outcome: str = "success") -> BenchmarkRun:
    return BenchmarkRun(
        environment=BenchmarkEnvironment(
            operating_system="Linux",
            architecture="x86_64",
            python_version="3.11",
            highspy_version="1",
            cpu_model="test",
            timestamp="now",
        ),
        models=[
            ModelBenchmarkResult(
                id="/private/model",
                fingerprint="abc",
                failure_reason="failed at /private/input.lp",
            )
        ],
        outcome=outcome,
        message="details at /private/input.lp",
    )


def test_same_path_falls_back_when_resolve_is_unavailable(tmp_path: Path) -> None:
    left = tmp_path / "left"
    right = tmp_path / "right"

    with (
        patch.object(Path, "samefile", side_effect=OSError("samefile unavailable")),
        patch.object(Path, "resolve", side_effect=OSError("resolve unavailable")),
    ):
        assert not _same_path(left, right)
        assert _same_path(left, left)


def test_decomposition_report_rejects_output_collision_before_solve_or_write(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "model.lp"
    output_path = tmp_path / "model.decomposition.json"

    with (
        patch("dwsolver.cli.Problem.from_standard_lp") as parse_standard_lp,
        patch("dwsolver.cli.solve") as solve,
        patch("pathlib.Path.write_text") as write_text,
    ):
        result = CliRunner().invoke(
            main,
            [
                "--decomposition-report",
                "--output",
                str(output_path),
                str(input_path),
            ],
        )

    assert result.exit_code == 1
    assert "must use different paths" in result.stderr
    parse_standard_lp.assert_not_called()
    solve.assert_not_called()
    write_text.assert_not_called()


def test_benchmark_run_command_forwards_manifest_and_run_options(tmp_path: Path) -> None:
    manifest_path = tmp_path / "models.yaml"
    output_path = tmp_path / "benchmark.json"
    manifest_path.write_text("models: []\n", encoding="utf-8")

    with patch("dwsolver.cli.run_external_model_benchmarks", create=True) as run_benchmarks:
        run_benchmarks.return_value = _benchmark_run()
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "run",
                "--manifest",
                str(manifest_path),
                "--output",
                str(output_path),
                "--repetitions",
                "2",
                "--fail-fast",
            ],
        )

    assert result.exit_code == 0, result.output
    run_benchmarks.assert_called_once()
    assert run_benchmarks.call_args.args[0].models == ()
    assert 2 in run_benchmarks.call_args.kwargs.values()
    assert True in run_benchmarks.call_args.kwargs.values()


def test_benchmark_compare_command_forwards_baseline_current_and_output(
    tmp_path: Path,
) -> None:
    baseline_path = tmp_path / "baseline.json"
    current_path = tmp_path / "current.json"
    output_path = tmp_path / "comparison.json"
    baseline_path.write_text("{}\n", encoding="utf-8")
    current_path.write_text("{}\n", encoding="utf-8")

    with patch("dwsolver.cli.compare_benchmark_runs", create=True) as compare_runs:
        compare_runs.return_value = SimpleNamespace(threshold_exceeded=False)
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "compare",
                "--baseline",
                str(baseline_path),
                "--current",
                str(current_path),
                "--output",
                str(output_path),
            ],
        )

    assert result.exit_code == 0, result.output
    compare_runs.assert_called_once()
    assert str(baseline_path) in repr(compare_runs.call_args)
    assert str(current_path) in repr(compare_runs.call_args)
    assert str(output_path) in repr(compare_runs.call_args)


def test_benchmark_run_without_manifest_is_a_skip() -> None:
    result = CliRunner().invoke(
        main, ["benchmark", "run"], env={"DWSOLVER_BENCHMARK_MANIFEST": None}
    )

    assert result.exit_code == 0, result.output
    assert "skipped" in result.output.lower() or "not configured" in result.output.lower()


def test_existing_flat_dwsolver_files_invocation_remains_compatible(tmp_path: Path) -> None:
    master_path = tmp_path / "master.lp"
    subproblem_path = tmp_path / "subproblem.lp"
    output_path = tmp_path / "result.json"
    problem = object()
    solution = SimpleNamespace(model_dump=lambda: {"status": "optimal"})

    with (
        patch("dwsolver.cli.Problem.from_lp", return_value=problem) as parse_lp,
        patch("dwsolver.cli.solve", return_value=solution) as solve,
    ):
        result = CliRunner().invoke(
            main,
            [
                "--output",
                str(output_path),
                "--workers",
                "2",
                str(master_path),
                str(subproblem_path),
            ],
        )

    assert result.exit_code == 0, result.output
    parse_lp.assert_called_once_with(str(master_path), [str(subproblem_path)])
    solve.assert_called_once()
    assert solve.call_args.kwargs["workers"] == 2
    assert output_path.exists()


def test_benchmark_run_rejects_output_manifest_collision_before_execution(
    tmp_path: Path,
) -> None:
    manifest_path = tmp_path / "models.yaml"
    manifest_path.write_text("models: []\n", encoding="utf-8")

    with patch("dwsolver.cli.run_external_model_benchmarks", create=True) as run_benchmarks:
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "run",
                "--manifest",
                str(manifest_path),
                "--output",
                str(manifest_path),
            ],
        )

    assert result.exit_code == 1
    assert "different paths" in result.output.lower()
    run_benchmarks.assert_not_called()


def test_benchmark_compare_rejects_output_collision_before_execution(tmp_path: Path) -> None:
    baseline_path = tmp_path / "baseline.json"
    current_path = tmp_path / "current.json"
    baseline_path.write_text("{}\n", encoding="utf-8")
    current_path.write_text("{}\n", encoding="utf-8")

    with patch("dwsolver.cli.compare_benchmark_runs", create=True) as compare_runs:
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "compare",
                "--baseline",
                str(baseline_path),
                "--current",
                str(current_path),
                "--output",
                str(current_path),
            ],
        )

    assert result.exit_code == 1
    assert "different paths" in result.output.lower()
    compare_runs.assert_not_called()


def test_benchmark_run_reports_unsupported_platform(tmp_path: Path) -> None:
    manifest_path = tmp_path / "models.yaml"
    output_path = tmp_path / "benchmark.json"
    manifest_path.write_text("models: []\n", encoding="utf-8")

    with patch(
        "dwsolver.cli.run_external_model_benchmarks",
        side_effect=RuntimeError("unsupported platform: win32"),
        create=True,
    ):
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "run",
                "--manifest",
                str(manifest_path),
                "--output",
                str(output_path),
            ],
        )

    assert result.exit_code == 1
    assert "unsupported platform" in result.output.lower()


def test_benchmark_output_rejects_directory_path(tmp_path: Path) -> None:
    from dwsolver.cli import _validate_output_path

    output_dir = tmp_path / "directory"
    output_dir.mkdir()
    with pytest.raises(Exception, match="not a file"):
        _validate_output_path(output_dir)


def test_benchmark_output_writer_accepts_models_and_plain_objects(tmp_path: Path) -> None:
    from dwsolver.cli import _write_json

    class Plain:
        def __init__(self) -> None:
            self.status = "ok"

    modeled = tmp_path / "modeled.json"
    plain = tmp_path / "plain.json"
    scalar = tmp_path / "scalar.json"
    _write_json(modeled, SimpleNamespace(model_dump=lambda mode: {"status": "ok"}))
    _write_json(plain, Plain())
    _write_json(scalar, 7)

    assert modeled.read_text() == '{\n  "status": "ok"\n}'
    assert plain.read_text() == '{\n  "status": "ok"\n}'
    assert scalar.read_text() == "7"


def test_benchmark_output_writer_preserves_old_artifact_when_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dwsolver.cli import _write_json

    output = tmp_path / "benchmark.json"
    output.write_text("old artifact", encoding="utf-8")

    def fail_replace(source: Path, destination: Path) -> None:
        assert source.parent == destination.parent
        assert source != destination
        raise OSError("replace failed")

    monkeypatch.setattr("dwsolver.benchmarks.runner.os.replace", fail_replace)

    with pytest.raises(OSError, match="replace failed"):
        _write_json(output, {"status": "new"})

    assert output.read_text(encoding="utf-8") == "old artifact"
    assert list(tmp_path.iterdir()) == [output]


def test_benchmark_run_rejects_missing_manifest_and_output_directory(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        main,
        [
            "benchmark",
            "run",
            "--manifest",
            str(tmp_path / "missing.yaml"),
            "--output",
            str(tmp_path / "run.json"),
        ],
    )
    assert result.exit_code == 1
    assert "manifest not found" in result.output.lower()

    directory_output = tmp_path / "as-directory"
    directory_output.mkdir()
    with patch("dwsolver.cli.run_external_model_benchmarks", create=True):
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "run",
                "--manifest",
                str(tmp_path / "missing.yaml"),
                "--output",
                str(directory_output),
            ],
        )
    assert result.exit_code == 1
    assert "manifest not found" in result.output.lower()


def test_benchmark_compare_requires_both_inputs_and_existing_files(tmp_path: Path) -> None:
    runner = CliRunner()
    missing_args = runner.invoke(main, ["benchmark", "compare"])
    assert missing_args.exit_code == 1
    assert "--baseline and --current" in missing_args.output

    missing_files = runner.invoke(
        main,
        [
            "benchmark",
            "compare",
            "--baseline",
            str(tmp_path / "missing-a.json"),
            "--current",
            str(tmp_path / "missing-b.json"),
        ],
    )
    assert missing_files.exit_code == 1
    assert "existing files" in missing_files.output


def test_benchmark_compare_reports_threshold_failure(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    output = tmp_path / "comparison.json"
    baseline.write_text("{}")
    current.write_text("{}")

    with patch(
        "dwsolver.cli.compare_benchmark_runs",
        return_value=SimpleNamespace(passed=False, threshold_exceeded=True),
    ):
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "compare",
                "--baseline",
                str(baseline),
                "--current",
                str(current),
                "--output",
                str(output),
            ],
        )

    assert result.exit_code == 1
    assert "thresholds exceeded" in result.output


def test_benchmark_run_validates_output_paths_before_execution(tmp_path: Path) -> None:
    manifest_path = tmp_path / "models.yaml"
    missing_output = tmp_path / "missing" / "benchmark.json"
    manifest_path.write_text("models: []\n", encoding="utf-8")

    with patch("dwsolver.cli.run_external_model_benchmarks", create=True) as run_benchmarks:
        result = CliRunner().invoke(
            main,
            [
                "benchmark",
                "run",
                "--manifest",
                str(manifest_path),
                "--output",
                str(missing_output),
            ],
        )

    assert result.exit_code == 1
    assert "output" in result.output.lower()
    assert "directory" in result.output.lower()
    run_benchmarks.assert_not_called()


def test_benchmark_run_rejects_model_output_aliases_before_execution(tmp_path: Path) -> None:
    model_path = tmp_path / "model.lp"
    model_path.write_text("model contents")
    manifest_path = tmp_path / "models.yaml"
    manifest_path.write_text("models:\n  - id: model\n    path: model.lp\n")
    symlink = tmp_path / "symlink.lp"
    symlink.symlink_to(model_path)
    hardlink = tmp_path / "hardlink.lp"
    os.link(model_path, hardlink)

    for output in (model_path, symlink, hardlink):
        with patch("dwsolver.cli.run_external_model_benchmarks") as run_benchmarks:
            result = CliRunner().invoke(
                main,
                ["benchmark", "run", "--manifest", str(manifest_path), "--output", str(output)],
            )
        assert result.exit_code == 1
        assert "different paths" in result.output
        assert model_path.read_text() == "model contents"
        run_benchmarks.assert_not_called()


def test_benchmark_cli_artifacts_redact_paths_and_report_unsuccessful_outcomes(
    tmp_path: Path,
) -> None:
    manifest_path = tmp_path / "models.yaml"
    manifest_path.write_text("models: []\n")
    for outcome in ("incomplete", "unsupported-platform", "failed"):
        output = tmp_path / f"{outcome}.json"
        with patch(
            "dwsolver.cli.run_external_model_benchmarks", return_value=_benchmark_run(outcome)
        ):
            result = CliRunner().invoke(
                main,
                ["benchmark", "run", "--manifest", str(manifest_path), "--output", str(output)],
            )
        assert result.exit_code == 1
        assert outcome in result.output
        assert "/private" not in output.read_text()
        assert json.loads(output.read_text())["outcome"] == outcome


def test_benchmark_compare_cli_redacts_paths(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    output = tmp_path / "comparison.json"
    baseline.write_text(_benchmark_run().model_dump_json())
    current.write_text(_benchmark_run().model_dump_json())
    result = CliRunner().invoke(
        main,
        [
            "benchmark",
            "compare",
            "--baseline",
            str(baseline),
            "--current",
            str(current),
            "--output",
            str(output),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "/private" not in output.read_text()
