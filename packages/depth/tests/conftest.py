"""Shared fixtures: the committed rig calibration and depth configurations.

``config`` is #88's frozen ``sgbm-pilot-v1``, whose behaviour the original tests pin;
``config_v2`` is its successor and the default for new runs (#147).
"""

import json
from pathlib import Path

import pytest
from argus_depth.calibration import load_calibration, parse_calibration
from argus_depth.config import load_config

ROOT = Path(__file__).resolve().parents[3]
CALIBRATION = ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json"
CONFIG = ROOT / "config" / "depth" / "sgbm-pilot-v1.json"
CONFIG_V2 = ROOT / "config" / "depth" / "sgbm-pilot-v2.json"


@pytest.fixture
def calibration():
    return load_calibration(CALIBRATION)


@pytest.fixture
def config():
    return load_config(CONFIG)


@pytest.fixture
def config_v2():
    return load_config(CONFIG_V2)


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
