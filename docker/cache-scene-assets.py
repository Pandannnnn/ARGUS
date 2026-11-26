#!/usr/bin/env python3
"""Fetch the versioned flood-scene models into the simulator image's Fuel cache."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree as ET


def model_directory(cache: Path, uri: str) -> Path:
    """Fuel stores model and owner names in lowercase, retaining the pinned version."""

    url = urlparse(uri)
    parts = unquote(url.path).strip("/").split("/")
    if (
        url.scheme != "https"
        or url.netloc != "fuel.gazebosim.org"
        or url.query
        or url.fragment
        or len(parts) != 5
        or parts[0] != "1.0"
        or parts[2] != "models"
        or not parts[4].isdigit()
        or int(parts[4]) < 1
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise ValueError(f"expected a pinned Gazebo Fuel model URI: {uri}")
    return cache / url.netloc / parts[1].lower() / "models" / parts[3].lower() / parts[4]


def fetch(assets: Path, cache: Path) -> None:
    cache = cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GZ_FUEL_CACHE_PATH=str(cache))
    for asset in json.loads(assets.read_text())["people"].values():
        uri = asset["uri"]
        directory = model_directory(cache, uri)
        subprocess.run(["gz", "fuel", "download", "-u", uri], env=env, check=True)
        # Some CLI failures only log an error. Never bake an incomplete cache into the image.
        for filename in ("model.config", "model.sdf"):
            if not (directory / filename).is_file():
                raise RuntimeError(f"Fuel download did not provide {directory / filename}")
        prepare_model(directory, asset)


def prepare_model(directory: Path, asset: dict) -> None:
    """Remove explicitly excluded upstream includes; reject new hidden model dependencies."""

    path = directory / "model.sdf"
    source = path.read_bytes()
    root = ET.fromstring(source)
    excluded = set(asset.get("excluded_includes", []))
    removed = []
    for parent in root.iter():
        for include in list(parent.findall("include")):
            uri = include.findtext("uri")
            if uri not in excluded:
                raise RuntimeError(f"undeclared nested model dependency in {asset['uri']}: {uri}")
            parent.remove(include)
            removed.append(uri)
    if removed:
        path.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        (directory / "argus-source.json").write_text(
            json.dumps(
                {
                    "uri": asset["uri"],
                    "upstream_sdf_sha256": hashlib.sha256(source).hexdigest(),
                    "prepared_sdf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "excluded_includes": removed,
                },
                indent=2,
            )
            + "\n"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--cache-dir", required=True, type=Path)
    args = parser.parse_args()
    fetch(args.assets, args.cache_dir)


if __name__ == "__main__":
    main()
