"""Performance and measurable acceptance checks for automatic decomposition."""

from __future__ import annotations

from pathlib import Path
from time import perf_counter

import pytest

from dwsolver.decomposition import convert_standard_lp, convert_standard_lp_text
from dwsolver.lp_parser import parse_standard_lp_text
from dwsolver.models import DWSolverInputError

_FIXTURES = Path(__file__).parent.parent / "fixtures" / "standard_lp"


def _standard_lp_text() -> str:
    objectives: list[str] = []
    constraints: list[str] = []
    bounds: list[str] = []

    for block in range(20):
        variables = [f"x{block}_{column}" for column in range(25)]
        objectives.extend(variables)
        local_constraint_count = 10 if block < 19 else 9
        for constraint in range(local_constraint_count):
            variable = variables[constraint % len(variables)]
            constraints.append(f" local_{block}_{constraint}: {variable} <= 10")
        bounds.extend(f" 0 <= {variable} <= 10" for variable in variables)

    coupling = [f"x{block}_0" for block in range(20)]
    constraints.append(f" coupling: {' + '.join(coupling)} <= 20")
    return "\n".join(
        [
            "Minimize",
            f" obj: {' + '.join(objectives)}",
            "Subject To",
            *constraints,
            "Bounds",
            *bounds,
            "End",
        ]
    )


def test_sc_001_and_sc_002_useful_decomposition_quality() -> None:
    reports = [
        convert_standard_lp(_FIXTURES / "separable.lp", max_blocks=2).report for _ in range(10)
    ]

    useful = [report for report in reports if report.quality == "useful"]
    assert len(useful) / len(reports) >= 0.90
    assert sum(report.coupling_constraint_count for report in reports) / len(reports) <= 1.5


def test_sc_004_conversion_completes_within_five_seconds_or_reports_bounded_work(
    record_property: pytest.RecordProperty,
) -> None:
    text = _standard_lp_text()
    standard = parse_standard_lp_text(text)
    assert len(standard.constraint_names) == 200
    assert len(standard.variable_names) == 500

    start = perf_counter()
    try:
        result = convert_standard_lp_text(text)
    except DWSolverInputError as exc:
        diagnostic = str(exc)
        elapsed = perf_counter() - start
        record_property("automatic_decomposition_runtime_seconds", f"{elapsed:.6f}")
        print(f"automatic decomposition runtime: {elapsed:.3f}s; {diagnostic}")
        assert "bounded-work limit prevented completion" in diagnostic, (
            f"unexpected conversion error after {elapsed:.3f}s: {diagnostic}"
        )
        return

    elapsed = perf_counter() - start
    record_property("automatic_decomposition_runtime_seconds", f"{elapsed:.6f}")
    print(f"automatic decomposition runtime: {elapsed:.3f}s")
    assert len(result.problem.blocks) >= 2
    assert elapsed < 5.0, f"automatic conversion took {elapsed:.3f}s"


@pytest.mark.parametrize("quality", ["useful", "dense", "no-benefit"])
def test_sc_008_report_quality_values_are_reviewable(quality: str) -> None:
    if quality == "dense":
        result = convert_standard_lp(_FIXTURES / "dense.lp")
    elif quality == "no-benefit":
        result = convert_standard_lp(_FIXTURES / "separable.lp", max_blocks=1)
    else:
        result = convert_standard_lp(_FIXTURES / "separable.lp", max_blocks=2)

    assert set(result.report.model_dump()) == {
        "block_count",
        "block_sizes",
        "coupling_constraint_count",
        "coupling_density",
        "quality",
    }
    assert result.report.quality == quality
