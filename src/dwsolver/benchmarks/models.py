"""Validated data contracts for opt-in external-model benchmarks."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

if TYPE_CHECKING:
    from dwsolver.benchmarks.worker import WorkerRequest

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

PositiveInt = Annotated[int, Field(gt=0)]
PositiveFloat = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNegativeFloat = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class FrozenBenchmarkModel(BaseModel):
    """Base class for immutable, closed benchmark contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class BenchmarkOutcome(StrEnum):
    """Normalized outcome of a benchmark model or run."""

    SUCCESS = "success"
    INCOMPLETE = "incomplete"
    FAILED = "failed"
    SKIPPED = "skipped"
    UNSUPPORTED_PLATFORM = "unsupported-platform"


class BenchmarkOptions(FrozenBenchmarkModel):
    """Solver and decomposition options for one manifest entry."""

    workers: PositiveInt | None = None
    max_iterations: PositiveInt = 1000
    max_blocks: PositiveInt | None = None
    timeout_seconds: PositiveFloat | None = None


class BenchmarkModel(FrozenBenchmarkModel):
    """A stable identifier and local path for one external model."""

    id: str
    path: Path
    options: BenchmarkOptions = Field(default_factory=BenchmarkOptions)

    def __repr_args__(self) -> list[tuple[str, object]]:
        """Keep resolved local paths out of diagnostic representations."""
        return [("id", self.id), ("path", self.path.name), ("options", self.options)]

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("model id must not be empty")
        return value

    @field_serializer("path")
    def _serialize_path(self, value: Path) -> str:
        """Never serialize an absolute local path into benchmark artifacts."""
        return value.name

    def to_worker_request(self, repetition: int) -> WorkerRequest:
        """Build a worker request lazily to avoid a model/worker import cycle."""
        from dwsolver.benchmarks.worker import WorkerRequest

        return WorkerRequest(
            model_path=str(self.path),
            model_id=self.id,
            repetition=repetition,
            workers=self.options.workers,
            max_iterations=self.options.max_iterations,
            max_blocks=self.options.max_blocks,
        )


class BenchmarkManifest(FrozenBenchmarkModel):
    """Benchmark manifest with unique stable model identifiers."""

    schema_version: Literal["1.0"] = "1.0"
    repetitions: PositiveInt = 3
    models: tuple[BenchmarkModel, ...]

    @model_validator(mode="after")
    def _unique_model_ids(self) -> BenchmarkManifest:
        identifiers = [model.id for model in self.models]
        duplicate = next(
            (identifier for identifier in identifiers if identifiers.count(identifier) > 1),
            None,
        )
        if duplicate is not None:
            raise ValueError(f"duplicate model id: {duplicate!r}")
        return self


class BenchmarkSample(FrozenBenchmarkModel):
    """Measurements from one isolated repetition."""

    repetition: PositiveInt
    parse_and_decompose_seconds: NonNegativeFloat
    solve_seconds: NonNegativeFloat
    total_seconds: NonNegativeFloat
    peak_rss_bytes: NonNegativeFloat
    solver_status: str
    dimensions: dict[str, int] | None = None
    selected_block_count: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _validate_timing_bounds(self) -> BenchmarkSample:
        phase_total = self.parse_and_decompose_seconds + self.solve_seconds
        if self.total_seconds + 1e-12 < phase_total:
            raise ValueError(
                "total_seconds must be at least parse_and_decompose_seconds + solve_seconds"
            )
        return self


class MetricAggregate(FrozenBenchmarkModel):
    """Summary statistics for one benchmark metric."""

    minimum: NonNegativeFloat
    median: NonNegativeFloat
    maximum: NonNegativeFloat
    mean: NonNegativeFloat

    @model_validator(mode="after")
    def _validate_statistics(self) -> MetricAggregate:
        if not self.minimum <= self.median <= self.maximum:
            raise ValueError("metric statistics must satisfy minimum <= median <= maximum")
        if not self.minimum <= self.mean <= self.maximum:
            raise ValueError("metric mean must be between minimum and maximum")
        return self


class AggregateMetrics(FrozenBenchmarkModel):
    """Aggregated repetitions for all measured benchmark metrics."""

    parse_and_decompose_seconds: MetricAggregate | None = None
    solve_seconds: MetricAggregate | None = None
    total_seconds: MetricAggregate | None = None
    peak_rss_bytes: MetricAggregate | None = None

    @model_validator(mode="after")
    def _require_at_least_one_metric(self) -> AggregateMetrics:
        if not any(
            (
                self.parse_and_decompose_seconds,
                self.solve_seconds,
                self.total_seconds,
                self.peak_rss_bytes,
            )
        ):
            raise ValueError("aggregate metrics must contain at least one metric")
        return self


class BenchmarkEnvironment(FrozenBenchmarkModel):
    """Environment metadata used to assess benchmark comparability."""

    operating_system: str = Field(validation_alias=AliasChoices("operating_system", "os"))
    architecture: str
    python_version: str
    highspy_version: str = Field(validation_alias=AliasChoices("highspy_version", "highs_version"))
    cpu_model: str
    solver_options_fingerprint: str = ""
    timestamp: str


class ModelBenchmarkResult(FrozenBenchmarkModel):
    """Benchmark evidence and outcome for a single model."""

    id: str = Field(validation_alias=AliasChoices("id", "model_id"))
    fingerprint: str | None = None
    options_fingerprint: str = ""
    dimensions: dict[str, int] | None = None
    selected_block_count: int | None = Field(default=None, ge=0)
    solver_status: str | None = None
    repetitions: tuple[BenchmarkSample, ...] = ()
    aggregates: AggregateMetrics | None = Field(
        default=None,
        validation_alias=AliasChoices("aggregates", "aggregate_metrics"),
    )
    configured_repetitions: PositiveInt = 1
    outcome: BenchmarkOutcome = BenchmarkOutcome.SUCCESS
    failure_reason: str | None = None

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("model id must not be empty")
        return value

    @model_validator(mode="after")
    def _require_success_fingerprint(self) -> ModelBenchmarkResult:
        if self.outcome == BenchmarkOutcome.SUCCESS and (
            self.fingerprint is None or not self.fingerprint.strip()
        ):
            raise ValueError("successful benchmark results require a nonempty fingerprint")
        return self


class BenchmarkRun(FrozenBenchmarkModel):
    """Machine-readable external-model benchmark run."""

    schema_version: Literal["1.0"] = "1.0"
    environment: BenchmarkEnvironment
    models: list[ModelBenchmarkResult] = Field(default_factory=list)
    outcome: BenchmarkOutcome = BenchmarkOutcome.SUCCESS
    message: str | None = None


class BenchmarkThresholds(FrozenBenchmarkModel):
    """Optional absolute and relative regression limits."""

    absolute_runtime_seconds: NonNegativeFloat | None = None
    relative_runtime: NonNegativeFloat | None = None
    absolute_peak_rss_bytes: NonNegativeFloat | None = None
    relative_peak_rss: NonNegativeFloat | None = None


class EnvironmentCompatibility(FrozenBenchmarkModel):
    """Exact compatibility outcome for a pair of benchmark environments."""

    compatible: bool
    mismatched_fields: tuple[str, ...] = ()


class MetricDelta(FrozenBenchmarkModel):
    """Absolute and relative change for a comparable metric."""

    absolute: float
    relative: float | None


class RuntimeDelta(FrozenBenchmarkModel):
    """Runtime delta in seconds."""

    absolute_seconds: float
    relative: float | None


class PeakRssDelta(FrozenBenchmarkModel):
    """Peak-RSS delta in bytes."""

    absolute_bytes: float
    relative: float | None


ComparisonClassification = Literal["added", "missing", "unchanged", "improved", "regressed"]


class ModelComparison(FrozenBenchmarkModel):
    """Comparison evidence for one stable model identifier."""

    model_id: str
    classification: ComparisonClassification
    fingerprints_match: bool | None = None
    input_compatible: bool = False
    environment_compatible: bool = False
    compatibility: EnvironmentCompatibility | None = None
    runtime_delta: RuntimeDelta | None = None
    peak_rss_delta: PeakRssDelta | None = None
    baseline: ModelBenchmarkResult | None = None
    current: ModelBenchmarkResult | None = None


class ComparisonViolation(FrozenBenchmarkModel):
    """A configured threshold exceeded by a model metric."""

    model_id: str
    metric: Literal["total_seconds", "peak_rss_bytes"]
    threshold: float
    actual: float
    threshold_type: Literal["absolute", "relative"]


class BenchmarkComparison(FrozenBenchmarkModel):
    """Result of comparing a current benchmark run with a baseline."""

    models: tuple[ModelComparison, ...] = ()
    environment_compatible: bool
    compatibility: EnvironmentCompatibility
    compatibility_override: bool = False
    passed: bool
    violations: tuple[ComparisonViolation, ...] = ()
    warnings: tuple[str, ...] = ()


# Public aliases retained for concise manifest and comparison APIs.
BenchmarkModelOptions = BenchmarkOptions
ComparisonResult = BenchmarkComparison
ComparisonThresholds = BenchmarkThresholds
ThresholdViolation = ComparisonViolation
