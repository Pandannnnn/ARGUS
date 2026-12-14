"""The observation journal and its uploader (#95) without ROS: restart, torn lines, the buffer
limit, acknowledgement and a ground link that fails. The end-to-end behaviour against the real
backend is in apps/backend/tests/test_observation_sync.py."""

import hashlib
import json

import pytest
from argus_executor.observation_sync import ObservationUploader, UploadConfig
from argus_executor.observations import (
    LOCAL_POSITION_LOG,
    Draft,
    JournalMismatch,
    LocalFile,
    LocalPositionLog,
    ObservationFollower,
    ObservationJournal,
    Sources,
)
from argus_executor.sync import Response, Unreachable


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def detector_run(folder, frames):
    """``frames``: (capture time s, number of candidates)."""

    (folder / "frames").mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"run_id": "det"}))
    lines = []
    for t, n in frames:
        content = f"image {t}".encode() * 50
        (folder / "frames" / f"{t}.png").write_bytes(content)
        regions = [
            {"candidate_id": f"c-{t}-{i}", "candidate": True, "rank": i, "detection": {}}
            for i in range(n)
        ]
        lines.append(
            {
                "kind": "argus.detection-frame",
                "status": "processed",
                "capture_time_ns": t * 10**9,
                "image": {
                    "path": f"frames/{t}.png",
                    "sha256": sha(content),
                    "media_type": "image/png",
                },
                "regions": regions,
                "timing": {},
            }
        )
    return lines


def write_lines(path, lines, torn=""):
    path.write_text("".join(json.dumps(line) + "\n" for line in lines) + torn)


class FakeGround:
    def __init__(self):
        self.down = False
        self.entries = {}
        self.files = set()

    def post(self, path, body):
        if self.down:
            raise Unreachable("cut")
        for item in body["files"]:
            self.files.add(item["sha256"])
        for entry in body["entries"]:
            assert self.entries.setdefault(entry["sequence"], entry["key"]) == entry["key"]
        acked = 0
        while acked + 1 in self.entries:
            acked += 1
        return Response(200, {"acked_through": acked, "missing_files": []})


def test_the_journal_reopens_on_its_stream_and_refuses_other_sources(tmp_path):
    journal = ObservationJournal(tmp_path / "j.sqlite", "uav-1", {"detector": "a"})
    stream = journal.stream_id
    journal.close()
    again = ObservationJournal(tmp_path / "j.sqlite", "uav-1", {"detector": "a"})
    assert again.stream_id == stream
    again.close()
    with pytest.raises(JournalMismatch):
        ObservationJournal(tmp_path / "j.sqlite", "uav-1", {"detector": "b"})
    with pytest.raises(JournalMismatch):
        ObservationJournal(tmp_path / "j.sqlite", "uav-2", {"detector": "a"})


def test_following_waits_for_a_torn_line_and_never_journals_twice(tmp_path):
    det = tmp_path / "det"
    lines = detector_run(det, [(1, 2), (2, 1)])
    write_lines(det / "detections.jsonl", lines[:1], torn='{"kind": "argus.dete')
    sources = Sources(detector=det)
    journal = ObservationJournal(tmp_path / "j.sqlite", "uav-1", sources.describe())
    follower = ObservationFollower(journal, sources)
    follower.poll()
    kinds = [e["kind"] for e in journal.next_batch().entries]
    assert kinds == ["config", "stage", "sighting", "sighting"]
    write_lines(det / "detections.jsonl", lines)
    follower.poll()
    follower.poll()
    assert journal.last_sequence() == 5
    journal.close()
    journal = ObservationJournal(tmp_path / "j.sqlite", "uav-1", sources.describe())
    journal.set_cursor("detector/detections.jsonl", 0)  # as if the cursor had been lost
    ObservationFollower(journal, sources).poll()
    assert journal.last_sequence() == 5
    journal.close()


def test_a_full_buffer_refuses_sightings_keeps_the_rest_and_frees_space_on_acknowledgement(
    tmp_path,
):
    det = tmp_path / "det"
    write_lines(det / "detections.jsonl", detector_run(det, [(1, 1), (2, 1), (3, 1), (4, 1)]))
    sources = Sources(detector=det)
    journal = ObservationJournal(
        tmp_path / "j.sqlite", "uav-1", sources.describe(), limit_bytes=2500, reserve_bytes=0
    )
    follower = ObservationFollower(journal, sources)
    ground = FakeGround()
    ground.down = True
    uploader = ObservationUploader(ground, journal, UploadConfig(uav_id="uav-1"))
    follower.poll()
    assert not uploader.step()
    status = journal.status()
    assert status["refused_sightings"] == {"buffer_full": 2}
    assert status["acked_through"] == 0 and status["used_bytes"] <= 2500 + 600
    refusals = [e for e in journal.next_batch().entries if e["kind"] == "refusal"]
    assert [r["body"]["candidate_id"] for r in refusals] == ["c-3-0", "c-4-0"]
    # A description of a refused region is refused with it.
    outcome = follower._record(Draft("annotation_state", "a:1", {}, candidate_id="c-3-0"))
    assert outcome == "refused"
    used = journal.used_bytes
    ground.down = False
    while uploader.step():
        pass
    assert journal.acked_through == journal.last_sequence()
    assert journal.used_bytes < used and journal.used_bytes == 0
    assert not any(p.is_file() for p in journal.buffer.rglob("*"))
    assert len(ground.entries) == journal.last_sequence()
    journal.close()


def test_an_update_past_the_reserve_pauses_instead_of_dropping(tmp_path):
    journal = ObservationJournal(
        tmp_path / "j.sqlite", "uav-1", {}, limit_bytes=100, reserve_bytes=0
    )
    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * 500)
    draft = Draft("depth", "depth:1", {}, (LocalFile(big, None, "application/x-npz"),))
    assert journal.record(draft) == "paused"
    assert journal.last_sequence() == 0
    journal.close()


def test_a_changed_source_file_is_refused(tmp_path):
    journal = ObservationJournal(tmp_path / "j.sqlite", "uav-1", {})
    image = tmp_path / "a.png"
    image.write_bytes(b"new")
    with pytest.raises(ValueError, match="not the recorded"):
        journal.record(Draft("sighting", "s", {}, (LocalFile(image, sha(b"old"), "image/png"),)))
    journal.close()


# --- #190: the executor's own PX4 local position, with no SLAM run ------------------------------


def test_the_px4_local_position_log_keeps_ten_rows_a_second_in_the_references_format(tmp_path):
    log = LocalPositionLog(tmp_path / "executor" / LOCAL_POSITION_LOG)
    written = [log.write(t, 1.0, 2.0, -3.0, 0.5, True, True) for t in range(0, 1_000_000, 20_000)]
    assert sum(written) == 10  # 50 Hz in, 10 Hz kept
    rows = [json.loads(line) for line in log.path.read_text().splitlines()]
    assert [r["timestamp_us"] for r in rows] == list(range(0, 1_000_000, 100_000))
    # The SLAM adapter's init-references.jsonl row, which the ground's gate already reads.
    assert rows[0] == {
        "timestamp_us": 0,
        "x": 1.0,
        "y": 2.0,
        "z": -3.0,
        "heading": 0.5,
        "xy_valid": True,
        "z_valid": True,
    }
    assert log.write(5_000, 0.0, 0.0, 0.0, 0.0, False, False)  # PX4 restarted: logged again
    log.close()
    assert not log.write(9_000_000, 0.0, 0.0, 0.0, 0.0, True, True)  # after shutdown


def test_with_no_slam_the_follower_journals_the_executors_px4_local_position(tmp_path):
    det = tmp_path / "det"
    write_lines(det / "detections.jsonl", detector_run(det, [(1, 1)]))
    log = LocalPositionLog(tmp_path / "executor" / LOCAL_POSITION_LOG)
    for t in range(3):
        log.write(t * 1_000_000, 0.0, 0.0, -float(t), 0.0, True, True)
    sources = Sources(detector=det, local_position=log.path)
    journal = ObservationJournal(tmp_path / "j.sqlite", "uav-1", sources.describe())
    follower = ObservationFollower(journal, sources)
    follower.poll()
    entries = journal.next_batch().entries
    # The samples come before the detector's lines, so the detector's end follows them.
    assert [e["kind"] for e in entries] == [
        "config",
        "local_position",
        "local_position",
        "local_position",
        "stage",
        "sighting",
    ]
    described = entries[0]["body"]["sources"]
    assert described["slam"] is None and described["local_position"] == str(log.path)
    assert entries[3]["body"]["line"]["z"] == -2.0
    log.write(3_000_000, 0.0, 0.0, -3.0, 0.0, True, True)
    follower.poll()
    follower.poll()
    kinds = [e["kind"] for e in journal.next_batch().entries]
    assert kinds.count("local_position") == 4  # each sample once
    journal.close()
