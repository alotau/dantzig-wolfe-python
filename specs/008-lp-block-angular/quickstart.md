# Quickstart: Automatic Block-Angular LP Conversion

Convert a complete CPLEX LP file from Python:

```python
from dwsolver import convert_standard_lp, solve

conversion = convert_standard_lp("standard.lp", max_blocks=4)
print(conversion.report.model_dump())
result = solve(conversion.problem)
```

The library also exposes `Problem.from_standard_lp(...)` and `Problem.from_standard_lp_text(...)`.

From the CLI:

```bash
dwsolver standard.lp --max-blocks 4 --decomposition-report
```

The solution is written to `standard.solution.json`. With `--decomposition-report`, a five-field report is written to `standard.decomposition.json` containing `block_count`, `block_sizes`, `coupling_constraint_count`, `coupling_density`, and `quality`.

Existing JSON problems and master-plus-subproblem CPLEX LP invocations remain unchanged. Standard-LP conversion is selected only for one `.lp` or `.cplex` input or explicit `--format lp` with one file.

The heuristic is deterministic and bounded to eight partition passes and `10 * max(1, nnz)` candidate moves. A dense LP is classified as `dense` when at least 75% of constraints are coupling constraints; a one-block fallback is `no-benefit`.
