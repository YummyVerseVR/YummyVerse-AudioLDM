"""One-shot AudioLDM worker adapter.

This module deliberately does not import the model controller at import time.  A
worker process can therefore validate its invocation (and tests can import this
module) without requiring CUDA or the model checkpoint to be available.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid
import wave


class WorkerError(RuntimeError):
    """An invocation or generated artifact is invalid."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate one AudioLDM WAV artifact")
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--output", required=True, help="Exact published WAV path")
    parser.add_argument("--config", required=True, help="AudioLDM JSON configuration")
    parser.add_argument("--manifest", required=True, help="Exact manifest JSON path")
    return parser.parse_args(argv)


def _read_config(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as stream:
            config = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkerError(f"invalid config JSON: {exc}") from exc
    if not isinstance(config, dict):
        raise WorkerError("config JSON must contain an object")
    for key in ("config", "checkpoint"):
        if not isinstance(config.get(key), str) or not config[key]:
            raise WorkerError(f"config must contain a non-empty string '{key}'")
    return config


def _wav_metadata(path: Path) -> dict:
    try:
        with wave.open(str(path), "rb") as wav:
            if wav.getcomptype() != "NONE":
                raise WorkerError("generated WAV is compressed")
            sample_rate = wav.getframerate()
            frames = wav.getnframes()
            duration = frames / sample_rate if sample_rate else 0.0
            metadata = {
                "sample_rate_hz": sample_rate,
                "duration_seconds": duration,
                "duration_target_seconds": 10.24,
                "channels": wav.getnchannels(),
                "sample_width_bytes": wav.getsampwidth(),
                "frame_count": frames,
            }
    except (OSError, wave.Error) as exc:
        raise WorkerError(f"generated file is not a readable WAV: {exc}") from exc
    if sample_rate != 16000:
        raise WorkerError(f"generated WAV sample rate is {sample_rate}, expected 16000")
    if abs(duration - 10.24) > 0.05:
        raise WorkerError(f"generated WAV duration is {duration:.4f}s, expected about 10.24s")
    return metadata


def _load_controller(config: dict):
    # Keep all project/model imports below validation and out of module scope.
    import yaml
    from controller import AudioLDMController
    from pylognet.client import LoggingClient

    config_path = Path(config["config"])
    try:
        with config_path.open(encoding="utf-8") as stream:
            model_config = yaml.load(stream, Loader=yaml.FullLoader)
    except (OSError, yaml.YAMLError) as exc:
        raise WorkerError(f"cannot read model config: {exc}") from exc
    endpoints = config.get("endpoints", {})
    logger = LoggingClient(
        "YummyAudioGenWorker",
        endpoints.get("logger", "http://localhost:9000"),
        disable=not config.get("system", {}).get("enable_logging", False),
    )
    return AudioLDMController(config["checkpoint"], model_config, logger)


def _write_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def run(args: argparse.Namespace) -> dict:
    config = _read_config(Path(args.config))
    output = Path(args.output)
    manifest_path = Path(args.manifest)
    if output == manifest_path:
        raise WorkerError("output and manifest paths must differ")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and output.is_dir():
        raise WorkerError("output path is a directory")

    controller = _load_controller(config)
    with tempfile.TemporaryDirectory(prefix="audioldm-worker-") as workdir:
        controller.set_savepath(workdir)
        controller.generate_audio(uuid.uuid4().hex, args.prompt)
        candidates = [p for p in Path(workdir).rglob("*") if p.is_file() and p.suffix.lower() == ".wav"]
        if len(candidates) != 1:
            raise WorkerError(f"expected exactly one generated WAV, found {len(candidates)}")
        metadata = _wav_metadata(candidates[0])
        digest = hashlib.sha256(candidates[0].read_bytes()).hexdigest()
        temporary_output = output.with_name(f".{output.name}.{uuid.uuid4().hex}.tmp")
        try:
            shutil.copyfile(candidates[0], temporary_output)
            os.replace(temporary_output, output)
        finally:
            if temporary_output.exists():
                temporary_output.unlink()

    manifest = {
        "artifact_type": "WAV",
        "media_type": "audio/wav",
        "path": output.name,
        "sha256": digest,
        "wav_metadata": metadata,
    }
    _write_manifest(manifest_path, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    try:
        run(parse_args(argv))
    except (WorkerError, OSError, RuntimeError, ValueError) as exc:
        print(f"worker failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
