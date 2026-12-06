"""Shared fixtures: the committed rig calibration and depth configuration."""

import json
from pathlib import Path

import pytest
from argus_depth.calibration import load_calibration, parse_calibration
from argus_depth.config import load_config

ROOT = Path(__file__).resolve().parents[3]
CALIBRATION = ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json"
CONFIG = ROOT / "config" / "depth" / "sgbm-pilot-v1.json"


@pytest.fixture
def calibration():
    return load_calibration(CALIBRATION)


@pytest.fixture
def config():
    return load_config(CONFIG)


@pytest.fixture
def calibration_data():
    return json.loads(CALIBRATION.read_text())


@pytest.fixture
def calibration_with(calibration_data):
    """Parse the committed calibration with nested ``a__b__c=value`` changes applied."""

    def build(**changes):
        data = json.loads(json.dumps(calibration_data))
        for path, value in changes.items():
            *parents, leaf = path.split("__")
            node = data
            for key in parents:
                node = node[key]
            node[leaf] = value
        return parse_calibration(json.dumps(data).encode())

    return build
