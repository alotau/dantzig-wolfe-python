# Feature Specification: Automatic Block-Angular LP Conversion

**Feature Branch**: `008-lp-block-angular`  
**Created**: 2026-12-17  
**Status**: Draft  
**Input**: User description: "New feature to take in a standard linear programming instance and automatically convert to appropriate block angular form for solving via Dantzig-Wolfe Decomposition. This can be computationally difficult to do optimally, but reasonable heuristics should complete it reasonably."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Automatic Conversion of a Standard LP (Priority: P1)

An operations researcher provides a standard linear programming instance without Dantzig-Wolfe master/subproblem annotations. The system analyzes the constraint structure, identifies useful groups of constraints and variables, converts the instance into a block-angular representation, and makes it available to the existing decomposition solver.

**Why this priority**: This is the primary capability and delivers the feature's core value: users can solve ordinary LP instances using Dantzig-Wolfe decomposition without manually restructuring matrices.

**Independent Test**: Provide a test LP whose constraints naturally separate into known blocks plus a small set of coupling constraints. Invoke the automatic conversion and verify that the reconstructed solution is valid and that the objective matches direct solving.

**Acceptance Scenarios**:

1. **Given** a valid standard LP with separable structure, **When** automatic conversion is requested, **Then** the system produces a master set, one or more subproblem blocks, and a mapping from original variables and constraints to the converted representation.
2. **Given** the converted representation, **When** the existing decomposition solver processes it, **Then** the returned objective and variable assignments are equivalent to the original LP within solver tolerance.
3. **Given** a standard LP already represented in master/subproblem form, **When** automatic conversion is requested, **Then** the existing decomposition structure is preserved or improved without changing the mathematical problem.

---

### User Story 2 - Heuristic Quality and Controls (Priority: P2)

A developer or analyst wants enough control to repeat or adjust automatic decomposition. They can choose a block limit or rely on the default heuristic, inspect a summary of the detected decomposition, and rerun conversion deterministically.

**Why this priority**: Automatic partitioning can vary and is NP-hard to optimize; predictable results and configurable limits let users trade conversion speed against solution quality.

**Independent Test**: Convert the same LP twice with the same settings and confirm identical block assignments and report output.

**Acceptance Scenarios**:

1. **Given** an LP and no explicit block limit, **When** conversion runs, **Then** the system selects a reasonable block decomposition using its default heuristic.
2. **Given** an optional requested maximum number of blocks, **When** conversion runs, **Then** every returned decomposition respects that limit or reports why the limit cannot be met.
3. **Given** the same LP and identical settings, **When** conversion is repeated, **Then** the produced partition and report are reproducible.

---

### User Story 3 - Decomposition Report and Diagnostics (Priority: P3)

A user needs to understand what the converter inferred. They receive a readable report showing the number of blocks, coupling constraints, block sizes, and a measure of conversion quality, plus actionable diagnostics when no useful decomposition is found.

**Why this priority**: A report allows users to judge whether the automatic form is useful and diagnose poor partitions instead of treating conversion as a black box.

**Independent Test**: Convert one dense LP and one separable LP, verify the report identifies dense coupling or useful blocks, and confirm no solution behavior changes.

**Acceptance Scenarios**:

1. **Given** a successful conversion, **When** the report is requested, **Then** it identifies block counts, constraints per block, variables per block, coupling constraints, and a coupling-density summary.
2. **Given** an LP with no exploitable block structure, **When** conversion completes, **Then** the system reports that decomposition is not beneficial rather than claiming a strong partition.
3. **Given** an LP that cannot be converted without losing constraints or variables, **When** conversion is attempted, **Then** the system rejects the input or proposed decomposition with an explicit diagnostic and leaves the original LP unchanged.

---

### Edge Cases

- **Already-decomposed input**: Existing JSON and master-plus-subproblem CPLEX workflows MUST bypass standard-LP conversion and preserve their known block assignments and coupling constraints. A caller that explicitly passes an existing `Problem` or the existing master/subproblem API MUST NOT be re-partitioned. This behavior MUST have a dedicated backward-compatibility test.
- **Dense LP**: A conversion with at least 75% of constraints in the master is valid only if structurally representable and MUST be classified as `quality="dense"`. It MUST return a reconstructable single-block or multi-block fallback rather than claiming a useful decomposition.
- **Empty or malformed blocks**: Conversion MUST NOT create empty blocks or silently discard constraints or variables.
- **Variables shared across blocks**: Variables MUST belong to exactly one block. A constraint that references variables in multiple blocks is moved to the master and represented in the corresponding sparse linking columns. The report MUST identify any cross-block constraints and MUST NOT duplicate variables across blocks.
- **Inconsistent constraint directions or objective sense**: Preserve the original LP semantics and its minimization or maximization direction throughout conversion.
- **Unsupported variable domains**: Integer-only domains are not introduced or transformed into a continuous LP; the system reports unsupported domain information when the existing solver cannot represent it.
- **Numerical edge cases**: Infeasible, unbounded, and degenerate converted models MUST preserve the original status or return an explicit diagnostic. Conversion MUST NOT convert a numerical edge case into a falsely optimal or feasible result.
- **Large instances**: Conversion has bounded heuristic work and should report a limitation or abort clearly instead of hanging indefinitely.
- **Zero or single block**: The system handles instances with no separable blocks by returning a valid fallback representation or a clear “no useful decomposition” result.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST accept a standard LP instance as input without requiring users to label master constraints or subproblems.
- **FR-002**: The system MUST analyze constraint-variable relationships and produce a block-angular representation comprising coupling constraints, local constraints, and variable/block assignments.
- **FR-003**: The system MUST ensure that every original constraint and variable is represented exactly once in the converted problem, or clearly marked as a coupling element shared by the original model and its blocks.
- **FR-004**: The system MUST preserve objective coefficients, objective direction, constraint directions, right-hand sides, and variable bounds.
- **FR-005**: The system MUST provide a deterministic heuristic that can create a useful decomposition in reasonable time for standard-sized inputs.
- **FR-006**: Users MUST be able to request an optional maximum block count; the default MUST be determined automatically from the instance.
- **FR-007**: The system MUST expose the generated decomposition and solution mapping through a library interface and, where applicable, the command-line workflow.
- **FR-008**: The system MUST provide a report containing block count, block sizes, coupling-constraint count, and coupling-density or equivalent quality information.
- **FR-009**: The system MUST detect and report instances with no useful block structure instead of presenting an arbitrary partition as optimal.
- **FR-010**: The system MUST validate the converted representation against the original model before solving, including all variables, constraints, objective coefficients, and bounds.
- **FR-011**: The system MUST reject malformed, unsupported, or non-reconstructable instances with an actionable diagnostic and non-zero failure status for the CLI.
- **FR-012**: The system MUST remain backward compatible with existing manually decomposed JSON and CPLEX LP inputs.
- **FR-013**: The system MUST use an approximation or heuristic approach and MUST NOT imply that the discovered decomposition is globally optimal.

### Decomposition Report Contract

The public library and CLI-facing report MUST use this shape:

- `block_count: int` — number of non-empty subproblem blocks.
- `block_sizes: dict[str, int]` — variable count per block ID.
- `coupling_constraint_count: int` — number of constraints retained in the master.
- `coupling_density: float` — coupling nonzero entries divided by all original nonzero coefficient entries.
- `quality: Literal["useful", "dense", "no-benefit"]` — heuristic quality classification.

The report MUST contain exactly these five public top-level usability fields. Stable coupling constraint names, heuristic identity, and global-optimality status MUST NOT be added as top-level fields; they may remain private implementation metadata if needed.

The public conversion result MUST contain `problem`, `mapping`, and `report`. `mapping.variable_blocks` maps each original variable to one block ID, and `mapping.constraint_locations` maps each original constraint to `"master"` or a block ID.

### Key Entities

- **Standard LP Instance**: A linear model containing an objective, constraints, variables, bounds, and variable-domain information before decomposition.
- **Constraint-Variable Matrix**: The relationship between constraints and variables used to discover coupling and separable structure.
- **Coupling Constraint**: A constraint involving variables assigned to multiple blocks or otherwise retained in the master representation.
- **Subproblem Block**: A coherent group of constraints and variables that can be solved as a decomposed block.
- **Decomposition**: The mapping of original constraints and variables into the coupling and block representation.
- **Decomposition Report**: Aggregate statistics and quality indicators describing the generated decomposition.
- **Conversion Mapping**: A reconstruction description that proves how original variables and constraints correspond to the generated representation.

## Assumptions

- “Standard LP instance” means a continuous linear model in a format already supported or readily representable by the project, including objective direction, constraints, variable bounds, and optional metadata.
- The initial implementation will prioritize continuous variables and may report unsupported integer or mixed-integer structure clearly rather than silently relaxing it.
- A reasonable default block count is derived automatically from instance size and detected structure; users may optionally override it.
- Deterministic heuristics are preferred because repeatability is more useful for routine workflows than small, randomized gains.
- Optimal partitioning is outside the guaranteed scope; success means finding a reconstructable and reasonably coupled decomposition that can be measured and compared.
- Heuristic work MUST be bounded by at most eight deterministic partition passes and at most `10 * max(1, nnz)` candidate moves, where `nnz` is the number of original nonzero matrix coefficients. A large or exceeded-work case MUST report a bounded-work limitation rather than continue indefinitely.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: At least 90% of valid separable test instances are detected as having a useful decomposition with at least two blocks and non-empty local constraint groups.
- **SC-002**: On separable benchmark instances, the average number of coupling constraints is at least 50% lower than the original unconsolidated constraint count.
- **SC-003**: The converted objective and variable assignments match direct solving within the solver's configured tolerance for 100% of validated test instances.
- **SC-004**: For benchmark instances up to 200 constraints and 500 continuous variables, automatic conversion completes within 5 seconds on the project's CI runner or reports a bounded-work limitation; the benchmark runner reports the measured runtime.
- **SC-005**: Identical conversion settings produce the same block assignments and report for 100% of repeated runs on supported instances.
- **SC-006**: 100% of malformed or unsupported conversions produce an actionable diagnostic and no silent loss of constraints or variables.
- **SC-007**: Existing manually decomposed workflows retain their current objective and solution behavior in 100% of backward-compatibility tests.
- **SC-008**: A successful or rejected conversion report exposes only the top-level fields `block_count`, `block_sizes`, `coupling_constraint_count`, `coupling_density`, and `quality` (with values `useful`, `dense`, or `no-benefit`) and has no required text longer than one summary sentence; 100% of reviewers identify usefulness correctly for a fixed set of one useful, one dense, and one no-benefit report within 10 seconds each.
