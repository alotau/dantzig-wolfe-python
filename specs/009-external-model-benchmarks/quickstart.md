# Quickstart: External Model Performance Benchmarks

External models remain outside the repository. Define them in a local YAML manifest:

```yaml
schema_version: "1.0"
repetitions: 3
models:
  - id: customer-network
    path: ../external-models/customer-network.lp
    options:
      max_blocks: 8
      workers: 4
      max_iterations: 1000
      timeout_seconds: 600
```

Relative paths resolve from the manifest directory. Result artifacts persist the stable model ID and model fingerprint, never the absolute local path.

Run from the library:

```python
from dwsolver.benchmarks import run_external_model_benchmarks

run = run_external_model_benchmarks("benchmark-models.yaml")
print(run.model_dump_json(indent=2))
```

Run from the CLI:

```bash
dwsolver benchmark run \
  --manifest benchmark-models.yaml \
  --output benchmark.json
```

Each repetition runs in an isolated worker on Linux or macOS. The result records:

- parse/decomposition, solve, and total wall-clock time
- peak worker RSS
- minimum, median, maximum, and mean aggregates
- model dimensions, selected block count, solver status, and input fingerprint

Worker startup is included in total runtime but excluded from parse/decomposition and solve phase timings. Failed, timed-out, signaled, OOM, or interrupted workers produce an incomplete outcome with partial repetitions retained.

Compare a later run with a baseline:

```bash
dwsolver benchmark compare \
  --baseline baseline.json \
  --current benchmark.json \
  --relative-runtime 0.10 \
  --relative-peak-rss 0.10 \
  --output comparison.json
```

Strict compatibility requires matching OS, architecture, Python version, HiGHS version, CPU model, and solver-options fingerprint. A mismatch is warning-only unless `--override-environment-compatibility` is supplied.

If no manifest is configured, normal tests continue without external-model measurements. CI can provision a model manifest and set `DWSOLVER_BENCHMARK_MANIFEST` before explicitly invoking the benchmark command.
