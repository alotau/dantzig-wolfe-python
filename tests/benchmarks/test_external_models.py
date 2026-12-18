"""Phase-one contracts for opt-in external-model performance benchmarks.

The benchmark package is intentionally absent while these tests are red. They
specify the public contracts that Phase 2 and Phase 3 must implement.
"""

from __future__ import annotations

import hashlib
import json
import signal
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
    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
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
            BenchmarkOutcome.INCOMPLETE,
            BenchmarkOutcome.INCOMPLETE,
            BenchmarkOutcome.SUCCESS,
        ]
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
            BenchmarkOutcome.INCOMPLETE,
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
