# argus-depth (M2-DPT01, #88)

The common stereo-depth procedure. It turns a detector region in the stereo rig's left image into an image-local, camera-frame person point, or an explicit unresolved result. One procedure serves every SLAM pipeline: it reads only the stereo pair, the rig calibration, the detector's regions and its own configuration. It reads no pose, map, simulator state or evaluator truth. Mission-frame projection belongs to Spatial Memory (#92).

- `calibration.py`: reads the rig's `calibration.json` and refuses a pair that is not rectified (identical pinhole intrinsics, no distortion, right camera along +x of the left with no rotation).
- `geometry.py`: disparity → depth (`Z = fx · baseline / d`) → left optical-frame point, and the calibrated body transform. Pure functions, tested against exact points.
- `disparity.py`: OpenCV CPU `StereoSGBM` on the grayscale pair, left as reference. Its raw fixed-point map is the kept evidence.
- `sampling.py`: the fixed rule `supported-core-mode/v1`, which picks one *supported sample*: an actual pixel with its own disparity. It never pairs a pixel with a depth from elsewhere. Ambiguous, contaminated, invalid, missing or too-far depth stays unresolved, with a closed list of reasons.
- `records.py`: per-capture `StereoFrameRecord` and per-region `DepthRegionRecord`. A region record keeps the pixel, disparity, depth, camera-frame point, body-frame point, the statistics the rule judged, and the contract's `DepthEvidence` unchanged.
- `config.py`: the versioned configuration in `config/depth/`. Each output records its hash.
- `pipeline.py`, `sources.py`, `cli.py`: the stereo pass (bag or live), the region pass, and run folders.

```bash
source /opt/ros/jazzy/setup.bash   # bag and live only
uv run --frozen argus-depth bag --bag <frame set>/bag --detections <detector run> --out data/runs/<new>
uv run --frozen argus-depth live --out data/runs/<new> --duration-s 100
uv run --frozen argus-depth regions --run data/runs/<stereo run> --detections <detector run>
```

The procedure, the reference it estimates, the tuning and the evidence are in [the M2-DPT01 evidence](../../docs/evidence/m2-dpt01.md). The unit tests use exact synthetic disparities and a synthetic stereo pair; they do not show how the procedure performs on rendered scenes.
