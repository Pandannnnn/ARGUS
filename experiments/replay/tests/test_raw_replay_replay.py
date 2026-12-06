"""M5-REP01 (#89): 1x replay, bounded buffering, identity comparison and isolation."""

import json
import re
import sys
import time
import types
from pathlib import Path

import pytest
from argus_replay import archive as arc
from argus_replay import consumer
from argus_replay.replay import ReplayOptions, plan, replay
from synth import make_archive

PACKAGE = Path(__file__).resolve().parents[1] / "argus_replay"


def run(archive, tmp_path, name, **opts):
    out = tmp_path / name
    out.mkdir()
    sink = consumer.HashingConsumer(out, delay_s=opts.pop("delay_s", 0.0))
    opts.setdefault("max_lateness_s", 1.0)  # tolerate a loaded test machine; recorded in results
    return replay(archive, sink, ReplayOptions(**opts), out_dir=out), out


def test_two_baseline_replays_deliver_identical_identities_hashes_and_stamps(tmp_path):
    archive = make_archive(tmp_path, seconds=1.0)
    a, out_a = run(archive, tmp_path, "a")
    b, out_b = run(archive, tmp_path, "b")
    for r in (a, b):
        assert r["status"] == "completed", r.get("failure")
        assert r["pacing"]["mode"] == "baseline_1x"
        assert r["messages"]["delivered"] == r["messages"]["planned"] > 0
        # One second of simulation time takes (at least) one second of wall time.
        assert r["timing"]["wall_s"] >= r["timing"]["source_span_s"] >= 0.95
        assert r["timing"]["achieved_rate"] == pytest.approx(1.0, abs=0.15)
    assert a["attempt_id"] != b["attempt_id"]
    c = consumer.compare_attempts(archive, [out_a, out_b])
    assert c["passed"] and c["identical_identities_hashes_and_stamps"]
    assert all(x["versus_archive"]["missing"] == 0 for x in c["attempts"])
    assert (out_a / "replay-attempt.md").read_text().startswith("# Replay attempt")
    rows = [json.loads(line) for line in (out_a / "deliveries.jsonl").read_text().splitlines()]
    assert [r["stamp_ns"] for r in rows] == sorted(r["stamp_ns"] for r in rows)


def test_plan_orders_by_source_time_then_arrival():
    e = arc.IndexEntry
    entries = [
        e("k/imu/1", "imu", 1, 20, 5, 0, "a", 1, "f", 0),
        e("k/left/0", "left_image", 0, 10, 6, 0, "b", 1, "f", 0),
        e("k/imu/0", "imu", 0, 10, 4, 0, "c", 1, "f", 0),
    ]
    assert [x.key for x in plan(entries)] == ["k/left/0", "k/imu/0", "k/imu/1"]


def test_a_slower_rate_is_debugging_only_and_faster_is_refused(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    refused, _ = run(archive, tmp_path, "slow", rate=0.5)
    assert refused["status"] == "refused"
    assert refused["refusals"][0]["code"] == "rate_refused"
    fast, _ = run(archive, tmp_path, "fast", rate=2.0, debug_pacing=True)
    assert fast["status"] == "refused"
    debug, out = run(archive, tmp_path, "debug", rate=0.5, debug_pacing=True)
    assert debug["status"] == "completed"
    assert debug["pacing"]["mode"] == "debug_slower"
    assert "DEBUGGING ONLY" in (out / "replay-attempt.md").read_text()
    baseline, out_b = run(archive, tmp_path, "base")
    assert not consumer.compare_attempts(archive, [out, out_b])["passed"]


def test_a_slow_consumer_overflows_the_bounded_queue_and_fails_explicitly(tmp_path):
    archive = make_archive(tmp_path, seconds=1.0)
    r, out = run(archive, tmp_path, "slow", queue_depth=4, delay_s=0.05)
    assert r["status"] == "failed"
    assert r["failure"]["code"] == "buffer_overflow"
    # Nothing released was dropped, and nothing was slowed to make room.
    assert r["messages"]["delivered"] == r["messages"]["released"] < r["messages"]["planned"]
    received = consumer.read_received(out)
    assert len(received) == r["messages"]["delivered"]
    assert r["buffer"]["queue_depth"] == 4


def test_a_not_accepted_recording_is_refused_unless_diagnostic(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3, accepted=False)
    r, _ = run(archive, tmp_path, "a")
    assert r["status"] == "refused"
    assert r["refusals"][0]["code"] == "recording_not_accepted"
    d, _ = run(archive, tmp_path, "b", diagnostic=True)
    assert d["status"] == "completed" and d["diagnostic"]


def test_a_corrupt_archive_is_refused_before_anything_is_delivered(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    (archive / "calibration.json").unlink()
    r, out = run(archive, tmp_path, "a")
    assert r["status"] == "refused"
    assert "calibration_missing" in {x["code"] for x in r["refusals"]}
    assert not (out / "consumer-received.jsonl").exists()


def test_comparison_catches_a_changed_payload(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    _, out = run(archive, tmp_path, "a")
    rows = (out / "consumer-received.jsonl").read_text().splitlines()
    first = json.loads(rows[0])
    first["sha256"] = "0" * 64
    rows[0] = json.dumps(first)
    (out / "consumer-received.jsonl").write_text("\n".join(rows) + "\n")
    check = consumer.compare(arc.read_index(archive), consumer.read_received(out))
    assert not check["passed"] and check["missing"] == 1 and check["unexpected"] == 1


def test_ros_consumer_bag_is_matched_by_content_without_keys(tmp_path):
    archive = make_archive(tmp_path, seconds=0.3)
    index = arc.read_index(archive)
    received = [{"stream": e.stream, "stamp_ns": e.stamp_ns, "sha256": e.sha256} for e in index]
    assert consumer.compare(index, received)["passed"]
    assert not consumer.compare(index, received + received[:1])["passed"]  # duplicate
    assert not consumer.compare(index, received[1:])["passed"]  # missing


# --- isolation ---------------------------------------------------------------------------------


def fake_ros(monkeypatch):
    published: dict[str, list] = {}

    class Publisher:
        def __init__(self, topic):
            self.topic = topic
            published[topic] = []

        def publish(self, data):
            published[self.topic].append(data)

        def get_subscription_count(self):
            return 1

    class Node:
        def create_publisher(self, msg_type, topic, qos):
            return Publisher(topic)

        def destroy_node(self):
            pass

    init_args = {}
    rclpy = types.ModuleType("rclpy")
    rclpy.Context = object
    rclpy.init = lambda **kw: init_args.update(kw)
    rclpy.create_node = lambda name, context: Node()
    rclpy.shutdown = lambda **kw: None
    qos = types.ModuleType("rclpy.qos")
    qos.QoSProfile = lambda **kw: kw
    qos.HistoryPolicy = types.SimpleNamespace(KEEP_LAST="keep_last")
    qos.ReliabilityPolicy = types.SimpleNamespace(RELIABLE="reliable")
    utilities = types.ModuleType("rosidl_runtime_py.utilities")
    utilities.get_message = lambda name: name
    for name, module in {
        "rclpy": rclpy,
        "rclpy.qos": qos,
        "rosidl_runtime_py": types.ModuleType("rosidl_runtime_py"),
        "rosidl_runtime_py.utilities": utilities,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    return published, init_args


def test_ros_sink_publishes_only_the_recorded_bytes_on_allowlisted_topics(tmp_path, monkeypatch):
    published, init_args = fake_ros(monkeypatch)
    archive = make_archive(tmp_path, seconds=0.3)
    sink = consumer.RosSink(domain_id=89)
    r = replay(archive, sink, ReplayOptions(), out_dir=tmp_path / "ros")
    assert r["status"] == "completed"
    assert init_args["domain_id"] == 89
    manifest = arc.load_manifest(archive)
    allowed = {s["replay_topic"] for s in manifest["inputs"]["streams"]}
    assert set(published) == allowed
    assert not any("/fmu/" in t for t in published)
    index = arc.read_index(archive)
    import hashlib

    sent = sorted(hashlib.sha256(d).hexdigest() for v in published.values() for d in v)
    assert sent == sorted(e.sha256 for e in index)
    assert r["sink_summary"]["published"] == len(index)


def test_ros_sink_refuses_the_live_domain_by_default():
    with pytest.raises(ValueError, match="domain 0"):
        consumer.RosSink(domain_id=0)
    assert consumer.RosSink(domain_id=0, allow_domain_0=True).domain_id == 0


def test_replay_code_cannot_start_the_simulator_executor_missions_or_dispatch():
    """Static guard: replay/consumer code names none of the flight stack's entry points."""

    forbidden = re.compile(
        r"sitl_|gz sim|\bpx4\b|MicroXRCE|executor_scenario|argus_executor|/api/v1|dispatch\(|"
        r"missions|urllib|http\.client|requests",
        re.I,
    )
    for name in ("replay.py", "consumer.py"):
        code = "\n".join(
            line
            for line in (PACKAGE / name).read_text().splitlines()
            if not line.lstrip().startswith("#")
        )
        body = re.sub(r'"""[\s\S]*?"""', "", code)  # docstrings may describe what is excluded
        assert not forbidden.search(body), f"{name}: {forbidden.search(body).group(0)}"


def test_the_ros_bag_consumer_drains_until_its_bag_stops_growing(tmp_path):
    import threading

    from argus_replay.consumer import RosBagConsumer

    sink = RosBagConsumer(tmp_path, quiet_s=0.5, max_drain_s=10.0)
    bag = tmp_path / "consumer-bag"
    bag.mkdir()
    part = bag / "consumer-bag_0.mcap"

    def lagging_writer():  # a consumer still catching up for ~1.5 s
        for _ in range(6):
            with part.open("ab") as f:
                f.write(b"x" * 1000)
            time.sleep(0.25)

    t = threading.Thread(target=lagging_writer)
    t.start()
    drain = sink._drain()
    t.join()
    assert drain["bag_bytes_at_stop"] == 6000
    assert 1.5 <= drain["drain_s"] < 5.0
