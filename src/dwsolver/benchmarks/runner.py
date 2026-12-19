"""Foundational helpers for external-model benchmark runs.

This module currently owns input fingerprinting and report serialization. Manifest
execution and isolated worker supervision are implemented by later benchmark phases.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from platform import architecture, machine, processor, system
from typing import Any

from dwsolver.benchmarks.manifest import load_benchmark_manifest
from dwsolver.benchmarks.models import (
    AggregateMetrics,
    BenchmarkEnvironment,
    BenchmarkManifest,
    BenchmarkModel,
    BenchmarkOutcome,
    BenchmarkRun,
    BenchmarkSample,
    MetricAggregate,
    ModelBenchmarkResult,
)
from dwsolver.benchmarks.worker import is_supported_platform, run_worker_process

_FINGERPRINT_CHUNK_SIZE = 1024 * 1024
_SENSITIVE_FIELDS = frozenset(
    {
        "content",
        "model_content",
        "model_path",
        "path",
        "source_content",
        "source_path",
    }
)
_POSIX_PATH = re.compile(r"(?<![\w:/])/(?!/)[^\s,'\"}\]]+")
_WINDOWS_PATH = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|\\\\)[^\s,'\"}\]]+")
_REDACTED_PATH = "[REDACTED_PATH]"


class IsolatedWorkerError(RuntimeError):
    """A worker outcome that could not produce a benchmark sample."""

    def __init__(self, outcome: BenchmarkOutcome, reason: str) -> None:
        super().__init__(reason)
        self.outcome = outcome


def _same_path(left: Path, right: Path) -> bool:
    try:
        return left.samefile(right)
    except (OSError, RuntimeError):
        try:
            return left.resolve() == right.resolve()
        except (OSError, RuntimeError):
            return left.absolute() == right.absolute()


def fingerprint_model(path: str | os.PathLike[str]) -> str:
    """Return the lowercase SHA-256 digest of a model's exact file bytes."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as model_file:
        while chunk := model_file.read(_FINGERPRINT_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _redact_sensitive_value(value: Any) -> Any:
    """Copy JSON-compatible data while removing local paths and model content."""
    if isinstance(value, Mapping):
        return {
            str(key): _redact_sensitive_value(item)
            for key, item in value.items()
            if str(key) not in _SENSITIVE_FIELDS
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_redact_sensitive_value(item) for item in value]
    if isinstance(value, (str, bytes, bytearray, os.PathLike)):
        if isinstance(value, os.PathLike):
            return _REDACTED_PATH
        if not isinstance(value, str):
            return "[REDACTED_CONTENT]"
        redacted = _WINDOWS_PATH.sub(_REDACTED_PATH, value)
        return _POSIX_PATH.sub(_REDACTED_PATH, redacted)
    return value


def _serialization_payload(value: Any) -> Any:
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            return model_dump(mode="json")
        except TypeError:
            return model_dump()
    legacy_dump = getattr(value, "dict", None)
    if callable(legacy_dump):
        return legacy_dump()
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, Mapping):
        return {str(key): _serialization_payload(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_serialization_payload(item) for item in value]
    attributes = getattr(value, "__dict__", None)
    if isinstance(attributes, Mapping):
        return {str(key): _serialization_payload(item) for key, item in attributes.items()}
    return value


def _safe_payload(run: object) -> Any:
    return _redact_sensitive_value(_serialization_payload(run))


def serialize_benchmark_run_json(run: object) -> str:
    """Serialize a benchmark run as deterministic, privacy-safe JSON."""
    return json.dumps(_safe_payload(run), indent=2, ensure_ascii=False)


def write_benchmark_run_json(path: str | os.PathLike[str], run: object) -> None:
    """Atomically write a serialized benchmark artifact."""
    destination = Path(path)
    payload = serialize_benchmark_run_json(run)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, destination)
    except BaseException:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "-"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _append_text(lines: list[str], key: str, value: Any, depth: int = 0) -> None:
    prefix = "  " * depth
    if isinstance(value, Mapping):
        lines.append(f"{prefix}{key}:")
        for nested_key, nested_value in value.items():
            _append_text(lines, str(nested_key), nested_value, depth + 1)
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        lines.append(f"{prefix}{key}:")
        if not value:
            lines.append(f"{prefix}  []")
        for index, item in enumerate(value, start=1):
            _append_text(lines, str(index), item, depth + 1)
        return
    lines.append(f"{prefix}{key}: {_format_value(value)}")


def serialize_benchmark_run_text(run: object) -> str:
    """Serialize a benchmark run as readable, privacy-safe text."""
    payload = _safe_payload(run)
    if not isinstance(payload, Mapping):
        return f"value: {_format_value(payload)}\n"
    lines: list[str] = []
    for key, value in payload.items():
        _append_text(lines, key, value)
    return "\n".join(lines) + "\n"


def _aggregate_metric(values: Sequence[float]) -> MetricAggregate:
    ordered = sorted(values)
    if not ordered:
        return MetricAggregate(minimum=0.0, median=0.0, maximum=0.0, mean=0.0)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return MetricAggregate(
        minimum=ordered[0],
        median=median,
        maximum=ordered[-1],
        mean=sum(ordered) / len(ordered),
    )


def aggregate_repetitions(samples: Sequence[BenchmarkSample]) -> AggregateMetrics:
    """Aggregate per-repetition measurements without discarding raw samples."""
    return AggregateMetrics(
        parse_and_decompose_seconds=_aggregate_metric(
            [sample.parse_and_decompose_seconds for sample in samples]
        ),
        solve_seconds=_aggregate_metric([sample.solve_seconds for sample in samples]),
        total_seconds=_aggregate_metric([sample.total_seconds for sample in samples]),
        peak_rss_bytes=_aggregate_metric([sample.peak_rss_bytes for sample in samples]),
    )


def run_isolated_repetition(model: BenchmarkModel, repetition: int) -> BenchmarkSample:
    """Run one model repetition through the isolated worker boundary."""
    result = run_worker_process(
        model.to_worker_request(repetition),
        timeout_seconds=model.options.timeout_seconds,
    )
    if not result.completed or any(
        value is None
        for value in (
            result.parse_and_decompose_seconds,
            result.solve_seconds,
            result.total_seconds,
            result.peak_rss_bytes,
            result.solver_status,
        )
    ):
        outcome = (
            BenchmarkOutcome.FAILED
            if result.outcome == BenchmarkOutcome.FAILED.value
            else BenchmarkOutcome.INCOMPLETE
        )
        raise IsolatedWorkerError(
            outcome, result.failure_reason or "isolated worker did not complete"
        )
    return BenchmarkSample(
        repetition=result.repetition,
        parse_and_decompose_seconds=result.parse_and_decompose_seconds or 0.0,
        solve_seconds=result.solve_seconds or 0.0,
        total_seconds=result.total_seconds or 0.0,
        peak_rss_bytes=result.peak_rss_bytes or 0.0,
        solver_status=result.solver_status or "unknown",
        dimensions=result.dimensions,
        selected_block_count=result.selected_block_count,
    )


def _environment() -> BenchmarkEnvironment:
    return BenchmarkEnvironment(
        operating_system=system(),
        architecture=machine() or architecture()[0],
        python_version=sys.version.split()[0],
        highspy_version=version("highspy"),
        cpu_model=processor() or machine() or "unknown",
        solver_options_fingerprint="default-dwsolver-v1",
        timestamp=datetime.now(UTC).isoformat(),
    )


def run_external_model_benchmarks(
    manifest: BenchmarkManifest | str | os.PathLike[str] | None,
    *,
    repetitions: int | None = None,
    fail_fast: bool = False,
    explicitly_requested: bool = True,
) -> BenchmarkRun:
    """Run an external model manifest with per-model isolation and stable ordering."""
    if manifest is None and not explicitly_requested:
        return BenchmarkRun(
            environment=_environment(),
            outcome=BenchmarkOutcome.SKIPPED,
            message="no external-model manifest configured",
        )
    if not is_supported_platform():
        return BenchmarkRun(
            environment=_environment(),
            outcome=BenchmarkOutcome.UNSUPPORTED_PLATFORM,
            message=f"unsupported benchmark platform: {sys.platform}",
        )
    if manifest is None:
        raise ValueError("an external benchmark manifest is required")

    if repetitions is not None and repetitions < 1:
        raise ValueError("repetitions must be at least 1")

    loaded = (
        load_benchmark_manifest(manifest)
        if not isinstance(manifest, BenchmarkManifest)
        else manifest
    )
    repetition_count = loaded.repetitions if repetitions is None else repetitions
    results: list[ModelBenchmarkResult] = []
    for model in loaded.models:
        samples: list[BenchmarkSample] = []
        failure: str | None = None
        fingerprint: str | None = None
        options = model.to_worker_request(1).model_dump(
            exclude={"model_path", "model_id", "repetition"}
        )
        options_fingerprint = hashlib.sha256(
            json.dumps(options, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        failure_outcome = BenchmarkOutcome.INCOMPLETE
        try:
            fingerprint = fingerprint_model(model.path)
            if not fingerprint.strip():
                raise ValueError("model fingerprint is empty")
        except Exception as exc:
            failure = str(exc)
            failure_outcome = BenchmarkOutcome.FAILED
        else:
            try:
                for repetition in range(1, repetition_count + 1):
                    samples.append(run_isolated_repetition(model, repetition))
            except IsolatedWorkerError as exc:
                failure = str(exc)
                failure_outcome = exc.outcome
            except Exception as exc:
                failure = str(exc)

        outcome = BenchmarkOutcome.SUCCESS
        if failure is not None or len(samples) != repetition_count:
            outcome = BenchmarkOutcome.INCOMPLETE if samples else failure_outcome
        first = samples[0] if samples else None
        results.append(
            ModelBenchmarkResult(
                id=model.id,
                fingerprint=fingerprint,
                options_fingerprint=options_fingerprint,
                dimensions=first.dimensions if first else None,
                selected_block_count=first.selected_block_count if first else None,
                solver_status=first.solver_status if first else None,
                repetitions=tuple(samples),
                aggregates=aggregate_repetitions(samples) if samples else None,
                configured_repetitions=repetition_count,
                outcome=outcome,
                failure_reason=failure,
            )
        )
        if fail_fast and outcome != BenchmarkOutcome.SUCCESS:
            break

    outcome = BenchmarkOutcome.SUCCESS
    if results and any(item.outcome == BenchmarkOutcome.FAILED for item in results):
        outcome = BenchmarkOutcome.FAILED
    elif results and any(item.outcome == BenchmarkOutcome.INCOMPLETE for item in results):
        outcome = BenchmarkOutcome.INCOMPLETE
    return BenchmarkRun(environment=_environment(), models=results, outcome=outcome)
