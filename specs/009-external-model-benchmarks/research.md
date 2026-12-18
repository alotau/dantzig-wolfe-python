# Research: External Model Performance Benchmarks

## Decision 1: Manifest format and validation

**Decision:** Use YAML as the manifest format, parsed and validated into frozen Pydantic models. Relative paths resolve against the manifest file's directory, never the process working directory. Duplicate stable IDs are invalid.

**Rationale:** YAML supports readable local configuration without forcing external model files into the repository. Pydantic provides the same strict validation style used elsewhere in the project.

**Alternatives considered:**
- TOML: concise but less familiar for list-oriented manifests.
- JSON: machine-friendly but noisier for human-authored benchmark configuration.
- Unvalidated dictionaries: simpler but would weaken actionable diagnostics and reproducibility.

## Decision 2: Worker isolation and peak memory

**Decision:** Execute every model repetition in an isolated worker process on Linux or macOS. The worker reports phase timings and peak RSS over its complete process lifetime; worker startup is excluded from phase timings and included in total timing. The coordinator supervises timeout, non-zero exit, signal termination, and interruption, then records a normalized incomplete outcome with any completed repetitions retained.

**Rationale:** Isolated workers prevent one model's memory from contaminating the next measurement, permit per-model failure containment, and provide a practical peak-RSS measurement without adding a tracing profiler dependency.

**Alternatives considered:**
- `tracemalloc`: measures Python allocations, not HiGHS/native RSS.
- Whole-process `resource` peak: cannot attribute peak memory to an individual model after multiple runs.
- Threads: share memory and cannot be attributed or safely terminated independently.
- Windows peak RSS in the initial release: deferred because the selected cross-platform standard-library approach does not provide equivalent process-level evidence; explicit invocation returns an unsupported-platform outcome.

## Decision 3: Timing and aggregation

**Decision:** Record `parse_and_decompose_seconds`, `solve_seconds`, `total_seconds`, and `peak_rss_bytes` for each repetition. Run three repetitions by default, with the manifest or CLI overriding the count. Preserve per-repetition samples and report minimum, median, maximum, and arithmetic mean aggregates for each metric.

**Rationale:** Raw samples retain evidence, while median and minimum reduce single-run noise and make drift review practical. The current solver and decomposition API expose clean phase boundaries.

**Alternatives considered:**
- Single-run measurement: too sensitive to scheduler and startup noise.
- Median-only storage: simpler but loses outliers and auditability.
- Statistical confidence intervals: useful but excessive for an initial opt-in benchmark suite.

## Decision 4: Result schema and privacy

**Decision:** Write JSON results containing stable model IDs, model fingerprints, dimensions, options, solver status, per-repetition metrics, aggregate metrics, environment metadata, and outcome. Do not persist absolute paths or model contents. Store stable IDs plus manifest-relative text or path hashes. Any local-only debugging display must be terminal-only and must never be written to JSON, text reports, logs, or committed artifacts.

**Rationale:** This preserves comparison usefulness while respecting external/proprietary model privacy and SC-008.

**Alternatives considered:**
- Always persist paths: simpler but risks leaking local filesystem layout.
- Persist no path metadata: safer but makes changed manifests harder to diagnose.
- Hash absolute paths: useful for privacy but unstable when the same model is moved.

## Decision 5: Baseline compatibility and regressions

**Decision:** Compare by stable model ID and model fingerprint. Added and missing models are explicit classifications. Strict environment compatibility requires equal OS, architecture, Python version, HiGHS version, CPU model, and solver-options fingerprint. A mismatch remains viewable but is marked incompatible for strict threshold pass/fail unless explicitly overridden. Thresholds accept absolute and relative values for runtime and peak RSS.

**Rationale:** This makes benchmark drift distinguishable from changed input or changed machines while retaining manual inspection.

**Alternatives considered:**
- Reject all environment differences: prevents useful exploratory comparisons.
- Ignore environment differences: can create false regressions across hardware.
- Require exact model and option equality but no fingerprint: allows silently changed model contents.

## Decision 6: Integration and opt-in behavior

**Decision:** Add the benchmark capability to the package as `dwsolver.benchmarks`, expose it through a benchmark subcommand on the existing CLI, and keep pytest coverage of the harness under normal tests. External-model execution is opt-in through `--manifest` or an environment-provided manifest; absence yields a distinct skipped/not-configured outcome and does not fail normal test commands.

**Rationale:** Library-first and CLI parity are constitutional requirements. Keeping harness tests in pytest while external runs remain opt-in preserves CI stability.

**Alternatives considered:**
- Pytest plugin-only integration: does not satisfy library/CLI parity.
- Always requiring a manifest: would break existing CI and local suites.
- A separate executable: fragments the package and duplicates configuration handling.

## Decision 7: Dependency strategy

**Decision:** Add PyYAML as a runtime dependency because manifest parsing is a public CLI/library capability. Use only standard-library process, timing, hashing, platform, and subprocess facilities for measurement; do not add a profiler or benchmark framework initially.

**Rationale:** YAML parsing is the only capability not already available. Avoiding a heavier framework keeps installation and CI costs small.

**Alternatives considered:**
- Pydantic YAML parsing via another adapter: unnecessary dependency layering.
- `memray`: valuable for deep Python allocations but does not directly match peak RSS and is not uniformly available on all supported platforms.
- `pytest-benchmark`: focused on in-process function benchmarks and not isolated external models.

## Decision 8: Worker supervision and incomplete outcomes

**Decision:** The coordinator owns a per-entry worker lifecycle: start, result wait, timeout, termination, and normalized exit. Non-zero exit, timeout, signal kill, OOM indication, or interruption yields `incomplete` unless every configured repetition completed. Partial completed repetitions remain in the result for diagnosis, but threshold comparison excludes incomplete entries by default.

**Rationale:** This preserves evidence while preventing a crashed or hung model from appearing successful or blocking subsequent configured models.

**Alternatives considered:**
- Treat the first worker failure as fatal for the entire run: violates model isolation.
- Retry transparently: can hide unstable behavior and double measurement cost.
- Report only an error string: loses partial repetition evidence and environment context.

## Decision 9: Initial platform scope

**Decision:** Support Linux and macOS for process-isolated peak-RSS measurement. Other platforms return an explicit `unsupported-platform` run outcome when the feature is invoked and continue to skip under normal pytest/no-manifest execution.

**Rationale:** The initial peak-RSS implementation must be testable and semantically consistent. Claiming Windows support without an equivalent RSS provider would violate numerical and environment-evidence requirements.

**Alternatives considered:**
- Require Windows-specific process APIs immediately: expands scope and requires an extra platform validation matrix.
- Use Python allocation tracing on Windows: measures a different quantity and is not comparable with RSS.
