"""Run one checkpoint over a fixed pair set, and the records every VLM run writes.

A run folder (always under the git-ignored ``data/``) holds:

- ``run.json``: the config and its hashes, the prompt hash, the pair set and its hash, model
  pins and runtime versions, the git commit and, at the end, the model's runtime facts;
- ``results.jsonl``: one :class:`VlmResult` per request, in completion order;
- ``summary.json``: counts, schema validity, latency, tokens and memory.

Each result embeds the observation contract's provisional
:class:`~argus_contracts.observations.SemanticAnnotation`. A reply that does not validate is
still ``completed`` with its raw text kept and ``structured`` empty; ``schema_valid`` and
``schema_error`` say why. Only an inference error is ``failed``; a request dropped from the
live queue is ``skipped``. The description is a model claim about the images, not truth.
"""

import json
import os
import resource
import statistics
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest
from argus_contracts.observations import AnnotationStatus, SemanticAnnotation
from argus_detection.pipeline import git_state
from pydantic import UUID4, Field, FiniteFloat

from argus_vlm.config import VlmConfig, file_sha256
from argus_vlm.description import parse_reply
from argus_vlm.model import Generation, VlmModel
from argus_vlm.pairs import PairRecord, open_pair

RESULT_KIND = "argus.vlm-result"


class Timing(ContractModel):
    """Wall-clock times (ns) and durations (ms). Simulation time is the capture time alone."""

    source_received_wall_ns: int | None = Field(default=None, ge=0)
    """When the detector received the frame (live runs)."""
    detector_finished_wall_ns: int | None = Field(default=None, ge=0)
    enqueued_wall_ns: int | None = Field(default=None, ge=0)
    started_wall_ns: int = Field(ge=0)
    finished_wall_ns: int = Field(ge=0)
    preprocess_ms: FiniteFloat | None = Field(default=None, ge=0)
    generate_ms: FiniteFloat | None = Field(default=None, ge=0)

    @property
    def request_ms(self) -> float:
        return (self.finished_wall_ns - self.started_wall_ns) / 1e6

    @property
    def evidence_age_ms(self) -> float | None:
        """Frame receipt to finished description: how old the evidence is when described."""

        if self.source_received_wall_ns is None:
            return None
        return (self.finished_wall_ns - self.source_received_wall_ns) / 1e6

    @property
    def queue_wait_ms(self) -> float | None:
        if self.enqueued_wall_ns is None:
            return None
        return (self.started_wall_ns - self.enqueued_wall_ns) / 1e6


class Tokens(ContractModel):
    prompt: int = Field(ge=0)
    generated: int = Field(ge=0)
    hit_limit: bool


class VlmResult(ContractModel):
    schema_version: SchemaVersion
    kind: Literal["argus.vlm-result"]
    run_id: UUID4
    pair_id: UUID4
    image_id: Annotated[str, Field(min_length=1, max_length=200)]
    candidate_id: uuid.UUID
    config_id: Annotated[str, Field(min_length=1, max_length=64)]
    config_sha256: Sha256Digest
    annotation: SemanticAnnotation
    schema_valid: bool
    schema_error: Annotated[str, Field(max_length=300)] | None = None
    generated: Annotated[str, Field(max_length=8000)] | None = None
    """Everything the model generated, per question or turn, when the reply was assembled from
    several generations (``per_field``, ``two_step``); the reply alone is ``raw_output``."""
    tokens: Tokens | None = None
    timing: Timing


def now() -> datetime:
    return datetime.now(UTC)


def annotate(
    config: VlmConfig,
    run_id: uuid.UUID,
    pair: PairRecord,
    status: AnnotationStatus,
    requested_at: datetime,
    timing: Timing,
    generation: Generation | None = None,
    reason: str | None = None,
) -> VlmResult:
    parsed = parse_reply(generation.reply, config.output.parse) if generation else None
    done = status is not AnnotationStatus.PENDING
    annotation = SemanticAnnotation(
        annotation_id=uuid.uuid4(),
        capture_id=pair.pair_id,
        capture_time_ns=pair.capture_time_ns,
        status=status,
        model=config.model.repo_id,
        model_revision=config.model.revision,
        precision=config.runtime.dtype,
        prompt_sha256=config.prompt.sha256,
        requested_at=requested_at,
        finished_at=now() if done else None,
        raw_output=generation.reply if generation else None,
        structured=(
            parsed.description.model_dump(mode="json")
            if parsed is not None and parsed.valid
            else None
        ),
        reason=reason,
    )
    return VlmResult(
        schema_version=1,
        kind=RESULT_KIND,
        run_id=run_id,
        pair_id=pair.pair_id,
        image_id=pair.image_id,
        candidate_id=pair.candidate_id,
        config_id=config.config_id,
        config_sha256=config.sha256,
        annotation=annotation,
        schema_valid=bool(parsed and parsed.valid),
        schema_error=parsed.error if parsed else None,
        generated=(
            generation.generated if generation and config.output.strategy != "single" else None
        ),
        tokens=(
            Tokens(
                prompt=generation.prompt_tokens,
                generated=generation.generated_tokens,
                hit_limit=generation.hit_token_limit,
            )
            if generation
            else None
        ),
        timing=timing,
    )


def describe_pair(
    config: VlmConfig,
    model: VlmModel,
    run_id: uuid.UUID,
    pair: PairRecord,
    crop,
    context,
    timing: dict | None = None,
) -> VlmResult:
    """One request. An exception becomes a ``failed`` result, never a lost request."""

    requested_at = now()
    started = time.time_ns()
    try:
        generation = model.generate(crop, context)
    except Exception as error:  # noqa: BLE001 - every failure is retained as a record
        return annotate(
            config,
            run_id,
            pair,
            AnnotationStatus.FAILED,
            requested_at,
            Timing(**(timing or {}), started_wall_ns=started, finished_wall_ns=time.time_ns()),
            reason=f"{type(error).__name__}: {error}"[:500],
        )
    return annotate(
        config,
        run_id,
        pair,
        AnnotationStatus.COMPLETED,
        requested_at,
        Timing(
            **(timing or {}),
            started_wall_ns=started,
            finished_wall_ns=time.time_ns(),
            preprocess_ms=generation.preprocess_ms,
            generate_ms=generation.generate_ms,
        ),
        generation,
    )


class ResultWriter:
    def __init__(self, out_dir: Path, config: VlmConfig, config_path: Path, manifest: dict):
        self.out_dir = Path(out_dir)
        if self.out_dir.exists() and any(self.out_dir.iterdir()):
            raise FileExistsError(f"{self.out_dir} already holds a run; choose a new folder")
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4()
        self.config = config
        self.results: list[VlmResult] = []
        self.started_wall_ns = time.time_ns()
        self._cpu_start = os.times()
        self.manifest = {
            "run_id": str(self.run_id),
            "started_at_wall_ns": self.started_wall_ns,
            "config_path": str(config_path),
            "config_sha256": config.sha256,
            "task_sha256": config.task_sha256,
            "images_sha256": config.images.sha256,
            "prompt_sha256": config.prompt.sha256,
            "config": config.model_dump(mode="json"),
            "git": git_state(),
            **manifest,
        }
        self._write_json("run.json", self.manifest)
        self._jsonl = open(self.out_dir / "results.jsonl", "a", encoding="utf-8")

    def _write_json(self, name: str, data: dict) -> None:
        path = self.out_dir / name
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        tmp.replace(path)

    def write(self, result: VlmResult) -> None:
        self._jsonl.write(result.model_dump_json() + "\n")
        self._jsonl.flush()
        self.results.append(result)

    def close(self, extra: dict, model_facts: dict) -> dict:
        self._jsonl.close()
        finished = time.time_ns()
        cpu_end = os.times()
        wall_s = (finished - self.started_wall_ns) / 1e9
        cpu_s = (cpu_end.user - self._cpu_start.user) + (cpu_end.system - self._cpu_start.system)
        summary = summarize(self.results, self.config)
        summary.update(extra)
        summary["process"] = {
            "wall_s": round(wall_s, 3),
            "cpu_mean_pct_of_one_core": round(100 * cpu_s / wall_s, 1) if wall_s > 0 else None,
            "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        }
        for key in ("gpu_max_memory_allocated_mb", "gpu_max_memory_reserved_mb"):
            if key in model_facts:
                summary["process"][key] = model_facts[key]
        self.manifest["finished_at_wall_ns"] = finished
        self.manifest["model"] = model_facts
        self._write_json("run.json", self.manifest)
        self._write_json("summary.json", summary)
        return summary


def _stats(values: list[float]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)

    def pct(p: float) -> float:
        return ordered[min(len(ordered) - 1, round(p * (len(ordered) - 1)))]

    return {
        "n": len(ordered),
        "mean": round(statistics.fmean(ordered), 2),
        "p50": round(pct(0.50), 2),
        "p95": round(pct(0.95), 2),
        "max": round(ordered[-1], 2),
    }


def summarize(results: list[VlmResult], config: VlmConfig) -> dict:
    by_status = {status.value: 0 for status in AnnotationStatus}
    for result in results:
        by_status[result.annotation.status.value] += 1
    completed = [r for r in results if r.annotation.status is AnnotationStatus.COMPLETED]
    valid = [r for r in completed if r.schema_valid]
    errors: dict[str, int] = {}
    for result in completed:
        if not result.schema_valid:
            kind = (result.schema_error or "unknown").split(":")[0]
            errors[kind] = errors.get(kind, 0) + 1
    return {
        "config_id": config.config_id,
        "config_sha256": config.sha256,
        "task_sha256": config.task_sha256,
        "requests": len(results),
        "status": by_status,
        "schema_valid": len(valid),
        "schema_valid_rate": round(len(valid) / len(completed), 4) if completed else None,
        "schema_errors": errors,
        "hit_token_limit": sum(1 for r in completed if r.tokens and r.tokens.hit_limit),
        "request_ms": _stats([r.timing.request_ms for r in completed]),
        "generate_ms": _stats([r.timing.generate_ms for r in completed if r.timing.generate_ms]),
        "queue_wait_ms": _stats(
            [r.timing.queue_wait_ms for r in completed if r.timing.queue_wait_ms is not None]
        ),
        "evidence_age_ms": _stats(
            [r.timing.evidence_age_ms for r in completed if r.timing.evidence_age_ms is not None]
        ),
        "generated_tokens": _stats([r.tokens.generated for r in completed if r.tokens]),
    }


def pairs_sha256(folder: Path) -> Sha256Digest:
    return file_sha256(Path(folder) / "pairs.jsonl")


def check_pairs(config: VlmConfig, pairs: list[PairRecord]) -> None:
    if not pairs:
        raise ValueError("the pair set is empty")
    wrong = {p.images_sha256 for p in pairs} - {config.images.sha256}
    if wrong:
        raise ValueError(
            f"the pairs were built with another images section ({sorted(wrong)}), "
            f"not {config.config_id}'s {config.images.sha256}"
        )


def reviewed(folder: Path, pairs: list[PairRecord]) -> Path:
    """The owner-checked references must cover the pair set before any screening output exists.

    Screening refuses to run earlier, so references are never revised after seeing replies.
    """

    path = Path(folder) / "references.jsonl"
    if not path.is_file():
        raise ValueError(f"{path} is missing: the owner reviews the pairs before screening")
    checked = set()
    for line in path.read_text().splitlines():
        if line.strip():
            ref = json.loads(line)
            if ref.get("checked_by") != "owner":
                raise ValueError(f"{path}: pair {ref.get('pair_id')} is not owner-checked")
            checked.add(ref["pair_id"])
    missing = {str(p.pair_id) for p in pairs} - checked
    if missing:
        raise ValueError(f"{path}: {len(missing)} pairs have no owner-checked reference")
    return path


def run_screening(
    config: VlmConfig,
    model: VlmModel,
    writer: ResultWriter,
    folder: Path,
    pairs: list[PairRecord],
) -> None:
    check_pairs(config, pairs)
    for pair in pairs:
        crop, context = open_pair(folder, pair)
        writer.write(describe_pair(config, model, writer.run_id, pair, crop, context))
