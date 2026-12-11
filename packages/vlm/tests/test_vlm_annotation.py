"""Bounded asynchronous annotations (#94) with controlled models: these show the scheduler,
the queues and the fault handling, not how a real model behaves (see docs/evidence/m2-vlm02.md).
"""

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
