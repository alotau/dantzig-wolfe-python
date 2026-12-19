"""Isolated-process worker for external-model benchmark repetitions.

The worker is deliberately independent from the benchmark coordinator.  It
accepts one JSON request on stdin and writes one JSON result on stdout, so a
model that fails cannot leave state behind for a later measurement.
"""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from dwsolver.decomposition import _convert_standard_lp
from dwsolver.lp_parser import parse_standard_lp_text
from dwsolver.models import DEFAULT_TOLERANCE, MAX_ITERATIONS
from dwsolver.solver import solve

_SUPPORTED_PLATFORMS = frozenset({"linux", "darwin"})
_POSIX_PATH = re.compile(r"(?<![\w:/])/(?!/)[^\s,'\"}\]]+")
_WINDOWS_PATH = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|\\\\)[^\s,'\"}\]]+")
_REDACTED_PATH = "[REDACTED_PATH]"


class WorkerRequest(BaseModel):
    """Serializable request for one isolated benchmark repetition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_path: str = Field(validation_alias=AliasChoices("model_path", "path"))
    model_id: str | None = None
    repetition: int = 1
    workers: int | None = None
    tolerance: float = DEFAULT_TOLERANCE
    max_iterations: int = MAX_ITERATIONS
    max_blocks: int | None = None

    @field_validator("repetition")
    @classmethod
    def _positive_repetition(cls, value: int) -> int:
        if value < 1:
            raise ValueError("repetition must be at least 1")
        return value

    @field_validator("max_iterations")
    @classmethod
    def _positive_iteration_limit(cls, value: int) -> int:
        if value < 1:
            raise ValueError("max_iterations must be at least 1")
        return value

    @field_validator("max_blocks")
    @classmethod
    def _positive_block_limit(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("max_blocks must be at least 1")
        return value


class WorkerResult(BaseModel):
    """Serializable outcome from a worker, including normalized failures."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    repetition: int
    model_id: str | None = None
    outcome: Literal["success", "incomplete", "failed"]
    parse_and_decompose_seconds: float | None = None
    solve_seconds: float | None = None
    total_seconds: float | None = None
    peak_rss_bytes: int | None = None
    dimensions: dict[str, int] = Field(default_factory=dict)
    selected_block_count: int | None = None
    solver_status: str | None = None
    failure_reason: str | None = None

    @property
    def completed(self) -> bool:
        """Whether all measured fields were produced by the worker."""
        return self.outcome == "success"


def is_supported_platform(platform: str | None = None) -> bool:
    """Return whether *platform* supports the worker RSS measurement."""
    return (platform or sys.platform) in _SUPPORTED_PLATFORMS


def require_supported_platform(platform: str | None = None) -> None:
    """Raise when process-isolated peak RSS is unsupported."""
    selected_platform = platform or sys.platform
    if not is_supported_platform(selected_platform):
        raise RuntimeError(f"unsupported benchmark platform: {selected_platform}")


def normalize_peak_rss(value: float, platform: str | None = None) -> int:
    """Convert ``resource.ru_maxrss`` to bytes for Linux or macOS."""
    selected_platform = platform or sys.platform
    if selected_platform == "linux":
        return int(value * 1024)
    if selected_platform == "darwin":
        return int(value)
    raise RuntimeError(f"unsupported benchmark platform: {selected_platform}")


def classify_worker_failure(
    returncode: int | None,
    *,
    timed_out: bool = False,
    interrupted: bool = False,
    oom: bool = False,
) -> str | None:
    """Normalize process termination into a stable coordinator reason."""
    if oom:
        return "oom"
    if timed_out:
        return "timeout"
    if interrupted:
        return "interrupted"
    if returncode is None:
        return None
    if returncode < 0:
        return "signal"
    if returncode != 0:
        return "nonzero-exit"
    return None


def _incomplete_result(
    repetition: int, reason: str, *, model_id: str | None = None
) -> WorkerResult:
    return WorkerResult(
        repetition=repetition,
        model_id=model_id,
        outcome="incomplete",
        failure_reason=reason,
    )


def _failed_result(repetition: int, reason: str, *, model_id: str | None = None) -> WorkerResult:
    return WorkerResult(
        repetition=repetition,
        model_id=model_id,
        outcome="failed",
        failure_reason=reason,
    )


def _sanitize_model_error(stage: str, error: Exception, model_path: str) -> str:
    detail = " ".join(str(error).split()) or error.__class__.__name__
    detail = detail.replace(model_path, _REDACTED_PATH)
    detail = detail.replace(repr(model_path), repr(_REDACTED_PATH))
    detail = _WINDOWS_PATH.sub(_REDACTED_PATH, detail)
    detail = _POSIX_PATH.sub(_REDACTED_PATH, detail)
    return f"{stage} error: {detail}"[:1000]


def execute_worker_request(request: WorkerRequest) -> WorkerResult:
    """Perform one conversion-and-solve measurement in the current process."""
    if not is_supported_platform():
        return _incomplete_result(
            request.repetition, "unsupported-platform", model_id=request.model_id
        )

    started = time.perf_counter()
    conversion_started = started
    try:
        model_text = Path(request.model_path).read_text(encoding="utf-8")
    except MemoryError:
        return _incomplete_result(request.repetition, "oom", model_id=request.model_id)
    except Exception as exc:
        return _failed_result(
            request.repetition,
            _sanitize_model_error("model read", exc, request.model_path),
            model_id=request.model_id,
        )

    try:
        standard = parse_standard_lp_text(model_text)
    except MemoryError:
        return _incomplete_result(request.repetition, "oom", model_id=request.model_id)
    except Exception as exc:
        return _failed_result(
            request.repetition,
            _sanitize_model_error("model parse", exc, request.model_path),
            model_id=request.model_id,
        )

    try:
        dimensions = {
            "variables": len(standard.variable_names),
            "constraints": len(standard.constraint_names),
            "nonzeros": sum(
                coefficient != 0.0
                for row in standard.constraint_coefficients
                for coefficient in row.values()
            ),
        }
        conversion = _convert_standard_lp(standard, request.max_blocks)
    except MemoryError:
        return _incomplete_result(request.repetition, "oom", model_id=request.model_id)
    except Exception as exc:
        return _failed_result(
            request.repetition,
            _sanitize_model_error("model conversion", exc, request.model_path),
            model_id=request.model_id,
        )
    conversion_finished = time.perf_counter()

    try:
        solve_started = conversion_finished
        solver_result = solve(
            conversion.problem,
            workers=request.workers,
            tolerance=request.tolerance,
            max_iterations=request.max_iterations,
        )
        solve_finished = time.perf_counter()
        resource_module = importlib.import_module("resource")
        usage = resource_module.getrusage(resource_module.RUSAGE_SELF)
        peak_rss = normalize_peak_rss(usage.ru_maxrss)
    except MemoryError:
        return _incomplete_result(request.repetition, "oom", model_id=request.model_id)
    except Exception:
        return _incomplete_result(request.repetition, "nonzero-exit", model_id=request.model_id)

    return WorkerResult(
        repetition=request.repetition,
        model_id=request.model_id,
        outcome="success",
        parse_and_decompose_seconds=conversion_finished - conversion_started,
        solve_seconds=solve_finished - solve_started,
        total_seconds=solve_finished - started,
        peak_rss_bytes=peak_rss,
        dimensions=dimensions,
        selected_block_count=conversion.report.block_count,
        solver_status=solver_result.status.value,
    )


def _parse_worker_result(output: str) -> WorkerResult | None:
    for line in reversed(output.splitlines()):
        try:
            return WorkerResult.model_validate_json(line)
        except ValueError:
            continue
    return None


def _looks_like_oom(output: str) -> bool:
    lowered = output.lower()
    return any(
        marker in lowered
        for marker in ("out of memory", "memoryerror", "cannot allocate memory", "oom")
    )


def _kill_process(process: subprocess.Popen[str]) -> tuple[str, str]:
    if process.poll() is None:
        process.kill()
    return process.communicate()


def run_worker_process(
    request: WorkerRequest,
    *,
    timeout_seconds: float | None = None,
) -> WorkerResult:
    """Start and supervise one worker process without coordinating other entries."""
    if not is_supported_platform():
        return _incomplete_result(
            request.repetition, "unsupported-platform", model_id=request.model_id
        )

    started = time.perf_counter()
    process = subprocess.Popen(
        [sys.executable, "-m", "dwsolver.benchmarks.worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    payload = request.model_dump_json() + "\n"
    try:
        stdout, stderr = process.communicate(payload, timeout=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        final_stdout, _ = _kill_process(process)
        initial_stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        partial = _parse_worker_result(initial_stdout + final_stdout)
        if partial is not None:
            return partial.model_copy(update={"outcome": "incomplete", "failure_reason": "timeout"})
        return _incomplete_result(request.repetition, "timeout", model_id=request.model_id)
    except KeyboardInterrupt:
        final_stdout, _ = _kill_process(process)
        partial = _parse_worker_result(final_stdout)
        if partial is not None:
            return partial.model_copy(
                update={"outcome": "incomplete", "failure_reason": "interrupted"}
            )
        return _incomplete_result(request.repetition, "interrupted", model_id=request.model_id)

    elapsed = time.perf_counter() - started
    result = _parse_worker_result(stdout)
    reason = classify_worker_failure(process.returncode, oom=_looks_like_oom(stderr))
    if reason is not None:
        if result is not None and result.outcome == "failed" and reason == "nonzero-exit":
            return result
        if result is not None:
            normalized_reason = result.failure_reason if result.failure_reason == "oom" else reason
            return result.model_copy(
                update={"outcome": "incomplete", "failure_reason": normalized_reason}
            )
        return _incomplete_result(request.repetition, reason, model_id=request.model_id)
    if result is None:
        return _incomplete_result(request.repetition, "nonzero-exit", model_id=request.model_id)
    if result.outcome == "incomplete":
        return result
    return result.model_copy(update={"total_seconds": elapsed})


def worker_main(input_stream: Any = sys.stdin, output_stream: Any = sys.stdout) -> int:
    """Read one protocol request and emit exactly one protocol result."""
    line = input_stream.readline()
    try:
        request = WorkerRequest.model_validate_json(line)
    except ValueError:
        print(_incomplete_result(1, "nonzero-exit").model_dump_json(), file=output_stream)
        return 2

    result = execute_worker_request(request)
    print(result.model_dump_json(), file=output_stream)
    return 0 if result.outcome == "success" else 1


if __name__ == "__main__":
    raise SystemExit(worker_main())
