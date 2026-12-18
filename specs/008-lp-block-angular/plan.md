# Implementation Plan: Automatic Block-Angular LP Conversion

**Branch**: `008-lp-block-angular` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `specs/008-lp-block-angular/spec.md`

## Summary

Add automatic conversion of a standard CPLEX LP instance into the existing Dantzig-Wolfe `Problem` model. A deterministic, bounded heuristic will partition the constraint-variable structure; cross-block constraints become the master, and local constraints remain with owned blocks. The implementation will add public library and CLI entry points, preserve existing manual JSON/CPLEX workflows, validate round-trip fidelity, and return a readable decomposition report that does not claim global optimality.

## Technical Context

**Language/Version**: Python 3.11
**Primary Dependencies**: click, pydantic>=2, highspy — existing dependencies only; no graph or LP-partition package
**Storage**: File I/O through `pathlib.Path`; CPLEX LP text as UTF-8; in-memory text API
**Testing**: pytest, pytest-bdd, pytest-cov, ruff, mypy strict
**Target Platform**: macOS / Linux / supported Python 3.11+ environments
**Project Type**: single Python library + `dwsolver` CLI
**Performance Goals**: bounded heuristic work; practical interactive conversion for benchmark-sized LP instances, with benchmark timing reported and no unresolved hangs
**Constraints**: strict mypy, ruff formatting/lint, TDD, backward compatibility, numerical tolerance 1e-6, deterministic output

## Constitution Check

*GATE: Must pass before implementation. Re-check after design review.*

| Principle | Status | Evidence |
|-----------|--------|----------|
| I. Library-First | PASS | `Problem.from_standard_lp()`/text and conversion/report APIs are independent of CLI |
| II. CLI Interface | PASS | Single standard `.lp`/`.cplex` input gains flags and writes the solution/report through existing CLI paths |
| III. Test-First | PASS | Plan requires failing parser, heuristic, round-trip, API, and BDD tests before implementation |
| IV. Massively Parallel | PASS | Conversion is sequential preparation; solver subproblem dispatch remains parallel and unchanged |
| V. Numerical Correctness | PASS | Round-trip validation, reference objective tests, and actionable infeasible/unsupported diagnostics |

**No violations — Complexity Tracking not required.**

## Applied Guidelines

- No migration/transformation guideline skill applies; this is a new algorithmic feature within an existing Python library.
- Repository conventions apply: existing Pydantic models, CPLEX LP subset parser, `DWSolverInputError`, strict mypy, ruff, and pytest.

## Implementation Steps

### Step 1: Standard-LP Parsing and Decomposition Data Models
- **Requirements**: FR-001, FR-003, FR-004, FR-011
- **Design inputs**: `spec.md`, `lp_parser.py`, `models.py`, `research.md` Decision 1 and Decision 5
- **Description**: Add internal dataclasses for a standard LP objective, variable bounds, constraints, and domains. Extend `lp_parser.py` to parse a complete single CPLEX LP file, including objective direction, constraint senses/RHS, bounds, comments, and deterministic variable discovery. Add public decomposition/report dataclasses or Pydantic models as needed. Reject integer, malformed, or ambiguous inputs without silently relaxing domains.

### Step 2: Deterministic Block-Detection Heuristic
- **Requirements**: FR-002, FR-005, FR-006, FR-009, FR-013
- **Design inputs**: `spec.md`, `research.md` Decisions 2 and 4
- **Description**: Implement a bounded, deterministic constraint-variable partition heuristic in `src/dwsolver/decomposition.py`. Derive a default block count from detected components and instance size, support a maximum-block override, seed stable blocks, and iteratively minimize coupling density. Mark `dense`/no-benefit and no-benefit cases without implying a global optimum.

### Step 3: Problem Assembly and Reconstruction Mapping
- **Requirements**: FR-002, FR-003, FR-004, FR-010, FR-012
- **Design inputs**: `models.py`, existing `lp_parser.py`, `research.md` Decision 3
- **Description**: Convert the partition into `Master`, `Block`, `BlockConstraints`, and sparse `LinkingColumns`. Add a reverse conversion/mapping that proves every original constraint and variable is represented. Preserve objective sense/coefficients, RHS/senses, bounds, and names. Keep existing JSON and manual CPLEX assembly paths unchanged.

### Step 4: Round-Trip Validation and Diagnostics
- **Requirements**: FR-003, FR-009, FR-010, FR-011, FR-013
- **Design inputs**: `models.py`, `DWSolverInputError`, `DEFAULT_TOLERANCE`, `research.md` Decision 5
- **Description**: Implement structural and numerical round-trip checks for every variable, constraint, objective coefficient, bound, and sense. Detect missing/unsupported structures and emit actionable `DWSolverInputError` messages. Provide explicit no-useful-decomposition and low-coupling-confidence information in the report.

### Step 5: Library API Integration
- **Requirements**: FR-001, FR-007, FR-008, FR-010, FR-013
- **Design inputs**: existing `Problem.from_file()` and `Problem.from_lp_text()` patterns
- **Description**: Add public `Problem.from_standard_lp()` and `Problem.from_standard_lp_text()` methods plus public decomposition/report access. Return a solver-ready `Problem` and expose block assignments, coupling constraints, coupling density, quality classification, and reconstruction mapping without CLI dependencies.

### Step 6: CLI and Report Integration
- **Requirements**: FR-007, FR-008, FR-011, FR-012
- **Design inputs**: `cli.py`, existing command conventions
- **Description**: Update format detection so a single `.lp`/`.cplex` file enters standard-LP conversion; retain multi-file LP behavior for manual master/subproblem input and JSON as before. Add `--max-blocks` and an optional decomposition-report output mode, keeping solution output and errors on the existing designated output/stderr channels.

### Step 7: Regression, Benchmark, and Documentation Validation
- **Requirements**: FR-005, FR-008, FR-010, FR-012, FR-013
- **Design inputs**: existing canonical fixtures, four_sea references, spec success criteria
- **Description**: Add separable, dense, malformed, repeated-run, and backward-compatibility fixtures; add direct-solver objective comparisons and report assertions. Document API/CLI quickstart behavior and benchmark practical conversion limits. Run all CI quality gates.

## Project Structure

```text
specs/008-lp-block-angular/
├── spec.md
├── plan.md
├── research.md
└── checkpoints/

src/dwsolver/
├── __init__.py          # MODIFY: export conversion/report APIs
├── cli.py               # MODIFY: standard-LP mode and report controls
├── decomposition.py     # NEW: deterministic heuristic, report, mapping
├── lp_parser.py         # MODIFY: standard CPLEX LP parsing
├── models.py            # MODIFY: public API and decomposition models
├── solver.py            # UNCHANGED: consume the assembled Problem
└── subproblem.py        # UNCHANGED

tests/
├── unit/
│   ├── test_decomposition.py  # NEW
│   ├── test_lp_parser.py      # MODIFY
│   └── test_models.py         # MODIFY
├── bdd/
│   └── steps/                 # ADD standard-LP scenarios
└── fixtures/
    └── standard_lp/           # NEW separable/dense/malformed LP fixtures
```

**Structure Decision:** Single-library layout. Add one new algorithm module and extend existing parser/model/CLI modules; do not split the solver or conversion path into separate packages.

## Testing Strategy

- **appType**: library + CLI
- **Critical user journeys**:
  1. Convert a separable standard CPLEX LP and solve it with objective and variable assignments matching direct solving.
  2. Repeat conversion with identical settings and verify identical partition/report.
  3. Convert a dense or no-benefit LP and verify `dense`/`no-benefit` reporting, exact five-field report shape, and shared-variable behavior.
  4. Submit malformed or unsupported LP input and verify an actionable error with no partial output.
  5. Exercise existing JSON and manual master/subproblem workflows to prove backward compatibility.
- **primaryValidationStack**: pytest, pytest-bdd, highspy direct solve, ruff, mypy strict
- **fallbackMatrix**:
  - `infra-tier`: highspy is the primary solver; no external service fallback is planned.
  - `browser-tier`: not applicable to a library/CLI feature.
- **Environment requirements**: Python 3.11+, project dev extras, highspy; no Docker or browser required. Benchmark threshold: 200 constraints / 500 variables within 5 seconds on the CI runner.
- **knownGaps**: The implementation initially validates continuous CPLEX LP syntax; integer/mixed-integer parsing may be detected and rejected rather than relaxed.
- **Test data strategy**: Small named fixtures for separable/dense/malformed/shared-variable/already-decomposed cases; canonical four_sea fixtures for solver regression; temporary files for CLI I/O. Success-criteria fixtures assert SC-001 (90% detection), SC-002 (50% average coupling reduction), SC-004 (5-second benchmark ceiling), and SC-008 (top-level report fields and 10-second review usability).
- **Acceptance criteria**: Tests fail before implementation, pass after implementation; 90% of separable fixtures detect useful two-block-plus decomposition, average coupling is at least 50% lower, 200x500 benchmarks finish within 5 seconds or report a bounded-work limitation, repeated runs are identical, and all quality gates pass.
- **Validation review expectations**: Review the round-trip validator, determinism, report semantics, CLI fallback behavior, and exact objective/variable equivalence.

## Task Breakdown

### Phase 1: Setup (Shared Infrastructure)

- [X] T001 [Plan:1.1] Add failing standard-LP, report-contract, shared-variable, dense, and already-decomposed tests
- [X] T002 [P] [Plan:1.1] Create separable/dense/shared-variable/malformed/already-decomposed fixtures
- [X] T003 [P] [Plan:1.1] Add failing CLI BDD scenarios

### Phase 2: Foundational (Blocking Prerequisites)

- [X] T004 [Plan:1.1] Implement standard CPLEX LP parsing in src/dwsolver/lp_parser.py
- [X] T005 [Plan:1.1] Add five-field report/result/mapping models in src/dwsolver/models.py
- [X] T006 [P] [Plan:1.1] Export public types from src/dwsolver/__init__.py
- [X] T007 [Plan:2.1,4.1] Implement graph and quality classification in src/dwsolver/decomposition.py
- [X] T008 [Plan:3.1,4.1] Implement assembly/reconstruction mapping in src/dwsolver/decomposition.py
- [X] T009 [Plan:4.1] Implement round-trip validation in src/dwsolver/decomposition.py

### Phase 3: User Story 1 (P1)

- [X] T010 [P] [US1] [Plan:2.1] Add failing heuristic tests
- [X] T011 [P] [US1] [Plan:3.1,4.1] Add failing assembly/round-trip tests
- [X] T012 [P] [US1] [Plan:5.1,7.1] Add failing API/direct-solver tests
- [X] T013 [P] [US1] [Plan:4.1,7.1] Add failing infeasible/unbounded/degenerate tests
- [X] T014 [US1] [Plan:4.1,7.1] Implement numerical edge-case handling in src/dwsolver/decomposition.py
- [X] T015 [US1] [Plan:2.1,3.1] Implement heuristic in src/dwsolver/decomposition.py
- [X] T016 [US1] [Plan:3.1] Assemble existing solver models in src/dwsolver/decomposition.py
- [X] T017 [US1] [Plan:5.1] Add standard-LP library APIs in src/dwsolver/models.py
- [X] T018 [P] [US1] [Plan:5.1] Export public types in src/dwsolver/__init__.py
- [X] T019 [US1] [Plan:7.1] Verify SC-003 equivalence within DEFAULT_TOLERANCE

### Phase 4: User Story 2 (P2)

- [X] T020 [P] [US2] [Plan:2.1] Add failing SC-005 determinism tests
- [X] T021 [P] [US2] [Plan:2.1] Add failing max-block tests
- [X] T022 [P] [US2] [Plan:2.1] Add failing bounded-work tests
- [X] T023 [US2] [Plan:2.1] Implement default block count
- [X] T024 [US2] [Plan:2.1] Implement max-block limits
- [X] T025 [US2] [Plan:2.1] Implement bounded work in src/dwsolver/decomposition.py

### Phase 5: User Story 3 (P3)

- [X] T026 [P] [US3] [Plan:4.1] Add failing report-contract tests
- [X] T027 [P] [US3] [Plan:4.1] Add failing SC-006 parser/diagnostic tests
- [X] T028 [P] [US3] [Plan:6.1] Add failing CLI report/error tests
- [X] T029 [US3] [Plan:4.1] Implement exact five-field report and quality thresholds
- [X] T030 [US3] [Plan:6.1] Implement CLI format/report handling

### Phase 6: Polish & Cross-Cutting Concerns

- [X] T031 [P] [Plan:7.1] Add benchmark fixtures
- [X] T032 [Plan:7.1] Add SC-001/SC-002 assertions
- [X] T033 [Plan:7.1] Add SC-004 benchmark assertions
- [X] T034 [Plan:7.1] Add fixed SC-008 usability assertions
- [X] T035 [Plan:7.1] Add SC-007 backward-compatibility assertions
- [X] T036 [Plan:7.1] Run benchmark smoke validation after T031
- [X] T037 [Plan:7.1] Document behavior and limits
- [X] T038 [Plan:7.1] Run all quality gates

## Requirement Mapping

| REQ ID | Description | Plan Items | Implementation Evidence |
|--------|-------------|------------|--------------------------|
| FR-001 | Accept standard LP without decomposition labels | 1.1, 5.1, 6.1 | `lp_parser.py`, `models.py`, `cli.py` |
| FR-002 | Analyze structure and create block-angular representation | 2.1, 3.1 | `decomposition.py`, `models.py` |
| FR-003 | Represent every constraint/variable or mark coupling elements | 1.1, 3.1, 4.1 | reconstruction mapping and round-trip tests |
| FR-004 | Preserve objective, directions, RHS, and bounds | 1.1, 3.1, 4.1 | parser, assembler, round-trip validator |
| FR-005 | Deterministic bounded heuristic | 2.1, 7.1 | `decomposition.py`, benchmark tests |
| FR-006 | Optional maximum block count | 2.1 | `max_blocks` API/CLI, repeatability tests |
| FR-007 | Library and CLI access plus solution mapping | 5.1, 6.1 | `Problem.from_standard_lp*`, CLI flags |
| FR-008 | Report block and coupling statistics | 5.1, 6.1, 7.1 | decomposition report model/output |
| FR-009 | Report no useful structure | 2.1, 4.1 | quality classification/report tests |
| FR-010 | Validate converted representation against original | 3.1, 4.1, 7.1 | round-trip validator/direct-solver tests |
| FR-011 | Reject malformed/unsupported/non-reconstructable input | 1.1, 4.1, 6.1 | `DWSolverInputError`, CLI stderr diagnostics |
| FR-012 | Preserve existing JSON/manual LP workflows | 3.1, 6.1, 7.1 | backward-compatibility tests |
| FR-013 | Heuristic without global-optimality claims | 2.1, 4.1, 5.1 | report wording, quality classification |
