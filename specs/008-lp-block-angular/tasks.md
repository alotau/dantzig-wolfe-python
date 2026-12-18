# Tasks: Automatic Block-Angular LP Conversion

**Input**: Design documents from `/specs/008-lp-block-angular/`
**Prerequisites**: plan.md (required), spec.md (required), research.md

**Tests**: Constitution III requires test-first development. Tests for each implementation area are listed before their implementation and must be confirmed failing first.

**Organization**: Tasks are grouped by user story so each story can be implemented and validated independently. Full plan-item, requirement, and success-criteria traceability is maintained in `checkpoints/plan-to-tasks.yaml` rather than inline per-task tags.

## Format: `- [ ] T### [P?] [US?] [Plan:X.Y] Description with exact file path`

- **[P]**: Can run in parallel with other `[P]` tasks at the same phase (different files, no dependencies on incomplete tasks)
- **[US1]** / **[US2]** / **[US3]**: User story scope marker — present only on User Story phase tasks (Phases 3-5)
- Setup, Foundational, and Polish phase tasks carry no story label
- All paths are relative to the repository root

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 [Plan:1.1] Write standard-LP parsing, report-contract, shared-variable, dense, and already-decomposed unit tests in tests/unit/test_decomposition.py and tests/unit/test_lp_parser.py, then confirm they fail
- [X] T002 [P] [Plan:1.1] Create separable, dense, shared-variable, malformed, already-decomposed, and max-block fixtures under tests/fixtures/standard_lp/
- [X] T003 [P] [Plan:1.1] Add failing CLI BDD scenarios for single-LP conversion, report output, errors, and format preservation in specs/001-gherkin-bdd-specs/features/cli_usage.feature

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T004 [Plan:1.1] Extend src/dwsolver/lp_parser.py to parse standard CPLEX LP objective, constraints, senses, RHS values, bounds, and domains
- [X] T005 [Plan:1.1] Add frozen result, report, mapping, and quality models with exactly the documented five public report fields in src/dwsolver/models.py
- [X] T006 [P] [Plan:1.1] Export public conversion and report types from src/dwsolver/__init__.py
- [X] T007 [Plan:2.1,4.1] Implement stable graph construction and no-benefit/dense quality thresholds in src/dwsolver/decomposition.py
- [X] T008 [Plan:3.1,4.1] Implement assembly and reverse reconstruction mapping, assigning shared-constraint variables as coupling elements in src/dwsolver/decomposition.py
- [X] T009 [Plan:4.1] Implement round-trip objective, RHS/sense, bound, coefficient, and variable validation in src/dwsolver/decomposition.py

**Checkpoint**: Foundation ready; T001/T003 red tests cover parsing, model shape, shared variables, dense input, and format preservation.

## Phase 3: User Story 1 - Automatic Conversion (P1) 🎯 MVP

**Goal**: Convert a standard LP into a solver-ready block-angular Problem with equivalent objective and variable assignments.

**Independent Test**: Convert a separable fixture through the library API and verify the decomposition solves to the same objective and variable values as direct solving.

- [X] T010 [P] [US1] [Plan:2.1] Write and run failing heuristic tests for block seeding and coupling-density reduction in tests/unit/test_decomposition.py
- [X] T011 [P] [US1] [Plan:3.1,4.1] Write and run failing assembly, shared-variable, single-block, and round-trip tests in tests/unit/test_decomposition.py
- [X] T012 [P] [US1] [Plan:5.1,7.1] Write and run failing library API and direct-solver equivalence tests in tests/unit/test_models.py and tests/unit/test_decomposition.py
- [X] T013 [P] [US1] [Plan:4.1,7.1] Write and run failing infeasible, unbounded, and degenerate standard-LP tests using named reference fixtures and solver statuses in tests/unit/test_decomposition.py
- [X] T014 [US1] [Plan:4.1,7.1] Implement numerical edge-case handling so infeasible, unbounded, and degenerate results are preserved or diagnosed explicitly in src/dwsolver/decomposition.py
- [X] T015 [US1] [Plan:2.1,3.1] Implement deterministic block seeding and iterative coupling-density reduction in src/dwsolver/decomposition.py
- [X] T016 [US1] [Plan:3.1] Assemble Master, BlockConstraints, Block, and sparse LinkingColumns in src/dwsolver/decomposition.py
- [X] T017 [US1] [Plan:5.1] Add Problem.from_standard_lp() and Problem.from_standard_lp_text() in src/dwsolver/models.py
- [X] T018 [P] [US1] [Plan:5.1] Export conversion API and result/report types in src/dwsolver/__init__.py
- [X] T019 [US1] [Plan:7.1] Verify SC-003 direct-solver equivalence and known reference optima within DEFAULT_TOLERANCE in tests/unit/test_decomposition.py

**Checkpoint**: P1 red tests pass, including numerical equivalence, reconstruction fidelity, and numerical edge statuses.

## Phase 4: User Story 2 - Heuristic Controls (P2)

**Goal**: Make decomposition deterministic and support an optional maximum block count.

**Independent Test**: Convert the same fixture repeatedly with identical settings and compare block assignments, report values, and max-block behavior.

- [X] T020 [P] [US2] [Plan:2.1] Write and run failing SC-005 repeated-run determinism tests in tests/unit/test_decomposition.py
- [X] T021 [P] [US2] [Plan:2.1] Write and run failing max-block and impossible-limit diagnostic tests in tests/unit/test_decomposition.py
- [X] T022 [P] [US2] [Plan:2.1] Write and run failing bounded-work tests for the eight-pass and `10 * nnz` candidate-move limits in tests/unit/test_decomposition.py
- [X] T023 [US2] [Plan:2.1] Implement derived default block count from instance structure and size in src/dwsolver/decomposition.py
- [X] T024 [US2] [Plan:2.1] Implement max-block enforcement and actionable impossible-limit diagnostics in src/dwsolver/decomposition.py
- [X] T025 [US2] [Plan:2.1] Implement the bounded deterministic work limit (eight passes, `10 * max(1, nnz)` candidate moves) and bounded-work report/diagnostic in src/dwsolver/decomposition.py

**Checkpoint**: P2 red tests pass; identical inputs are reproducible, block limits are enforced, and work cannot run indefinitely.

## Phase 5: User Story 3 - Report and Diagnostics (P3)

**Goal**: Report useful block statistics and quality, and reject malformed or unsupported conversions clearly.

**Independent Test**: Convert separable and dense fixtures, inspect report fields, and verify unsupported or malformed input produces an actionable error without output mutation.

- [X] T026 [P] [US3] [Plan:4.1] Write and run failing report-contract, dense-LP, no-benefit, and shared-variable report tests in tests/unit/test_decomposition.py
- [X] T027 [P] [US3] [Plan:4.1] Write and run failing SC-006 malformed, unsupported-domain, and reconstruction-failure tests in tests/unit/test_lp_parser.py
- [X] T028 [P] [US3] [Plan:6.1] Write and run failing CLI report, error, and already-decomposed preservation tests in tests/bdd/steps/test_cli_usage.py
- [X] T029 [US3] [Plan:4.1] Implement exactly the five public report fields, the 75%-coupling dense threshold, no-benefit fallback, and shared-variable handling in src/dwsolver/decomposition.py
- [X] T030 [US3] [Plan:6.1] Update format detection and CLI options, preserving existing JSON/manual LP workflows in src/dwsolver/cli.py

**Checkpoint**: P3 red tests pass; users receive the stable report shape or precise diagnostics through library and CLI paths.

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Validate measurable success criteria, backward compatibility, benchmarks, documentation, and all quality gates.

- [X] T031 [P] [Plan:7.1] Add canonical benchmark fixtures covering SC-001 and SC-002 under tests/fixtures/standard_lp/; complete fixture set before benchmark execution
- [X] T032 [Plan:7.1] Add SC-001 and SC-002 assertions: at least 90% useful detection and at least 50% average coupling reduction in tests/unit/test_decomposition.py
- [X] T033 [Plan:7.1] Add SC-004 benchmark assertions for up to 200 constraints and 500 variables within 5 seconds or a bounded-work diagnostic in tests/benchmarks/test_automatic_decomposition.py
- [X] T034 [Plan:7.1] Add SC-008 fixed-report usability assertions for exactly five top-level fields and one useful/dense/no-benefit review case each within 10 seconds in tests/unit/test_decomposition.py
- [X] T035 [Plan:7.1] Add SC-007 already-decomposed preservation and backward-compatibility assertions for manual JSON/master-subproblem APIs in tests/unit/test_models.py and tests/bdd/steps/test_cli_usage.py
- [X] T036 [Plan:7.1] Run benchmark smoke validation after T031 fixture creation in tests/benchmarks/test_automatic_decomposition.py
- [X] T037 [Plan:7.1] Document five-field report, numerical edge behavior, bounded work, thresholds, benchmark limits, and API/CLI usage in README.md and specs/008-lp-block-angular/quickstart.md
- [X] T038 [Plan:7.1] Run coverage, ruff, mypy, unit, BDD, benchmark, numerical-edge, and backward-compatibility quality gates for `pyproject.toml` and `.github/workflows/ci.yml`

**Checkpoint**: Feature is complete, measurable criteria are tested, backward compatible, documented, benchmarked, and passing repository quality gates.

## Dependencies & Execution Order

- Phase 1 establishes failing tests and fixtures.
- Phase 2 depends on Phase 1 and blocks all user stories.
- Phase 3 numerical, heuristic, assembly, and API tests T010-T013 must fail before T014-T019 implementation.
- Phase 4 test tasks T020-T022 must fail before T023-T025 implementation.
- Phase 5 test tasks T026-T028 must fail before T029-T030 implementation.
- T031 fixture creation is a prerequisite for T032-T036 benchmark and success-criteria tasks; T036 benchmark smoke validation strictly follows T031.
- Phase 6 full-gate task T038 depends on T031-T037.

## Parallel Opportunities

- T002 and T003 can run in parallel during Setup.
- T006 is parallelizable with independent foundational model/export work.
- T010-T013 can run in parallel as separate P1 test files once fixtures exist.
- T020-T022 can run in parallel as separate determinism/control/bound tests.
- T026-T028 can run in parallel as separate report, parser, and CLI tests.
- T031 can be prepared in parallel with T037 documentation drafting, but benchmark execution T036 strictly follows T031 and is not marked `[P]`.

## Requirement Traceability (FR)

| REQ ID | Tasks |
|--------|-------|
| FR-001 | T001, T004, T006, T017, T018, T030 |
| FR-002 | T007, T008, T010, T011, T015, T016 |
| FR-003 | T001, T005, T008, T009, T011, T016, T026, T027 |
| FR-004 | T004, T008, T009, T011, T016 |
| FR-005 | T007, T015, T022, T025, T031, T033 |
| FR-006 | T020, T021, T023, T024 |
| FR-007 | T012, T017, T018, T028, T030 |
| FR-008 | T005, T012, T026, T029, T034 |
| FR-009 | T007, T026, T029 |
| FR-010 | T009, T011, T019, T027, T029, T035 |
| FR-011 | T001, T009, T021, T024, T027, T028 |
| FR-012 | T003, T028, T030, T035 |
| FR-013 | T007, T009, T017, T029, T037 |

## Success Criteria Traceability (SC)

| SC ID | Description | Tasks |
|-------|-------------|-------|
| SC-001 | 90% separable detection with ≥2 useful blocks | T031, T032 |
| SC-002 | ≥50% average coupling reduction on benchmarks | T031, T032 |
| SC-003 | Objective/variable equivalence within tolerance | T012, T019 |
| SC-004 | 200×500 benchmark within 5s or bounded-work report | T033, T036 |
| SC-005 | Reproducible repeated-run partitions and reports | T020, T023 |
| SC-006 | Malformed/unsupported input yields actionable diagnostic | T027, T029 |
| SC-007 | Backward-compatible existing workflows | T028, T035 |
| SC-008 | Fixed five-field report usable within 10 seconds | T034 |

## Preserved Design & Numerical Constraints

- **Numerical edge coverage**: infeasible, unbounded, and degenerate standard-LP conversions are covered by T013 (red tests) and T014 (implementation), and re-verified by T019 (SC-003 equivalence).
- **Bounded heuristic work**: at most eight deterministic partition passes and at most `10 * max(1, nnz)` candidate moves are covered by T022 (red tests) and T025 (implementation).
- **Public report shape**: exactly the five fields `block_count`, `block_sizes`, `coupling_constraint_count`, `coupling_density`, `quality` are covered by T005 (model), T026/T029 (report behavior), and T034 (SC-008 usability).
- **Dense threshold**: the 75%-of-constraints-in-master dense classification is covered by T007 (thresholds) and T029 (implementation + report wording).
- **Already-decomposed preservation**: existing JSON and master/subproblem CPLEX inputs bypass standard-LP conversion per T001/T003 (red tests), T028 (CLI red tests), T030 (CLI implementation), and T035 (SC-007 assertions).
