# argus-detection (M2-DET01, #87)

Pretrained RGB person detection on the stereo rig's left camera. It turns selected camera images into image-local person regions. It holds no poses, depth or world coordinates, and it never reads evaluator truth.

- `selection.py`: the fixed sensor-time policy. The first frame captured in each 0.5 s bin of simulation time is selected, independent of SLAM keyframes, arrival order and detector load.
- `config.py`: the versioned configuration in `config/detection/`, which holds the weight pins, preprocessing, thresholds, selection and queue. Files whose hashes differ from the pins are refused.
- `model.py`: the model seam, with the real `PekingU/rtdetr_r18vd` adapter (torch and Transformers, local files only).
- `postprocess.py`: maps the model's normalized boxes onto the source image and keeps scored regions.
- `records.py`: one `FrameRecord` per selected image. Each region embeds the observation contract's `Detection` unchanged.
- `pipeline.py`, `sources.py`, `cli.py`: run folders, the live ROS 2 topic, recorded bags, identical-image replay and annotation.

The default install has only NumPy and Pillow. The real model is the `model` extra:

```bash
uv sync --frozen --all-packages --extra model
uv run --frozen argus-detect verify --image some.png
```

A plain `uv sync --frozen --all-packages` removes torch again. The `live` and `bag` sources also need ROS 2 Jazzy's Python path (`source /opt/ros/jazzy/setup.bash`). NumPy stays below 2 because ROS 2 Jazzy's Python modules are built against NumPy 1.26.

The commands, the run layout and the evidence are in [the M2-DET01 evidence](../../docs/evidence/m2-det01.md). The tests use a stub model. They do not show how the real model performs.
