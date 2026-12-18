# Research: Automatic Block-Angular LP Conversion

## Decision 1: Standard input format

**Decision:** Support a single CPLEX LP file as the standard LP input, reusing and extending the existing CPLEX LP parser. Preserve JSON and master-plus-subproblem CPLEX LP workflows unchanged.

**Rationale:** The project already has a CPLEX LP parser and a documented CPLEX LP subset. A single-file CPLEX LP contains the objective, all constraints, variable bounds, and can represent continuous LP data needed for decomposition. This avoids introducing a second file format or a mandatory dependency in the first implementation.

**Alternatives considered:**
- New purpose-built JSON standard-LP schema: useful eventually, but redundant while a parser and LP examples already exist.
- MPS format support: more syntax and test surface, but not required by the existing product and less consistent with current inputs.
- Supporting mixed-integer LP: explicitly deferred because the existing solver operates on continuous LP relaxation and integer domains are not modeled in `Problem`.

## Decision 2: Partitioning heuristic

**Decision:** Use a deterministic greedy hypergraph/constraint-co-occurrence heuristic. Seed blocks from constraints that share the fewest cross-block variables, iteratively assign highly coupled constraints or variables to reduce master row density, and choose a local optimum over deterministic candidates.

**Rationale:** This is implementable without new dependencies, is reproducible, and directly minimizes an objective relevant to Dantzig-Wolfe: the number and density of coupling constraints. It is bounded by instance size and can report when dense structure makes decomposition unhelpful.

**Alternatives considered:**
- Exact graph partitioning: globally optimal but NP-hard and impractical for routine instances.
- Randomized METIS-style clustering: potentially stronger but adds nondeterminism and a native dependency.
- Variable-only partitioning: simpler, but can leave constraints that share variables across several blocks without a clear rule for master assignment.

## Decision 3: Coupling representation

**Decision:** Any constraint referencing variables assigned to more than one block becomes a master/coupling constraint. Variables belong to exactly one block. Objective coefficients and bounds remain attached to the owning block. Constraint coefficients for master constraints become sparse linking columns.

**Rationale:** This matches the existing `Problem` model exactly: local constraints stay in `Block.constraints`, and cross-block coefficients are encoded in `LinkingColumns`/`Master`.

**Alternatives considered:**
- Duplicate shared variables: rejected because `Problem` explicitly requires unique variable names across blocks.
- Move every dense constraint and all referenced variables into the master: less aggressive but preserves correctness; the heuristic will retain cross-block constraints only.
- Split constraint coefficients across artificial variables: rejected because it would change variable identity and require an additional reconstruction model.

## Decision 4: Deterministic defaults and limits

**Decision:** Default block count is derived from the number of variables and detected connected components, capped for large instances. An optional maximum block count is enforced after decomposition. Repeated runs use no randomness and stable input/constraint/variable ordering.

**Rationale:** The same LP should produce the same report and block assignment. A derived count avoids an arbitrary user setting, while a hard cap bounds work.

**Alternatives considered:**
- Always use all connected components: may create too many blocks and be poor on medium-grain structure.
- Fixed default of two blocks: simple but poor for multi-site or multi-period models.
- User-required block count: useful but makes the primary workflow harder and less automatic.

## Decision 5: Validation and fallback

**Decision:** Before solving, validate converted dimensions and round-trip model semantics: objective sense and coefficients, constraint names/senses/RHS, variable bounds, and all nonzero coefficients. For dense or no-benefit structures, return a valid one-block decomposition plus a low-confidence/no-benefit report rather than present it as a strong partition. Reject missing, unsupported, or reconstruction-inconsistent input.

**Rationale:** Numerical and structural fidelity is more important than partition attractiveness. Existing solver models can represent a one-block problem, and a clear report avoids false optimality claims.

**Alternatives considered:**
- Fail on every dense LP: too restrictive for a converter that should accept standard LP inputs.
- Silently solve with a heuristic partition: violates diagnostics and the requirement to state usefulness.
- Reconstruct from floating-point matrices with tolerance: required for round-trip checks, using the project's existing `DEFAULT_TOLERANCE` as the comparison convention.

## Decision 6: Public API and CLI

**Decision:** Add `Problem.from_standard_lp(path)`, `Problem.from_standard_lp_text(text)`, and a decomposition report/result object. Add CLI support for a single standard `.lp` or `.cplex` file plus `--max-blocks` and `--decomposition-report`; retain existing JSON and explicit master/subproblem workflows.

**Rationale:** This satisfies library-first and CLI parity while fitting existing public API patterns. The report is needed for the P3 story and can be exposed both as a Python object and text/JSON output.

**Alternatives considered:**
- Library-only conversion: rejected by the constitution's CLI-parity principle.
- CLI-only conversion: rejected by the library-first principle.
- A separate `decompose()` function with no `Problem` integration: less ergonomic because callers would need to manually assemble the solver input.

## Decision 7: Decomposition report contract

**Decision:** Use frozen public result/report/mapping dataclasses or Pydantic models with the top-level fields specified in the feature specification. The report is informational and the result exposes the solver-ready `Problem` separately from mapping and report data.

**Rationale:** A fixed schema makes CLI JSON output and library consumers stable while keeping the existing solver data model unchanged.

**Alternatives considered:**
- Returning a tuple: rejected because positional access is fragile and unclear.
- Printing only CLI text: rejected by library-first and testability requirements.
- Embedding report fields in `Problem.metadata`: rejected because metadata is string-only and should remain solver input metadata.

## Decision 8: Already-decomposed input handling

**Decision:** Existing JSON and master-plus-subproblem CPLEX APIs bypass automatic decomposition. Standard-LP conversion is invoked only for a single standard CPLEX LP or the explicit `Problem.from_standard_lp*` entry points.

**Rationale:** This preserves existing semantics and provides an unambiguous format boundary.

**Alternatives considered:**
- Re-detecting master/subproblem structure inside a single file: rejected because it can misclassify ordinary LP structure without an explicit format marker.
- Automatically normalizing every `Problem`: rejected because it could discard intentional manual block assignments.

## Decision 9: Measurable quality thresholds and benchmark limit

**Decision:** Classify `no-benefit` when only one non-empty block remains or no improvement over an unconsolidated fallback is detected. Classify `dense` when at least 75% of original constraints become coupling constraints. Classify `useful` only when at least two non-empty blocks remain and fewer than 75% of constraints are coupling constraints. Benchmark success uses instances up to 200 constraints and 500 variables within 5 seconds on the CI runner.

**Rationale:** These thresholds make quality and performance testable while preserving the requirement that the heuristic is not globally optimal.

**Alternatives considered:**
- Purely subjective quality labels: rejected because they cannot be regression-tested.
- Exact optimum comparison: rejected because partitioning is NP-hard and the feature explicitly uses a heuristic.

## Decision 10: Numerical edge-case handling

**Decision:** Conversion preserves or returns explicit solver-status evidence for infeasible, unbounded, and degenerate LPs. Degenerate cases use the existing named solver tolerance and known reference fixtures; conversion must not change feasibility or status while preserving objective semantics.

**Rationale:** The constitution requires explicit numerical edge-case handling and reference-backed result verification.

**Alternatives considered:****
- Ignoring edge cases: rejected because it can produce silent wrong answers.
- Adding tolerance-specific solver behavior to conversion: rejected; solver status and tolerance handling remain owned by the solver.
