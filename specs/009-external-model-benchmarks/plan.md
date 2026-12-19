# Implementation Plan: External Model Performance Benchmarks

**Branch**: `009-external-model-benchmarks` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

## Summary

Add an opt-in performance harness for externally located monolithic CPLEX LP models. A validated YAML manifest selects stable model IDs and local paths. Each model repetition runs in an isolated worker, uses the existing `convert_standard_lp*` path in memory, solves the generated `Problem`, and records phase timings, peak RSS, dimensions, status, and input fingerprint. Runs produce JSON and text reports; a comparison command matches baseline/current IDs, checks input/environment compatibility, reports runtime/memory deltas, and can fail on configured thresholds. External model paths and contents remain outside committed artifacts.

## Technical Context

**Language/Version**: Python 3.11+
**Primary Dependencies**: pydantic>=2, click, highspy, PyYAML; standard-library multiprocessing, resource, time, hashlib, platform, importlib.metadata
**Storage**: YAML manifest input; JSON result/comparison artifacts; no external model persistence
**Testing**: pytest, pytest-bdd, pytest-cov, ruff, strict mypy, isolated worker integration tests
**Target Platform**: Linux/macOS for isolated peak-RSS measurement; other platforms return unsupported-platform when explicitly invoked
**Performance Goals**: measure, do not constrain, external model solve time; benchmark overhead MUST be small and phase attribution MUST be explicit
**Constraints**: external models opt-in; no model-content/path leakage; per-model failures isolated; normal tests skip when no manifest exists; reproducible tool versions

## Constitution Check

*GATE: Must pass before implementation and before merge readiness.*

| Principle | Status | Evidence |
|-----------|--------|----------|
| I. Library-First | PASS | Manifest/run/compare APIs live in `dwsolver.benchmarks` without CLI dependencies |
| II. CLI Interface | PASS | Run and compare capabilities exposed through CLI; output paths prevalidated; failures atomic |
| III. Test-First | PASS | Manifest, worker, comparison, privacy, and failure tests are written and confirmed failing before implementation |
| IV. Massively Parallel | PASS | Worker isolation is intentionally measurement-oriented; DW subproblem parallelism remains unchanged |
| V. Numerical Correctness | PASS | Benchmark runs preserve solver status and fingerprint model input; tests use known local fixtures |
| VI. Independent Semantic Review | PASS | Final task requires review of model privacy, timing boundaries, isolation, comparison compatibility, and output semantics |

## Applied Guidelines

- No migration/transformation guideline applies; this is a new Python benchmark subsystem.
- Existing project conventions apply: Pydantic models, Click CLI, strict mypy, Ruff, pytest, and library-first public APIs.
- Runtime-validation principles apply: keep external dependencies opt-in, verify environment prerequisites, persist machine-readable evidence, and record skipped capability state.

## Implementation Steps

### Step 1: Benchmark Manifest and Public Data Models
- **Requirements**: FR-001, FR-002, FR-004, FR-011, FR-014, FR-015
- **Design inputs**: spec clarifications; `research.md` Decisions 1 and 4
- **Description**: Add frozen/validated models for manifest entries, model options, per-repetition samples, aggregate metrics, model outcomes, runs, and environment metadata. Validate duplicate IDs, paths, repetition counts, thresholds, and redacted path output. Resolve relative paths against manifest location.

### Step 2: Isolated Measurement Worker
- **Requirements**: FR-003, FR-004, FR-005, FR-014
- **Design inputs**: existing `Problem.from_standard_lp` and `dwsolver.solve`; research Decisions 2 and 3
- **Description**: Implement an isolated worker entry point that measures ingestion/decomposition, solve, and total wall-clock time, captures peak RSS, preserves solver status, and returns a serializable outcome. Separate coordinator and worker boundaries so one failure cannot corrupt other entries.

### Step 3: Manifest Runner and Report Writer
- **Requirements**: FR-002, FR-005, FR-006, FR-007, FR-011, FR-012, FR-015
- **Design inputs**: Steps 1-2, privacy requirements, existing JSON output conventions
- **Description**: Implement library functions to load a YAML manifest, hash model content, run repetitions in stable manifest order, aggregate samples, collect environment metadata, and emit redacted JSON/text reports. Support fail-fast and continue-on-model-error policies. No external model content or absolute path is copied into output by default.

### Step 4: Baseline Comparison and Regression Policy
- **Requirements**: FR-008, FR-009, FR-010, FR-011, FR-014
- **Design inputs**: Step 1 result schema; research Decision 5
- **Description**: Compare runs by stable ID and fingerprint, classify added/missing/unchanged/improved/regressed models, report absolute and relative timing/RSS deltas, and apply absolute/relative thresholds. Mark environment-incompatible comparisons and prevent strict failure unless explicitly overridden.

### Step 5: Library and CLI Integration
- **Requirements**: FR-006, FR-012, FR-013, FR-014, FR-015
- **Design inputs**: existing `dwsolver.cli:main`, library export conventions, Steps 1-4
- **Description**: Expose `run_external_model_benchmarks`, `compare_benchmark_runs`, and public models. Add CLI benchmark run/compare operations with manifest, output, repetitions, fail-fast, baseline, threshold, and environment-override options. Validate output collisions and writability before starting workers.

### Step 6: Regression and Opt-In Validation
- **Requirements**: FR-001 through FR-015
- **Design inputs**: spec success criteria, existing local LP fixtures, benchmark suite, constitution gates
- **Description**: Add committed small synthetic harness fixtures while keeping real external models out of the repo. Verify no-manifest skip behavior, per-model failure isolation, path privacy, relative path resolution, fingerprints, worker RSS measurements, aggregate metrics, comparisons, and threshold exits. Document manifest examples and CI provisioning behavior.

## Project Structure

```text
specs/009-external-model-benchmarks/
├── spec.md
├── plan.md
├── research.md
├── quickstart.md
└── checkpoints/

src/dwsolver/benchmarks/
├── __init__.py          # public benchmark API
├── models.py            # manifest/run/comparison Pydantic models
├── manifest.py          # YAML loading, path resolution, privacy
├── worker.py            # isolated model repetition and RSS capture
├── runner.py            # orchestration, aggregation, result output
└── compare.py           # baseline comparison and threshold policy

src/dwsolver/
└── cli.py               # benchmark run/compare entry points

tests/benchmarks/
├── test_external_models.py
├── test_external_model_compare.py
└── fixtures/
    └── external_models/
        ├── manifest.yaml
        └── small_model.lp
```

**Structure Decision:** Add one focused `dwsolver.benchmarks` package for public benchmark concerns and extend the existing CLI. Keep external model corpus files out of the repository.

## Testing Strategy

- **appType**: library + CLI performance harness
- **Critical user journeys**:
  1. Run one local manifest and produce per-run/aggregate timing, peak RSS, dimensions, fingerprint, and solver status.
  2. Run multiple entries where one fails and confirm the remaining entries complete.
  3. Compare baseline/current runs and classify unchanged/improved/regressed/added/missing entries.
  4. Trigger a threshold regression and verify non-zero comparison exit with named metric/model.
  5. Run with no manifest and confirm the external suite skips without breaking normal CI.
- **primaryValidationStack**: pytest subprocess/isolation tests, Pydantic schema assertions, Click CliRunner, real small LP solve through highspy, JSON/text artifact assertions, Ruff, strict mypy
- **fallbackMatrix**:
  - `infra-tier`: isolated local worker processes → in-process test double only for narrow worker unit tests. Prerequisite: supported multiprocessing plus RSS measurement. Gap: no process-isolation or OS-RSS fidelity in the unit fallback.
  - `browser-tier`: not applicable to a library/CLI feature.
- **Environment requirements**: Python 3.11+, PyYAML, highspy, multiprocessing; no Docker or browser required. CI external-model job requires separately provisioned local paths.
- **knownGaps**: Peak RSS attribution is process-wide for the isolated worker and platform-specific; exact timings are noisy across machines and are only used for strict pass/fail when environment compatibility is accepted.
- **Test data strategy**: committed small synthetic LP files only for harness behavior; external user/provisioned models are referenced by temporary test manifests; results are written under pytest temporary directories and cleaned automatically.
- **Acceptance criteria**: all required fields present, stable IDs/order/fingerprints, per-model isolation, no absolute path leakage, no-manifest skip, comparison classifications complete, threshold exit semantics correct, and all CI quality gates pass.
- **Validation review expectations**: independently review worker isolation, RSS attribution, phase timing boundaries, path redaction, fingerprint/input compatibility, failure atomicity, and CLI/library parity.

## Task Breakdown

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

## Requirement Mapping

| REQ ID | Description | Plan Items | Implementation Evidence |
|--------|-------------|------------|--------------------------|
| FR-001 | YAML manifest and per-model options | 1.1 | `benchmarks/models.py`, `manifest.py`, tests |
| FR-002 | Local path resolution without copying | 1.1, 3.1 | manifest resolver and privacy tests |
| FR-003 | End-to-end ingest/decompose/solve | 2.1, 3.1 | isolated worker and real LP tests |
| FR-004 | Repetitions, phase timing, RSS, dimensions/status | 2.1, 3.1 | worker samples and aggregate models |
| FR-005 | Per-model isolation and fail-fast | 2.1, 3.1 | process boundary and runner tests |
| FR-006 | Structured and human-readable results | 3.1, 5.1 | JSON/text writers and CLI tests |
| FR-007 | Model content fingerprint | 3.1 | SHA-256 field and comparison tests |
| FR-008 | Baseline delta/classification | 4.1 | compare model and tests |
| FR-009 | Runtime/RSS threshold configuration | 4.1 | threshold fields and policy tests |
| FR-010 | Non-zero threshold regression exit | 4.1, 5.1 | comparison status and CLI tests |
| FR-011 | Environment metadata and compatibility | 1.1, 4.1 | environment model and compatibility warnings |
| FR-012 | Opt-in/no-manifest skip | 3.1, 5.1 | runner skip and CLI/pytest tests |
| FR-013 | Library and CLI entry points | 5.1 | public API and Click commands |
| FR-014 | Distinct success/failure/skipped/incomplete outcomes | 1.1, 2.1, 4.1, 5.1 | outcome enum and tests |
| FR-015 | No model/path leakage by default | 1.1, 3.1, 5.1 | redaction model, artifact privacy tests |

## Complexity Tracking

No constitution violations. Worker-process isolation adds complexity, but it is required to attribute peak RSS and contain failures per model; in-process measurement was rejected because it cannot provide equivalent evidence.
