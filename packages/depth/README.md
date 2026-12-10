# argus-depth (M2-DPT01, #88; matcher v2, M2-DPT02, #147)

The common stereo-depth procedure. It turns a detector region in the stereo rig's left image into an image-local, camera-frame person point, or an explicit unresolved result. One procedure serves every SLAM pipeline: it reads only the stereo pair, the rig calibration, the detector's regions and its own configuration. It reads no pose, map, simulator state or evaluator truth. Mission-frame projection belongs to Spatial Memory (#92).

- `calibration.py`: reads the rig's `calibration.json` and refuses a pair that is not rectified (identical pinhole intrinsics, no distortion, right camera along +x of the left with no rotation).
- `geometry.py`: disparity → depth (`Z = fx · baseline / d`) → left optical-frame point, and the calibrated body transform. Pure functions, tested against exact points.
- `disparity.py`: OpenCV CPU `StereoSGBM` on the grayscale pair, left as reference. Its raw fixed-point map is the kept evidence. With `left_padding_px` (v2), blank columns are added to the left of both images and cropped from the result, so the first 48 columns become searchable.
- `sampling.py`: the fixed rules `supported-core-mode/v1` (#88) and `/v2` (#147, v1 plus the search-ceiling guard). Each picks one *supported sample*: an actual pixel with its own disparity. It never pairs a pixel with a depth from elsewhere. Ambiguous, contaminated, invalid, missing or too-far depth stays unresolved, with a closed list of reasons; under `/v2` a sample at or above `ceiling_disparity_px` (47 px) is `too_near`, because the true surface may be nearer than the search reaches.
- `records.py`: per-capture `StereoFrameRecord` and per-region `DepthRegionRecord`. A region record keeps the pixel, disparity, depth, camera-frame point, body-frame point, the statistics the rule judged, and the contract's `DepthEvidence` unchanged.
- `config.py`: the versioned configuration in `config/depth/`. Each output records its hash. The default is `sgbm-pilot-v2` (#147); `--config config/depth/sgbm-pilot-v1.json` reproduces #88's runs, and v1 keeps its pinned hash.
- `pipeline.py`, `sources.py`, `cli.py`: the stereo pass (bag or live), the region pass, and run folders.

```bash
source /opt/ros/jazzy/setup.bash   # bag and live only
uv run --frozen argus-depth bag --bag <frame set>/bag --detections <detector run> --out data/runs/<new>
uv run --frozen argus-depth live --out data/runs/<new> --duration-s 100
uv run --frozen argus-depth regions --run data/runs/<stereo run> --detections <detector run>
```

The procedure, the reference it estimates, the tuning and the evidence are in [the M2-DPT01 evidence](../../docs/evidence/m2-dpt01.md); the v2 comparison with v1 is in [the M2-DPT02 evidence](../../docs/evidence/m2-dpt02.md). The unit tests use exact synthetic disparities and a synthetic stereo pair; they do not show how the procedure performs on rendered scenes.
