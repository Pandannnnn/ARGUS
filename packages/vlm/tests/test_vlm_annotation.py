"""Bounded asynchronous annotations (#94) with controlled models: these show the scheduler,
the queues and the fault handling, not how a real model behaves (see docs/evidence/m2-vlm02.md).
"""

import hashlib
import json
import threading
import time
import uuid
from collections import Counter

import pytest
from argus_contracts.observations import AnnotationStatus
from argus_vlm import cli
from argus_vlm.annotation import (
    AnnotationLog,
    AnnotationSettings,
    Annotator,
    Request,
    RequestRecord,
    Scheduler,
    UavQueue,
    load_settings,
    read_states,
    run_annotation,
    status_report,
)
from argus_vlm.config import PinMismatch
from argus_vlm.model import Generation, InferenceTimeout, TransformersVlmModel
from conftest import CONFIG_DIR, VALID

S = 1_000_000_000
SETTINGS = CONFIG_DIR / "annotation-dev-v1.json"
PERSON = (0.9, 0.5, 0.5, 0.05, 0.1)
WEAKER = (0.4, 0.2, 0.2, 0.05, 0.1)
BELOW = (0.07, 0.5, 0.5, 0.05, 0.1)
"""Recorded, but under the 0.10 candidate threshold."""


class FakeVlm:
    """Plays a script, one entry per call: ``valid``, ``malformed``, ``crash``, ``hang`` (stops
    at the deadline, as the real adapter does), ``stuck`` (ignores the deadline until
    released) or ``slow`` (``delay_s``, then valid). The last entry repeats."""

    def __init__(self, script=("valid",), delay_s: float = 0.0) -> None:
        self.script = list(script)
        self.delay_s = delay_s
        self.calls = 0
        self.release = threading.Event()

    def generate(self, crop, context, *, deadline=None) -> Generation:
        self.calls += 1
        assert crop.size == (512, 512) and context.size == (512, 512)
        step = self.script[min(self.calls, len(self.script)) - 1]
        if step == "crash":
            raise RuntimeError("CUDA error: an illegal memory access was encountered")
        if step == "hang":
            while time.monotonic() < deadline:
                time.sleep(0.01)
            raise InferenceTimeout("the request passed its deadline")
        if step == "stuck":
            self.release.wait(10)
        if step == "slow":
            time.sleep(self.delay_s)
        reply = "I can see a person standing on a roof." if step == "malformed" else VALID
        return Generation(reply, reply, 300, 12, False, 1.0, 5.0)

    def describe(self) -> dict:
        return {"adapter": "FakeVlm"}


@pytest.fixture
def loaded():
    return load_settings(SETTINGS)


def quick(settings: AnnotationSettings, **changes) -> AnnotationSettings:
    """The committed settings with test-sized time limits."""

    values = {"stale_after_s": 5.0, "timeout_s": 2.0, "abandon_grace_s": 1.0} | changes
    return settings.model_copy(update=values)


def new_log(tmp_path, settings, config, name="ann"):
    return AnnotationLog(tmp_path / name, settings, SETTINGS, config, {"mode": "test"})


def finals_and_pendings(out):
    states = read_states(out)
    by_id: dict[uuid.UUID, list] = {}
    for state in states:
        by_id.setdefault(state.annotation.annotation_id, []).append(state)
    return states, by_id


def check_every_request_has_one_pending_then_one_final(out):
    states, by_id = finals_and_pendings(out)
    for chain in by_id.values():
        statuses = [s.annotation.status for s in chain]
        assert statuses[0] is AnnotationStatus.PENDING
        assert len(statuses) == 2 and statuses[1] is not AnnotationStatus.PENDING
        first, last = chain
        assert first.request == last.request  # the same capture, candidate and images
        assert last.annotation.capture_id == first.request.capture_id
        assert last.annotation.capture_time_ns == first.request.capture_time_ns
        assert last.annotation.requested_at == first.annotation.requested_at
        assert last.annotation.finished_at >= last.annotation.requested_at
        assert last.annotation.admitted is False
        assert last.model_label == "development model, not admitted"
    return [chain[-1] for chain in by_id.values()]


def replay(tmp_path, settings, config, model, runs, factory=None, speed=1e6, name="ann"):
    log = new_log(tmp_path, settings, config, name)
    said = []
    stats, annotator = run_annotation(
        settings,
        config,
        factory or (lambda: model),
        log,
        runs,
        replay_speed=speed,
        poll_s=0.01,
        say=said.append,
    )
    summary = log.close({"run": stats}, {})
    return log.out_dir, stats, summary, said


def test_the_committed_settings_pin_the_development_sample(loaded, tmp_path):
    settings, config, path = loaded
    assert path.name == "gemma-4-e2b-forced-v3.json"
    assert config.model.repo_id == "google/gemma-4-E2B-it"
    assert config.model.quantization == "bnb-nf4" and config.output.strategy == "forced"
    assert settings.admitted is False
    assert settings.model_label == "development model, not admitted"
    assert settings.queue.max_waiting_per_uav == 4
    assert settings.queue.priority == ("first_sighting", "reinspection", "periodic")
    assert (settings.stale_after_s, settings.timeout_s, settings.periodic.every_s) == (30, 60, 30)
    changed = json.loads(SETTINGS.read_text()) | {"model_config_sha256": "sha256:" + "0" * 64}
    (tmp_path / "gemma-4-e2b-forced-v3.json").write_text(
        (CONFIG_DIR / "gemma-4-e2b-forced-v3.json").read_text()
    )
    (tmp_path / "s.json").write_text(json.dumps(changed))
    with pytest.raises(PinMismatch):
        load_settings(tmp_path / "s.json")
    with pytest.raises(ValueError, match="admitted"):
        AnnotationSettings.model_validate(json.loads(SETTINGS.read_text()) | {"admitted": True})


def test_the_live_stand_in_settings_differ_only_in_the_model_and_its_label(loaded):
    dev, gemma, _ = loaded
    standin, smol, path = load_settings(CONFIG_DIR / "annotation-live-standin-v1.json")
    assert path.name == "smolvlm-256m-forced-v3.json"
    assert smol.model.repo_id == "HuggingFaceTB/SmolVLM-256M-Instruct"
    assert smol.output.strategy == "forced" and smol.task_sha256 == gemma.task_sha256
    assert standin.admitted is False
    assert standin.model_label == "development stand-in, not admitted"
    same = ("first_sighting", "periodic", "queue", "stale_after_s", "timeout_s", "abandon_grace_s")
    assert all(getattr(standin, k) == getattr(dev, k) for k in same)


def request(kind: str, seq: int, priority: int) -> Request:
    r = Request(record=None, crop=None, context=None, requested_at=None, enqueued_at=0.0, timing={})
    r.seq, r.priority = seq, priority
    r.kind = kind
    return r


def test_a_full_queue_skips_its_oldest_lowest_priority_request():
    queue = UavQueue(4)
    first = [request("first_sighting", i, 0) for i in (1, 2)]
    periodic = [request("periodic", i, 2) for i in (3, 4)]
    for r in first + periodic:
        assert queue.put(r) is None
    newest = request("first_sighting", 5, 0)
    assert queue.put(newest) is periodic[0]  # the oldest of the lowest priority
    assert queue.put(request("reinspection", 6, 1)) is periodic[1]
    late_periodic = request("periodic", 7, 2)
    assert queue.put(late_periodic) is late_periodic  # nothing lower is waiting: itself
    assert queue.put(request("first_sighting", 8, 0)).kind == "reinspection"
    assert queue.best() is first[0]  # priority, then oldest
    assert [r.seq for r in queue.waiting] == [1, 2, 5, 8]
    for r in queue.waiting:
        r.enqueued_at = 0.0 if r.seq < 5 else 9.0
    assert [r.seq for r in queue.expire(10.0, 5.0)] == [1, 2]


def test_each_frame_requests_its_best_candidate_and_periodic_frames_follow_capture_time(
    tmp_path, loaded, make_detector_run
):
    settings, config, _ = loaded
    times = [i * 10 * S for i in range(8)]  # 0 to 70 s
    make_detector_run(tmp_path / "det", times, [WEAKER, PERSON])
    make_detector_run(tmp_path / "empty", [95 * S], [BELOW])
    submitted = []

    class Recorder:
        def submit(self, r):
            submitted.append(r)

    scheduler = Scheduler(settings, config, tmp_path / "ann", Recorder())
    records = [
        json.loads(x) for x in (tmp_path / "det" / "detections.jsonl").read_text().splitlines()
    ]
    from argus_detection.records import FrameRecord

    for raw in records:  # one frame per poll, as a live run delivers them
        scheduler.frames(tmp_path / "det", [FrameRecord.model_validate(raw)], lambda r: {})
    empty = (tmp_path / "empty" / "detections.jsonl").read_text().splitlines()
    scheduler.frames(tmp_path / "empty", [FrameRecord.model_validate_json(empty[0])], lambda r: {})

    kinds = Counter(r.record.kind for r in submitted)
    assert kinds == {"first_sighting": 8, "periodic": 3}  # 30 s, 60 s, and 95 s (no candidate)
    firsts = [r.record for r in submitted if r.record.kind == "first_sighting"]
    assert all(r.detection.confidence == pytest.approx(0.9) for r in firsts)  # the best one
    assert len({r.candidate_id for r in firsts}) == 8
    periodic = [r.record for r in submitted if r.record.kind == "periodic"]
    assert [p.capture_time_ns // S for p in periodic] == [30, 60, 95]
    for p in periodic:
        assert p.candidate_id is None and p.detection is None  # never a sighting
        assert (p.crop_box.x_px, p.crop_box.y_px, p.crop_box.width_px) == (200, 120, 240)
        assert (tmp_path / "ann" / p.crop.path).is_file()
    ids = [r.record.capture_id for r in submitted]
    assert len(set(ids)) == len(ids)
    assert scheduler.stats["frames_with_candidates"] == 8
    # Reinspection exists as a request type; nothing above triggered one.
    assert "reinspection" not in kinds
    with pytest.raises(ValueError, match="periodic frame has no candidate"):
        RequestRecord.model_validate(firsts[0].model_dump() | {"kind": "periodic"}, context=None)


def test_every_request_ends_once_and_overload_is_recorded_as_queue_full(
    tmp_path, loaded, make_detector_run
):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [i * S // 2 for i in range(10)], [PERSON])
    model = FakeVlm(("slow",), delay_s=0.2)
    out, stats, summary, said = replay(tmp_path, quick(settings), config, model, [tmp_path / "det"])
    finals = check_every_request_has_one_pending_then_one_final(out)
    assert said[0].startswith("[vlm] model ready")
    reasons = Counter(f.annotation.reason for f in finals)
    statuses = Counter(f.annotation.status.value for f in finals)
    assert len(finals) == 10 == summary["requests"] and summary["still_pending"] == 0
    assert statuses["completed"] == model.calls
    assert reasons["queue_full"] == 10 - model.calls > 0  # at most 4 waiting
    assert summary["reasons"]["skipped: queue_full"] == reasons["queue_full"]
    completed = [f for f in finals if f.annotation.status is AnnotationStatus.COMPLETED]
    assert completed[0].annotation.structured["person"] == "yes"
    assert completed[0].annotation.raw_output == VALID
    assert completed[0].annotation.model == "google/gemma-4-E2B-it"
    assert completed[0].annotation.precision == "bnb-nf4+bfloat16"
    report = status_report(out)
    assert report["requests"] == 10 and report["by_kind"]["first_sighting"]["completed"] > 0


def test_malformed_output_fails_and_keeps_the_raw_reply(tmp_path, loaded, make_detector_run):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [0, S // 2], [PERSON])
    model = FakeVlm(("malformed", "valid"))
    out, *_ = replay(tmp_path, quick(settings), config, model, [tmp_path / "det"])
    finals = check_every_request_has_one_pending_then_one_final(out)
    malformed, valid = sorted(finals, key=lambda f: f.annotation.capture_time_ns)
    assert malformed.annotation.status is AnnotationStatus.FAILED
    assert malformed.annotation.reason == "malformed_output: not_json"
    assert malformed.annotation.raw_output.startswith("I can see a person")
    assert malformed.annotation.structured is None and malformed.schema_error == "not_json"
    assert valid.annotation.status is AnnotationStatus.COMPLETED  # the worker went on


def test_a_crash_makes_every_waiting_and_new_request_fail_without_a_restart(
    tmp_path, loaded, make_detector_run
):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [i * S for i in range(6)], [PERSON])
    model = FakeVlm(("valid", "crash", "valid"))
    out, stats, *_ = replay(tmp_path, quick(settings), config, model, [tmp_path / "det"], speed=4.0)
    finals = sorted(
        check_every_request_has_one_pending_then_one_final(out),
        key=lambda f: f.annotation.capture_time_ns,
    )
    assert model.calls == 2  # never called again after the crash
    assert finals[0].annotation.status is AnnotationStatus.COMPLETED
    assert finals[1].annotation.reason.startswith(
        "model_unavailable: the model crashed during this request: RuntimeError: CUDA error"
    )
    for later in finals[2:]:
        assert later.annotation.status is AnnotationStatus.FAILED
        assert later.annotation.reason.startswith("model_unavailable: the model crashed")
    assert stats["model_status"] == "unavailable"


def test_a_model_that_fails_to_load_fails_every_request_and_the_run_goes_on(
    tmp_path, loaded, make_detector_run
):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [0, S], [PERSON])

    def broken():
        raise OSError("weights not found")

    out, stats, summary, said = replay(
        tmp_path, quick(settings), config, None, [tmp_path / "det"], factory=broken
    )
    finals = check_every_request_has_one_pending_then_one_final(out)
    assert (
        said[0] == "[vlm] model unavailable: the model failed to load: OSError: weights not found"
    )
    assert [f.annotation.reason.split(":")[0] for f in finals] == ["model_unavailable"] * 2
    assert summary["status"]["failed"] == 2
    manifest = json.loads((out / "run.json").read_text())
    assert manifest["model_status"] == "unavailable"
    assert manifest["model_load_error"] == "OSError: weights not found"


def test_a_hung_request_times_out_and_the_worker_moves_on(tmp_path, loaded, make_detector_run):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [0, S // 2], [PERSON])
    model = FakeVlm(("hang", "valid"))
    out, stats, *_ = replay(
        tmp_path, quick(settings, timeout_s=0.3), config, model, [tmp_path / "det"]
    )
    finals = sorted(
        check_every_request_has_one_pending_then_one_final(out),
        key=lambda f: f.annotation.capture_time_ns,
    )
    assert finals[0].annotation.status is AnnotationStatus.FAILED
    assert finals[0].annotation.reason.startswith("timeout")
    assert 0.25 < finals[0].timing.request_ms / 1e3 < 1.0
    assert finals[1].annotation.status is AnnotationStatus.COMPLETED
    assert stats["model_status"] == "ready"
    if stats["late_returns_after_timeout"]:  # stopped at its deadline, just after the timeout
        assert stats["late_return_ms"]["max"] < 500


def test_a_model_that_never_returns_after_a_timeout_becomes_unavailable(
    tmp_path, loaded, make_detector_run
):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [0, S // 2, S], [PERSON])
    model = FakeVlm(("stuck",))
    try:
        out, stats, *_ = replay(
            tmp_path,
            quick(settings, timeout_s=0.2, abandon_grace_s=0.2),
            config,
            model,
            [tmp_path / "det"],
        )
    finally:
        model.release.set()
    finals = sorted(
        check_every_request_has_one_pending_then_one_final(out),
        key=lambda f: f.annotation.capture_time_ns,
    )
    assert finals[0].annotation.reason.startswith("timeout")
    assert all(f.annotation.reason.startswith("model_unavailable") for f in finals[1:])
    assert "did not return" in stats["model_unavailable_reason"]
    assert model.calls == 1


def test_requests_that_wait_too_long_are_skipped_as_stale(tmp_path, loaded, make_detector_run):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [0, S // 2, S], [PERSON])
    model = FakeVlm(("slow",), delay_s=0.5)
    out, *_ = replay(
        tmp_path, quick(settings, stale_after_s=0.2), config, model, [tmp_path / "det"]
    )
    finals = check_every_request_has_one_pending_then_one_final(out)
    reasons = Counter(
        f.annotation.reason.split(":")[0] if f.annotation.reason else "-" for f in finals
    )
    assert reasons == {"-": 1, "stale": 2}
    stale = [f for f in finals if f.annotation.status is AnnotationStatus.SKIPPED]
    assert all(f.timing.started_wall_ns is None for f in stale)
    assert all(f.timing.queue_wait_ms > 200 for f in stale)


def test_requests_left_when_a_live_run_stops_end_as_run_ended(tmp_path, loaded, make_detector_run):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [i * S // 2 for i in range(4)], [PERSON])
    model = FakeVlm(("stuck",))
    log = new_log(tmp_path, quick(settings, timeout_s=0.5, abandon_grace_s=5.0), config)

    def stop_once_the_first_request_runs():
        # Stop only once all four frames are requested (one running, three waiting): the
        # follower reads them on its own schedule, and stopping earlier left fewer behind (#159).
        deadline = time.monotonic() + 10.0
        while (model.calls == 0 or log.requests < 4) and time.monotonic() < deadline:
            time.sleep(0.01)
        (log.out_dir / "stop").touch()
        time.sleep(0.2)
        model.release.set()

    threading.Thread(target=stop_once_the_first_request_runs).start()
    stats, _ = run_annotation(
        log.settings,
        config,
        lambda: model,
        log,
        [tmp_path / "det"],
        stop_file=log.out_dir / "stop",
        poll_s=0.01,
        say=lambda text: None,
    )
    finals = check_every_request_has_one_pending_then_one_final(log.out_dir)
    reasons = Counter(f.annotation.reason.split(":")[0] for f in finals if f.annotation.reason)
    assert stats["left_at_end"] == reasons["run_ended"] == 3
    assert len(finals) == 4


def test_first_sightings_are_served_before_reinspections_and_periodic_frames(
    tmp_path, loaded, make_detector_run
):
    settings, config, _ = loaded
    records = make_detector_run(tmp_path / "det", [0, S, 2 * S, 3 * S], [PERSON])
    model = FakeVlm(("stuck", "valid"))
    log = new_log(tmp_path, quick(settings), config)
    annotator = Annotator(log.settings, config, log)
    annotator.load(lambda: model)
    annotator.start()
    scheduler = Scheduler(log.settings, config, log.out_dir, annotator)
    timing = {}
    scheduler.request("first_sighting", tmp_path / "det", records[0], records[0].regions[0], timing)
    while model.calls == 0:
        time.sleep(0.01)  # the first request is in the model; the rest wait
    scheduler.request("periodic", tmp_path / "det", records[1], None, timing)
    scheduler.reinspection(tmp_path / "det", records[2], records[2].regions[0], timing)
    scheduler.request("first_sighting", tmp_path / "det", records[3], records[3].regions[0], timing)
    assert annotator.waiting() == {"uav-1": 3}
    model.release.set()
    while not annotator.idle():
        time.sleep(0.01)
    annotator.close()
    log.close({}, {})
    completed = [
        s.request.kind
        for s in read_states(log.out_dir)
        if s.annotation.status is AnnotationStatus.COMPLETED
    ]
    assert completed == ["first_sighting", "first_sighting", "reinspection", "periodic"]


def test_the_annotations_command_reads_a_run_while_it_is_being_written(
    tmp_path, loaded, make_detector_run, capsys
):
    settings, config, _ = loaded
    make_detector_run(tmp_path / "det", [0], [PERSON])
    out, *_ = replay(tmp_path, quick(settings), config, FakeVlm(), [tmp_path / "det"])
    with open(out / "annotations.jsonl", "a") as handle:
        handle.write('{"schema_version": 1, "kind": "argus.vlm-annot')  # a line being written
    assert cli.main(["annotations", "--run", str(out)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["requests"] == 1 and report["states"] == {"completed": 1}
    assert report["newest"][0]["label"] == "development model, not admitted"


def test_the_real_adapter_stops_at_its_deadline():
    adapter = object.__new__(TransformersVlmModel)
    adapter._deadline = time.monotonic() - 0.01
    with pytest.raises(InferenceTimeout):
        adapter._check_deadline()
    adapter._deadline = None
    adapter._check_deadline()


def test_the_real_adapter_keeps_its_gpu_duty_cycle():
    adapter = object.__new__(TransformersVlmModel)
    adapter._deadline = None
    adapter.gpu_duty = 1.0
    adapter._pass_started = time.perf_counter() - 0.1
    start = time.perf_counter()
    adapter._yield_gpu()
    assert time.perf_counter() - start < 0.02  # full duty: no pause
    adapter.gpu_duty = 0.5
    adapter._pass_started = time.perf_counter() - 0.1  # the previous pass took 100 ms
    start = time.perf_counter()
    adapter._yield_gpu()
    assert 0.09 < time.perf_counter() - start < 0.3  # as long again: half the time on the GPU
    adapter._deadline = time.monotonic() + 0.01
    adapter._pass_started = time.perf_counter() - 1.0
    start = time.perf_counter()
    adapter._yield_gpu()
    assert time.perf_counter() - start < 0.1  # never pauses past the request's deadline


def test_the_worker_refuses_an_impossible_gpu_duty(tmp_path):
    with pytest.raises(SystemExit, match="gpu-duty"):
        cli.main(
            ["annotate", "--detector-run", str(tmp_path), "--out", str(tmp_path / "o")]
            + ["--gpu-duty", "0"]
        )


# -- M2-VLM03 (#162): the in-flight filter and the after-landing catch-up ----------------

SETTINGS_V2 = CONFIG_DIR / "annotation-dev-v2.json"


def confident(*confidences):
    """Per-frame rows: frame ``i`` (at ``i`` × 0.5 s) has one candidate of ``confidences[i]``."""

    def rows(t_ns):
        return [(confidences[t_ns // (S // 2)], 0.5, 0.5, 0.05, 0.1)]

    return rows


def half_seconds(n):
    return [i * S // 2 for i in range(n)]


def by_kind(out, kind):
    return [s for s in read_states(out) if s.request.kind == kind]


def test_the_v2_settings_add_only_the_filter_and_the_catch_up_and_v1_keeps_its_hash():
    for v1_name in ("annotation-dev-v1.json", "annotation-live-standin-v1.json"):
        v1, config1, _ = load_settings(CONFIG_DIR / v1_name)
        v2, config2, _ = load_settings(CONFIG_DIR / v1_name.replace("-v1", "-v2"))
        assert config1 == config2 and v1.after_landing is None
        assert v2.settings_id == v1.settings_id.replace("-v1", "-v2")
        assert v2.after_landing.in_flight_min_confidence == 0.3
        assert v2.after_landing.order == "detector_confidence_desc"
        changed = {"settings_id", "status", "after_landing"}
        assert v2.model_dump(exclude=changed) == v1.model_dump(exclude=changed)
    # #94's settings keep the hash their runs recorded (m2-demo-3, qa01-live-2).
    standin_v1, _, _ = load_settings(CONFIG_DIR / "annotation-live-standin-v1.json")
    assert standin_v1.sha256 == (
        "sha256:b8ab1ecdb21e9d135f1328662850e37fe59c961bea9feb052d5d56b383f6cc85"
    )
    with pytest.raises(ValueError):
        AnnotationSettings.model_validate(
            json.loads(SETTINGS_V2.read_text())
            | {"after_landing": {"in_flight_min_confidence": 1.5}}
        )


def test_in_flight_only_confident_first_sightings_are_requested_and_the_rest_are_deferred(
    tmp_path, make_detector_run
):
    settings, config, _ = load_settings(SETTINGS_V2)
    confidences = (0.9, 0.2, 0.3, 0.29, 0.5, 0.12)
    records = make_detector_run(tmp_path / "det", half_seconds(6), confident(*confidences))
    log = AnnotationLog(tmp_path / "ann", settings, SETTINGS_V2, config, {"mode": "test"})
    submitted = []

    class Recorder:
        def __init__(self):
            self.log = log

        def submit(self, r):
            submitted.append(r)

    scheduler = Scheduler(settings, config, log.out_dir, Recorder())
    scheduler.frames(tmp_path / "det", records, lambda r: {})
    requested = [r.record.detection.confidence for r in submitted]
    assert requested == pytest.approx([0.9, 0.3, 0.5])  # at or above 0.3: as in #94
    deferred = [json.loads(x) for x in (log.out_dir / "deferred.jsonl").read_text().splitlines()]
    assert [d["confidence"] for d in deferred] == pytest.approx([0.2, 0.29, 0.12])
    assert {d["in_flight_min_confidence"] for d in deferred} == {0.3}
    assert {d["kind"] for d in deferred} == {"argus.vlm-deferred-first-sighting"}
    assert [d["candidate_id"] for d in deferred] == [
        str(records[i].regions[0].candidate_id) for i in (1, 3, 5)
    ]
    # Every frame's first sighting is kept for after landing; none is a request yet.
    assert len(scheduler.first_sightings) == 6
    assert scheduler.stats["deferred_first_sighting"] == 3
    assert log.requests == 0 and not (log.out_dir / "annotations.jsonl").read_text()


def test_after_landing_describes_every_undescribed_first_sighting_highest_confidence_first(
    tmp_path, make_detector_run
):
    settings, config, _ = load_settings(SETTINGS_V2)
    confidences = (0.95, 0.15, 0.6, 0.31, 0.25, 0.8, 0.45, 0.7, 0.35, 0.5)
    make_detector_run(tmp_path / "det", half_seconds(10), confident(*confidences))
    model = FakeVlm(("slow",), delay_s=0.8)  # 8 in-flight requests, at most 1 + 4 held
    out, stats, summary, said = replay(
        tmp_path, quick(settings), config, model, [tmp_path / "det"], speed=20.0
    )
    finals = check_every_request_has_one_pending_then_one_final(out)
    in_flight = {s.request.candidate_id: s for s in finals if s.request.kind == "first_sighting"}
    after = [s for s in finals if s.request.kind == "after_landing"]
    deferred = [json.loads(x) for x in (out / "deferred.jsonl").read_text().splitlines()]
    assert len(deferred) == 2  # 0.15 and 0.25: no request in flight
    assert len(in_flight) == 8
    reasons = Counter(reason_code_of(s) for s in in_flight.values())
    assert reasons["queue_full"] > 0  # the in-flight queue overflowed
    described = {
        c for c, s in in_flight.items() if s.annotation.status is AnnotationStatus.COMPLETED
    }
    owed = {uuid.UUID(d["candidate_id"]) for d in deferred} | (set(in_flight) - described)
    # Every first sighting without an in-flight description has exactly one after-landing
    # request; none was dropped, and none of the described ones was asked again.
    assert sorted(str(s.request.candidate_id) for s in after) == sorted(str(c) for c in owed)
    assert all(s.annotation.status is AnnotationStatus.COMPLETED for s in after)
    # Requested highest detector confidence first.
    pendings = [s for s in by_kind(out, "after_landing") if s.annotation.status.value == "pending"]
    order = [s.request.detection.confidence for s in pendings]
    assert order == sorted(order, reverse=True)
    # The first sighting's own capture: the in-flight request's capture ID, crop and time.
    for s in after:
        before = in_flight.get(s.request.candidate_id)
        if before is not None:
            assert s.request.capture_id == before.request.capture_id
            assert (
                s.request.crop == before.request.crop
                and s.request.context == before.request.context
            )
            assert s.request.annotation_id != before.request.annotation_id
        assert s.request.capture_time_ns == s.annotation.capture_time_ns
    assert len({s.request.annotation_id for s in finals}) == len(finals)
    assert stats["after_landing"]["planned"] == len(owed) == stats["after_landing"]["requested"]
    assert stats["after_landing"]["done"] is True
    assert stats["after_landing"]["flight_ended"] == "every replayed detector record released"
    assert summary["deferred_in_flight"] == 2
    assert summary["by_kind"]["after_landing"] == {"completed": len(owed)}
    assert any(line.startswith("[vlm] after landing: done") for line in said)
    report = status_report(out)
    assert report["deferred_in_flight"] == 2 and report["by_kind"]["after_landing"]["completed"]


def reason_code_of(state):
    return (state.annotation.reason or state.annotation.status.value).split(":")[0]


def test_in_flight_records_stay_unchanged_after_landing(tmp_path, make_detector_run):
    settings, config, _ = load_settings(SETTINGS_V2)
    confidences = (0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.95, 0.85, 0.75, 0.65, 0.55, 0.45)
    make_detector_run(tmp_path / "det", half_seconds(12), confident(*confidences))
    model = FakeVlm(("slow",), delay_s=0.5)  # 12 requests, at most 1 running and 4 waiting
    log = new_log(tmp_path, quick(settings), config)
    lines_at_landing: list[str] = []
    images_at_landing: dict = {}

    def say(text):
        if text.startswith("[vlm] after landing:") and not lines_at_landing:
            lines_at_landing.extend((log.out_dir / "annotations.jsonl").read_text().splitlines())
            for path in (log.out_dir / "images").iterdir():
                images_at_landing[path.name] = path.stat().st_mtime_ns

    stats, _ = run_annotation(
        log.settings,
        config,
        lambda: model,
        log,
        [tmp_path / "det"],
        replay_speed=20.0,
        poll_s=0.01,
        say=say,
    )
    log.close({"run": stats}, {})
    lines = (log.out_dir / "annotations.jsonl").read_text().splitlines()
    assert stats["after_landing"]["planned"] > 0
    assert lines[: len(lines_at_landing)] == lines_at_landing  # appended after, never rewritten
    after = [json.loads(x) for x in lines[len(lines_at_landing) :]]
    assert {a["request"]["kind"] for a in after} == {"after_landing"}
    # The images of a capture are written once, in flight: after landing they are reused.
    assert images_at_landing
    for name, mtime_ns in images_at_landing.items():
        assert (log.out_dir / "images" / name).stat().st_mtime_ns == mtime_ns
    for state in read_states(log.out_dir):
        for ref in (state.request.crop, state.request.context):
            digest = hashlib.sha256((log.out_dir / ref.path).read_bytes()).hexdigest()
            assert ref.sha256 == "sha256:" + digest


def test_a_live_worker_ends_the_flight_when_px4_reports_landed_and_disarmed(
    tmp_path, make_detector_run
):
    settings, config, _ = load_settings(SETTINGS_V2)
    # The detector is still running (no summary.json): only the timeline can end the flight.
    make_detector_run(tmp_path / "det", half_seconds(4), confident(0.9, 0.1, 0.2, 0.6), close=False)
    timeline = tmp_path / "timeline.jsonl"
    timeline.write_text(json.dumps({"wall": 1.0, "armed": False, "landed": True}) + "\n")
    model = FakeVlm()
    log = new_log(tmp_path, quick(settings), config)
    seen: dict = {}

    def fly_and_land():
        deadline = time.monotonic() + 10.0
        while log.requests < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.3)
        # Landed and disarmed on the pad before arming is not the end of the flight.
        seen["before_arming"] = json.loads((log.out_dir / "run.json").read_text()).get(
            "flight_ended"
        )
        with open(timeline, "a") as handle:
            handle.write(json.dumps({"wall": 2.0, "armed": True, "landed": True}) + "\n")
            handle.write(json.dumps({"wall": 3.0, "armed": True, "landed": False}) + "\n")
            handle.write(json.dumps({"wall": 4.0, "error": "backend unreachable"}) + "\n")
            handle.write(json.dumps({"wall": 9.0, "armed": False, "landed": True}) + "\n")

    threading.Thread(target=fly_and_land).start()
    stats, _ = run_annotation(
        log.settings,
        config,
        lambda: model,
        log,
        [tmp_path / "det"],
        duration_s=20.0,
        flight_timeline=timeline,
        poll_s=0.01,
        say=lambda text: None,
    )
    log.close({"run": stats}, {})
    assert seen["before_arming"] is None
    after = stats["after_landing"]
    assert after["flight_ended"] == "PX4 landed and disarmed (timeline sample at wall 9.0)"
    assert after["done"] is True and after["planned"] == 2  # the worker ended by itself
    finals = check_every_request_has_one_pending_then_one_final(log.out_dir)
    assert Counter(f.request.kind for f in finals) == {"first_sighting": 2, "after_landing": 2}
    manifest = json.loads((log.out_dir / "run.json").read_text())
    assert manifest["flight_ended"] == after["flight_ended"]


def test_without_a_timeline_the_end_of_every_detector_run_ends_the_flight(
    tmp_path, make_detector_run
):
    settings, config, _ = load_settings(SETTINGS_V2)
    make_detector_run(tmp_path / "det", half_seconds(3), confident(0.2, 0.9, 0.1))
    log = new_log(tmp_path, quick(settings), config)
    stats, _ = run_annotation(
        log.settings,
        config,
        lambda: FakeVlm(),
        log,
        [tmp_path / "det"],
        duration_s=20.0,
        poll_s=0.01,
        say=lambda text: None,
    )
    log.close({"run": stats}, {})
    assert stats["after_landing"]["flight_ended"] == "every detector run ended"
    finals = check_every_request_has_one_pending_then_one_final(log.out_dir)
    after = [f for f in finals if f.request.kind == "after_landing"]
    assert [f.request.detection.confidence for f in after] == pytest.approx([0.2, 0.1])
    assert all(f.annotation.status is AnnotationStatus.COMPLETED for f in after)


def test_first_sightings_still_owed_when_the_run_ends_are_skipped_with_a_reason(
    tmp_path, make_detector_run
):
    settings, config, _ = load_settings(SETTINGS_V2)
    # The run ends during the flight: every owed first sighting is still recorded.
    make_detector_run(tmp_path / "det", half_seconds(3), confident(0.9, 0.1, 0.2), close=False)
    log = new_log(tmp_path, quick(settings), config)

    def stop_after_the_flight_started():
        deadline = time.monotonic() + 10.0
        while (log.requests < 1 or log.deferred_count < 2) and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.2)
        (log.out_dir / "stop").touch()

    threading.Thread(target=stop_after_the_flight_started).start()
    stats, _ = run_annotation(
        log.settings,
        config,
        lambda: FakeVlm(),
        log,
        [tmp_path / "det"],
        stop_file=log.out_dir / "stop",
        poll_s=0.01,
        say=lambda text: None,
    )
    log.close({"run": stats}, {})
    finals = check_every_request_has_one_pending_then_one_final(log.out_dir)
    after = [f for f in finals if f.request.kind == "after_landing"]
    assert [f.annotation.reason for f in after] == ["run_ended: before the flight ended"] * 2
    assert stats["after_landing"]["flight_ended"] is None
    assert stats["after_landing"]["ended_unstarted"] == 2

    # The run ends during the catch-up: the one running finishes, the rest are skipped.
    det = tmp_path / "det2"
    make_detector_run(det, half_seconds(4), confident(0.1, 0.15, 0.2, 0.25))
    model = FakeVlm(("stuck", "valid"))
    log = new_log(tmp_path, quick(settings, timeout_s=5.0), config, name="ann2")

    def stop_during_the_catch_up():
        deadline = time.monotonic() + 10.0
        while model.calls == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        (log.out_dir / "stop").touch()
        time.sleep(0.2)
        model.release.set()

    threading.Thread(target=stop_during_the_catch_up).start()
    stats, _ = run_annotation(
        log.settings,
        config,
        lambda: model,
        log,
        [det],
        stop_file=log.out_dir / "stop",
        poll_s=0.01,
        say=lambda text: None,
    )
    log.close({"run": stats}, {})
    finals = check_every_request_has_one_pending_then_one_final(log.out_dir)
    statuses = sorted(
        (f.request.detection.confidence, f.annotation.status.value, f.annotation.reason)
        for f in finals
    )
    assert statuses == [
        (pytest.approx(0.1), "skipped", "run_ended"),
        (pytest.approx(0.15), "skipped", "run_ended"),
        (pytest.approx(0.2), "skipped", "run_ended"),
        (pytest.approx(0.25), "completed", None),  # the highest, started first
    ]


def test_with_no_model_every_owed_first_sighting_fails_after_landing_with_its_reason(
    tmp_path, make_detector_run
):
    settings, config, _ = load_settings(SETTINGS_V2)
    make_detector_run(tmp_path / "det", half_seconds(2), confident(0.1, 0.9))

    def broken():
        raise OSError("weights not found")

    out, stats, summary, _ = replay(
        tmp_path, quick(settings), config, None, [tmp_path / "det"], factory=broken
    )
    finals = check_every_request_has_one_pending_then_one_final(out)
    assert Counter((f.request.kind, reason_code_of(f)) for f in finals) == {
        ("first_sighting", "model_unavailable"): 1,
        ("after_landing", "model_unavailable"): 2,
    }
