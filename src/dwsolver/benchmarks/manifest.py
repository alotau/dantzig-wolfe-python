"""Loading and validation for local external-model benchmark manifests."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import yaml

from .models import BenchmarkManifest, BenchmarkModel

if TYPE_CHECKING:
    from os import PathLike


_RELATIVE_PATH_FIELDS = ("manifest_relative_path", "relative_path")
_PATH_HASH_FIELD = "path_hash"


def _path_text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _path_hash(path: Path) -> str:
    """Return a deterministic, non-reversible identifier for a local path."""
    return hashlib.sha256(str(path).encode("utf-8")).hexdigest()


def _model_fields(model_type: type[BenchmarkModel]) -> set[str]:
    """Read Pydantic fields without coupling this module to its implementation details."""
    fields = getattr(model_type, "model_fields", {})
    return set(fields)


def _add_private_path_metadata(
    model: BenchmarkModel,
    *,
    relative_path: str | None,
    resolved_path: Path,
) -> None:
    # Private data is deliberately omitted by Pydantic serialization and reprs. It is
    # retained only for the terminal display helper below.
    object.__setattr__(model, "_manifest_relative_path", relative_path)
    object.__setattr__(model, "_resolved_path", resolved_path)
    object.__setattr__(model, "_path_hash", _path_hash(resolved_path))


def _validated_model_payload(
    raw_model: Mapping[str, Any],
    *,
    manifest_directory: Path,
    index: int,
) -> dict[str, Any]:
    payload = dict(raw_model)
    path_label = f"models[{index}].path"
    raw_path = Path(_path_text(payload.get("path"), field=path_label))
    relative_path = None if raw_path.is_absolute() else raw_path.as_posix()
    resolved_path = raw_path if raw_path.is_absolute() else manifest_directory / raw_path
    resolved_path = resolved_path.resolve()
    if not resolved_path.is_file():
        raise ValueError(f"{path_label} does not reference an existing file")

    payload["path"] = resolved_path

    fields = _model_fields(BenchmarkModel)
    for relative_field in _RELATIVE_PATH_FIELDS:
        if relative_field in fields:
            payload[relative_field] = relative_path
            break
    if _PATH_HASH_FIELD in fields:
        payload[_PATH_HASH_FIELD] = _path_hash(resolved_path)

    return payload


def _reject_duplicate_ids(manifest: BenchmarkManifest) -> None:
    seen: set[str] = set()
    duplicates: list[str] = []
    for model in manifest.models:
        if model.id in seen and model.id not in duplicates:
            duplicates.append(model.id)
        seen.add(model.id)
    if duplicates:
        joined = ", ".join(repr(item) for item in duplicates)
        raise ValueError(f"duplicate benchmark model id(s): {joined}")


def load_benchmark_manifest(path: str | PathLike[str]) -> BenchmarkManifest:
    """Load and exactly validate a YAML benchmark manifest.

    Relative model paths are resolved from the manifest's directory. Resolved
    local paths remain available to the coordinator, while serialized metadata is
    limited to an original manifest-relative path or a path hash when the model
    supports those fields.
    """
    manifest_path = Path(path)
    try:
        source = manifest_path.read_text(encoding="utf-8")
    except OSError:
        raise

    try:
        raw = yaml.safe_load(source)
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid benchmark manifest YAML: {exc}") from exc

    if not isinstance(raw, Mapping):
        raise ValueError("benchmark manifest must be a YAML mapping")

    payload = dict(raw)
    raw_models = payload.get("models")
    if raw_models is not None and not isinstance(raw_models, list):
        raise ValueError("models must be a YAML sequence")

    metadata: list[tuple[str | None, Path]] = []
    if isinstance(raw_models, list):
        validated_models: list[Any] = []
        for index, raw_model in enumerate(raw_models):
            if not isinstance(raw_model, Mapping):
                raise ValueError(f"models[{index}] must be a mapping")
            raw_model_mapping = cast(Mapping[str, Any], raw_model)
            model_payload = _validated_model_payload(
                raw_model_mapping,
                manifest_directory=manifest_path.parent.resolve(),
                index=index,
            )
            raw_path = Path(
                _path_text(raw_model_mapping.get("path"), field=f"models[{index}].path")
            )
            relative_path = None if raw_path.is_absolute() else raw_path.as_posix()
            metadata.append((relative_path, cast(Path, model_payload["path"])))
            validated_models.append(model_payload)
        payload["models"] = validated_models

    manifest = BenchmarkManifest.model_validate(payload)
    _reject_duplicate_ids(manifest)

    for model, (relative_path, resolved_path) in zip(manifest.models, metadata, strict=True):
        _add_private_path_metadata(
            model,
            relative_path=relative_path,
            resolved_path=resolved_path,
        )

    return manifest


def redacted_path_metadata(model: BenchmarkModel) -> dict[str, str]:
    """Return serializable path metadata that never contains a resolved path."""
    fields = _model_fields(type(model))
    relative_path: str | None = None
    for relative_field in _RELATIVE_PATH_FIELDS:
        if relative_field in fields:
            candidate = getattr(model, relative_field)
            if candidate is not None:
                relative_path = str(candidate)
            break
    if relative_path is None:
        relative_path = cast(str | None, getattr(model, "_manifest_relative_path", None))
    if relative_path is not None:
        return {"relative_path": relative_path}

    path_hash = getattr(model, _PATH_HASH_FIELD, None) or getattr(model, "_path_hash", None)
    if path_hash is None:
        path_hash = _path_hash(Path(model.path).resolve())
    return {"path_hash": str(path_hash)}


def resolved_path_for_terminal(model: BenchmarkModel) -> Path:
    """Expose a resolved model path for an explicit terminal-only view.

    This helper must not be called by JSON/text report serialization code.
    """
    return cast(Path, getattr(model, "_resolved_path", Path(model.path).resolve()))


def terminal_manifest_paths(manifest: BenchmarkManifest) -> tuple[tuple[str, Path], ...]:
    """Return stable IDs and local resolved paths for terminal-only diagnostics."""
    return tuple((model.id, resolved_path_for_terminal(model)) for model in manifest.models)
