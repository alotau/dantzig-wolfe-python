"""Baseline/current comparison and regression policy for benchmark runs."""

from __future__ import annotations

from collections.abc import Mapping
from os import PathLike
from pathlib import Path
from typing import Literal

from dwsolver.benchmarks.models import (
    BenchmarkComparison,
    BenchmarkEnvironment,
    BenchmarkOutcome,
    BenchmarkRun,
    BenchmarkThresholds,
    ComparisonViolation,
    EnvironmentCompatibility,
    ModelBenchmarkResult,
    ModelComparison,
    PeakRssDelta,
    RuntimeDelta,
)
from dwsolver.benchmarks.runner import _same_path, serialize_benchmark_run_json

_ENVIRONMENT_FIELDS = (
    ("operating_system", "os"),
    ("architecture", "architecture"),
    ("python_version", "python_version"),
    ("highspy_version", "highs_version"),
    ("cpu_model", "cpu_model"),
    ("solver_options_fingerprint", "solver_options_fingerprint"),
)


def _compatibility(
    baseline: BenchmarkEnvironment,
    current: BenchmarkEnvironment,
) -> EnvironmentCompatibility:
    mismatched = tuple(
        public_name
        for attribute_name, public_name in _ENVIRONMENT_FIELDS
        if getattr(baseline, attribute_name) != getattr(current, attribute_name)
    )
    return EnvironmentCompatibility(compatible=not mismatched, mismatched_fields=mismatched)


def _median(model: ModelBenchmarkResult, metric: str) -> float | None:
    if model.aggregates is None:
        return None
    aggregate = getattr(model.aggregates, metric, None)
    return None if aggregate is None else aggregate.median


def _delta(baseline: float | None, current: float | None) -> tuple[float, float | None] | None:
    if baseline is None or current is None:
        return None
    absolute = current - baseline
    relative = None if baseline == 0 else absolute / baseline
    return absolute, relative


def _entry_comparison(
    baseline: ModelBenchmarkResult | None,
    current: ModelBenchmarkResult | None,
    run_compatibility: EnvironmentCompatibility,
) -> ModelComparison:
    model_id = current.id if current is not None else baseline.id  # type: ignore[union-attr]
    if baseline is None:
        return ModelComparison(
            model_id=model_id,
            classification="added",
            current=current,
            environment_compatible=run_compatibility.compatible,
            compatibility=run_compatibility,
        )
    if current is None:
        return ModelComparison(
            model_id=model_id,
            classification="missing",
            baseline=baseline,
            current=None,
            environment_compatible=run_compatibility.compatible,
            compatibility=run_compatibility,
        )

    fingerprints_match = (
        baseline.fingerprint == current.fingerprint
        if baseline.fingerprint and current.fingerprint
        else None
    )
    options_match = baseline.options_fingerprint == current.options_fingerprint
    option_mismatch = (
        ("solver_options_fingerprint",)
        if (
            not options_match
            and "solver_options_fingerprint" not in run_compatibility.mismatched_fields
        )
        else ()
    )
    compatibility = EnvironmentCompatibility(
        compatible=run_compatibility.compatible and options_match,
        mismatched_fields=run_compatibility.mismatched_fields + option_mismatch,
    )
    runtime_values = _delta(
        _median(baseline, "total_seconds"),
        _median(current, "total_seconds"),
    )
    rss_values = _delta(
        _median(baseline, "peak_rss_bytes"),
        _median(current, "peak_rss_bytes"),
    )
    runtime = (
        RuntimeDelta(absolute_seconds=runtime_values[0], relative=runtime_values[1])
        if runtime_values is not None
        else None
    )
    peak_rss = (
        PeakRssDelta(absolute_bytes=rss_values[0], relative=rss_values[1])
        if rss_values is not None
        else None
    )

    regression = any(
        delta is not None and delta[0] > 0 for delta in (runtime_values, rss_values) if delta
    )
    improvement = any(
        delta is not None and delta[0] < 0 for delta in (runtime_values, rss_values) if delta
    )
    classification: Literal["improved", "regressed", "unchanged"]
    if regression:
        classification = "regressed"
    elif improvement:
        classification = "improved"
    else:
        classification = "unchanged"

    return ModelComparison(
        model_id=model_id,
        classification=classification,
        fingerprints_match=fingerprints_match,
        input_compatible=fingerprints_match is True,
        environment_compatible=compatibility.compatible,
        compatibility=compatibility,
        runtime_delta=runtime,
        peak_rss_delta=peak_rss,
        baseline=baseline,
        current=current,
    )


def _append_violation(
    violations: list[ComparisonViolation],
    entry: ModelComparison,
    *,
    metric: Literal["total_seconds", "peak_rss_bytes"],
    absolute: float,
    relative: float | None,
    absolute_limit: float | None,
    relative_limit: float | None,
) -> None:
    if absolute_limit is not None and absolute > absolute_limit:
        violations.append(
            ComparisonViolation(
                model_id=entry.model_id,
                metric=metric,
                threshold=absolute_limit,
                actual=absolute,
                threshold_type="absolute",
            )
        )
    if relative_limit is not None and relative is not None and relative > relative_limit:
        violations.append(
            ComparisonViolation(
                model_id=entry.model_id,
                metric=metric,
                threshold=relative_limit,
                actual=relative,
                threshold_type="relative",
            )
        )


def compare_benchmark_runs(
    baseline: BenchmarkRun | str | PathLike[str],
    current: BenchmarkRun | str | PathLike[str],
    *,
    thresholds: BenchmarkThresholds | Mapping[str, float] | None = None,
    override_environment_compatibility: bool = False,
    output: str | PathLike[str] | None = None,
) -> BenchmarkComparison:
    """Compare benchmark runs and apply configured regression thresholds."""
    if output is not None:
        output_path = Path(output)
        for input_run in (baseline, current):
            if not isinstance(input_run, BenchmarkRun) and _same_path(output_path, Path(input_run)):
                raise ValueError("output and input paths must use different paths")
    if not isinstance(baseline, BenchmarkRun):
        baseline = BenchmarkRun.model_validate_json(Path(baseline).read_text(encoding="utf-8"))
    if not isinstance(current, BenchmarkRun):
        current = BenchmarkRun.model_validate_json(Path(current).read_text(encoding="utf-8"))

    run_compatibility = _compatibility(baseline.environment, current.environment)
    baseline_by_id = {model.id: model for model in baseline.models}
    current_by_id = {model.id: model for model in current.models}
    entries = tuple(
        _entry_comparison(
            baseline_by_id.get(model_id),
            current_by_id.get(model_id),
            run_compatibility,
        )
        for model_id in sorted(set(baseline_by_id) | set(current_by_id))
    )

    if thresholds is None:
        limits = BenchmarkThresholds()
    elif isinstance(thresholds, BenchmarkThresholds):
        limits = thresholds
    else:
        limits = BenchmarkThresholds.model_validate(thresholds)

    strict = run_compatibility.compatible or override_environment_compatibility
    violations: list[ComparisonViolation] = []
    if strict:
        for entry in entries:
            if (
                entry.baseline is None
                or entry.current is None
                or not entry.input_compatible
                or (not entry.environment_compatible and not override_environment_compatibility)
                or entry.baseline.outcome != BenchmarkOutcome.SUCCESS
                or entry.current.outcome != BenchmarkOutcome.SUCCESS
            ):
                continue
            if entry.runtime_delta is not None:
                _append_violation(
                    violations,
                    entry,
                    metric="total_seconds",
                    absolute=entry.runtime_delta.absolute_seconds,
                    relative=entry.runtime_delta.relative,
                    absolute_limit=limits.absolute_runtime_seconds,
                    relative_limit=limits.relative_runtime,
                )
            if entry.peak_rss_delta is not None:
                _append_violation(
                    violations,
                    entry,
                    metric="peak_rss_bytes",
                    absolute=entry.peak_rss_delta.absolute_bytes,
                    relative=entry.peak_rss_delta.relative,
                    absolute_limit=limits.absolute_peak_rss_bytes,
                    relative_limit=limits.relative_peak_rss,
                )

    warnings: list[str] = []
    if not run_compatibility.compatible:
        warnings.append(
            "benchmark environments are incompatible; strict thresholds were not applied"
            if not override_environment_compatibility
            else "benchmark environments are incompatible; strict thresholds applied by override"
        )
    fingerprint_changes = sum(entry.fingerprints_match is False for entry in entries)
    if fingerprint_changes:
        warnings.append(
            f"{fingerprint_changes} model fingerprint change(s) excluded from strict thresholds"
        )

    comparison = BenchmarkComparison(
        models=entries,
        environment_compatible=run_compatibility.compatible,
        compatibility=run_compatibility,
        compatibility_override=override_environment_compatibility,
        passed=not violations,
        violations=tuple(violations),
        warnings=tuple(warnings),
    )
    if output is not None:
        Path(output).write_text(serialize_benchmark_run_json(comparison), encoding="utf-8")
    return comparison
