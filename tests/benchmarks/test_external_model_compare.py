"""Red contract tests for external benchmark-run comparison (T003)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from dwsolver.benchmarks import BenchmarkRun, compare_benchmark_runs

_ENVIRONMENT: dict[str, str] = {
    "os": "Darwin",
    "architecture": "arm64",
    "python_version": "3.11.9",
    "highs_version": "1.8.0",
    "cpu_model": "test-cpu",
    "timestamp": "2026-12-18T12:00:00+00:00",
}


def _model(
    model_id: str,
    *,
    total_seconds: float = 10.0,
    peak_rss_bytes: float = 1_000.0,
    fingerprint: str = "sha256:model-content",
    options_fingerprint: str = "sha256:solver-options",
) -> dict[str, Any]:
    return {
        "model_id": model_id,
        "fingerprint": fingerprint,
        "options_fingerprint": options_fingerprint,
        "outcome": "success",
        "aggregate_metrics": {
            "total_seconds": {
                "minimum": total_seconds,
                "median": total_seconds,
                "maximum": total_seconds,
                "mean": total_seconds,
            },
            "peak_rss_bytes": {
                "minimum": peak_rss_bytes,
                "median": peak_rss_bytes,
                "maximum": peak_rss_bytes,
                "mean": peak_rss_bytes,
            },
        },
    }


def _run(
    *models: dict[str, Any],
    environment: dict[str, str] | None = None,
) -> BenchmarkRun:
    return BenchmarkRun.model_validate(
        {
            "schema_version": "1.0",
            "environment": _ENVIRONMENT | (environment or {}),
            "models": list(models),
        }
    )


def _entries_by_id(comparison: Any) -> dict[str, Any]:
    return {entry.model_id: entry for entry in comparison.models}


def test_comparison_loads_paths_and_accepts_threshold_model(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    baseline.write_text(_run(_model("model")).model_dump_json())
    current.write_text(_run(_model("model")).model_dump_json())

    from dwsolver.benchmarks.models import BenchmarkThresholds

    comparison = compare_benchmark_runs(
        baseline,
        current,
        thresholds=BenchmarkThresholds(),
    )
    assert comparison.passed


def test_comparison_handles_missing_metrics() -> None:
    baseline = _run(_model("missing-metrics"))
    current = _run(_model("missing-metrics"))
    baseline.models[0] = baseline.models[0].model_copy(update={"aggregates": None})

    comparison = compare_benchmark_runs(baseline, current)
    assert comparison.models[0].runtime_delta is None
    assert comparison.models[0].peak_rss_delta is None


def test_comparison_reports_matching_added_and_missing_models() -> None:
    baseline = _run(_model("matching"), _model("missing"))
    current = _run(_model("matching"), _model("added"))

    comparison = compare_benchmark_runs(baseline, current)
    entries = _entries_by_id(comparison)

    assert list(entries) == ["added", "matching", "missing"]
    assert entries["added"].classification == "added"
    assert entries["matching"].classification == "unchanged"
    assert entries["matching"].fingerprints_match is True
    assert entries["missing"].classification == "missing"


def test_comparison_classifies_improved_regressed_and_unchanged() -> None:
    baseline = _run(
        _model("improved", total_seconds=10.0, peak_rss_bytes=1_000.0),
        _model("regressed", total_seconds=10.0, peak_rss_bytes=1_000.0),
        _model("unchanged", total_seconds=10.0, peak_rss_bytes=1_000.0),
    )
    current = _run(
        _model("improved", total_seconds=8.0, peak_rss_bytes=800.0),
        _model("regressed", total_seconds=13.0, peak_rss_bytes=1_250.0),
        _model("unchanged", total_seconds=10.0, peak_rss_bytes=1_000.0),
    )

    entries = _entries_by_id(compare_benchmark_runs(baseline, current))

    assert entries["improved"].classification == "improved"
    assert entries["regressed"].classification == "regressed"
    assert entries["unchanged"].classification == "unchanged"


def test_comparison_reports_absolute_and_relative_deltas() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model", total_seconds=10.0, peak_rss_bytes=1_000.0)),
        _run(_model("model", total_seconds=13.0, peak_rss_bytes=1_250.0)),
    )

    entry = comparison.models[0]
    assert entry.runtime_delta.absolute_seconds == pytest.approx(3.0)
    assert entry.runtime_delta.relative == pytest.approx(0.3)
    assert entry.peak_rss_delta.absolute_bytes == pytest.approx(250.0)
    assert entry.peak_rss_delta.relative == pytest.approx(0.25)


def test_fingerprint_change_prevents_input_compatible_comparison() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model", fingerprint="sha256:baseline")),
        _run(_model("model", fingerprint="sha256:current")),
    )

    entry = comparison.models[0]
    assert entry.fingerprints_match is False
    assert entry.input_compatible is False
    assert comparison.environment_compatible is True
    assert comparison.passed is True


@pytest.mark.parametrize(
    ("field", "changed_value"),
    [
        ("os", "Linux"),
        ("architecture", "x86_64"),
        ("python_version", "3.12.0"),
        ("highs_version", "1.9.0"),
        ("cpu_model", "different-cpu"),
    ],
)
def test_exact_environment_fields_make_comparison_incompatible(
    field: str, changed_value: str
) -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model")),
        _run(_model("model"), environment={field: changed_value}),
    )

    assert comparison.environment_compatible is False
    assert comparison.compatibility.mismatched_fields == (field,)


def test_timestamp_is_recorded_but_not_a_compatibility_field() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model")),
        _run(_model("model"), environment={"timestamp": "2026-12-18T13:00:00+00:00"}),
    )

    assert comparison.environment_compatible is True
    assert comparison.compatibility.mismatched_fields == ()


def test_solver_options_fingerprint_is_an_exact_compatibility_field() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model", options_fingerprint="sha256:options-a")),
        _run(_model("model", options_fingerprint="sha256:options-b")),
    )

    entry = comparison.models[0]
    assert entry.environment_compatible is False
    assert entry.compatibility.mismatched_fields == ("solver_options_fingerprint",)


def test_runtime_and_memory_thresholds_support_absolute_and_relative_limits() -> None:
    baseline = _run(_model("runtime", total_seconds=10.0), _model("memory"))

    runtime = compare_benchmark_runs(
        baseline,
        _run(
            _model("runtime", total_seconds=10.6),
            _model("memory", peak_rss_bytes=1_000.0),
        ),
        thresholds={"absolute_runtime_seconds": 0.5},
    )
    relative_runtime = compare_benchmark_runs(
        baseline,
        _run(_model("runtime", total_seconds=10.6), _model("memory")),
        thresholds={"relative_runtime": 0.05},
    )
    memory = compare_benchmark_runs(
        baseline,
        _run(_model("runtime"), _model("memory", peak_rss_bytes=1_101.0)),
        thresholds={"absolute_peak_rss_bytes": 100.0},
    )
    relative_memory = compare_benchmark_runs(
        baseline,
        _run(_model("runtime"), _model("memory", peak_rss_bytes=1_101.0)),
        thresholds={"relative_peak_rss": 0.10},
    )

    assert runtime.passed is False
    assert relative_runtime.passed is False
    assert memory.passed is False
    assert relative_memory.passed is False
    assert runtime.violations[0].model_id == "runtime"
    assert relative_runtime.violations[0].metric == "total_seconds"
    assert memory.violations[0].metric == "peak_rss_bytes"
    assert relative_memory.violations[0].metric == "peak_rss_bytes"


def test_thresholds_at_or_inside_the_limit_pass() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model", total_seconds=10.0, peak_rss_bytes=1_000.0)),
        _run(_model("model", total_seconds=11.0, peak_rss_bytes=1_100.0)),
        thresholds={
            "absolute_runtime_seconds": 1.0,
            "relative_runtime": 0.1,
            "absolute_peak_rss_bytes": 100.0,
            "relative_peak_rss": 0.1,
        },
    )

    assert comparison.passed is True
    assert comparison.violations == ()


def test_incompatible_environment_does_not_trigger_strict_thresholds_by_default() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model")),
        _run(_model("model", total_seconds=20.0), environment={"cpu_model": "different"}),
        thresholds={"relative_runtime": 0.1},
    )

    assert comparison.environment_compatible is False
    assert comparison.passed is True
    assert comparison.violations == ()
    assert any("incompatible" in warning.lower() for warning in comparison.warnings)


def test_explicit_override_applies_thresholds_to_incompatible_runs() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model")),
        _run(_model("model", total_seconds=20.0), environment={"cpu_model": "different"}),
        thresholds={"relative_runtime": 0.1},
        override_environment_compatibility=True,
    )

    assert comparison.environment_compatible is False
    assert comparison.compatibility_override is True
    assert comparison.passed is False
    assert comparison.violations[0].model_id == "model"


def test_environment_solver_options_are_compared() -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model"), environment={"solver_options_fingerprint": "a"}),
        _run(
            _model("model", total_seconds=20),
            environment={"solver_options_fingerprint": "b"},
        ),
        thresholds={"relative_runtime": 0.1},
    )
    assert comparison.compatibility.mismatched_fields == ("solver_options_fingerprint",)
    assert comparison.passed


@pytest.mark.parametrize("override", [False, True])
def test_entry_options_gate_thresholds(override: bool) -> None:
    comparison = compare_benchmark_runs(
        _run(_model("model", options_fingerprint="a")),
        _run(_model("model", total_seconds=20, options_fingerprint="b")),
        thresholds={"relative_runtime": 0.1},
        override_environment_compatibility=override,
    )
    assert not comparison.models[0].environment_compatible
    assert comparison.passed is not override


@pytest.mark.parametrize("incomplete_side", ["baseline", "current"])
@pytest.mark.parametrize("override", [False, True])
def test_incomplete_entries_keep_deltas_but_do_not_fail_thresholds(
    incomplete_side: str, override: bool
) -> None:
    baseline = _model("model")
    current = _model("model", total_seconds=20)
    (baseline if incomplete_side == "baseline" else current)["outcome"] = "incomplete"
    comparison = compare_benchmark_runs(
        _run(baseline),
        _run(current),
        thresholds={"relative_runtime": 0.1},
        override_environment_compatibility=override,
    )
    assert comparison.models[0].runtime_delta.absolute_seconds == 10
    assert comparison.passed


def test_missing_fingerprints_are_not_input_compatible() -> None:
    baseline = _model("model")
    current = _model("model", total_seconds=20)
    baseline["fingerprint"] = current["fingerprint"] = None
    baseline["outcome"] = current["outcome"] = "failed"
    comparison = compare_benchmark_runs(
        _run(baseline), _run(current), thresholds={"relative_runtime": 0.1}
    )
    assert comparison.models[0].fingerprints_match is None
    assert not comparison.models[0].input_compatible
    assert comparison.passed


def test_comparison_output_preserves_old_artifact_when_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "comparison.json"
    output.write_text("old artifact", encoding="utf-8")

    def fail_replace(source: Path, destination: Path) -> None:
        assert source.parent == destination.parent
        assert source != destination
        raise OSError("replace failed")

    monkeypatch.setattr("dwsolver.benchmarks.runner.os.replace", fail_replace)

    with pytest.raises(OSError, match="replace failed"):
        compare_benchmark_runs(_run(_model("model")), _run(_model("model")), output=output)

    assert output.read_text(encoding="utf-8") == "old artifact"
    assert list(tmp_path.iterdir()) == [output]


def test_comparison_output_is_written_and_redacted(tmp_path: Path) -> None:
    baseline = _model("/private/model", total_seconds=10)
    baseline["failure_reason"] = "failed at /private/input.lp"
    output = tmp_path / "comparison.json"
    comparison = compare_benchmark_runs(_run(baseline), _run(baseline), output=output)
    data = json.loads(output.read_text())
    assert comparison.passed
    assert "/private" not in output.read_text()
    assert data["models"][0]["model_id"] == "[REDACTED_PATH]"


@pytest.mark.parametrize("alias", ["same", "symlink", "hardlink"])
def test_comparison_output_cannot_overwrite_input(tmp_path: Path, alias: str) -> None:
    baseline = tmp_path / "baseline.json"
    baseline.write_text(_run(_model("model")).model_dump_json())
    original = baseline.read_text()
    output = tmp_path / "alias.json"
    if alias == "same":
        output = baseline
    elif alias == "symlink":
        output.symlink_to(baseline)
    else:
        os.link(baseline, output)
    with pytest.raises(ValueError, match="different paths"):
        compare_benchmark_runs(baseline, _run(_model("model")), output=output)
    assert baseline.read_text() == original
