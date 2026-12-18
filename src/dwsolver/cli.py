"""Command-line interface for dwsolver — T011/T020.

Entry point: ``dwsolver [OPTIONS] FILES...``

Accepts either a single JSON problem file or a master + subproblem CPLEX LP
file set.  Format is auto-detected from the first file's extension unless
``--format`` overrides it.

Exit codes:
    0  — solver ran successfully (optimal, infeasible, unbounded, or iteration limit)
    1  — tool failure (bad input file, I/O error, etc.)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from dwsolver.benchmarks import compare_benchmark_runs, run_external_model_benchmarks
from dwsolver.benchmarks.models import BenchmarkRun, BenchmarkThresholds
from dwsolver.models import DEFAULT_TOLERANCE, DWSolverInputError, Problem
from dwsolver.solver import solve

_LP_EXTENSIONS = frozenset({".lp", ".cplex"})


def _detect_format(files: tuple[str, ...], fmt: str | None) -> str:
    """Return ``json``, ``lp``, or ``standard-lp`` for the invocation.

    Raises ``DWSolverInputError`` for unknown extensions or invalid argument
    combinations (e.g. single LP file without ``--format json``).
    """
    if fmt == "json":
        return "json"
    if fmt == "lp":
        return "lp" if len(files) > 1 else "standard-lp"

    # Auto-detect from first file's extension.
    first_ext = Path(files[0]).suffix.lower()
    if first_ext == ".json":
        return "json"
    if first_ext in _LP_EXTENSIONS:
        return "standard-lp" if len(files) == 1 else "lp"

    raise DWSolverInputError(
        f"Cannot determine input format from extension {first_ext!r}. "
        "Use --format json or --format lp."
    )


def _same_path(left: Path, right: Path) -> bool:
    """Return whether two paths refer to the same output location."""
    try:
        return left.samefile(right)
    except (OSError, RuntimeError):
        try:
            return left.resolve() == right.resolve()
        except (OSError, RuntimeError):
            return left.absolute() == right.absolute()


@click.command()
@click.argument("files", nargs=-1, required=True)
@click.option(
    "--format",
    "fmt",
    default=None,
    type=click.Choice(["json", "lp"]),
    help="Override input format detection (json or lp).",
)
@click.option(
    "--output",
    "-o",
    default=None,
    help="Output path (default: <first file stem>.solution.json)",
)
@click.option("--workers", "-w", default=None, type=int, help="Parallel subproblem workers")
@click.option(
    "--max-blocks",
    default=None,
    type=click.IntRange(min=1),
    help="Maximum automatically generated block count.",
)
@click.option("--manifest", type=click.Path(path_type=Path), default=None, hidden=True)
@click.option("--repetitions", type=click.IntRange(min=1), default=None, hidden=True)
@click.option("--fail-fast", is_flag=True, default=False, hidden=True)
@click.option("--baseline", type=click.Path(path_type=Path), default=None, hidden=True)
@click.option("--current", type=click.Path(path_type=Path), default=None, hidden=True)
@click.option("--absolute-runtime-seconds", type=float, default=None, hidden=True)
@click.option("--relative-runtime", type=float, default=None, hidden=True)
@click.option("--absolute-peak-rss-bytes", type=float, default=None, hidden=True)
@click.option("--relative-peak-rss", type=float, default=None, hidden=True)
@click.option("--override-environment-compatibility", is_flag=True, default=False, hidden=True)
@click.option(
    "--decomposition-report",
    is_flag=True,
    default=False,
    help="Write a decomposition report beside the solution output.",
)
@click.option(
    "--tolerance",
    "-t",
    default=DEFAULT_TOLERANCE,
    type=float,
    show_default=True,
    help="DW convergence tolerance",
)
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    default=False,
    help="Emit per-iteration solver diagnostics to stderr.",
)
def main(
    files: tuple[str, ...],
    fmt: str | None,
    output: str | None,
    workers: int | None,
    tolerance: float,
    max_blocks: int | None,
    manifest: Path | None,
    repetitions: int | None,
    fail_fast: bool,
    baseline: Path | None,
    current: Path | None,
    absolute_runtime_seconds: float | None,
    relative_runtime: float | None,
    absolute_peak_rss_bytes: float | None,
    relative_peak_rss: float | None,
    override_environment_compatibility: bool,
    decomposition_report: bool,
    verbose: bool,
) -> None:
    """Solve a block-angular LP using Dantzig-Wolfe decomposition.

    FILES is one JSON problem file, or a master CPLEX LP file followed by one
    or more subproblem CPLEX LP files.  Format is auto-detected from the first
    file's extension (.json → JSON, .lp/.cplex → CPLEX LP).

    The solution is written to <first-file-stem>.solution.json by default.
    """
    if len(files) >= 2 and files[0] == "benchmark":
        action = files[1]
        if len(files) != 2:
            raise click.UsageError("benchmark accepts exactly 'run' or 'compare'")
        if action == "run":
            _benchmark_run(
                manifest,
                Path(output) if output is not None else Path("benchmark.json"),
                repetitions,
                fail_fast,
            )
            return
        if action == "compare":
            _benchmark_compare(
                baseline,
                current,
                Path(output) if output is not None else Path("comparison.json"),
                absolute_runtime_seconds,
                relative_runtime,
                absolute_peak_rss_bytes,
                relative_peak_rss,
                override_environment_compatibility,
            )
            return
        raise click.UsageError(f"unknown benchmark action: {action!r}")

    conversion_result = None
    try:
        detected = _detect_format(files, fmt)
        if decomposition_report and detected != "standard-lp":
            raise DWSolverInputError(
                "--decomposition-report requires a single standard LP input file"
            )

        first = Path(files[0])
        out_path = first.parent / f"{first.stem}.solution.json" if output is None else Path(output)
        report_path = (
            out_path.with_name(f"{first.stem}.decomposition.json") if decomposition_report else None
        )
        if report_path is not None and _same_path(out_path, report_path):
            raise DWSolverInputError(
                "--output and --decomposition-report must use different paths "
                f"(both resolve to {out_path})"
            )

        if detected == "json":
            if len(files) != 1:
                raise DWSolverInputError(
                    "JSON input requires exactly one problem file. "
                    f"Received {len(files)} files: {', '.join(repr(f) for f in files)}."
                )
            problem = Problem.from_file(files[0])
        elif detected == "standard-lp":
            conversion_result = Problem.from_standard_lp(files[0], max_blocks=max_blocks)
            problem = conversion_result.problem
        else:
            problem = Problem.from_lp(files[0], list(files[1:]))
    except DWSolverInputError as exc:
        click.echo(str(exc), err=True)
        sys.exit(1)

    result = solve(
        problem,
        workers=workers,
        tolerance=tolerance,
        verbose_stream=sys.stderr if verbose else None,
    )

    try:
        out_path.write_text(json.dumps(result.model_dump(), indent=2), encoding="utf-8")
        if report_path is not None and conversion_result is not None:
            report_payload = conversion_result.report.model_dump()
            report_payload["variable_blocks"] = conversion_result.mapping.variable_blocks
            report_payload["constraint_locations"] = conversion_result.mapping.constraint_locations
            report_path.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
    except (OSError, DWSolverInputError) as exc:
        click.echo(f"Cannot write output: {exc}", err=True)
        sys.exit(1)


def _validate_output_path(output: Path, *inputs: Path) -> None:
    if not output.parent.exists() or not output.parent.is_dir():
        raise click.ClickException(f"output directory does not exist: {output.parent}")
    if any(_same_path(output, input_path) for input_path in inputs):
        raise click.ClickException("output and input paths must use different paths")
    if output.exists() and not output.is_file():
        raise click.ClickException(f"output path is not a file: {output}")


def _write_json(path: Path, model: BenchmarkRun | object) -> None:
    if hasattr(model, "model_dump"):
        payload = model.model_dump(mode="json")
    elif hasattr(model, "__dict__"):
        payload = vars(model)
    else:
        payload = model
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _benchmark_run(
    manifest: Path | None,
    output: Path,
    repetitions: int | None,
    fail_fast: bool,
) -> None:
    """Run opt-in external-model performance benchmarks."""
    effective_manifest = manifest
    if effective_manifest is None:
        from os import environ

        configured = environ.get("DWSOLVER_BENCHMARK_MANIFEST")
        effective_manifest = Path(configured) if configured else None
    if effective_manifest is not None and not effective_manifest.is_file():
        raise click.ClickException(f"benchmark manifest not found: {effective_manifest}")
    if output is not None:
        _validate_output_path(output, *([effective_manifest] if effective_manifest else []))
    try:
        run = run_external_model_benchmarks(
            effective_manifest,
            repetitions=repetitions,
            fail_fast=fail_fast,
            explicitly_requested=effective_manifest is not None,
        )
    except (RuntimeError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if effective_manifest is None:
        click.echo("benchmark skipped: no manifest configured")
        return
    _write_json(output, run)
    click.echo(f"Benchmark result written to {output}")


def _benchmark_compare(
    baseline: Path | None,
    current: Path | None,
    output: Path,
    absolute_runtime_seconds: float | None,
    relative_runtime: float | None,
    absolute_peak_rss_bytes: float | None,
    relative_peak_rss: float | None,
    override_environment_compatibility: bool,
) -> None:
    """Compare a current benchmark run against a baseline."""
    if baseline is None or current is None:
        raise click.ClickException("--baseline and --current are required for comparison")
    if not baseline.is_file() or not current.is_file():
        raise click.ClickException("baseline and current must reference existing files")
    _validate_output_path(output, baseline, current)
    thresholds = BenchmarkThresholds(
        absolute_runtime_seconds=absolute_runtime_seconds,
        relative_runtime=relative_runtime,
        absolute_peak_rss_bytes=absolute_peak_rss_bytes,
        relative_peak_rss=relative_peak_rss,
    )
    comparison = compare_benchmark_runs(
        baseline,
        current,
        thresholds=thresholds,
        override_environment_compatibility=override_environment_compatibility,
        output=output,
    )
    _write_json(output, comparison)
    click.echo(f"Benchmark comparison written to {output}")
    threshold_exceeded = bool(
        getattr(comparison, "threshold_exceeded", False) or not getattr(comparison, "passed", True)
    )
    if threshold_exceeded:
        raise click.ClickException("benchmark regression thresholds exceeded")
