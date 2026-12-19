# Feature Specification: External Model Performance Benchmarks

**Feature Branch**: `009-external-model-benchmarks`  
**Created**: 2026-12-18  
**Status**: Draft  
**Input**: User description: "Expand testing to benchmark existing external monolithic LP models for runtime and memory usage, using a local-path benchmark manifest. Use the monolithic LP ingestion feature to decompose each model in memory, and make benchmark results comparable across runs without requiring the models to be committed to the repository."

## Clarifications

### Session 2026-12-18

- Q: Which manifest format should be the primary supported format? → A: YAML manifest
- Q: How should benchmark result output handle absolute local model paths? → A: Never persist absolute paths by default
- Q: How should peak memory be measured for the benchmark result? → A: Peak RSS of an isolated worker process
- Q: How should comparisons with different environment metadata be handled? → A: Warn and mark incompatible for strict pass/fail
- Q: How many repetitions should the runner use for stable runtime measurements? → A: User-configured repetitions, default 3
- Q: Which platforms should initial isolated peak-RSS measurement support? → A: Linux and macOS only; unsupported platforms fail clearly

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Run Performance Benchmarks on External Models (Priority: P1)

A maintainer has one or more externally maintained LP models available on their local machine. They provide a manifest naming each model and its local path, then run the benchmark suite. The system ingests each monolithic model, performs automatic decomposition in memory, solves the resulting model, and records wall-clock runtime and peak memory usage without copying the model into the repository.

**Why this priority**: This is the primary capability. It turns real external models into repeatable performance evidence for the solver's new monolithic-LP workflow.

**Independent Test**: Point a manifest at one small local LP model with known expected behavior, run the benchmark command, and verify that a structured result records conversion runtime, solve runtime, total runtime, and peak memory.

**Acceptance Scenarios**:

1. **Given** a valid local manifest containing at least one LP path, **When** the benchmark command runs, **Then** every listed model is ingested, decomposed in memory, solved, and measured independently.
2. **Given** a model is absent, unreadable, malformed, or unsupported, **When** the benchmark is run, **Then** its result records an actionable failure and the run continues to other configured models unless the user requests fail-fast behavior.
3. **Given** a model is solved successfully, **When** benchmark results are written, **Then** the record identifies the model, model dimensions, selected block count, status, runtime phases, and peak memory.
4. **Given** an existing manifest, **When** the benchmark is rerun with the same environment and options, **Then** equivalent output fields and model ordering are produced for comparison.

---

### User Story 2 - Compare Runs and Detect Regressions (Priority: P2)

A maintainer wants to determine whether a code change made external-model performance better or worse. They can save a benchmark baseline, compare a later run against it, and identify statistically meaningful runtime or memory regressions by model.

**Why this priority**: Raw measurements are useful, but regression detection is what makes benchmarks actionable in development and review.

**Independent Test**: Run the same benchmark manifest twice, save one result as a baseline, compare the second result, and verify that matched models and deltas are reported deterministically.

**Acceptance Scenarios**:

1. **Given** baseline and current structured benchmark results containing the same model identifiers, **When** comparison is requested, **Then** per-model runtime and memory deltas are reported in both absolute and relative form.
2. **Given** a configurable regression tolerance, **When** a model exceeds the tolerance, **Then** the comparison exits as a benchmark failure and names the affected model and metric.
3. **Given** a model exists only in one run, **When** comparison is performed, **Then** it is reported as added or missing rather than treated as zero performance.
4. **Given** a metric varies only by a very small amount, **When** the amount is inside tolerance, **Then** no regression is reported.

---

### User Story 3 - Use the Benchmarks in CI or Local Development (Priority: P3)

A contributor can run the performance suite locally with their own model manifest, while CI can run a selected subset when external model files have been provisioned. Benchmark artifacts are machine-readable for automated checks and human-readable for review.

**Why this priority**: The suite must be practical for both developer investigation and repeatable CI use without making proprietary or large external models part of the repository.

**Independent Test**: Run the benchmark command with no configured external models and verify it exits clearly with a skipped/no-models result rather than failing the normal test suite.

**Acceptance Scenarios**:

1. **Given** no external-model manifest is configured, **When** the standard test suite runs, **Then** performance benchmarks are skipped with a clear reason and do not block normal tests.
2. **Given** a manifest is configured through a local path or environment-provided location, **When** the benchmark suite runs, **Then** it consumes the models without copying or committing them to repository content.
3. **Given** a benchmark run completes, **When** results are requested as an artifact, **Then** the system can emit both a machine-readable result and a concise human-readable summary.

---

### Edge Cases

- A manifest entry has a duplicate identifier; the benchmark MUST reject the manifest rather than overwrite one model's result.
- The same local model is listed more than once with different options; each entry MUST remain distinguishable and attributable.
- Paths are relative to the manifest location or absolute; relative paths MUST resolve consistently regardless of the process working directory.
- A model produces infeasible, unbounded, or iteration-limit status; runtime and memory are still recorded, and the solver status is preserved.
- A benchmark worker runs out of memory, times out, exits non-zero, is killed by a signal, or is interrupted; the coordinator MUST terminate remaining work for that entry as needed and record an `incomplete` outcome with a normalized reason without reporting it as successful performance data.
- The external model disappears or changes between runs; the result MUST include a stable content fingerprint to expose changed inputs.
- Runtime noise creates small fluctuations; comparison tolerances MUST prevent trivial changes from being labeled regressions.
- Different machines or Python environments produce non-comparable absolute values; strict compatibility requires matching operating system, architecture, Python version, HiGHS version, CPU model, and solver-options fingerprint. Runs outside that set are warning/incompatible results.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST accept a YAML benchmark manifest containing named external LP model paths and per-model options.
- **FR-002**: The system MUST resolve manifest paths without requiring external model files to be copied into or committed to the repository.
- **FR-003**: The system MUST benchmark the end-to-end monolithic-LP workflow, including file ingestion, in-memory decomposition, and solving.
- **FR-004**: On Linux and macOS, the system MUST run each measured model in an isolated worker for a user-configurable number of repetitions (default 3). It MUST record per-repetition conversion/decomposition, solve, total runtime, and worker peak RSS; aggregate each metric as minimum, median, maximum, and mean; and preserve model dimensions, block count, solver status, and model identifier. Worker startup MUST be excluded from conversion and solve phases, while total runtime MUST include worker startup plus model execution.
- **FR-005**: The system MUST keep each model measurement isolated and supervised so one non-zero exit, timeout, termination signal, or interruption does not erase other model results, unless fail-fast is explicitly requested. Partial repetitions MUST be retained and the model outcome MUST be marked `incomplete` unless every configured repetition succeeds.
- **FR-006**: The system MUST provide structured result output and a concise human-readable summary.
- **FR-007**: The system MUST compute and store a content fingerprint for every benchmarked model and expose whether baseline and current inputs are identical.
- **FR-008**: The system MUST compare baseline and current results by stable model identifier and report added, missing, unchanged, improved, and regressed entries. Strict compatibility requires matching operating system, architecture, Python version, HiGHS version, CPU model, and solver-options fingerprint. Environment-incompatible comparisons MUST be warned and marked unsuitable for strict threshold pass/fail unless the user explicitly overrides compatibility checks.
- **FR-009**: Users MUST be able to configure absolute and relative regression thresholds for runtime and memory metrics.
- **FR-010**: Benchmark comparison MUST fail when a configured regression threshold is exceeded and MUST name the model and metric responsible.
- **FR-011**: Results MUST record environment metadata sufficient to identify meaningful hardware or runtime differences, including operating system, processor architecture, Python version, solver version, and timestamp.
- **FR-012**: External-model benchmarks MUST be opt-in and MUST NOT block the normal unit, BDD, or repository benchmark suites when no manifest is configured. On unsupported platforms, explicit benchmark invocation MUST return a clear unsupported-platform outcome; this MUST remain a skip/no-op unless the external suite was explicitly requested.
- **FR-013**: The system MUST support a library entry point and a command-line entry point for invoking external-model benchmarks and comparisons.
- **FR-014**: The benchmark runner MUST clearly report incomplete, skipped, failed, and successful model outcomes as distinct states.
- **FR-015**: Model contents and absolute paths MUST remain local. Benchmark result artifacts MUST NOT persist absolute model paths. Results MUST use stable model identifiers plus manifest-relative or path-hash metadata. Any local-only debugging view MUST be terminal-only and MUST NOT write resolved paths into JSON, text, logs, or committed artifacts.

### Key Entities

- **Benchmark Manifest**: A local configuration identifying external models, stable names, paths, and optional benchmark options.
- **Model Benchmark Entry**: One model measurement, including input fingerprint, dimensions, options, solver status, timings, memory, and outcome.
- **Benchmark Run**: A collection of model entries plus environment metadata and run-level status.
- **Benchmark Baseline**: A prior run selected for comparison.
- **Comparison Result**: Per-model absolute and relative deltas, compatibility checks, and regression classification.
- **Environment Metadata**: Machine- and software-level attributes needed to interpret performance changes.

## Assumptions

- External models remain outside the repository and are supplied by local path through a manifest selected at benchmark time.
- Models are monolithic CPLEX LP files compatible with the existing standard-LP ingestion feature.
- Runtime means wall-clock elapsed time, measured separately for decomposition and solve phases and for the total workflow.
- Memory means peak resident set size (RSS) of an isolated worker process for one model benchmark, not the shared benchmark coordinator process or Python allocation-only peaks.
- Default regression policy is measurement-only until a user explicitly supplies thresholds or enables CI failure.
- Small benchmark test fixtures may be committed for harness testing, but real external models are not expected to be committed.
- Linux and macOS are the initial supported measurement platforms. Other platforms are reported as unsupported when the external benchmark feature is explicitly invoked.
- Worker startup is excluded from phase timings and included in total timing. Peak RSS is the process peak of the complete worker, including startup.
- Runs on materially different environments are labeled incompatible for strict absolute comparison using the exact compatibility fields in FR-008, though deltas may still be inspected manually and compatibility may be explicitly overridden.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of valid models in a manifest are attempted independently, and a failure in one model does not prevent later models from running unless fail-fast is selected.
- **SC-002**: Every successful model record contains all required per-repetition and min/median/max/mean timing and peak-RSS fields, dimension, repetition-count, status, fingerprint, and environment fields.
- **SC-003**: A benchmark rerun over the same unchanged models produces stable model identifiers, ordering, fingerprints, and result schema in 100% of tested runs.
- **SC-004**: Baseline comparison identifies 100% of added, missing, unchanged, improved, and regressed test cases and reports deltas for runtime and memory.
- **SC-005**: A configured regression threshold causes a non-zero benchmark comparison result for 100% of cases that exceed it and no failure for cases inside tolerance.
- **SC-006**: With no manifest configured, the normal project test suite completes without external-model benchmark failure and records the benchmark suite as skipped or not configured; existing `dwsolver FILES...` behavior remains unchanged.
- **SC-007**: 100% of tested relative-path manifests resolve paths consistently from the manifest location rather than the caller's working directory.
- **SC-008**: No committed benchmark artifact contains external model contents or absolute local model paths by default.
