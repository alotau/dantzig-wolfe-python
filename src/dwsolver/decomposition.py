"""Deterministic conversion of standard LP text into block-angular Problems."""

from __future__ import annotations

from math import isfinite, sqrt
from pathlib import Path
from typing import Literal

from dwsolver.lp_parser import StandardLP, parse_standard_lp_text
from dwsolver.models import (
    CONVERSION_TOLERANCE,
    CONVERSION_ZERO_TOLERANCE,
    Block,
    BlockConstraints,
    Bounds,
    ConversionMapping,
    ConversionReport,
    ConversionResult,
    DWSolverInputError,
    LinkingColumns,
    Master,
    Problem,
)

MAX_PARTITION_PASSES = 8
CANDIDATE_MOVES_PER_NNZ = 10


def _coupling_constraint_count(
    standard: StandardLP,
    variable_blocks: dict[str, str],
) -> int:
    return sum(
        len({variable_blocks[variable] for variable in row if variable in variable_blocks}) > 1
        for row in standard.constraint_coefficients
    )


def _improve_partition(
    standard: StandardLP,
    variable_blocks: dict[str, str],
    block_count: int,
) -> dict[str, str]:
    if block_count <= 1:
        return variable_blocks
    if MAX_PARTITION_PASSES < 1:
        raise DWSolverInputError(
            "bounded-work limit prevented completion: no partition passes are available"
        )

    nnz = sum(len(row) for row in standard.constraint_coefficients)
    max_candidate_moves = CANDIDATE_MOVES_PER_NNZ * max(1, nnz)
    candidate_moves = 0
    current_score = _coupling_constraint_count(standard, variable_blocks)

    for _ in range(MAX_PARTITION_PASSES):
        improved = False
        for variable in standard.variable_names:
            source = variable_blocks[variable]
            occupancy = [
                sum(assigned == f"block_{idx}" for assigned in variable_blocks.values())
                for idx in range(block_count)
            ]
            best_block = source
            best_score = current_score

            for block_idx in range(block_count):
                target = f"block_{block_idx}"
                if target == source:
                    continue
                candidate_moves += 1
                if candidate_moves > max_candidate_moves:
                    raise DWSolverInputError(
                        "bounded-work limit prevented completion: "
                        f"candidate move limit of {max_candidate_moves} exceeded"
                    )
                if occupancy[int(source.split("_")[1])] <= 1:
                    continue

                variable_blocks[variable] = target
                candidate_score = _coupling_constraint_count(standard, variable_blocks)
                if candidate_score < best_score:
                    best_score = candidate_score
                    best_block = target

            variable_blocks[variable] = best_block
            if best_block != source:
                current_score = best_score
                improved = True

        if not improved:
            break

    return variable_blocks


def _choose_blocks(standard: StandardLP, max_blocks: int | None) -> list[list[str]]:
    n_variables = len(standard.variable_names)
    if n_variables == 0:
        raise DWSolverInputError("Standard LP: no variables found")

    candidate_constraints = [
        (idx, standard.constraint_names[idx], set(row.keys()))
        for idx, row in enumerate(standard.constraint_coefficients)
        if row
    ]
    candidate_constraints.sort(key=lambda item: (len(item[2]), item[1], item[0]))

    if max_blocks is None:
        candidate_count = len(candidate_constraints)
        if candidate_count == 0:
            block_count = 1
        else:
            block_count = min(max(2, round(sqrt(n_variables))), candidate_count, n_variables)
    else:
        if max_blocks < 1:
            raise DWSolverInputError("max_blocks must be at least 1")
        block_count = min(max_blocks, n_variables)

    if block_count <= 1:
        return [list(standard.variable_names)]

    seeds: list[set[str]] = []
    for _, _, variables in candidate_constraints:
        if len(seeds) >= block_count:
            break
        if variables and not any(
            variables.issubset(seed) or seed.issubset(variables) for seed in seeds
        ):
            seeds.append(set(variables))

    if not seeds:
        return [list(standard.variable_names)]

    while len(seeds) < block_count:
        for variable in standard.variable_names:
            if all(variable not in seed for seed in seeds):
                seeds.append({variable})
                break
        else:
            break

    variable_blocks: dict[str, str] = {}
    for block_idx, seed in enumerate(seeds):
        for variable in seed:
            variable_blocks.setdefault(variable, f"block_{block_idx}")

    for variable in standard.variable_names:
        if variable in variable_blocks:
            continue
        scores: list[tuple[int, int]] = []
        for block_idx, seed in enumerate(seeds):
            score = 0
            for _, _, variables in candidate_constraints:
                if variable in variables:
                    score += len(variables.intersection(seed))
            scores.append((score, -block_idx))
        best_score = max(scores)[0]
        block_idx = next(i for i, score in enumerate(scores) if score[0] == best_score)
        variable_blocks[variable] = f"block_{block_idx}"

    variable_blocks = _improve_partition(standard, variable_blocks, len(seeds))
    blocks: list[list[str]] = [[] for _ in seeds]
    for variable in standard.variable_names:
        block_idx = int(variable_blocks[variable].split("_")[1])
        blocks[block_idx].append(variable)

    return [block for block in blocks if block]


def _tighten_bounds_from_master(
    standard: StandardLP,
    master_names: list[str],
) -> dict[str, tuple[float, float | None]]:
    bounds = dict(standard.bounds)
    rows_by_name = dict(
        zip(
            standard.constraint_names,
            zip(
                standard.constraint_senses,
                standard.constraint_rhs,
                standard.constraint_coefficients,
                strict=True,
            ),
            strict=True,
        )
    )

    for name in master_names:
        sense, rhs, row = rows_by_name[name]
        direction = -1.0 if sense == ">=" else 1.0
        normalized_row = {
            variable: direction * coefficient for variable, coefficient in row.items()
        }
        if any(coefficient < -CONVERSION_ZERO_TOLERANCE for coefficient in normalized_row.values()):
            continue

        normalized_rhs = direction * rhs
        for variable, coefficient in normalized_row.items():
            if coefficient <= CONVERSION_ZERO_TOLERANCE:
                continue

            residual_minimum = 0.0
            for other, other_coefficient in normalized_row.items():
                if other == variable or other_coefficient <= CONVERSION_ZERO_TOLERANCE:
                    continue
                other_lower = bounds[other][0]
                if not isfinite(other_lower):
                    residual_minimum = float("-inf")
                    break
                residual_minimum += other_coefficient * other_lower

            if not isfinite(residual_minimum):
                continue

            implied_upper = (normalized_rhs - residual_minimum) / coefficient
            if not isfinite(implied_upper):
                continue
            variable_lower = bounds[variable][0]
            if isfinite(variable_lower) and implied_upper < variable_lower - CONVERSION_TOLERANCE:
                continue
            current_upper = bounds[variable][1]
            if current_upper is None or implied_upper < current_upper:
                bounds[variable] = (bounds[variable][0], implied_upper)

    return bounds


def _validate_round_trip(
    standard: StandardLP,
    problem: Problem,
    constraint_locations: dict[str, str],
) -> None:
    converted_variables = [name for block in problem.blocks for name in block.variable_names]
    original_converted_variables = [
        variable for variable in converted_variables if variable != "__objective_constant__"
    ]
    if set(original_converted_variables) != set(standard.variable_names) or len(
        original_converted_variables
    ) != len(set(original_converted_variables)):
        raise DWSolverInputError("Standard LP conversion lost or duplicated variables")

    objective_sign = -1.0 if standard.maximize else 1.0
    for block in problem.blocks:
        for variable, objective, bounds in zip(
            block.variable_names,
            block.objective,
            block.bounds,
            strict=True,
        ):
            if variable == "__objective_constant__":
                expected_objective = standard.objective_constant * objective_sign
            else:
                expected_objective = standard.objective.get(variable, 0.0) * objective_sign
            if abs(objective - expected_objective) > CONVERSION_TOLERANCE:
                raise DWSolverInputError(
                    f"Standard LP conversion changed objective coefficient for {variable!r}"
                )
            if variable == "__objective_constant__":
                if bounds.lower != 1.0 or bounds.upper != 1.0:
                    raise DWSolverInputError(
                        "Standard LP conversion changed objective constant bounds"
                    )
                continue
            expected_bounds = standard.bounds[variable]
            if abs(bounds.lower - expected_bounds[0]) > CONVERSION_TOLERANCE:
                raise DWSolverInputError(
                    f"Standard LP conversion changed lower bound for {variable!r}"
                )
            expected_upper = expected_bounds[1]
            if expected_upper is None:
                # A tighter finite upper bound may be implied by a nonnegative
                # master constraint and is redundant with the original LP.
                pass
            elif bounds.upper is None or bounds.upper > expected_upper + CONVERSION_TOLERANCE:
                raise DWSolverInputError(
                    f"Standard LP conversion changed upper bound for {variable!r}"
                )

    if len(problem.master.constraint_names) + sum(
        len(block.constraints.rhs) for block in problem.blocks
    ) != len(standard.constraint_names):
        raise DWSolverInputError("Standard LP conversion lost or duplicated constraints")

    for master_idx, name in enumerate(problem.master.constraint_names):
        original_idx = standard.constraint_names.index(name)
        if problem.master.senses[master_idx] != standard.constraint_senses[original_idx]:
            raise DWSolverInputError(
                f"Standard LP conversion changed sense for constraint {name!r}"
            )
        if (
            abs(problem.master.rhs[master_idx] - standard.constraint_rhs[original_idx])
            > CONVERSION_TOLERANCE
        ):
            raise DWSolverInputError(f"Standard LP conversion changed RHS for constraint {name!r}")

        reconstructed_row: dict[str, float] = {}
        for block in problem.blocks:
            for k, row_idx in enumerate(block.linking_columns.rows):
                if row_idx == master_idx:
                    col_idx = block.linking_columns.cols[k]
                    variable = block.variable_names[col_idx]
                    coefficient = block.linking_columns.values[k]
                    reconstructed_row[variable] = reconstructed_row.get(variable, 0.0) + coefficient
        original_row = standard.constraint_coefficients[original_idx]
        reconstructed_nonzero = {
            variable for variable, coefficient in reconstructed_row.items() if coefficient != 0.0
        }
        if reconstructed_nonzero != {
            variable for variable, coefficient in original_row.items() if coefficient != 0.0
        }:
            raise DWSolverInputError(
                f"Standard LP conversion changed coefficients for constraint {name!r}"
            )
        for variable, coefficient in original_row.items():
            if abs(reconstructed_row.get(variable, 0.0) - coefficient) > CONVERSION_TOLERANCE:
                raise DWSolverInputError(
                    f"Standard LP conversion changed coefficients for constraint {name!r}"
                )

    for block in problem.blocks:
        block_name = block.block_id
        expected_rows: list[tuple[tuple[float, ...], str, float]] = []
        for original_idx, name in enumerate(standard.constraint_names):
            if constraint_locations[name] != block_name:
                continue
            row = standard.constraint_coefficients[original_idx]
            vector = tuple(row.get(variable, 0.0) for variable in block.variable_names)
            expected_rows.append(
                (
                    vector,
                    standard.constraint_senses[original_idx],
                    standard.constraint_rhs[original_idx],
                )
            )

        actual_rows = list(
            zip(
                (tuple(row) for row in block.constraints.matrix),
                block.constraints.senses,
                block.constraints.rhs,
                strict=True,
            )
        )
        if len(actual_rows) != len(expected_rows):
            raise DWSolverInputError(
                f"Standard LP conversion changed local constraint count for {block_name!r}"
            )

        unmatched = list(actual_rows)
        for expected_vector, expected_sense, expected_rhs in expected_rows:
            match = next(
                (
                    idx
                    for idx, (actual_vector, actual_sense, actual_rhs) in enumerate(unmatched)
                    if actual_sense == expected_sense
                    and abs(actual_rhs - expected_rhs) <= CONVERSION_TOLERANCE
                    and len(actual_vector) == len(expected_vector)
                    and all(
                        abs(actual_value - expected_value) <= CONVERSION_TOLERANCE
                        for actual_value, expected_value in zip(
                            actual_vector,
                            expected_vector,
                            strict=True,
                        )
                    )
                ),
                None,
            )
            if match is None:
                raise DWSolverInputError(
                    f"Standard LP conversion changed local constraints for {block_name!r}"
                )
            unmatched.pop(match)


def convert_standard_lp_text(text: str, max_blocks: int | None = None) -> ConversionResult:
    """Convert complete CPLEX LP text into a solver-ready block-angular Problem."""
    return _convert_standard_lp(parse_standard_lp_text(text), max_blocks)


def _convert_standard_lp(standard: StandardLP, max_blocks: int | None = None) -> ConversionResult:
    if standard.has_integer_domains:
        raise DWSolverInputError("Standard LP: integer/general variable domains are unsupported")

    variable_groups = _choose_blocks(standard, max_blocks)
    variable_blocks = {
        variable: f"block_{block_idx}"
        for block_idx, variables in enumerate(variable_groups)
        for variable in variables
    }

    constraint_locations: dict[str, str] = {}
    master_names: list[str] = []
    master_senses: list[str] = []
    master_rhs: list[float] = []

    local_constraints: dict[str, list[tuple[list[float], str, float]]] = {
        f"block_{idx}": [] for idx in range(len(variable_groups))
    }

    for name, sense, rhs, row in zip(
        standard.constraint_names,
        standard.constraint_senses,
        standard.constraint_rhs,
        standard.constraint_coefficients,
        strict=True,
    ):
        owners = {variable_blocks[variable] for variable in row if variable in variable_blocks}
        if len(row) == 0:
            raise DWSolverInputError(f"Malformed standard LP constraint {name!r}: no variables")
        if len(owners) > 1:
            constraint_locations[name] = "master"
            master_names.append(name)
            master_senses.append(sense)
            master_rhs.append(rhs)
        elif len(owners) == 1:
            owner = next(iter(owners))
            constraint_locations[name] = owner
            owner_idx = int(owner.split("_")[1])
            local_constraints[owner].append(
                (
                    [row.get(variable, 0.0) for variable in variable_groups[owner_idx]],
                    sense,
                    rhs,
                )
            )
        else:
            raise DWSolverInputError(
                f"Malformed standard LP constraint {name!r}: "
                "variable ownership could not be determined"
            )

    effective_bounds = _tighten_bounds_from_master(standard, master_names)
    blocks: list[Block] = []
    for block_idx, variables in enumerate(variable_groups):
        block_id = f"block_{block_idx}"
        objective_sign = -1.0 if standard.maximize else 1.0
        objective = [
            standard.objective.get(variable, 0.0) * objective_sign for variable in variables
        ]
        has_objective_constant = (
            block_idx == 0 and abs(standard.objective_constant) > CONVERSION_ZERO_TOLERANCE
        )
        if has_objective_constant:
            objective.append(standard.objective_constant * objective_sign)
        bounds = [
            Bounds(
                lower=effective_bounds[variable][0],
                upper=effective_bounds[variable][1],
            )
            for variable in variables
        ]

        if has_objective_constant:
            variables = [*variables, "__objective_constant__"]
            bounds.append(Bounds(lower=1.0, upper=1.0))

        local_rows = local_constraints[block_id]
        matrix = [row for row, _, _ in local_rows]
        if matrix and len(variables) > len(matrix[0]):
            matrix = [row + [0.0] for row in matrix]
        constraint_rhs = [row_rhs for _, _, row_rhs in local_rows]
        senses = [row_sense for _, row_sense, _ in local_rows]

        linking_rows: list[int] = []
        linking_cols: list[int] = []
        linking_values: list[float] = []
        for master_idx, master_name in enumerate(master_names):
            row = standard.constraint_coefficients[standard.constraint_names.index(master_name)]
            for col_idx, variable in enumerate(variables):
                coefficient = row.get(variable, 0.0)
                if coefficient != 0.0:
                    linking_rows.append(master_idx)
                    linking_cols.append(col_idx)
                    linking_values.append(coefficient)

        blocks.append(
            Block(
                block_id=block_id,
                variable_names=variables,
                objective=objective,
                bounds=bounds,
                constraints=BlockConstraints(
                    matrix=matrix,
                    rhs=constraint_rhs,
                    senses=senses,
                ),
                linking_columns=LinkingColumns(
                    rows=linking_rows,
                    cols=linking_cols,
                    values=linking_values,
                ),
            )
        )

    problem = Problem(
        metadata={"objective_sense": "maximize" if standard.maximize else "minimize"},
        master=Master(
            constraint_names=master_names,
            rhs=master_rhs,
            senses=master_senses,
        ),
        blocks=blocks,
    )

    _validate_round_trip(standard, problem, constraint_locations)

    total_nonzero = sum(
        1
        for row in standard.constraint_coefficients
        for coefficient in row.values()
        if coefficient != 0.0
    )
    coupling_nonzero = sum(
        sum(1 for coefficient in row.values() if coefficient != 0.0)
        for name, row in zip(
            standard.constraint_names,
            standard.constraint_coefficients,
            strict=True,
        )
        if constraint_locations[name] == "master"
    )
    coupling_density = (coupling_nonzero / total_nonzero) if total_nonzero else 0.0

    block_count = len(blocks)
    coupling_ratio = len(master_names) / max(1, len(standard.constraint_names))
    quality: Literal["useful", "dense", "no-benefit"]
    if coupling_ratio >= 0.75:
        quality = "dense"
    elif block_count <= 1:
        quality = "no-benefit"
    else:
        quality = "useful"

    report = ConversionReport(
        block_count=block_count,
        block_sizes={block.block_id: len(block.variable_names) for block in blocks},
        coupling_constraint_count=len(master_names),
        coupling_density=coupling_density,
        quality=quality,
    )
    mapping = ConversionMapping(
        variable_blocks=variable_blocks,
        constraint_locations=constraint_locations,
    )
    return ConversionResult(problem=problem, mapping=mapping, report=report)


def convert_standard_lp(path: str | Path, max_blocks: int | None = None) -> ConversionResult:
    """Read a standard CPLEX LP file and convert it deterministically."""
    lp_path = Path(path)
    try:
        text = lp_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise DWSolverInputError(f"Standard LP file not found: {lp_path}") from exc
    except OSError as exc:
        raise DWSolverInputError(f"Error reading standard LP file {lp_path}: {exc}") from exc
    return convert_standard_lp_text(text, max_blocks=max_blocks)
