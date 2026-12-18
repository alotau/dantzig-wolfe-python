<!--
SYNC IMPACT REPORT
==================
Version change: 2.0.3 → 2.1.0 (MINOR: added independent semantic-validation and
pre-merge review requirements; materially expanded parser, numerical, CLI, and testing gates.)
Modified principles:
  - II. CLI Interface — added pre-execution output-path validation and failure atomicity
  - III. Test-First — added adversarial, independent-reference, and equivalence-variant testing
  - V. Numerical Correctness — added independent source-model round-trip validation
Added sections:
  - VI. Independent Semantic Review
  - CI/CD review and deterministic-toolchain gates
Removed sections: N/A
Templates requiring updates:
  - .specify/templates/spec-template.md ✅ added adversarial/equivalence and failure-atomicity prompts
  - .specify/templates/plan-template.md ✅ added mandatory constitution-check coverage prompts
  - .specify/templates/tasks-template.md ✅ added independent validation and review task categories
  - .specify/templates/commands/ N/A — directory not present
Follow-up TODOs: N/A
-->


# DWSolver Constitution

## Core Principles

### I. Library-First

The solver core MUST be implemented as a self-contained, independently importable
Python package (`dwsolver`). Every algorithmic capability — problem parsing, master
problem management, subproblem dispatch, and result extraction — MUST be accessible
programmatically via the library API with no dependency on the CLI layer.

Libraries MUST be independently testable and documented with clear public interfaces.
No module exists solely for organizational purposes; every module MUST have a clear
algorithmic or structural responsibility.

### II. CLI Interface

Every capability exposed by the library MUST also be reachable via a standalone
command-line interface (`dwsolver` entry point). The CLI is a first-class artifact,
not an afterthought.

All output paths MUST be validated for writability and collision before solving or transforming
input. A failed invocation MUST NOT overwrite or partially replace a previously valid artifact.

Protocol: problem files and options via arguments/stdin → solution output to the designated output file (not stdout) → errors and diagnostics to stderr. Input formats are NOT required to be
compatible with the original C solver. Modern, well-structured formats (e.g., JSON,
TOML, or a purpose-designed schema) are preferred where they better serve usability
and tooling. The original C solver's example input files and expected outputs MUST
be used as a guide for problem coverage and reference solutions, but format
conversion or compatibility shims are not required.

### III. Test-First (NON-NEGOTIABLE)

TDD is mandatory. The Red-Green-Refactor cycle MUST be strictly enforced:

- Tests are written and reviewed before implementation begins.
- Tests MUST be confirmed to fail before implementation.
- Implementation proceeds only to make failing tests pass.
- Parser and converter tests MUST include unsupported syntax, repeated declarations, malformed
  tokens, semantic variants, and round-trip cases that are independent of implementation
  assumptions.
- Every optimization or transformation MUST be checked against independently calculated or
  externally established reference outcomes, not only values derived from the new code path.
- Features with CLI output MUST test path collisions, pre-flight validation, and failure
  atomicity before implementation is complete.

Automated tests run on every push to the remote repository via CI. Merging to
`main` is **blocked** unless all tests are passing. This is enforced by branch
protection rules — no exceptions. Reference problems from the original C solver
example suite MUST be used as regression baselines to validate numerical fidelity.

### IV. Massively Parallel by Design

Dantzig-Wolfe decomposition is inherently parallel at the subproblem level.
The architecture MUST exploit this: subproblem solving MUST be dispatched
concurrently, targeting thousands of simultaneous workers using Python's
`concurrent.futures` (with `ThreadPoolExecutor` as the default executor).

No sequential subproblem loops are permitted in the hot path. Thread safety of
shared data structures (master problem state, column pool, convergence criteria)
MUST be explicitly designed, documented, and tested. Parallelism strategy changes
MUST be treated as architectural decisions requiring constitutional review.

### V. Numerical Correctness

This is a mathematical optimization program. Correctness of results is
non-negotiable and supersedes performance considerations.

- All floating-point tolerances (primal feasibility, dual feasibility, optimality
  gap) MUST be named constants, documented with their mathematical justification,
  and consistent across the codebase.
- Every solver result MUST be verifiable against a known reference solution. New
  problem types MUST include a reference optimum in their test fixtures.
- Numerical instability, degenerate cases, and infeasible/unbounded subproblems
  MUST be handled explicitly — silent wrong answers are a critical defect.
- Every converter or parser MUST either fully consume a supported construct or reject it
  explicitly. Unrecognized or leftover input MUST NOT be silently ignored.
- Transformation round trips MUST be validated against an independent representation of the
  original source model, not only against the parser's own intermediate representation.
- Numerical and status equivalence MUST cover bounded, infeasible, unbounded, degenerate,
  maximization/minimization, and locally unbounded but globally bounded cases.

### VI. Independent Semantic Review

Before a feature is declared merge-ready, it MUST receive an independent semantic review that
is separate from the implementation and its self-authored tests. The review MUST evaluate:

- model or data preservation across every conversion boundary;
- parser completeness, unsupported-syntax rejection, and adversarial equivalent inputs;
- output-path collisions, failure atomicity, and backward compatibility;
- independently established reference outcomes and numerical status preservation.

High-severity semantic findings block merge. Review findings that reveal a governance gap MUST
be converted into a constitution, template, or checklist amendment before closure.

## CI/CD & Quality Gates

All code pushed to the remote repository triggers the full automated test suite
via GitHub Actions. The following gates MUST pass before any merge to `main`:

1. **Unit tests** — all unit tests pass.
2. **Integration tests** — all integration tests pass, including execution of the
   canonical example problems from the original C solver suite.
3. **Linting / formatting** — code MUST conform to the project's style rules
   (e.g., `ruff` for linting and format checking).
4. **Type checking** — static type checking MUST pass (e.g., `mypy` or `pyright`
   in strict mode).
5. **Adversarial semantic tests** — parser/converter features MUST exercise unsupported syntax,
   equivalent input spellings, round-trip fidelity, and numerical status preservation.
6. **Independent review** — all high-severity semantic review findings MUST be resolved before
   merge.
7. **Reproducible toolchain** — lint, format, and type-check tool versions MUST be pinned or
   locked so local and CI validation use the same rules.

Branch protection on `main` enforces these gates. Direct pushes to `main` are
forbidden. All changes arrive via pull requests.

## Development Workflow

0. **Branch discipline (NON-NEGOTIABLE)** — all work MUST happen on a feature branch,
   never directly on `main`. Branch names MUST follow the pattern `<spec-id>-<slug>`
   (e.g., `001-gherkin-bdd-specs`). `git push` MUST only ever target a feature branch.
   Direct commits or pushes to `main` — by humans or AI agents — are **forbidden**.
   This applies at every step: setup, implementation, polish, and hotfixes alike.

   **Keep branches current (NON-NEGOTIABLE)** — before every `git push` to the remote
   feature branch, MUST run `git fetch origin && git merge origin/main --no-edit` to
   incorporate any changes that have landed on `main`. Merge conflicts MUST be resolved
   locally before pushing. Rationale: keeps the integration surface small, prevents CI
   failures caused by diverged branches, and ensures reviewers see diffs against a
   current baseline.

1. **Spec first** — new capabilities begin with a feature spec (`/speckit.spec`)
   before any code is written.
2. **Plan before build** — an implementation plan (`/speckit.plan`) is produced
   and reviewed before tasks are created.
3. **Tasks drive execution** — a task list (`/speckit.tasks`) breaks the plan into
   independently implementable, testable slices.
4. **Tests before implementation** — per Principle III, tests are written, reviewed,
   and confirmed failing before implementation begins.
5. **PR review** — all PRs MUST verify compliance with this constitution before
   merge. The reviewer is responsible for raising constitutional violations.
6. **Independent semantic review** — before merge readiness, an independent review MUST cover
   conversion fidelity, adversarial parser cases, output atomicity, and numerical equivalence.
   A passing self-authored suite is not sufficient evidence by itself.

Reference material: the original C implementation at
`https://github.com/alotau/dwsolver` serves as the algorithmic reference. When
behavior is ambiguous, the C solver's documented behavior is the ground truth
until explicitly superseded by a constitutional amendment.

## Governance

This constitution supersedes all other development practices and guidelines.
When a conflict exists between this document and any other guideline, this
document prevails.

**Amendment procedure**:
1. Proposed amendments are documented in a PR with a clear rationale.
2. The amendment MUST specify the version bump type (MAJOR / MINOR / PATCH) and
   justify the classification.
3. Any amendment that removes or redefines a principle is a MAJOR bump and
   requires explicit acknowledgment of the migration impact on existing code and
   tests.
4. `LAST_AMENDED_DATE` MUST be updated to the date the amended constitution is
   merged to `main`.

**Versioning policy** (semantic):
- **MAJOR**: Backward-incompatible governance changes — principle removal,
  redefinition, or mandatory-constraint removal.
- **MINOR**: New principle or section added; materially expanded guidance.
- **PATCH**: Clarifications, wording improvements, typo fixes.

**Compliance review**: Every PR reviewer MUST check compliance with this
constitution. Non-compliance blocks merge, same as a failing test.

**Version**: 2.1.0 | **Ratified**: 2026-03-03 | **Last Amended**: 2026-12-18
