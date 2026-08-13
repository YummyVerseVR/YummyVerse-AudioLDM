import hashlib
import json
import sys
import types
import wave

import pytest

import worker_cli


def wav_bytes(rate=16000, frames=163840):
    import io

    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\0\0" * frames)
    return stream.getvalue()


def install_fake_controller(monkeypatch, data):
    class FakeController:
        def __init__(self, checkpoint, config, logger):
            self.directory = None

        def set_savepath(self, directory):
            self.directory = directory

        def generate_audio(self, identifier, prompt):
            path = self.directory + "/generated.wav"
            with open(path, "wb") as stream:
                stream.write(data)

    module = types.ModuleType("controller")
    module.AudioLDMController = FakeController
    monkeypatch.setitem(sys.modules, "controller", module)
    client = types.ModuleType("pylognet.client")
    client.LoggingClient = lambda *args, **kwargs: object()
    package = types.ModuleType("pylognet")
    package.client = client
    monkeypatch.setitem(sys.modules, "pylognet", package)
    monkeypatch.setitem(sys.modules, "pylognet.client", client)


def config_file(tmp_path):
    path = tmp_path / "config.json"
    model = tmp_path / "model.yaml"
    model.write_text("model: fake")
    path.write_text(json.dumps({"config": str(model), "checkpoint": str(tmp_path / "model.ckpt")}))
    return path


def test_parse_args_requires_worker_paths():
    args = worker_cli.parse_args(["--prompt", "rain", "--output", "x.wav", "--config", "c.json", "--manifest", "m.json"])
    assert args.prompt == "rain"
    assert args.manifest == "m.json"


def test_run_publishes_wav_and_manifest(tmp_path, monkeypatch):
    data = wav_bytes()
    install_fake_controller(monkeypatch, data)
    output = tmp_path / "published.wav"
    manifest_path = tmp_path / "published.json"
    manifest = worker_cli.run(worker_cli.parse_args([
        "--prompt", "rain", "--output", str(output), "--config", str(config_file(tmp_path)),
        "--manifest", str(manifest_path),
    ]))
    assert output.read_bytes() == data
    assert manifest["sha256"] == hashlib.sha256(data).hexdigest()
    assert json.loads(manifest_path.read_text()) == manifest
    assert manifest["wav_metadata"]["sample_rate_hz"] == 16000


def test_invalid_wav_does_not_create_manifest(tmp_path, monkeypatch):
    install_fake_controller(monkeypatch, wav_bytes(rate=8000))
    output = tmp_path / "published.wav"
    manifest_path = tmp_path / "published.json"
    with pytest.raises(worker_cli.WorkerError, match="sample rate"):
        worker_cli.run(worker_cli.parse_args([
            "--prompt", "rain", "--output", str(output), "--config", str(config_file(tmp_path)),
            "--manifest", str(manifest_path),
        ]))
    assert not manifest_path.exists()


def test_output_directory_is_rejected_before_model_load(tmp_path, monkeypatch):
    called = False

    def fail(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("controller should not load")

    monkeypatch.setattr(worker_cli, "_load_controller", fail)
    output = tmp_path / "directory"
    output.mkdir()
    with pytest.raises(worker_cli.WorkerError, match="directory"):
        worker_cli.run(worker_cli.parse_args([
            "--prompt", "rain", "--output", str(output), "--config", str(config_file(tmp_path)),
            "--manifest", str(tmp_path / "m.json"),
        ]))
    assert not called
