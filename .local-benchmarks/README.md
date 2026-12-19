# Local External-Model Benchmarks

This directory provides stable, private locations for benchmarking external LP models without committing model contents or benchmark results.

```text
.local-benchmarks/
├── manifests/
│   ├── example.yaml
│   └── local.yaml          # ignored; create this for your machine
├── models/                  # ignored; place external LP files here
└── results/                 # ignored; benchmark outputs go here
```

## Setup

1. Copy the committed example manifest:

   ```bash
   cp .local-benchmarks/manifests/example.yaml \
      .local-benchmarks/manifests/local.yaml
   ```

2. Put private LP files under `.local-benchmarks/models/`.
3. Replace the example model entry in `local.yaml` with your local model paths and options.
4. Run the benchmark:

   ```bash
   dwsolver benchmark run \
     --manifest .local-benchmarks/manifests/local.yaml \
     --output .local-benchmarks/results/latest.json
   ```

Paths in a manifest are relative to the manifest file. Therefore, a model under `.local-benchmarks/models/` is referenced from `.local-benchmarks/manifests/local.yaml` as `../models/model.lp`.

For repeated runs, optionally set:

```bash
export DWSOLVER_BENCHMARK_MANIFEST="$PWD/.local-benchmarks/manifests/local.yaml"
```

## Privacy

- `.local-benchmarks/models/` is ignored by Git.
- `.local-benchmarks/results/` is ignored by Git.
- `local*.yaml` and `local*.yml` manifests are ignored by Git.
- Benchmark result artifacts omit absolute model paths and model contents by default.

Check private files are ignored before adding content:

```bash
git check-ignore -v .local-benchmarks/models/model.lp
git check-ignore -v .local-benchmarks/results/latest.json
git check-ignore -v .local-benchmarks/manifests/local.yaml
```
