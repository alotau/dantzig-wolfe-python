# Tasks: External Model Performance Benchmarks

**Input**: Design documents from `/specs/009-external-model-benchmarks/`
**Prerequisites**: plan.md (required), spec.md (required), research.md

**Tests**: Constitution III requires test-first development. Every implementation phase has red tests before implementation.

**Organization**: Tasks are grouped by user story to preserve independently testable increments.

## Format: `- [ ] T### [P?] [US?] [Plan:X.Y] Description with exact file path`

### Phase 1: Setup

- [X] T001 [Plan:1.1] Create `src/dwsolver/benchmarks/` package scaffold and benchmark fixture directory in `tests/benchmarks/fixtures/external_models/`
- [X] T002 [P] [Plan:1.1] Add failing manifest/model/report contract, privacy, and unsupported-platform tests in `tests/benchmarks/test_external_models.py`
- [X] T003 [P] [Plan:4.1] Add failing baseline, compatibility-field, added/missing, and threshold tests in `tests/benchmarks/test_external_model_compare.py`
- [X] T004 [P] [Plan:3.1] Add a small committed LP fixture and YAML manifest under `tests/benchmarks/fixtures/external_models/`

- [X] T005 [P] [Plan:2.1,3.1] Add failing isolated-worker, OOM/signal/interruption, timeout, partial-repetition, and peak-RSS tests in `tests/benchmarks/test_external_models.py`
- [X] T006 [P] [Plan:3.1] Add failing per-model failure-isolation, fail-fast, repetition aggregation, dimensions, and fingerprint tests in `tests/benchmarks/test_external_models.py`
- [X] T007 [P] [Plan:5.1] Add failing CLI run/compare, existing-CLI regression, output-collision, and no-manifest tests in `tests/unit/test_cli.py`

### Phase 2: Foundational

- [X] T008 [Plan:1.1] Add PyYAML runtime dependency in `pyproject.toml` and update the lockfile
- [X] T009 [Plan:1.1] Implement frozen manifest, repetition, aggregate, run, outcome, environment, and comparison models in `src/dwsolver/benchmarks/models.py`
- [X] T010 [Plan:1.1] Implement YAML manifest loading, exact compatibility fields, duplicate-ID validation, relative path resolution, and terminal-only local path display in `src/dwsolver/benchmarks/manifest.py`
- [X] T011 [Plan:3.1] Implement SHA-256 model fingerprinting and JSON/text serialization in `src/dwsolver/benchmarks/runner.py`
- [X] T012 [Plan:2.1] Implement isolated worker protocol, timeout/signal/non-zero termination normalization, and partial-result transport in `src/dwsolver/benchmarks/worker.py`
- [X] T013 [Plan:2.1] Implement worker phase timing, peak RSS capture, Linux/macOS platform checks, and solver-status preservation in `src/dwsolver/benchmarks/worker.py`

**Checkpoint:** Validated contracts, isolation, privacy, worker-failure, and compatibility tests are all red before foundational implementation and green after it.

### Phase 3: User Story 1 - Run External Models (P1)

- [X] T014 [P] [US1] [Plan:2.1,3.1] Add failing one-model end-to-end worker/run test in `tests/benchmarks/test_external_models.py`
- [X] T015 [P] [US1] [Plan:3.1] Add failing min/median/max/mean aggregation and incomplete-repetition classification tests in `tests/benchmarks/test_external_models.py`
- [X] T016 [US1] [Plan:3.1] Implement ordered manifest execution, repetition aggregation, continue-on-error, and fail-fast behavior in `src/dwsolver/benchmarks/runner.py`
- [X] T017 [US1] [Plan:3.1] Implement redacted JSON and text report writing in `src/dwsolver/benchmarks/runner.py`
- [X] T018 [US1] [Plan:3.1] Export `run_external_model_benchmarks` and public models from `src/dwsolver/benchmarks/__init__.py`

**Checkpoint:** P1 tests are red before implementation and green for complete, failed, and incomplete isolated model runs.

### Phase 4: User Story 2 - Compare Runs (P2)

- [X] T019 [P] [US2] [Plan:4.1] Add failing matching/added/missing/improved/regressed/unchanged comparison tests in `tests/benchmarks/test_external_model_compare.py`
- [X] T020 [P] [US2] [Plan:4.1] Add failing absolute/relative threshold, fingerprint mismatch, environment incompatibility, and override tests in `tests/benchmarks/test_external_model_compare.py`
- [X] T021 [US2] [Plan:4.1] Implement stable-ID/fingerprint comparison and delta classification in `src/dwsolver/benchmarks/compare.py`
- [X] T022 [US2] [Plan:4.1] Implement threshold exit status, exact environment compatibility fields, override policy, and JSON/text comparison reports in `src/dwsolver/benchmarks/compare.py`
- [X] T023 [US2] [Plan:5.1] Export `compare_benchmark_runs` from `src/dwsolver/benchmarks/__init__.py`

**Checkpoint:** Baseline/current comparison is deterministic, compatibility-aware, privacy-safe, and correctly names threshold regressions.

### Phase 5: User Story 3 - CLI and Opt-In CI Use (P3)

- [X] T024 [P] [US3] [Plan:5.1] Add failing CLI run/compare and opt-in/no-manifest execution tests in `tests/unit/test_cli.py` and `tests/benchmarks/test_external_models.py`
- [X] T025 [US3] [Plan:5.1] Add benchmark run and compare subcommands/options to `src/dwsolver/cli.py`
- [X] T026 [US3] [Plan:5.1] Add environment-based manifest selection, unsupported-platform outcome, and no-manifest skipped outcome to `src/dwsolver/benchmarks/runner.py`
- [X] T027 [US3] [Plan:5.1] Validate output paths and prevent partial/overwriting artifacts before worker execution in `src/dwsolver/cli.py`
- [X] T028 [US3] [Plan:5.1] Run existing flat `dwsolver FILES...`, JSON, and manual CPLEX regressions to preserve backward compatibility in `tests/unit/test_cli.py`

**Checkpoint:** Local and CI users can invoke run/compare through library or CLI; normal CLI and no-manifest behavior remain unchanged.

### Phase 6: Polish and Cross-Cutting Concerns

- [X] T029 [P] [Plan:6.1] Document YAML schema, local path privacy, Linux/macOS RSS semantics, repetitions, worker startup/total timing, comparison, and CI provisioning in `README.md` and `specs/009-external-model-benchmarks/quickstart.md`
- [X] T030 [Plan:6.1] Add privacy leakage and cross-platform environment-metadata assertions in `tests/benchmarks/test_external_models.py`
- [X] T031 [Plan:6.1] Run full unit, BDD, benchmark, Ruff, format, strict mypy, and coverage validation
- [X] T032 [Plan:6.1] Complete independent semantic review of isolation, timing, privacy, compatibility, failure atomicity, output schema, and unsupported-platform behavior

## Dependencies & Execution Order

- Phase 1 establishes failing tests, fixtures, and manifest contracts.
- Phase 2 blocks all user stories and completes worker/manifest primitives.
- P1 (T014-T018) delivers the standalone external-model runner MVP.
- P2 (T019-T023) adds baseline comparison and regression policy.
- P3 (T024-T028) adds CLI and opt-in/no-manifest behavior.
- Phase 6 finalizes privacy, interruption handling, documentation, review, and all quality gates.
- Tasks marked `[P]` can run in parallel when they touch different files and prerequisites are complete.

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1 and Phase 2.
2. Confirm P1 tests fail, then implement T016-T018.
3. Stop and validate isolated end-to-end measurement and per-model failure handling.

### Incremental Delivery

1. Add comparison and thresholds (P2).
2. Add CLI and no-manifest opt-in behavior (P3).
3. Complete privacy, crash handling, documentation, full gates, and independent review.
