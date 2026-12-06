#!/usr/bin/env python3
"""M5-REP01 (#89) raw stereo/IMU record, verify/inspect and replay: see README.md.

python3 experiments/replay/raw_replay.py --help
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from argus_replay.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
