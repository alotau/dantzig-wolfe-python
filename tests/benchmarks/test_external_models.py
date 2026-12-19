"""Phase-one contracts for opt-in external-model performance benchmarks.

The benchmark package is intentionally absent while these tests are red. They
specify the public contracts that Phase 2 and Phase 3 must implement.
"""

from __future__ import annotations

import hashlib
import json
import signal
import subprocess
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from dwsolver.benchmarks import (
    AggregateMetrics,
    BenchmarkEnvironment,
    BenchmarkManifest,
    BenchmarkModel,
    BenchmarkOutcome,
    BenchmarkRun,
    BenchmarkSample,
    MetricAggregate,
    ModelBenchmarkResult,
    aggregate_repetitions,
    classify_worker_failure,
    fingerprint_model,
    load_benchmark_manifest,
    normalize_peak_rss,
    run_external_model_benchmarks,
)
from dwsolver.benchmarks.manifest import (
    _add_private_path_metadata,
    _reject_duplicate_ids,
    _validated_model_payload,
    redacted_path_metadata,
    terminal_manifest_paths,
)
from dwsolver.benchmarks.runner import (
    IsolatedWorkerError,
    _append_text,
    _format_value,
    run_isolated_repetition,
    serialize_benchmark_run_json,
    serialize_benchmark_run_text,
)
from dwsolver.benchmarks.worker import (
    WorkerRequest,
    WorkerResult,
    execute_worker_request,
    require_supported_platform,
    run_worker_process,
    worker_main,
)


@pytest.fixture
def model_path(tmp_path: Path) -> Path:
    path = tmp_path / "private" / "customer-model.lp"
    path.parent.mkdir()
    path.write_text("Minimize\n obj: x\nSubject To\n c: x >= 1\nEnd\n")
    return path


@pytest.fixture
def manifest_path(tmp_path: Path, model_path: Path) -> Path:
    path = tmp_path / "manifest.yaml"
    path.write_text(
        "\n".join(
            [
                'schema_version: "1.0"',
                "repetitions: 2",
                "models:",
                "  - id: customer-model",
                "    path: private/customer-model.lp",
                "    options:",
                "      workers: 2",
                "      max_iterations: 25",
                "",
            ]
        )
    )
    return path


def _sample(
    repetition: int = 1,
    *,
    parse_and_decompose_seconds: float = 1.0,
    solve_seconds: float = 2.0,
    total_seconds: float = 4.0,
    peak_rss_bytes: int = 1024,
) -> BenchmarkSample:
    return BenchmarkSample(
        repetition=repetition,
        parse_and_decompose_seconds=parse_and_decompose_seconds,
        solve_seconds=solve_seconds,
        total_seconds=total_seconds,
        peak_rss_bytes=peak_rss_bytes,
        solver_status="optimal",
    )


def _environment() -> BenchmarkEnvironment:
    return BenchmarkEnvironment(
        operating_system="Linux",
        architecture="x86_64",
        python_version="3.11.9",
        highspy_version="1.12.0",
        cpu_model="example-cpu",
        solver_options_fingerprint="ab" * 32,
        timestamp="2026-12-18T22:00:00Z",
    )


class TestManifestContract:
    def test_manifest_read_error_is_propagated(self, tmp_path: Path) -> None:
        with pytest.raises(OSError):
            load_benchmark_manifest(tmp_path / "does-not-exist.yaml")

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            ("[]", "mapping"),
            ("models: {}", "sequence"),
            ("models:\n  - not-a-mapping", "mapping"),
            ("models:\n  - id: x\n    path: ''", "non-empty"),
            ("models: [", "invalid benchmark manifest YAML"),
        ],
    )
    def test_manifest_loader_rejects_invalid_structure(
        self, tmp_path: Path, content: str, expected: str
    ) -> None:
        path = tmp_path / "invalid.yaml"
        path.write_text(content)
        with pytest.raises(ValueError, match=expected):
            load_benchmark_manifest(path)

    @pytest.mark.parametrize("model_path", ["/missing/model.lp", "missing.lp"])
    def test_manifest_accepts_missing_model_paths(self, tmp_path: Path, model_path: str) -> None:
        path = tmp_path / "manifest.yaml"
        path.write_text(f"models:\n  - id: missing\n    path: {model_path}\n")

        manifest = load_benchmark_manifest(path)

        expected = Path(model_path)
        if not expected.is_absolute():
            expected = tmp_path / expected
        assert manifest.models[0].path == expected.resolve()

    def test_loads_relative_paths_from_manifest_directory(self, manifest_path: Path) -> None:
        manifest = load_benchmark_manifest(manifest_path)

        assert manifest.schema_version == "1.0"
        assert manifest.repetitions == 2
        assert manifest.models[0].id == "customer-model"
        assert manifest.models[0].path == manifest_path.parent / "private/customer-model.lp"
        assert manifest.models[0].options.workers == 2
        assert manifest.models[0].options.max_iterations == 25

    def test_manifest_model_and_manifest_are_frozen(self, model_path: Path) -> None:
        model = BenchmarkModel(id="stable", path=model_path)
        manifest = BenchmarkManifest(models=[model])

        with pytest.raises((AttributeError, ValidationError)):
            model.id = "changed"
        with pytest.raises((AttributeError, ValidationError)):
            manifest.models = []

    def test_private_path_helpers_and_duplicate_guard(
        self, tmp_path: Path, model_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        model = BenchmarkModel(id="model", path=model_path)
        _add_private_path_metadata(model, relative_path=None, resolved_path=model_path)
        assert redacted_path_metadata(model) == {
            "path_hash": redacted_path_metadata(model)["path_hash"]
        }

        monkeypatch.setattr("dwsolver.benchmarks.manifest._model_fields", lambda _: set())
        payload = _validated_model_payload(
            {"id": "model", "path": str(model_path)},
            manifest_directory=tmp_path,
            index=0,
        )
        assert payload["path"] == model_path.resolve()

        monkeypatch.setattr(
            "dwsolver.benchmarks.manifest._model_fields",
            lambda _: {"relative_path", "path_hash"},
        )
        enriched = _validated_model_payload(
            {"id": "model", "path": str(model_path)},
            manifest_directory=tmp_path,
            index=0,
        )
        assert "relative_path" in enriched and "path_hash" in enriched

        duplicate_manifest = BenchmarkManifest.model_construct(
            schema_version="1.0", repetitions=3, models=(model, model.model_copy())
        )
        # Bypass model-level validation so the explicit guard itself is exercised.
        with pytest.raises(ValueError, match="duplicate"):
            _reject_duplicate_ids(duplicate_manifest)

    def test_duplicate_stable_ids_are_rejected(self, tmp_path: Path, model_path: Path) -> None:
        manifest_path = tmp_path / "duplicates.yaml"
        manifest_path.write_text(
            "\n".join(
                [
                    "models:",
                    "  - id: duplicate",
                    f"    path: {model_path}",
                    "  - id: duplicate",
                    f"    path: {model_path}",
                ]
            )
        )

        with pytest.raises((ValueError, ValidationError), match="duplicate"):
            load_benchmark_manifest(manifest_path)

    @pytest.mark.parametrize("repetitions", [0, -1])
    def test_repetitions_must_be_positive(self, model_path: Path, repetitions: int) -> None:
        with pytest.raises(ValidationError, match="repetitions"):
            BenchmarkManifest(
                models=[BenchmarkModel(id="stable", path=model_path)],
                repetitions=repetitions,
            )

    def test_unknown_manifest_fields_are_rejected(self, tmp_path: Path, model_path: Path) -> None:
        path = tmp_path / "unknown-field.yaml"
        path.write_text(f"models:\n  - id: stable\n    path: {model_path}\n    typo: true\n")

        with pytest.raises((ValueError, ValidationError), match="typo"):
            load_benchmark_manifest(path)


class TestReportContractAndPrivacy:
    def test_model_repr_and_result_id_redaction(self, model_path: Path) -> None:
        model = BenchmarkModel(id=" customer ", path=model_path)
        assert str(model_path) not in repr(model)
        with pytest.raises(ValidationError, match="model id"):
            ModelBenchmarkResult(id="", fingerprint="x")

    @pytest.mark.parametrize("fingerprint", [None, "", "   "])
    def test_successful_result_requires_nonempty_fingerprint(self, fingerprint: str | None) -> None:
        with pytest.raises(ValidationError, match="nonempty fingerprint"):
            ModelBenchmarkResult(id="model", fingerprint=fingerprint)

    @pytest.mark.parametrize("outcome", [BenchmarkOutcome.FAILED, BenchmarkOutcome.INCOMPLETE])
    def test_unsuccessful_results_allow_missing_fingerprint(
        self, outcome: BenchmarkOutcome
    ) -> None:
        result = ModelBenchmarkResult(id="model", outcome=outcome)

        assert result.fingerprint is None

    @pytest.mark.parametrize(
        ("model", "expected"),
        [
            ({"id": ""}, "model id"),
            ({"id": "x", "path": "x.lp", "options": {"workers": 0}}, "greater than 0"),
        ],
    )
    def test_public_models_reject_invalid_values(
        self, model: dict[str, Any], expected: str
    ) -> None:
        with pytest.raises(ValidationError, match=expected):
            BenchmarkModel.model_validate(model)

    def test_sample_and_aggregate_validators_reject_invalid_evidence(self) -> None:
        with pytest.raises(ValidationError, match="total_seconds"):
            BenchmarkSample(
                repetition=1,
                parse_and_decompose_seconds=2,
                solve_seconds=2,
                total_seconds=3,
                peak_rss_bytes=1,
                solver_status="optimal",
            )
        with pytest.raises(ValidationError, match="minimum"):
            MetricAggregate(minimum=2, median=1, maximum=3, mean=2)
        with pytest.raises(ValidationError, match="mean"):
            MetricAggregate(minimum=1, median=2, maximum=3, mean=4)
        with pytest.raises(ValidationError, match="at least one"):
            AggregateMetrics()

    def test_text_formatter_handles_scalar_and_empty_sequence_values(self) -> None:
        assert _format_value(True) == "true"
        assert _format_value(None) == "-"
        assert _format_value({"x": 1}) == '{"x": 1}'
        lines: list[str] = []
        _append_text(lines, "empty", [])
        _append_text(lines, "values", [1, 2])
        assert "[]" in "\n".join(lines)
        assert "1:" in "\n".join(lines)

    def test_serialization_redacts_sequences_and_pathlike_values(self) -> None:
        from dwsolver.benchmarks.runner import _redact_sensitive_value

        assert _redact_sensitive_value([Path("secret.lp"), b"model bytes"]) == [
            "[REDACTED_PATH]",
            "[REDACTED_CONTENT]",
        ]

    def test_run_contract_contains_environment_models_and_schema_version(
        self, model_path: Path
    ) -> None:
        sample = _sample()
        result = ModelBenchmarkResult(
            id="customer-model",
            fingerprint=fingerprint_model(model_path),
            dimensions={"variables": 1, "constraints": 1, "nonzeros": 1},
            selected_block_count=1,
            solver_status="optimal",
            repetitions=[sample],
            aggregates=aggregate_repetitions([sample]),
            configured_repetitions=1,
            outcome=BenchmarkOutcome.SUCCESS,
        )
        run = BenchmarkRun(
            schema_version="1.0",
            environment=_environment(),
            models=[result],
            outcome=BenchmarkOutcome.SUCCESS,
        )

        payload = json.loads(run.model_dump_json())
        assert payload["schema_version"] == "1.0"
        assert payload["outcome"] == "success"
        assert payload["environment"]["solver_options_fingerprint"]
        assert payload["models"][0]["dimensions"] == {
            "variables": 1,
            "constraints": 1,
            "nonzeros": 1,
        }
        assert payload["models"][0]["solver_status"] == "optimal"

    def test_serialization_helpers_preserve_contract_and_redact_paths(
        self, manifest_path: Path, model_path: Path
    ) -> None:
        manifest = load_benchmark_manifest(manifest_path)
        run = BenchmarkRun(
            environment=_environment(),
            models=[],
            outcome=BenchmarkOutcome.SKIPPED,
        )

        json_text = serialize_benchmark_run_json(run)
        text = serialize_benchmark_run_text(run)
        metadata = redacted_path_metadata(manifest.models[0])
        terminal_paths = terminal_manifest_paths(manifest)

        assert str(model_path) not in json_text
        assert str(model_path) not in text
        assert metadata == {"relative_path": "private/customer-model.lp"}
        assert terminal_paths == (("customer-model", model_path),)

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(
            "dwsolver.benchmarks.manifest._model_fields", lambda _: {"relative_path"}
        )
        object.__setattr__(manifest.models[0], "relative_path", None)
        object.__delattr__(manifest.models[0], "_manifest_relative_path")
        monkeypatch.setattr("dwsolver.benchmarks.manifest._model_fields", lambda _: set())
        object.__delattr__(manifest.models[0], "_path_hash")
        assert set(redacted_path_metadata(manifest.models[0])) == {"path_hash"}
        monkeypatch.undo()

    def test_serialized_contract_never_contains_absolute_model_path(
        self, manifest_path: Path, model_path: Path, tmp_path: Path
    ) -> None:
        manifest = load_benchmark_manifest(manifest_path)
        run = BenchmarkRun(
            schema_version="1.0",
            environment=_environment(),
            models=[],
            outcome=BenchmarkOutcome.SKIPPED,
        )

        json_text = run.model_dump_json() + manifest.model_dump_json()
        json_text += str(run)

        assert str(model_path) not in json_text
        assert str(tmp_path) not in json_text

    def test_empty_aggregation_uses_zero_statistics(self) -> None:
        aggregate = aggregate_repetitions([])
        assert aggregate.total_seconds.minimum == 0
        assert aggregate.total_seconds.maximum == 0

    def test_aggregation_has_min_median_max_and_mean_for_every_metric(self) -> None:
        samples = [
            _sample(
                1,
                parse_and_decompose_seconds=2,
                solve_seconds=5,
                total_seconds=8,
                peak_rss_bytes=100,
            ),
            _sample(
                2,
                parse_and_decompose_seconds=1,
                solve_seconds=3,
                total_seconds=4,
                peak_rss_bytes=300,
            ),
            _sample(
                3,
                parse_and_decompose_seconds=4,
                solve_seconds=4,
                total_seconds=9,
                peak_rss_bytes=200,
            ),
        ]

        aggregates = aggregate_repetitions(samples)

        assert isinstance(aggregates, AggregateMetrics)
        assert aggregates.parse_and_decompose_seconds == MetricAggregate(
            minimum=1, median=2, maximum=4, mean=7 / 3
        )
        assert aggregates.solve_seconds == MetricAggregate(minimum=3, median=4, maximum=5, mean=4)
        assert aggregates.total_seconds == MetricAggregate(minimum=4, median=8, maximum=9, mean=7)
        assert aggregates.peak_rss_bytes == MetricAggregate(
            minimum=100, median=200, maximum=300, mean=200
        )


class TestPlatformAndRunOutcomes:
    def test_unsupported_platform_is_explicit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("dwsolver.benchmarks.runner.sys.platform", "win32")

        run = run_external_model_benchmarks(manifest=None, explicitly_requested=True)

        assert run.outcome == BenchmarkOutcome.UNSUPPORTED_PLATFORM
        assert run.models == []
        assert "unsupported" in (run.message or "").lower()

    def test_explicit_missing_manifest_is_an_error(self) -> None:
        with pytest.raises(ValueError, match="manifest is required"):
            run_external_model_benchmarks(None, explicitly_requested=True)

    def test_no_manifest_is_a_skip_only_when_not_explicitly_requested(self) -> None:
        run = run_external_model_benchmarks(manifest=None, explicitly_requested=False)

        assert run.outcome == BenchmarkOutcome.SKIPPED
        assert run.models == []
        assert "manifest" in (run.message or "").lower()

    def test_no_manifest_skips_on_unsupported_platform(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("dwsolver.benchmarks.runner.sys.platform", "win32")
        assert run_external_model_benchmarks(None, explicitly_requested=False).outcome == (
            BenchmarkOutcome.SKIPPED
        )


class TestWorkerSupervision:
    @pytest.mark.parametrize("field", ["repetition", "max_iterations", "max_blocks"])
    def test_worker_request_validates_positive_limits(self, field: str) -> None:
        payload: dict[str, Any] = {"model_path": "model.lp"}
        payload[field] = 0
        with pytest.raises(ValidationError):
            WorkerRequest.model_validate(payload)

    def test_supported_platform_guard_is_explicit(self) -> None:
        require_supported_platform("linux")
        with pytest.raises(RuntimeError, match="unsupported"):
            require_supported_platform("win32")

    def test_execute_worker_normalizes_unsupported_oom_and_other_failure(
        self, model_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        request = WorkerRequest(model_path=str(model_path))
        monkeypatch.setattr("dwsolver.benchmarks.worker.is_supported_platform", lambda: False)
        unsupported = execute_worker_request(request)
        assert unsupported.outcome == "incomplete"
        assert unsupported.failure_reason == "unsupported-platform"

        monkeypatch.setattr("dwsolver.benchmarks.worker.is_supported_platform", lambda: True)
        monkeypatch.setattr(
            "dwsolver.benchmarks.worker.parse_standard_lp_text",
            lambda *args, **kwargs: (_ for _ in ()).throw(MemoryError("oom")),
        )
        oom = execute_worker_request(request)
        assert oom.outcome == "incomplete"
        assert oom.failure_reason == "oom"

        monkeypatch.setattr(
            "dwsolver.benchmarks.worker.parse_standard_lp_text",
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("bad model")),
        )
        failed = execute_worker_request(request)
        assert failed.outcome == "failed"
        assert failed.failure_reason == "model parse error: bad model"

    def test_worker_retains_sanitized_conversion_error(
        self, model_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        request = WorkerRequest(model_path=str(model_path))
        error = ValueError(f"unsupported domain in {model_path}")
        monkeypatch.setattr(
            "dwsolver.benchmarks.worker._convert_standard_lp",
            lambda *args, **kwargs: (_ for _ in ()).throw(error),
        )

        result = execute_worker_request(request)

        assert result.outcome == "failed"
        assert result.failure_reason == (
            "model conversion error: unsupported domain in [REDACTED_PATH]"
        )

    def test_worker_executes_conversion_and_solve_in_process(self, model_path: Path) -> None:
        result = execute_worker_request(
            WorkerRequest(
                model_path=str(model_path),
                model_id="direct",
                repetition=1,
                max_blocks=1,
                workers=1,
            )
        )

        assert result.completed
        assert result.solver_status in {"optimal", "iteration_limit"}
        assert result.dimensions == {"variables": 1, "constraints": 1, "nonzeros": 1}
        assert result.parse_and_decompose_seconds is not None
        assert result.solve_seconds is not None
        assert result.total_seconds is not None
        assert result.peak_rss_bytes is not None

    def test_worker_main_handles_invalid_and_valid_requests(self, model_path: Path) -> None:
        invalid_output = StringIO()
        assert worker_main(StringIO("{}\n"), invalid_output) == 2
        assert '"failure_reason":"nonzero-exit"' in invalid_output.getvalue()

        request = WorkerRequest(model_path=str(model_path), max_blocks=1)
        valid_output = StringIO()
        assert worker_main(StringIO(request.model_dump_json() + "\n"), valid_output) == 0
        assert WorkerResult.model_validate_json(valid_output.getvalue()).completed

    def test_worker_subprocess_returns_and_parses_result(self, model_path: Path) -> None:
        result = run_worker_process(
            WorkerRequest(model_path=str(model_path), model_id="subprocess", max_blocks=1),
            timeout_seconds=20,
        )

        assert result.completed
        assert result.model_id == "subprocess"
        assert result.repetition == 1
        assert result.failure_reason is None

    def test_worker_process_normalizes_timeout_nonzero_and_invalid_output(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        request = WorkerRequest(model_path="model.lp")

        class FakeProcess:
            returncode = 1

            def __init__(
                self, *, stdout: str = "", behavior: str = "ok", returncode: int = 1
            ) -> None:
                self.stdout = stdout
                self.behavior = behavior
                self.returncode = returncode

            def communicate(self, payload: str = "", timeout: float | None = None):
                if self.behavior == "timeout":
                    raise subprocess.TimeoutExpired("worker", timeout or 1, output="")
                if self.behavior == "interrupt":
                    raise KeyboardInterrupt
                return self.stdout, ""

            def poll(self):
                return None

            def kill(self):
                return None

        processes = iter(
            [
                FakeProcess(behavior="timeout"),
                FakeProcess(behavior="interrupt"),
                FakeProcess(stdout="not-json"),
                FakeProcess(
                    stdout=WorkerResult(
                        repetition=1,
                        outcome="failed",
                        failure_reason="model parse error: unsupported model",
                    ).model_dump_json(),
                ),
                FakeProcess(
                    stdout=WorkerResult(repetition=1, outcome="success").model_dump_json(),
                    returncode=0,
                ),
            ]
        )
        monkeypatch.setattr(
            "dwsolver.benchmarks.worker.subprocess.Popen", lambda *a, **k: next(processes)
        )
        monkeypatch.setattr("dwsolver.benchmarks.worker._kill_process", lambda process: ("", ""))

        assert run_worker_process(request, timeout_seconds=1).failure_reason == "timeout"
        assert run_worker_process(request).failure_reason == "interrupted"
        assert run_worker_process(request).failure_reason == "nonzero-exit"
        failed = run_worker_process(request)
        assert failed.outcome == "failed"
        assert failed.failure_reason == "model parse error: unsupported model"
        success = run_worker_process(request)
        assert success.failure_reason is None

    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            ({"returncode": 0}, None),
            ({"returncode": None}, None),
            ({"returncode": 1}, "nonzero-exit"),
            ({"returncode": -signal.SIGTERM}, "signal"),
            ({"returncode": -signal.SIGKILL, "oom": True}, "oom"),
            ({"returncode": None, "timed_out": True}, "timeout"),
            ({"returncode": None, "interrupted": True}, "interrupted"),
        ],
    )
    def test_worker_failures_have_normalized_reasons(
        self, kwargs: dict[str, Any], expected: str
    ) -> None:
        failure = classify_worker_failure(**kwargs)

        assert failure == expected

    def test_partial_repetitions_are_incomplete_and_retained(self) -> None:
        completed = [_sample(1)]
        result = ModelBenchmarkResult(
            id="partial",
            fingerprint="a" * 64,
            dimensions={"variables": 1, "constraints": 1, "nonzeros": 1},
            selected_block_count=1,
            solver_status="optimal",
            repetitions=completed,
            aggregates=aggregate_repetitions(completed),
            configured_repetitions=3,
            outcome=BenchmarkOutcome.INCOMPLETE,
            failure_reason="timeout",
        )

        assert result.outcome == BenchmarkOutcome.INCOMPLETE
        assert len(result.repetitions) == 1
        assert len(result.repetitions) < result.configured_repetitions
        assert result.aggregates.solve_seconds.maximum == 2

    def test_peak_rss_normalization_matches_platform_units(self) -> None:
        assert normalize_peak_rss(512, platform="linux") == 512 * 1024
        assert normalize_peak_rss(524_288, platform="darwin") == 524_288

    @pytest.mark.parametrize("platform", ["win32", "cygwin"])
    def test_peak_rss_rejects_unsupported_platforms(self, platform: str) -> None:
        with pytest.raises(RuntimeError, match="unsupported"):
            normalize_peak_rss(1, platform=platform)


class TestRunIsolationAndFingerprints:
    @pytest.mark.parametrize("repetitions", [0, -1])
    def test_invalid_repetition_override_is_rejected(
        self, manifest_path: Path, repetitions: int
    ) -> None:
        with pytest.raises(ValueError, match="repetitions"):
            run_external_model_benchmarks(manifest_path, repetitions=repetitions)

    def test_missing_and_malformed_models_do_not_abort_later_entries(
        self, tmp_path: Path, model_path: Path
    ) -> None:
        bad_path = tmp_path / "bad.lp"
        bad_path.write_text("not an LP")
        manifest = tmp_path / "models.yaml"
        manifest.write_text(
            f"repetitions: 1\nmodels:\n  - id: missing\n    path: missing.lp\n"
            f"  - id: malformed\n    path: {bad_path}\n"
            f"  - id: valid\n    path: {model_path}\n"
        )

        run = run_external_model_benchmarks(manifest)

        assert [model.outcome for model in run.models] == [
            BenchmarkOutcome.FAILED,
            BenchmarkOutcome.FAILED,
            BenchmarkOutcome.SUCCESS,
        ]
        assert run.outcome == BenchmarkOutcome.FAILED
        assert run.models[0].fingerprint is None
        assert run.models[0].dimensions is None
        assert run.models[1].dimensions is None

    def test_fingerprint_error_is_isolated(
        self, model_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from dwsolver.benchmarks import runner

        original = runner.fingerprint_model

        def fingerprint(path: Path) -> str:
            if path.name == "unreadable.lp":
                raise PermissionError("unreadable")
            return original(path)

        manifest = BenchmarkManifest(
            models=[
                BenchmarkModel(id="bad", path=model_path.with_name("unreadable.lp")),
                BenchmarkModel(id="good", path=model_path),
            ],
            repetitions=1,
        )
        monkeypatch.setattr(runner, "fingerprint_model", fingerprint)
        monkeypatch.setattr(runner, "run_isolated_repetition", lambda model, repetition: _sample())
        run = run_external_model_benchmarks(manifest)
        assert [result.outcome for result in run.models] == [
            BenchmarkOutcome.FAILED,
            BenchmarkOutcome.SUCCESS,
        ]
        assert run.models[0].fingerprint is None

    def test_effective_options_fingerprint_is_stable_and_sensitive(
        self, model_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "dwsolver.benchmarks.runner.run_isolated_repetition",
            lambda model, repetition: _sample(repetition),
        )
        model = BenchmarkModel(id="model", path=model_path)
        changed = BenchmarkModel(id="model", path=model_path, options={"workers": 2})
        first = run_external_model_benchmarks(BenchmarkManifest(models=[model], repetitions=1))
        repeat = run_external_model_benchmarks(BenchmarkManifest(models=[model], repetitions=2))
        other = run_external_model_benchmarks(BenchmarkManifest(models=[changed], repetitions=1))
        assert len(first.models[0].options_fingerprint) == 64
        assert first.models[0].options_fingerprint == repeat.models[0].options_fingerprint
        assert first.models[0].options_fingerprint != other.models[0].options_fingerprint

    def test_worker_parses_model_once(
        self, model_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from dwsolver.benchmarks import worker

        parse = worker.parse_standard_lp_text
        calls = 0

        def count_parses(text: str) -> Any:
            nonlocal calls
            calls += 1
            return parse(text)

        monkeypatch.setattr(worker, "parse_standard_lp_text", count_parses)
        result = worker.execute_worker_request(worker.WorkerRequest(model_path=str(model_path)))
        assert result.outcome == "success"
        assert result.dimensions == {"variables": 1, "constraints": 1, "nonzeros": 1}
        assert calls == 1

    def test_worker_timing_separates_phases_but_total_includes_startup(self) -> None:
        sample = _sample(
            parse_and_decompose_seconds=0.25,
            solve_seconds=0.5,
            total_seconds=1.0,
        )

        assert sample.total_seconds >= sample.parse_and_decompose_seconds
        assert sample.total_seconds >= sample.solve_seconds
        assert sample.total_seconds >= sample.parse_and_decompose_seconds + sample.solve_seconds

    def test_model_fingerprint_is_sha256_of_exact_bytes(self, model_path: Path) -> None:
        expected = hashlib.sha256(model_path.read_bytes()).hexdigest()

        fingerprint = fingerprint_model(model_path)

        assert fingerprint == expected
        assert len(fingerprint) == 64

    def test_fingerprint_changes_when_external_model_changes(self, model_path: Path) -> None:
        before = fingerprint_model(model_path)
        model_path.write_bytes(model_path.read_bytes() + b"\n* changed\n")

        assert fingerprint_model(model_path) != before

    def test_run_isolated_repetition_builds_complete_sample(
        self, manifest_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        manifest = load_benchmark_manifest(manifest_path)
        monkeypatch.setattr(
            "dwsolver.benchmarks.runner.run_worker_process",
            lambda *args, **kwargs: WorkerResult(
                repetition=2,
                model_id="customer-model",
                outcome="success",
                parse_and_decompose_seconds=0.1,
                solve_seconds=0.2,
                total_seconds=0.4,
                peak_rss_bytes=1024,
                dimensions={"variables": 1},
                selected_block_count=1,
                solver_status="optimal",
            ),
        )
        sample = run_isolated_repetition(manifest.models[0], 2)
        assert sample.repetition == 2
        assert sample.dimensions == {"variables": 1}

    def test_run_isolated_repetition_rejects_incomplete_worker_result(
        self, manifest_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        manifest = load_benchmark_manifest(manifest_path)
        monkeypatch.setattr(
            "dwsolver.benchmarks.runner.run_worker_process",
            lambda *args, **kwargs: WorkerResult(
                repetition=1,
                outcome="incomplete",
                failure_reason="timeout",
            ),
        )
        with pytest.raises(RuntimeError, match="timeout"):
            run_isolated_repetition(manifest.models[0], 1)

    def test_failure_of_one_model_does_not_erase_later_result(
        self,
        manifest_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        calls: list[str] = []

        def fake_worker(model: BenchmarkModel, repetition: int) -> BenchmarkSample:
            calls.append(model.id)
            if model.id == "bad":
                raise OSError("worker exited")
            return _sample(repetition)

        manifest = load_benchmark_manifest(manifest_path)
        model = manifest.models[0]
        two_models = BenchmarkManifest(
            models=[model.model_copy(update={"id": "bad"}), model],
            repetitions=1,
        )
        monkeypatch.setattr("dwsolver.benchmarks.runner.run_isolated_repetition", fake_worker)

        run = run_external_model_benchmarks(two_models, fail_fast=False)

        assert calls == ["bad", "customer-model"]
        assert [item.id for item in run.models] == ["bad", "customer-model"]
        assert [item.outcome for item in run.models] == [
            BenchmarkOutcome.INCOMPLETE,
            BenchmarkOutcome.SUCCESS,
        ]

    def test_failure_after_completed_repetition_is_incomplete(
        self, manifest_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_worker(model: BenchmarkModel, repetition: int) -> BenchmarkSample:
            if repetition == 2:
                raise IsolatedWorkerError(
                    BenchmarkOutcome.FAILED, "model conversion error: unsupported model"
                )
            return _sample(repetition)

        monkeypatch.setattr("dwsolver.benchmarks.runner.run_isolated_repetition", fake_worker)

        run = run_external_model_benchmarks(manifest_path, repetitions=3)

        assert run.models[0].outcome == BenchmarkOutcome.INCOMPLETE
        assert len(run.models[0].repetitions) == 1
        assert run.models[0].failure_reason == "model conversion error: unsupported model"

    def test_fail_fast_stops_after_first_model_failure(
        self,
        manifest_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        calls: list[str] = []

        def fake_worker(model: BenchmarkModel, repetition: int) -> BenchmarkSample:
            calls.append(model.id)
            raise RuntimeError("worker failed")

        manifest = load_benchmark_manifest(manifest_path)
        model = manifest.models[0]
        two_models = BenchmarkManifest(
            models=[
                model.model_copy(update={"id": "first"}),
                model.model_copy(update={"id": "second"}),
            ],
            repetitions=1,
        )
        monkeypatch.setattr("dwsolver.benchmarks.runner.run_isolated_repetition", fake_worker)

        run = run_external_model_benchmarks(two_models, fail_fast=True)

        assert calls == ["first"]
        assert len(run.models) == 1
        assert run.models[0].outcome == BenchmarkOutcome.INCOMPLETE

    def test_dimensions_and_block_count_are_preserved_per_model(
        self, manifest_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sample = _sample()
        sample = sample.model_copy(
            update={
                "dimensions": {"variables": 7, "constraints": 4, "nonzeros": 11},
                "selected_block_count": 3,
            }
        )
        monkeypatch.setattr(
            "dwsolver.benchmarks.runner.run_isolated_repetition",
            lambda model, repetition: sample,
        )

        run = run_external_model_benchmarks(manifest_path, repetitions=1)

        result = run.models[0]
        assert result.dimensions == {"variables": 7, "constraints": 4, "nonzeros": 11}
        assert result.selected_block_count == 3
