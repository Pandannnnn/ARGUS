#!/usr/bin/env python3
"""M3-ORB01 (#90) ORB-SLAM3 stereo-inertial feasibility: settings and history analysis.

python3 experiments/slam/orbslam3/orb01.py settings --calibration <calibration.json> --out <yaml>
uv run --frozen python experiments/slam/orbslam3/orb01.py analyze <run-dir> --calibration <json>

See README.md in this folder.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from argus_orb01.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
