"""The simulator build must fail rather than ship missing or unpinned scene assets."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("scene_assets", ROOT / "docker/cache-scene-assets.py")
assert spec is not None and spec.loader is not None
assets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assets)


def config(tmp_path):
    path = tmp_path / "assets.json"
    path.write_text(
        json.dumps(
            {"people": {"person": {"uri": "https://fuel.gazebosim.org/1.0/Owner/models/Person/3"}}}
        )
    )
    return path


def test_build_downloads_to_the_persistent_image_cache(tmp_path, monkeypatch):
    cache = tmp_path / "image-cache"

    def download(command, *, env, check):
        assert command == [
            "gz",
            "fuel",
            "download",
            "-u",
            "https://fuel.gazebosim.org/1.0/Owner/models/Person/3",
        ]
        assert check and env["GZ_FUEL_CACHE_PATH"] == str(cache)
        model = cache / "fuel.gazebosim.org/owner/models/person/3"
        model.mkdir(parents=True)
        (model / "model.config").write_text("config")
        (model / "model.sdf").write_text('<sdf version="1.6"><model name="person"/></sdf>')

    monkeypatch.setattr(assets.subprocess, "run", download)
    assets.fetch(config(tmp_path), cache)


def test_a_successful_cli_without_the_requested_model_fails_the_build(tmp_path, monkeypatch):
    monkeypatch.setattr(assets.subprocess, "run", lambda *args, **kwargs: None)
    with pytest.raises(RuntimeError, match="Fuel download did not provide"):
        assets.fetch(config(tmp_path), tmp_path / "cache")


def test_a_download_error_fails_the_build(tmp_path, monkeypatch):
    def fail(command, **kwargs):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(assets.subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        assets.fetch(config(tmp_path), tmp_path / "cache")


def test_preparation_removes_only_the_declared_detector_and_records_provenance(tmp_path):
    source = (
        '<sdf version="1.6"><model name="person">'
        "<include><uri>https://example.org/unpinned-detector</uri></include>"
        '<link name="person"><collision name="solid"/><visual name="person"/></link>'
        "</model></sdf>"
    )
    (tmp_path / "model.sdf").write_text(source)
    asset = {
        "uri": "https://fuel.gazebosim.org/1.0/Owner/models/Person/3",
        "excluded_includes": ["https://example.org/unpinned-detector"],
    }
    assets.prepare_model(tmp_path, asset)
    root = assets.ET.parse(tmp_path / "model.sdf").getroot()
    assert not root.findall(".//include")
    assert root.find(".//collision").attrib["name"] == "solid"
    assert root.find(".//visual").attrib["name"] == "person"
    provenance = json.loads((tmp_path / "argus-source.json").read_text())
    assert provenance["uri"] == asset["uri"]
    assert provenance["excluded_includes"] == asset["excluded_includes"]
    assert provenance["upstream_sdf_sha256"] != provenance["prepared_sdf_sha256"]
    # A second invocation on the prepared cache retains its original provenance.
    assets.prepare_model(tmp_path, asset)
    assert json.loads((tmp_path / "argus-source.json").read_text()) == provenance


def test_an_unexpected_nested_dependency_fails_the_build(tmp_path):
    (tmp_path / "model.sdf").write_text(
        "<sdf><model><include><uri>https://example.org/new-model</uri></include></model></sdf>"
    )
    with pytest.raises(RuntimeError, match="undeclared nested model dependency"):
        assets.prepare_model(tmp_path, {"uri": "https://example.org/person"})


@pytest.mark.parametrize("version", ["", "tip", "0", "../3"])
def test_unpinned_or_invalid_model_versions_are_rejected(tmp_path, version):
    with pytest.raises(ValueError, match="pinned Gazebo Fuel model URI"):
        assets.model_directory(
            tmp_path, f"https://fuel.gazebosim.org/1.0/Owner/models/Person/{version}"
        )
