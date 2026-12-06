"""The model seam: a person model takes an RGB image and returns per-query person scores.

:class:`RtDetrPersonModel` is the real pinned RT-DETR checkpoint through Hugging Face
Transformers. It imports torch lazily, loads only verified local files and never contacts the
network. Tests substitute a controlled model with the same ``predict`` method.
"""

import time
from pathlib import Path
from typing import Protocol

import numpy as np

from argus_detection.config import DetectorConfig, WeightsMismatch, verify_weights
from argus_detection.postprocess import RawPrediction


class PersonModel(Protocol):
    def predict(self, rgb: np.ndarray) -> RawPrediction:
        """``rgb`` is an (H, W, 3) uint8 array of the source image."""
        ...

    def describe(self) -> dict:
        """Runtime facts for the run manifest (versions, device)."""
        ...


def check_loaded_processor(config: DetectorConfig, processor) -> None:
    """The processor as loaded (library defaults included) must match the declared steps."""

    pre = config.preprocessing
    actual = {
        "do_resize": bool(processor.do_resize),
        "size": (processor.size.height, processor.size.width),
        "resample": int(processor.resample),
        "do_rescale": bool(processor.do_rescale),
        "rescale_factor": float(processor.rescale_factor),
        "do_normalize": bool(processor.do_normalize),
        "do_pad": bool(processor.do_pad),
    }
    expected = {
        "do_resize": True,
        "size": (pre.resize.height_px, pre.resize.width_px),
        "resample": 2,  # PIL.Image.BILINEAR
        "do_rescale": True,
        "rescale_factor": pre.rescale_factor,
        "do_normalize": pre.normalize,
        "do_pad": pre.pad,
    }
    wrong = {k: actual[k] for k in expected if actual[k] != expected[k]}
    if wrong:
        raise WeightsMismatch(f"the loaded image processor differs from the config: {wrong}")


class RtDetrPersonModel:
    def __init__(self, config: DetectorConfig, weights_dir: Path, device: str | None = None):
        import torch
        import transformers
        from transformers import RTDetrForObjectDetection, RTDetrImageProcessorPil

        self.config = config
        self.weights_dir = Path(weights_dir)
        self.verified_files = verify_weights(config, self.weights_dir)
        self.device = device or config.runtime.device
        if self.device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but torch sees no CUDA device")
        self._torch = torch
        self._transformers_version = transformers.__version__
        # The PIL backend: the upstream resize semantics, and no torchvision dependency.
        self.processor = RTDetrImageProcessorPil.from_pretrained(
            self.weights_dir, local_files_only=True
        )
        check_loaded_processor(config, self.processor)
        self.model, info = RTDetrForObjectDetection.from_pretrained(
            self.weights_dir,
            local_files_only=True,
            dtype=torch.float32,
            output_loading_info=True,
        )
        self.loading_info = {key: sorted(map(str, value)) for key, value in info.items()}
        incomplete = {
            key: self.loading_info.get(key)
            for key in ("missing_keys", "mismatched_keys")
            if self.loading_info.get(key)
        }
        if incomplete:
            raise WeightsMismatch(f"the checkpoint did not load completely: {incomplete}")
        index = config.model.person_class_index
        label = self.model.config.id2label.get(index)
        if label != config.model.person_label:
            raise WeightsMismatch(f"class {index} is {label!r}, not {config.model.person_label!r}")
        self.model.to(self.device).eval()
        self.warmup_ms = None

    def warm_up(self) -> float:
        """One untimed-for-results inference so CUDA setup is not counted as frame latency."""

        blank = np.zeros((self.config.input.height_px, self.config.input.width_px, 3), np.uint8)
        start = time.perf_counter()
        self.predict(blank)
        self.warmup_ms = (time.perf_counter() - start) * 1e3
        return self.warmup_ms

    def _sync(self) -> None:
        if self.device == "cuda":
            self._torch.cuda.synchronize()

    def predict(self, rgb: np.ndarray) -> RawPrediction:
        torch = self._torch
        start = time.perf_counter()
        inputs = self.processor(images=rgb, return_tensors="pt", input_data_format="channels_last")
        pixel_values = inputs["pixel_values"].to(self.device)
        self._sync()
        preprocessed = time.perf_counter()
        with torch.inference_mode():
            outputs = self.model(pixel_values=pixel_values)
        logits = outputs.logits[0, :, self.config.model.person_class_index]
        scores = logits.sigmoid().float().cpu().numpy()
        boxes = outputs.pred_boxes[0].float().cpu().numpy()
        finished = time.perf_counter()
        return RawPrediction(
            person_scores=scores,
            boxes_cxcywh=boxes,
            preprocess_ms=(preprocessed - start) * 1e3,
            inference_ms=(finished - preprocessed) * 1e3,
        )

    def describe(self) -> dict:
        torch = self._torch
        facts = {
            "adapter": "RtDetrPersonModel",
            "weights_dir": str(self.weights_dir),
            "verified_files": self.verified_files,
            "device": self.device,
            "torch": torch.__version__,
            "torch_cuda": torch.version.cuda,
            "transformers": self._transformers_version,
            "processor": type(self.processor).__name__,
            "loading_info": self.loading_info,
            "warmup_ms": self.warmup_ms,
        }
        if self.device == "cuda":
            facts["gpu"] = torch.cuda.get_device_name(0)
            facts["gpu_max_memory_allocated_mb"] = round(
                torch.cuda.max_memory_allocated() / 2**20, 1
            )
            facts["gpu_max_memory_reserved_mb"] = round(torch.cuda.max_memory_reserved() / 2**20, 1)
        return facts
