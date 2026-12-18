"""Public API for opt-in external-model performance benchmarking."""

from dwsolver.benchmarks.compare import compare_benchmark_runs
from dwsolver.benchmarks.manifest import load_benchmark_manifest
from dwsolver.benchmarks.models import (
    AggregateMetrics,
    BenchmarkComparison,
    BenchmarkEnvironment,
    BenchmarkManifest,
    BenchmarkModel,
    BenchmarkOutcome,
    BenchmarkRun,
    BenchmarkSample,
    BenchmarkThresholds,
    ComparisonResult,
    ComparisonThresholds,
    MetricAggregate,
    ModelBenchmarkResult,
)
from dwsolver.benchmarks.runner import (
    aggregate_repetitions,
    fingerprint_model,
    run_external_model_benchmarks,
)
from dwsolver.benchmarks.worker import (
    classify_worker_failure,
    normalize_peak_rss,
)

__all__ = [
    "AggregateMetrics",
    "BenchmarkComparison",
    "BenchmarkEnvironment",
    "BenchmarkManifest",
    "BenchmarkModel",
    "BenchmarkOutcome",
    "BenchmarkRun",
    "BenchmarkSample",
    "BenchmarkThresholds",
    "ComparisonResult",
    "ComparisonThresholds",
    "MetricAggregate",
    "ModelBenchmarkResult",
    "aggregate_repetitions",
    "classify_worker_failure",
    "compare_benchmark_runs",
    "fingerprint_model",
    "load_benchmark_manifest",
    "normalize_peak_rss",
    "run_external_model_benchmarks",
]
