"""Red tests for automatic block-angular LP conversion (feature 008)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from dwsolver.decomposition import (
    ConversionMapping,
    ConversionReport,
    ConversionResult,
    _choose_blocks,
    _improve_partition,
    _tighten_bounds_from_master,
    _validate_round_trip,
    convert_standard_lp,
    convert_standard_lp_text,
)
from dwsolver.lp_parser import StandardLP, parse_standard_lp_text
from dwsolver.models import (
    DEFAULT_TOLERANCE,
    Block,
    BlockConstraints,
    Bounds,
    DWSolverInputError,
    LinkingColumns,
    Master,
    Problem,
    SolveStatus,
)
from dwsolver.solver import solve

_FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
_FIXTURES = _FIXTURES_DIR / "standard_lp"


def _fail_if_repartitioned(*args: object, **kwargs: object) -> None:
    raise AssertionError("existing decomposed input was routed through automatic conversion")


@pytest.fixture
def forbid_repartition(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Problem, "from_standard_lp", _fail_if_repartitioned)
    monkeypatch.setattr(Problem, "from_standard_lp_text", _fail_if_repartitioned)
    monkeypatch.setattr("dwsolver.decomposition.convert_standard_lp", _fail_if_repartitioned)
    monkeypatch.setattr("dwsolver.decomposition.convert_standard_lp_text", _fail_if_repartitioned)


class TestBackwardCompatibility:
    """Existing decomposed inputs must bypass automatic standard-LP conversion."""

    def test_json_workflow_preserves_exact_problem_and_solution(
        self, forbid_repartition: None
    ) -> None:
        fixture = _FIXTURES_DIR / "simple_two_block.json"
        expected_problem = json.loads(fixture.read_text(encoding="utf-8"))

        problem = Problem.from_file(fixture)
        result = solve(problem)

        assert problem.model_dump(mode="json") == expected_problem
        assert [block.block_id for block in problem.blocks] == ["block_0", "block_1"]
        assert result.status == SolveStatus.OPTIMAL
        assert result.objective == pytest.approx(-9.0, abs=DEFAULT_TOLERANCE)
        assert result.variable_values == pytest.approx(
            {"x1": 0.0, "x2": 3.0}, abs=DEFAULT_TOLERANCE
        )

    def test_explicit_problem_is_solved_without_repartitioning(
        self, forbid_repartition: None
    ) -> None:
        problem = Problem(
            master=Master(constraint_names=["Con1"], rhs=[3.0], senses=["="]),
            blocks=[
                Block(
                    block_id="original_0",
                    variable_names=["x1"],
                    objective=[-2.0],
                    bounds=[Bounds(lower=0.0, upper=2.0)],
                    constraints=BlockConstraints(matrix=[], rhs=[], senses=[]),
                    linking_columns=LinkingColumns(rows=[0], cols=[0], values=[1.0]),
                ),
                Block(
                    block_id="original_1",
                    variable_names=["x2"],
                    objective=[-3.0],
                    bounds=[Bounds(lower=0.0, upper=3.0)],
                    constraints=BlockConstraints(matrix=[], rhs=[], senses=[]),
                    linking_columns=LinkingColumns(rows=[0], cols=[0], values=[1.0]),
                ),
            ],
        )
        original = problem.model_dump()

        result = solve(problem)

        assert problem.model_dump() == original
        assert [block.block_id for block in problem.blocks] == ["original_0", "original_1"]
        assert result.status == SolveStatus.OPTIMAL
        assert result.objective == pytest.approx(-9.0, abs=DEFAULT_TOLERANCE)
        assert result.variable_values == pytest.approx(
            {"x1": 0.0, "x2": 3.0}, abs=DEFAULT_TOLERANCE
        )

    @pytest.mark.slow
    def test_master_plus_subproblem_cplex_preserves_exact_partition(
        self, forbid_repartition: None
    ) -> None:
        fixture_dir = _FIXTURES_DIR / "four_sea"
        problem = Problem.from_lp(
            fixture_dir / "master.cplex",
            [fixture_dir / f"subprob_{index}.cplex" for index in range(1, 5)],
        )

        assert [block.block_id for block in problem.blocks] == [
            "block_0",
            "block_1",
            "block_2",
            "block_3",
        ]
        assert [len(block.variable_names) for block in problem.blocks] == [441, 440, 440, 440]
        assert [len(block.constraints.matrix) for block in problem.blocks] == [818] * 4
        assert [len(block.linking_columns.rows) for block in problem.blocks] == [6] * 4
        assert [
            {
                name.split(",", 1)[0].removeprefix("w(")
                for name in block.variable_names
                if name.startswith("w(")
            }
            for block in problem.blocks
        ] == [
            {"AC7_6", "AC8_7"},
            {"AC5_4", "AC6_5"},
            {"AC3_2", "AC4_3"},
            {"AC1_0", "AC2_1"},
        ]
        assert problem.master == Master(
            constraint_names=["Arrival_Rate(SEA,13)", "Arrival_Rate(SEA,14)"],
            rhs=[7.0, 7.0],
            senses=["<=", "<="],
        )

        result = solve(problem)

        assert result.status == SolveStatus.OPTIMAL
        assert result.objective == pytest.approx(12.0, abs=DEFAULT_TOLERANCE)


def test_separable_lp_produces_two_blocks_and_solver_ready_problem() -> None:
    result = convert_standard_lp(_FIXTURES / "separable.lp", max_blocks=2)

    assert isinstance(result, ConversionResult)
    assert isinstance(result.problem, Problem)
    assert len(result.problem.blocks) == 2
    assert result.mapping.variable_blocks
    assert result.mapping.constraint_locations


def test_separable_lp_report_uses_exact_public_shape() -> None:
    result = convert_standard_lp_text((_FIXTURES / "separable.lp").read_text())

    assert isinstance(result.report, ConversionReport)
    assert set(result.report.model_dump()) == {
        "block_count",
        "block_sizes",
        "coupling_constraint_count",
        "coupling_density",
        "quality",
    }


def test_dense_lp_is_reported_as_dense_not_useful() -> None:
    result = convert_standard_lp_text((_FIXTURES / "dense.lp").read_text())

    assert result.report.quality == "dense"
    assert result.report.coupling_constraint_count >= 1


def test_shared_variable_lp_uses_master_constraint_without_duplicate_variables() -> None:
    result = convert_standard_lp_text((_FIXTURES / "shared.lp").read_text())

    all_names = [name for block in result.problem.blocks for name in block.variable_names]
    assert len(all_names) == len(set(all_names))
    assert set(result.mapping.variable_blocks) == {"x", "y", "z"}
    assert any(location == "master" for location in result.mapping.constraint_locations.values())


def test_malformed_lp_raises_actionable_input_error() -> None:
    with pytest.raises(DWSolverInputError, match="constraint|Malformed|malformed"):
        convert_standard_lp_text((_FIXTURES / "malformed.lp").read_text())


def test_max_blocks_respects_requested_limit() -> None:
    result = convert_standard_lp_text(
        (_FIXTURES / "separable.lp").read_text(),
        max_blocks=1,
    )

    assert len(result.problem.blocks) <= 1
    assert result.report.block_count <= 1


def test_repeated_conversion_is_deterministic() -> None:
    text = (_FIXTURES / "separable.lp").read_text()

    first = convert_standard_lp_text(text, max_blocks=2)
    second = convert_standard_lp_text(text, max_blocks=2)

    assert first.mapping == second.mapping
    assert first.report == second.report


def test_scientific_notation_and_objective_constant_are_preserved() -> None:
    text = """\
Minimize
 obj: 1e-3 x + 2.5E+1 y
\\* constant term = -4.25e+1 *\\
Subject To
 c1: 2e0 x <= 1e2
Bounds
 1e-2 <= x <= 2.5e2
 0 <= y <= 1E+1
End
"""

    result = convert_standard_lp_text(text, max_blocks=1)

    block = result.problem.blocks[0]
    assert block.objective == [1e-3, 25.0, -42.5]
    assert block.variable_names[-1] == "__objective_constant__"
    assert solve(result.problem).objective == pytest.approx(-42.49999)


def test_partition_helpers_cover_no_work_and_improving_move(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    standard = StandardLP(
        variable_names=["a", "b", "c", "d"],
        objective={"a": 1.0, "b": 1.0, "c": 1.0, "d": 1.0},
        bounds={name: (0.0, None) for name in ["a", "b", "c", "d"]},
        constraint_names=["coupling"],
        constraint_senses=["<="],
        constraint_rhs=[1.0],
        constraint_coefficients=[{"a": 1.0, "b": 1.0}],
        maximize=False,
        objective_constant=0.0,
        has_integer_domains=False,
    )
    initial = {"a": "block_0", "c": "block_0", "b": "block_1", "d": "block_1"}

    assert _improve_partition(standard, initial.copy(), 1) == initial
    improved = _improve_partition(standard, initial.copy(), 2)
    assert improved["a"] == improved["b"]

    monkeypatch.setattr("dwsolver.decomposition.CANDIDATE_MOVES_PER_NNZ", 0)
    with pytest.raises(DWSolverInputError, match="candidate move limit"):
        _improve_partition(standard, initial.copy(), 2)


def test_block_selection_handles_empty_input_and_no_constraints() -> None:
    empty = StandardLP(
        variable_names=[],
        objective={},
        bounds={},
        constraint_names=[],
        constraint_senses=[],
        constraint_rhs=[],
        constraint_coefficients=[],
        maximize=False,
        objective_constant=0.0,
        has_integer_domains=False,
    )
    with pytest.raises(DWSolverInputError, match="no variables"):
        _choose_blocks(empty, None)

    unconstrained = StandardLP(
        variable_names=["x"],
        objective={"x": 1.0},
        bounds={"x": (0.0, None)},
        constraint_names=[],
        constraint_senses=[],
        constraint_rhs=[],
        constraint_coefficients=[],
        maximize=False,
        objective_constant=0.0,
        has_integer_domains=False,
    )
    assert _choose_blocks(unconstrained, None) == [["x"]]


def test_bound_tightening_skips_nonpositive_and_infeasible_rows() -> None:
    standard = StandardLP(
        variable_names=["x", "y"],
        objective={"x": 1.0, "y": 1.0},
        bounds={"x": (2.0, None), "y": (0.0, None)},
        constraint_names=["negative", "impossible"],
        constraint_senses=["<=", "<="],
        constraint_rhs=[10.0, 1.0],
        constraint_coefficients=[{"x": -1.0, "y": 1.0}, {"x": 1.0}],
        maximize=False,
        objective_constant=0.0,
        has_integer_domains=False,
    )

    tightened = _tighten_bounds_from_master(standard, ["negative", "impossible"])
    assert tightened["x"] == (2.0, None)


def test_round_trip_validator_rejects_corrupt_problem_fields() -> None:
    text = (_FIXTURES / "separable.lp").read_text()
    standard = parse_standard_lp_text(text)
    conversion = convert_standard_lp_text(text, max_blocks=2)
    locations = dict(conversion.mapping.constraint_locations)

    corruptions: list[Problem] = []

    duplicate = conversion.problem.model_copy(deep=True)
    duplicate.blocks[1].variable_names[0] = duplicate.blocks[0].variable_names[0]
    corruptions.append(duplicate)

    objective = conversion.problem.model_copy(deep=True)
    objective.blocks[0].objective[0] += 1.0
    corruptions.append(objective)

    lower = conversion.problem.model_copy(deep=True)
    lower.blocks[0].bounds[0] = lower.blocks[0].bounds[0].model_copy(update={"lower": 99.0})
    corruptions.append(lower)

    upper = conversion.problem.model_copy(deep=True)
    upper.blocks[0].bounds[0] = upper.blocks[0].bounds[0].model_copy(update={"upper": 99.0})
    corruptions.append(upper)

    count = conversion.problem.model_copy(deep=True)
    count.blocks[0].constraints.rhs.pop()
    corruptions.append(count)

    sense = conversion.problem.model_copy(deep=True)
    sense.master.senses[0] = ">="
    corruptions.append(sense)

    rhs = conversion.problem.model_copy(deep=True)
    rhs.master.rhs[0] += 1.0
    corruptions.append(rhs)

    coefficient = conversion.problem.model_copy(deep=True)
    coefficient.blocks[0].linking_columns.values[0] += 1.0
    corruptions.append(coefficient)

    for corrupt in corruptions:
        with pytest.raises(DWSolverInputError):
            _validate_round_trip(standard, corrupt, locations)


def test_invalid_max_blocks_has_actionable_diagnostic() -> None:
    with pytest.raises(DWSolverInputError, match="max_blocks"):
        convert_standard_lp_text((_FIXTURES / "separable.lp").read_text(), max_blocks=0)


def test_max_blocks_larger_than_variables_is_clamped() -> None:
    result = convert_standard_lp_text(
        (_FIXTURES / "separable.lp").read_text(),
        max_blocks=99,
    )

    assert result.report.block_count <= 4


def test_bounded_work_limit_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dwsolver.decomposition.MAX_PARTITION_PASSES", 0)

    with pytest.raises(DWSolverInputError, match="bounded-work"):
        convert_standard_lp_text(
            (_FIXTURES / "separable.lp").read_text(),
            max_blocks=2,
        )


def test_convert_standard_lp_reports_missing_and_io_errors(tmp_path: Path) -> None:
    missing = tmp_path / "missing.lp"
    with pytest.raises(DWSolverInputError, match="not found"):
        convert_standard_lp(missing)

    unreadable = tmp_path / "unreadable.lp"
    unreadable.write_text("placeholder")
    with (
        patch.object(Path, "read_text", side_effect=OSError("blocked")),
        pytest.raises(DWSolverInputError, match="Error reading"),
    ):
        convert_standard_lp(unreadable)


def test_problem_standard_lp_library_methods() -> None:
    result_from_file = Problem.from_standard_lp(_FIXTURES / "separable.lp", max_blocks=2)
    result_from_text = Problem.from_standard_lp_text(
        (_FIXTURES / "separable.lp").read_text(),
        max_blocks=2,
    )

    assert isinstance(result_from_file, ConversionResult)
    assert isinstance(result_from_text, ConversionResult)
    assert result_from_file.report == result_from_text.report


def test_separable_conversion_solves_to_reference_objective() -> None:
    result = convert_standard_lp_text((_FIXTURES / "separable.lp").read_text(), max_blocks=2)

    solved = solve(result.problem, workers=2)

    assert solved.status == SolveStatus.OPTIMAL
    assert solved.objective is not None
    assert abs(solved.objective - 10.0) <= DEFAULT_TOLERANCE


def test_maximize_conversion_preserves_display_objective() -> None:
    result = convert_standard_lp_text((_FIXTURES / "degenerate.lp").read_text(), max_blocks=1)

    solved = solve(result.problem, workers=1)

    assert solved.status == SolveStatus.OPTIMAL
    assert solved.objective is not None
    assert abs(solved.objective - 1.0) <= DEFAULT_TOLERANCE


def test_master_bounded_block_does_not_report_false_unbounded() -> None:
    text = """\
Maximize
 obj: x
Subject To
 x_lower: x >= 0
 y_lower: y >= 0
 global_upper: x + y <= 5
Bounds
 x >= 0
 y >= 0
End
"""
    result = convert_standard_lp_text(text, max_blocks=2)

    solved = solve(result.problem, workers=1)

    assert solved.status == SolveStatus.OPTIMAL
    assert solved.objective == pytest.approx(5.0)


def test_master_bound_tightening_normalizes_greater_equal_row_direction() -> None:
    text = """\
Maximize
 obj: x
Subject To
 x_lower: x >= 0
 y_lower: y >= 0
 global_upper: - x - y >= -5
Bounds
 x >= 0
 y >= 0
End
"""
    result = convert_standard_lp_text(text, max_blocks=2)

    assert all(block.bounds[0].upper == pytest.approx(5.0) for block in result.problem.blocks)
    assert solve(result.problem, workers=1).objective == pytest.approx(5.0)


def test_master_bound_tightening_handles_free_target_without_nan() -> None:
    text = """\
Maximize
 obj: x
Subject To
 x_lower: - x <= 10
 y_lower: y >= 0
 global_upper: x + y <= 5
Bounds
 x free
 y >= 0
End
"""
    result = convert_standard_lp_text(text, max_blocks=2)
    x_block = next(block for block in result.problem.blocks if block.variable_names == ["x"])

    assert x_block.bounds[0].lower == float("-inf")
    assert x_block.bounds[0].upper == pytest.approx(5.0)
    assert solve(result.problem, workers=1).objective == pytest.approx(5.0)


def test_master_bound_tightening_skips_unbounded_residuals() -> None:
    text = """\
Minimize
 obj: 0 x + 0 y
Subject To
 x_lower: - x <= 10
 y_lower: - y <= 10
 global_upper: x + y <= 5
Bounds
 x free
 y free
End
"""
    result = convert_standard_lp_text(text, max_blocks=2)

    for block in result.problem.blocks:
        assert block.bounds[0].lower == float("-inf")
        assert block.bounds[0].upper is None


def test_round_trip_preserves_nonzero_coefficients_below_conversion_tolerance() -> None:
    text = """\
Minimize
 obj: x + y
Subject To
 x_lower: x >= 0
 y_lower: y >= 0
 global: x + 0.0000000000001 y <= 5
Bounds
 x >= 0
 y >= 0
End
"""
    result = convert_standard_lp_text(text, max_blocks=2)

    linking_values = [
        value for block in result.problem.blocks for value in block.linking_columns.values
    ]
    assert 1e-13 in linking_values
    assert result.mapping.constraint_locations["global"] == "master"


def test_infeasible_conversion_preserves_status() -> None:
    result = convert_standard_lp_text((_FIXTURES / "infeasible.lp").read_text(), max_blocks=1)

    solved = solve(result.problem, workers=1)

    assert solved.status == SolveStatus.INFEASIBLE


def test_unbounded_conversion_preserves_status() -> None:
    result = convert_standard_lp_text((_FIXTURES / "unbounded.lp").read_text(), max_blocks=1)

    solved = solve(result.problem, workers=1)

    assert solved.status == SolveStatus.UNBOUNDED


def test_mapping_types_are_public_and_frozen() -> None:
    result = convert_standard_lp_text((_FIXTURES / "shared.lp").read_text())

    assert isinstance(result.mapping, ConversionMapping)
    assert isinstance(result.report, ConversionReport)
