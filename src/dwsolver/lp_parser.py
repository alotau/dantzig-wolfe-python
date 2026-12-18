"""CPLEX LP parser for dwsolver.

Internal module — not part of the public ``dwsolver`` API.

Converts CPLEX LP format files into the ``Problem`` data model used by the
solver.  Only the CPLEX LP subset produced by ``alotau/dwsolver``-style files
is supported (``Minimize``/``Maximize``, ``Subject To``, ``Bounds``,
``Generals``/``Binary``, ``End``; backslash line comments; block comments).
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from pydantic import ValidationError

from dwsolver.models import (
    Block,
    BlockConstraints,
    Bounds,
    DWSolverInputError,
    LinkingColumns,
    Master,
    Problem,
)

# ---------------------------------------------------------------------------
# Regex constants
# ---------------------------------------------------------------------------

# CPLEX LP variable name: starts with letter or underscore; may contain
# letters, digits, underscores, dots, parentheses, and commas.  This covers
# the four_sea convention ``w(AC8_7,SEA,199)`` as well as ordinary names.
_VARNAME = r"[a-zA-Z_][a-zA-Z0-9_.,()]*"
_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"

# Match an optional ±coefficient then a variable name.
# Examples:  "- 2 x1"  "+ y"  "3.5 z"  "w(AC8_7,SEA,199)"
_COEFF_VAR_RE = re.compile(r"([+-]?\s*(?:" + _NUMBER + r")?\s*)(" + _VARNAME + r")")

# Block comment delimiters:  \* ... *\  (used for "constant term = N")
_BLOCK_COMMENT_RE = re.compile(r"\\\*.*?\*\\", re.DOTALL)

# Objective constant term inside a block comment.
_OBJ_CONST_RE = re.compile(r"\\\*\s*constant\s+term\s*=\s*(-?" + _NUMBER + r")\s*\*\\")

# Section headers (case-insensitive; leading whitespace permitted).
_HDR_RE = re.compile(
    r"^[ \t]*(Minimize|Maximize|Subject\s+To|Bounds|Generals|General|Gen"
    r"|Binaries|Binary|Bins|Bin|Integers|Integer|End)\b",
    re.IGNORECASE | re.MULTILINE,
)

# Map raw (lower-cased) section keywords to canonical keys.
_SECTION_KEY_MAP: dict[str, str] = {
    "minimize": "minimize",
    "maximize": "maximize",
    "bounds": "bounds",
    "generals": "generals",
    "general": "generals",
    "gen": "generals",
    "binary": "generals",
    "binaries": "generals",
    "bin": "generals",
    "bins": "generals",
    "integers": "generals",
    "integer": "generals",
    "end": "end",
}

# Bounds line patterns — try in this order to avoid partial double-bound matches.
_DOUBLE_BOUND_RE = re.compile(
    r"(-?" + _NUMBER + r")\s*<=\s*(" + _VARNAME + r")\s*<=\s*(-?" + _NUMBER + r")"
)
_FREE_VAR_RE = re.compile(r"(" + _VARNAME + r")\s+free", re.IGNORECASE)
_LOWER_BOUND_RE = re.compile(r"(" + _VARNAME + r")\s*>=\s*(-?" + _NUMBER + r")")
_UPPER_BOUND_RE = re.compile(r"(" + _VARNAME + r")\s*<=\s*(-?" + _NUMBER + r")")

# ---------------------------------------------------------------------------
# Intermediate dataclasses  (internal — not exported)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class MasterLP:
    """Parsed representation of a master CPLEX LP file."""

    constraint_names: list[str]
    rhs: list[float]
    senses: list[str]
    objective: dict[str, float]
    row_coefficients: list[dict[str, float]]
    obj_constant: float


@dataclasses.dataclass(frozen=True)
class SubproblemLP:
    """Parsed representation of one subproblem CPLEX LP file."""

    block_id: str
    variable_names: list[str]
    bounds: list[tuple[float, float | None]]
    objective: dict[str, float]
    constraints_matrix: list[list[float]]
    constraints_rhs: list[float]
    constraints_senses: list[str]
    constraints_names: list[str]


@dataclasses.dataclass(frozen=True)
class LinkingSpec:
    """Sparse COO encoding of the linking matrix D_i."""

    rows: list[int]
    cols: list[int]
    values: list[float]


@dataclasses.dataclass(frozen=True)
class StandardLP:
    """Parsed representation of one complete standard CPLEX LP file."""

    variable_names: list[str]
    objective: dict[str, float]
    bounds: dict[str, tuple[float, float | None]]
    constraint_names: list[str]
    constraint_senses: list[str]
    constraint_rhs: list[float]
    constraint_coefficients: list[dict[str, float]]
    maximize: bool
    objective_constant: float
    has_integer_domains: bool

    @property
    def constraints(self) -> list[dict[str, float]]:
        """Expose parsed constraints as coefficient dictionaries for tests and clients."""
        return self.constraint_coefficients


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _parse_coeff(raw: str) -> float:
    """Convert a raw coefficient token string to a float.

    Examples: ``""`` → 1.0,  ``"+"`` → 1.0,  ``"-"`` → −1.0,
    ``"- 2"`` → −2.0,  ``"2.5"`` → 2.5.
    """
    s = raw.strip().replace(" ", "")
    if s in ("", "+"):
        return 1.0
    if s == "-":
        return -1.0
    return float(s)


def _clean_text(text: str) -> str:
    """Remove block comments and backslash line comments from CPLEX LP text."""
    # Remove \* ... *\ block comments first (constant term already extracted).
    text = _BLOCK_COMMENT_RE.sub("", text)
    # Remove lines that start with a backslash comment marker.
    lines = [line for line in text.splitlines() if not line.strip().startswith("\\")]
    return "\n".join(lines)


def _split_sections(text: str) -> dict[str, str]:
    """Split cleaned CPLEX LP text into ``{canonical_key: body_text}`` mapping.

    Keys: ``"minimize"``, ``"maximize"``, ``"subject_to"``, ``"bounds"``,
    ``"generals"``, ``"end"``.
    """
    result: dict[str, str] = {}
    matches = list(_HDR_RE.finditer(text))
    for i, m in enumerate(matches):
        kw = m.group(1).strip().lower()
        # Normalize "subject to" / "subject\tto" etc.
        key = "subject_to" if kw.startswith("subject") else _SECTION_KEY_MAP.get(kw, kw)
        body_start = m.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        result[key] = text[body_start:body_end]
    return result


def _parse_linear_expression(text: str, context: str) -> tuple[dict[str, float], float]:
    """Parse a complete signed linear expression, rejecting unconsumed tokens."""
    coeffs: dict[str, float] = {}
    constant = 0.0
    pos = 0
    first = True
    term_re = re.compile(
        r"(?P<sign>[+-]?)\s*(?:(?P<number>" + _NUMBER + r")(?![eE])\s*)?"
        r"(?P<variable>" + _VARNAME + r")|(?P<constant_sign>[+-]?)\s*(?P<constant>" + _NUMBER + r")"
    )
    stripped = text.strip()
    while pos < len(stripped):
        whitespace = re.match(r"\s*", stripped[pos:])
        assert whitespace is not None
        pos += whitespace.end()
        if pos >= len(stripped):
            break
        match = term_re.match(stripped, pos)
        if match is None:
            raise DWSolverInputError(
                f"Malformed {context}: unsupported or unconsumed token at {stripped[pos:]!r}"
            )
        sign = match.group("sign") if match.group("variable") else match.group("constant_sign")
        if not first and not sign:
            raise DWSolverInputError(
                f"Malformed {context}: missing operator before {match.group(0)!r}"
            )
        sign_value = 1.0 if not sign else -1.0 if sign == "-" else 1.0
        variable = match.group("variable")
        if variable is not None:
            coefficient = float(match.group("number") or 1.0) * sign_value
            coeffs[variable] = coeffs.get(variable, 0.0) + coefficient
        else:
            constant += float(match.group("constant")) * sign_value
        pos = match.end()
        first = False
    return coeffs, constant


def _parse_obj_section(text: str, negate: bool) -> tuple[dict[str, float], float]:
    """Parse objective coefficients and its literal constant."""
    clean = text.strip()
    label_m = re.match(r"^(" + _VARNAME + r")\s*:", clean)
    if label_m:
        clean = clean[label_m.end() :]
    objective, constant = _parse_linear_expression(clean, "objective expression")
    if negate:
        objective = {name: -coefficient for name, coefficient in objective.items()}
        constant = -constant
    return objective, constant


def _split_constraint_blocks(section_text: str) -> list[str]:
    """Split named constraints, rejecting unnamed rows instead of discarding them."""
    label_re = re.compile(r"(?m)^[ \t]*(" + _VARNAME + r")[ \t]*:")
    matches = list(label_re.finditer(section_text))
    if not matches:
        if section_text.strip():
            raise DWSolverInputError("Malformed constraint row: constraint name is required")
        return []
    if section_text[: matches[0].start()].strip():
        raise DWSolverInputError("Malformed constraint row: constraint name is required")

    blocks: list[str] = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(section_text)
        blocks.append(section_text[match.start() : end].strip())
    return blocks


def _parse_constraint(block: str) -> tuple[str, str, float, dict[str, float]]:
    """Parse one named constraint, including constant-on-left forms."""
    name_m = re.match(r"^[ \t]*(" + _VARNAME + r")[ \t]*:", block)
    if name_m is None:
        raise DWSolverInputError("Malformed constraint row: constraint name is required")
    name = name_m.group(1)
    body = block[name_m.end() :].strip().replace("\n", " ")
    operators = list(re.finditer(r"<=|>=|=|<|>", body))
    if len(operators) != 1 or operators[0].group(0) not in {"<=", ">=", "="}:
        raise DWSolverInputError(
            f"Malformed constraint {name!r}: expected exactly one of <=, >=, ="
        )

    operator_match = operators[0]
    sense = operator_match.group(0)
    left, left_constant = _parse_linear_expression(
        body[: operator_match.start()], f"constraint {name!r}"
    )
    right, right_constant = _parse_linear_expression(
        body[operator_match.end() :], f"constraint {name!r}"
    )
    if left and right:
        raise DWSolverInputError(f"Malformed constraint {name!r}: RHS must be a constant")
    if not left and not right:
        raise DWSolverInputError(f"Malformed constraint {name!r}: no variables")
    if right:
        rhs = left_constant - right_constant
        left = right
        sense = {"<=": ">=", ">=": "<=", "=": "="}[sense]
    else:
        rhs = right_constant - left_constant
    return name, sense, rhs, left


def _parse_master_constraints(
    section_text: str,
) -> tuple[list[str], list[str], list[float], list[dict[str, float]]]:
    """Parse master coupling constraints into sparse-dict rows.

    Returns ``(names, senses, rhs, row_coefficients)``.
    """
    names: list[str] = []
    senses: list[str] = []
    rhs: list[float] = []
    row_coefficients: list[dict[str, float]] = []

    for block in _split_constraint_blocks(section_text):
        name, sense, rhs_value, row = _parse_constraint(block)
        names.append(name)
        senses.append(sense)
        rhs.append(rhs_value)
        row_coefficients.append(row)

    return names, senses, rhs, row_coefficients


def _parse_subproblem_constraints(
    section_text: str, var_names: list[str]
) -> tuple[list[str], list[str], list[float], list[list[float]]]:
    """Parse subproblem constraints into a dense matrix.

    Only variables in ``var_names`` are recorded; other variables appearing in
    the expression (e.g. variables belonging to other blocks in cross-block
    constraints) are silently skipped.

    Returns ``(names, senses, rhs, dense_matrix)``.
    """
    var_index = {name: i for i, name in enumerate(var_names)}
    n_vars = len(var_names)

    names: list[str] = []
    senses: list[str] = []
    rhs: list[float] = []
    matrix: list[list[float]] = []

    for block in _split_constraint_blocks(section_text):
        name, sense, rhs_value, coefficients = _parse_constraint(block)
        row = [0.0] * n_vars
        for variable, coefficient in coefficients.items():
            if variable in var_index:
                row[var_index[variable]] += coefficient

        names.append(name)
        senses.append(sense)
        rhs.append(rhs_value)
        matrix.append(row)

    return names, senses, rhs, matrix


def _parse_bounds_section(
    section_text: str,
) -> tuple[list[str], list[tuple[float, float | None]]]:
    """Parse and accumulate bounds, retaining first-occurrence variable order."""
    var_names: list[str] = []
    bounds_by_name: dict[str, tuple[float, float | None]] = {}

    def update(variable: str, lower: float | None = None, upper: float | None = None) -> None:
        if variable not in bounds_by_name:
            var_names.append(variable)
            bounds_by_name[variable] = (0.0, None)
        current_lower, current_upper = bounds_by_name[variable]
        if lower is not None:
            current_lower = max(current_lower, lower)
        if upper is not None:
            current_upper = upper if current_upper is None else min(current_upper, upper)
        if current_upper is not None and current_lower > current_upper:
            raise DWSolverInputError(
                f"Malformed bound for {variable!r}: lower ({current_lower}) exceeds "
                f"upper ({current_upper})"
            )
        bounds_by_name[variable] = (current_lower, current_upper)

    for line in section_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        double = re.fullmatch(
            r"(-?" + _NUMBER + r")\s*<=\s*(" + _VARNAME + r")\s*<=\s*(-?" + _NUMBER + r")",
            stripped,
        )
        if double:
            update(double.group(2), float(double.group(1)), float(double.group(3)))
            continue
        free = re.fullmatch(r"(" + _VARNAME + r")\s+free", stripped, re.IGNORECASE)
        if free:
            variable = free.group(1)
            if variable not in bounds_by_name:
                var_names.append(variable)
            bounds_by_name[variable] = (float("-inf"), None)
            continue
        fixed = re.fullmatch(r"(" + _VARNAME + r")\s*=\s*(-?" + _NUMBER + r")", stripped)
        if fixed:
            value = float(fixed.group(2))
            update(fixed.group(1), value, value)
            continue
        lower = re.fullmatch(r"(" + _VARNAME + r")\s*>=\s*(-?" + _NUMBER + r")", stripped)
        if lower:
            update(lower.group(1), lower=float(lower.group(2)))
            continue
        reverse_lower = re.fullmatch(r"(-?" + _NUMBER + r")\s*<=\s*(" + _VARNAME + r")", stripped)
        if reverse_lower:
            update(reverse_lower.group(2), lower=float(reverse_lower.group(1)))
            continue
        upper = re.fullmatch(r"(" + _VARNAME + r")\s*<=\s*(-?" + _NUMBER + r")", stripped)
        if upper:
            update(upper.group(1), upper=float(upper.group(2)))
            continue
        reverse_upper = re.fullmatch(r"(-?" + _NUMBER + r")\s*>=\s*(" + _VARNAME + r")", stripped)
        if reverse_upper:
            update(reverse_upper.group(2), upper=float(reverse_upper.group(1)))
            continue
        raise DWSolverInputError(f"Malformed bound expression {stripped!r}")

    return var_names, [bounds_by_name[name] for name in var_names]


# ---------------------------------------------------------------------------
# Public parse functions
# ---------------------------------------------------------------------------


def parse_master(text: str) -> MasterLP:
    """Parse the text of a master CPLEX LP file.

    Args:
        text: Full UTF-8 text of the master ``.lp`` or ``.cplex`` file.

    Returns:
        :class:`MasterLP` dataclass.

    Raises:
        DWSolverInputError: If no ``Subject To`` section is found, or the
            section contains no coupling constraints.
    """
    # Extract objective constant from raw text before comment removal.
    const_m = _OBJ_CONST_RE.search(text)
    obj_constant = float(const_m.group(1)) if const_m else 0.0

    clean = _clean_text(text)
    sections = _split_sections(clean)

    # Parse objective direction, coefficients, and literal constant.
    if "maximize" in sections:
        objective, literal_constant = _parse_obj_section(sections["maximize"], negate=True)
    else:
        objective, literal_constant = _parse_obj_section(sections.get("minimize", ""), negate=False)
    obj_constant += literal_constant

    # Validate Subject To section presence.
    if "subject_to" not in sections:
        raise DWSolverInputError(
            "Master file: no 'Subject To' section found — is this a valid CPLEX LP file?"
        )

    names, senses, rhs, row_coefficients = _parse_master_constraints(sections["subject_to"])

    if not names:
        raise DWSolverInputError(
            "Master file: no coupling constraints found in 'Subject To' section"
        )

    return MasterLP(
        constraint_names=names,
        rhs=rhs,
        senses=senses,
        objective=objective,
        row_coefficients=row_coefficients,
        obj_constant=obj_constant,
    )


def parse_standard_lp_text(text: str) -> StandardLP:
    """Parse one complete CPLEX LP file for automatic block decomposition."""
    const_match = _OBJ_CONST_RE.search(text)
    objective_constant = float(const_match.group(1)) if const_match else 0.0
    clean = _clean_text(text)
    sections = _split_sections(clean)

    maximize = "maximize" in sections
    objective, literal_constant = _parse_obj_section(
        sections["maximize"] if maximize else sections.get("minimize", ""),
        negate=False,
    )
    objective_constant += literal_constant

    if "subject_to" not in sections:
        raise DWSolverInputError("Standard LP: no 'Subject To' section found")

    names, senses, rhs, coefficients = _parse_master_constraints(sections["subject_to"])
    constraint_blocks = _split_constraint_blocks(sections["subject_to"])
    if len(names) != len(constraint_blocks):
        raise DWSolverInputError(
            "Malformed standard LP: every constraint must have a name, sense, and RHS"
        )

    var_names: list[str] = []
    seen: set[str] = set()

    def add_names(names_to_add: list[str]) -> None:
        for name in names_to_add:
            if name not in seen:
                seen.add(name)
                var_names.append(name)

    add_names(list(objective.keys()))
    for row in coefficients:
        add_names(list(row.keys()))

    bound_names: list[str] = []
    bound_values: list[tuple[float, float | None]] = []
    if "bounds" in sections:
        bound_names, bound_values = _parse_bounds_section(sections["bounds"])
    add_names(bound_names)

    bounds: dict[str, tuple[float, float | None]] = {name: (-0.0, None) for name in var_names}
    for name, bounds_tuple in zip(bound_names, bound_values, strict=True):
        bounds[name] = bounds_tuple

    if not var_names:
        raise DWSolverInputError("Malformed standard LP: no variables found")

    has_integer_domains = "generals" in sections
    return StandardLP(
        variable_names=var_names,
        objective=objective,
        bounds=bounds,
        constraint_names=names,
        constraint_senses=senses,
        constraint_rhs=rhs,
        constraint_coefficients=coefficients,
        maximize=maximize,
        objective_constant=objective_constant,
        has_integer_domains=has_integer_domains,
    )


def parse_subproblem(text: str, block_id: str) -> SubproblemLP:
    """Parse the text of one subproblem CPLEX LP file.

    Args:
        text: Full UTF-8 text of a subproblem ``.lp`` or ``.cplex`` file.
        block_id: Caller-supplied identifier, e.g. ``"block_0"``.

    Returns:
        :class:`SubproblemLP` dataclass.

    Raises:
        DWSolverInputError: If the ``Bounds`` section is absent or declares
            no variables.
    """
    clean = _clean_text(text)
    sections = _split_sections(clean)

    # Validate Bounds section.
    if "bounds" not in sections:
        raise DWSolverInputError(f"Subproblem {block_id!r}: no 'Bounds' section found")

    var_names, bounds_tuples = _parse_bounds_section(sections["bounds"])

    if not var_names:
        raise DWSolverInputError(
            f"Subproblem {block_id!r}: no variables declared in 'Bounds' section"
        )

    # Parse subproblem objective (may be empty / placeholder).
    if "maximize" in sections:
        sub_obj, _ = _parse_obj_section(sections["maximize"], negate=True)
    else:
        sub_obj, _ = _parse_obj_section(sections.get("minimize", ""), negate=False)

    # Parse local constraints (dense matrix over this block's variables only).
    if "subject_to" in sections:
        c_names, c_senses, c_rhs, c_matrix = _parse_subproblem_constraints(
            sections["subject_to"], var_names
        )
    else:
        n_vars = len(var_names)
        c_names, c_senses, c_rhs, c_matrix = [], [], [], []
        _ = n_vars  # unused — empty constraint system is valid

    return SubproblemLP(
        block_id=block_id,
        variable_names=var_names,
        bounds=bounds_tuples,
        objective=sub_obj,
        constraints_matrix=c_matrix,
        constraints_rhs=c_rhs,
        constraints_senses=c_senses,
        constraints_names=c_names,
    )


def infer_linking(master: MasterLP, sub: SubproblemLP) -> LinkingSpec:
    """Build the sparse COO linking matrix for one subproblem.

    Matches variable names from the subproblem's ``Bounds`` section against
    the master's ``Subject To`` constraint expressions.

    Args:
        master: Parsed master.
        sub: Parsed subproblem.

    Returns:
        :class:`LinkingSpec` with COO triplets ``(row_idx, col_idx, coeff)``.
        An empty spec (all lists empty) is valid — the subproblem has no
        variables appearing in the master coupling constraints.
    """
    var_index = {name: i for i, name in enumerate(sub.variable_names)}

    rows: list[int] = []
    cols: list[int] = []
    values: list[float] = []

    for row_idx, row_dict in enumerate(master.row_coefficients):
        for var_name, coeff in row_dict.items():
            if var_name in var_index:
                rows.append(row_idx)
                cols.append(var_index[var_name])
                values.append(coeff)

    return LinkingSpec(rows=rows, cols=cols, values=values)


def resolve_block_objective(master: MasterLP, sub: SubproblemLP) -> list[float]:
    """Determine the objective coefficient list for a block.

    Strategy: master-first, subproblem fallback.

    If the master objective contains any non-zero coefficient for at least one
    variable in this block, use the master objective for the full block
    (missing variables default to 0.0).  This handles the common CPLEX LP
    convention where the master file carries the global objective and the
    subproblem files contain a placeholder or partial objective.

    Otherwise (master has zero coefficients for all block variables), fall back
    to the subproblem's own objective section.

    Args:
        master: Parsed master.
        sub: Parsed subproblem.

    Returns:
        ``list[float]`` of length ``len(sub.variable_names)``.
    """
    master_coeffs = [master.objective.get(v, 0.0) for v in sub.variable_names]
    if any(c != 0.0 for c in master_coeffs):
        return master_coeffs

    # Fallback: use the subproblem's own objective.
    return [sub.objective.get(v, 0.0) for v in sub.variable_names]


def _assemble_problem(master: MasterLP, subs: list[SubproblemLP]) -> Problem:
    """Assemble a validated ``Problem`` from parsed intermediate objects.

    Args:
        master: Parsed master.
        subs: Parsed subproblems in argument order (determines ``block_id``
            assignment and block index).

    Returns:
        Validated :class:`~dwsolver.models.Problem` instance.

    Raises:
        DWSolverInputError: If ``subs`` is empty, if a variable name appears
            in more than one subproblem, if any master coupling-constraint
            variable is not declared in any subproblem ``Bounds`` section, or
            if Pydantic validation fails.
    """
    if not subs:
        raise DWSolverInputError("At least one subproblem file is required for CPLEX LP format")

    # Check for duplicate variable names across blocks.
    all_vars: dict[str, str] = {}  # var_name → block_id
    for sub in subs:
        for var in sub.variable_names:
            if var in all_vars:
                raise DWSolverInputError(
                    f"Variable {var!r} appears in both {all_vars[var]!r} and {sub.block_id!r}"
                )
            all_vars[var] = sub.block_id

    # Check that every master coupling-constraint variable is owned by a block.
    for row_dict in master.row_coefficients:
        for var in row_dict:
            if var not in all_vars:
                raise DWSolverInputError(
                    f"Variable {var!r} appears in master coupling constraints "
                    f"but is not declared in any subproblem Bounds section"
                )

    # Build Block objects.
    blocks: list[Block] = []
    for i, sub in enumerate(subs):
        obj = resolve_block_objective(master, sub)
        linking = infer_linking(master, sub)

        var_names = list(sub.variable_names)
        bounds = [Bounds(lower=lb, upper=ub) for lb, ub in sub.bounds]
        matrix = [list(row) for row in sub.constraints_matrix]

        # Inject objective constant as a pinned dummy variable into block 0.
        if i == 0 and master.obj_constant != 0.0:
            var_names.append("__objective_constant__")
            obj.append(master.obj_constant)
            bounds.append(Bounds(lower=1.0, upper=1.0))
            matrix = [row + [0.0] for row in matrix]

        blocks.append(
            Block(
                block_id=sub.block_id,
                variable_names=var_names,
                objective=obj,
                bounds=bounds,
                constraints=BlockConstraints(
                    matrix=matrix,
                    rhs=list(sub.constraints_rhs),
                    senses=list(sub.constraints_senses),
                ),
                linking_columns=LinkingColumns(
                    rows=linking.rows,
                    cols=linking.cols,
                    values=linking.values,
                ),
            )
        )

    master_model = Master(
        constraint_names=list(master.constraint_names),
        rhs=list(master.rhs),
        senses=list(master.senses),
    )

    try:
        return Problem(master=master_model, blocks=blocks)
    except ValidationError as exc:
        raise DWSolverInputError(f"Problem assembly failed schema validation: {exc}") from exc


def assemble_problem(master: MasterLP, subs: list[SubproblemLP]) -> Problem:
    """Assemble parsed LP data, translating model validation failures to input errors."""
    try:
        return _assemble_problem(master, subs)
    except ValidationError as exc:
        raise DWSolverInputError(f"Problem assembly failed schema validation: {exc}") from exc


def load_problem_from_lp(master_path: Path, subproblem_paths: list[Path]) -> Problem:
    """Load, parse, and assemble a ``Problem`` from CPLEX LP files.

    Args:
        master_path: Path to the master LP file.
        subproblem_paths: Ordered list of subproblem LP file paths.  Position
            determines ``block_id`` (``"block_0"``, ``"block_1"``, …).

    Returns:
        Validated :class:`~dwsolver.models.Problem`.

    Raises:
        DWSolverInputError: For any file I/O, parse, or assembly error.
    """
    # Read master file.
    try:
        master_text = master_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise DWSolverInputError(f"Master file not found: {str(master_path)!r}") from exc
    except OSError as exc:
        raise DWSolverInputError(f"Error reading master file {str(master_path)!r}: {exc}") from exc

    # Read subproblem files.
    sub_texts: list[tuple[str, str]] = []  # (block_id, text)
    for idx, sp in enumerate(subproblem_paths):
        block_id = f"block_{idx}"
        try:
            text = sp.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise DWSolverInputError(f"Subproblem file not found: {str(sp)!r}") from exc
        except OSError as exc:
            raise DWSolverInputError(f"Error reading subproblem file {str(sp)!r}: {exc}") from exc
        sub_texts.append((block_id, text))

    # Parse master and subproblems.
    master = parse_master(master_text)
    subs: list[SubproblemLP] = []
    for block_id, text in sub_texts:
        subs.append(parse_subproblem(text, block_id))

    return assemble_problem(master, subs)
