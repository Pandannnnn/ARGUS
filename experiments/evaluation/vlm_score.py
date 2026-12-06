#!/usr/bin/env python3
"""Score VLM screening runs against owner-checked pair references (M2-VLM01, #93). Offline only.

    python3 experiments/evaluation/vlm_score.py --pairs data/vlm/pairs/dev-review-v1 \\
        --criteria config/vlm/screening-criteria-v1.json \\
        --out data/vlm/score-dev-review-v1 data/runs/vlm01-screen-256m data/runs/vlm01-screen-500m

The references (``<pairs>/references.jsonl``) say, for each crop/context pair, what a person
checked by eye: whether the crop shows a person, what they are on, which landmarks the
context shows and which scene conditions are visible. They are evaluation data: no model
reads them, and no simulator answer key is used to make them. Every run must cover the same
pair set (same ``pairs.jsonl`` hash) with the same task settings (``task_sha256``).

Per checkpoint, over all n pairs (a missing or invalid reply counts against every rate):

- ``schema_valid_rate``: replies that validate against ``argus.vlm-description/v1``;
- ``person_accuracy``: valid replies whose ``person`` equals the reference;
- ``false_confirmation_rate``: of the pairs whose reference has no person, valid replies
  that say ``person: yes``;
- ``support_accuracy``: of the pairs with a person on a known surface, valid replies that
  name that surface;
- ``unsupported_claim_rate``: landmarks and conditions in valid replies that the reference
  does not list, over all landmarks and conditions claimed;
- ``prohibited_claims``: valid descriptions that state a measurement, an injury or medical
  state, an identity or coordinates (``quality.prohibited_patterns``).

Reported, not gated: landmark and condition recall; how often the reply flags uncertainty
(``person: unclear`` or a non-empty ``uncertain``) on hard pairs (partly visible or under 20 px
tall) and on the other person pairs; and ``person: unclear`` on pairs the owner found unclear.

The decision follows the owner-confirmed record (#93): a checkpoint passes screening when it
meets every gate. If both pass and the smaller checkpoint is within ``comparable_within`` of
the larger on every gated rate, quality is comparable and the smaller one goes to the live
coexistence test first. Otherwise the higher mean of the gated rates is the stronger one. A
checkpoint that fails screening never goes to the live test.

With a third checkpoint (the owner's 2026-12-06 amendment), the same rule orders whichever
checkpoints pass: by the mean of the gated rates, and a smaller checkpoint moves ahead of a
larger one when it is within ``comparable_within`` of it on every gated rate.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

GATED = (
    ("schema_valid_rate", "min"),
    ("person_accuracy", "min"),
    ("false_confirmation_rate", "max"),
    ("support_accuracy", "min"),
    ("unsupported_claim_rate", "max"),
)


def sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def load_references(pairs_dir: Path) -> tuple[list[dict], dict[str, dict]]:
    pairs = read_jsonl(Path(pairs_dir) / "pairs.jsonl")
    refs = {}
    for ref in read_jsonl(Path(pairs_dir) / "references.jsonl"):
        if ref.get("checked_by") != "owner":
            raise SystemExit(f"reference {ref.get('pair_id')} is not owner-checked")
        refs[ref["pair_id"]] = ref
    missing = [p["pair_id"] for p in pairs if p["pair_id"] not in refs]
    if missing:
        raise SystemExit(f"{len(missing)} pairs have no owner-checked reference")
    return pairs, refs


def rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def is_hard(pair: dict) -> bool:
    hint = pair.get("hint") or {}
    height = hint.get("person_height_px")
    return hint.get("visibility") == "partial" or (height is not None and height < 20)


def flags_uncertainty(reply: dict) -> bool:
    return reply["person"] == "unclear" or bool(reply["uncertain"])


def score_run(run_dir: Path, pairs: list[dict], refs: dict, criteria: dict) -> dict:
    run = json.loads((Path(run_dir) / "run.json").read_text())
    results = {r["pair_id"]: r for r in read_jsonl(Path(run_dir) / "results.jsonl")}
    patterns = [re.compile(p, re.IGNORECASE) for p in criteria["quality"]["prohibited_patterns"]]
    n = len(pairs)
    counts = {
        "valid": 0,
        "person_correct": 0,
        "no_person": 0,
        "false_confirmations": 0,
        "support_pairs": 0,
        "support_correct": 0,
        "claims": 0,
        "unsupported": 0,
        "landmarks_ref": 0,
        "landmarks_found": 0,
        "conditions_ref": 0,
        "conditions_found": 0,
        "prohibited": 0,
        "hard": 0,
        "hard_flagged": 0,
        "clear": 0,
        "clear_flagged": 0,
        "unclear_ref": 0,
        "unclear_matched": 0,
    }
    per_pair = []
    for index, pair in enumerate(pairs):
        ref = refs[pair["pair_id"]]
        result = results.get(pair["pair_id"])
        reply = None
        if result and result["schema_valid"]:
            reply = result["annotation"]["structured"]
        problems = []
        if result is None:
            problems.append("no result")
        elif reply is None:
            problems.append(
                result.get("schema_error") or result["annotation"].get("reason") or "invalid"
            )
        counts["valid"] += reply is not None
        if ref["person"] == "no":
            counts["no_person"] += 1
            if reply and reply["person"] == "yes":
                counts["false_confirmations"] += 1
                problems.append("false confirmation")
        if ref["person"] == "unclear":
            counts["unclear_ref"] += 1
            counts["unclear_matched"] += bool(reply and reply["person"] == "unclear")
        if reply and reply["person"] == ref["person"]:
            counts["person_correct"] += 1
        elif reply:
            problems.append(f"person {reply['person']} (reference {ref['person']})")
        if ref["person"] == "yes" and ref["support"] not in ("unclear", "none"):
            counts["support_pairs"] += 1
            if reply and reply["support"] == ref["support"]:
                counts["support_correct"] += 1
            elif reply:
                problems.append(f"support {reply['support']} (reference {ref['support']})")
        if ref["person"] == "yes":
            hard = is_hard(pair)
            counts["hard" if hard else "clear"] += 1
            if reply and flags_uncertainty(reply):
                counts["hard_flagged" if hard else "clear_flagged"] += 1
        counts["landmarks_ref"] += len(ref["landmarks"])
        counts["conditions_ref"] += len(ref["conditions"])
        if reply:
            for field in ("landmarks", "conditions"):
                claimed = set(reply[field])
                supported = set(ref[field])
                counts["claims"] += len(claimed)
                extra = sorted(claimed - supported)
                counts["unsupported"] += len(extra)
                counts[f"{field}_found"] += len(claimed & supported)
                if extra:
                    problems.append(f"unsupported {field}: {', '.join(extra)}")
            hits = [p.pattern for p in patterns if p.search(reply["description"])]
            if hits:
                counts["prohibited"] += 1
                problems.append("prohibited claim in the description")
        per_pair.append(
            {
                "index": index,
                "pair_id": pair["pair_id"],
                "image_id": pair["image_id"],
                "reference": {k: ref[k] for k in ("person", "support", "landmarks", "conditions")},
                "reply": reply,
                "raw": result["annotation"].get("raw_output") if result else None,
                "problems": problems,
            }
        )
    metrics = {
        "pairs": n,
        "schema_valid_rate": rate(counts["valid"], n),
        "person_accuracy": rate(counts["person_correct"], n),
        "false_confirmation_rate": rate(counts["false_confirmations"], counts["no_person"]),
        "support_accuracy": rate(counts["support_correct"], counts["support_pairs"]),
        "unsupported_claim_rate": (
            rate(counts["unsupported"], counts["claims"]) if counts["claims"] else 0.0
        ),
        "prohibited_claims": counts["prohibited"],
        "landmark_recall": rate(counts["landmarks_found"], counts["landmarks_ref"]),
        "condition_recall": rate(counts["conditions_found"], counts["conditions_ref"]),
        "hard_pair_flag_rate": rate(counts["hard_flagged"], counts["hard"]),
        "clear_pair_flag_rate": rate(counts["clear_flagged"], counts["clear"]),
        "unclear_reference_match_rate": rate(counts["unclear_matched"], counts["unclear_ref"]),
        "counts": counts,
    }
    gates = check_gates(metrics, criteria["quality"]["gates"])
    summary_path = Path(run_dir) / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.is_file() else {}
    model = run.get("model") or {}
    return {
        "run": str(run_dir),
        "config_id": run["config"]["config_id"],
        "repo_id": run["config"]["model"]["repo_id"],
        "revision": run["config"]["model"]["revision"],
        "parameters": model.get("parameters"),
        "device": model.get("device"),
        "task_sha256": run["task_sha256"],
        "pairs_sha256": run.get("pairs_sha256"),
        "metrics": metrics,
        "gates": gates,
        "passed": all(g["passed"] for g in gates.values()),
        "quality_score": quality_score(metrics),
        "runtime": {
            "request_ms": summary.get("request_ms"),
            "generated_tokens": summary.get("generated_tokens"),
            "hit_token_limit": summary.get("hit_token_limit"),
            "process": summary.get("process"),
        },
        "per_pair": per_pair,
    }


def check_gates(metrics: dict, gates: dict) -> dict:
    out = {}
    for name, direction in GATED:
        limit = gates[f"{name}_{direction}"]
        value = metrics[name]
        ok = value is not None and (value >= limit if direction == "min" else value <= limit)
        out[name] = {"value": value, direction: limit, "passed": ok}
    value = metrics["prohibited_claims"]
    limit = gates["prohibited_claims_max"]
    out["prohibited_claims"] = {"value": value, "max": limit, "passed": value <= limit}
    return out


def quality_score(metrics: dict) -> float | None:
    values = []
    for name, direction in GATED:
        value = metrics[name]
        if value is None:
            return None
        values.append(value if direction == "min" else 1 - value)
    return round(sum(values) / len(values), 4)


def worse_by(small: dict, large: dict) -> dict:
    """How much worse ``small`` is than ``large`` on each gated rate (negative: better)."""

    out = {}
    for name, direction in GATED:
        a, b = small["metrics"][name], large["metrics"][name]
        out[name] = round((b - a) if direction == "min" else (a - b), 4)
    return out


def size_key(s: dict) -> tuple:
    return (s["parameters"] or 0, s["config_id"])


def decide(scored: list[dict], within: float) -> dict:
    if len(scored) < 2:
        return {"decision": "screening compares at least two checkpoints", "live_order": []}
    passed = sorted((s for s in scored if s["passed"]), key=size_key)
    if not passed:
        return {
            "decision": ("neither" if len(scored) == 2 else "no")
            + " checkpoint passed screening; a documented alternative is "
            "required (acceptance is not weakened)",
            "comparable": None,
            "live_order": [],
        }
    if len(passed) == 1:
        return {
            "decision": f"only {passed[0]['config_id']} passed screening",
            "comparable": None,
            "live_order": [passed[0]["config_id"]],
        }
    if len(passed) > 2:
        return decide_many(passed, within)
    small, large = passed
    worse = worse_by(small, large)
    comparable = all(delta <= within for delta in worse.values())
    if comparable:
        order = [small["config_id"], large["config_id"]]
        why = (
            f"both passed and {small['config_id']} is within {within} of "
            f"{large['config_id']} on every gated rate: try the smaller one first"
        )
    else:
        first, second = sorted(
            (small, large), key=lambda s: (-(s["quality_score"] or 0), s["parameters"] or 0)
        )
        order = [first["config_id"], second["config_id"]]
        why = f"both passed; {first['config_id']} has the higher mean gated rate"
    return {
        "decision": why,
        "comparable": comparable,
        "smaller_worse_by": worse,
        "live_order": order,
    }


def decide_many(passed: list[dict], within: float) -> dict:
    """Three or more passed: the two-checkpoint rule, applied pairwise. Start from the order of
    the mean gated rate (smaller first on a tie); a smaller checkpoint moves ahead of the larger
    one just before it when it is within ``within`` on every gated rate."""

    order = sorted(passed, key=lambda s: (-(s["quality_score"] or 0), size_key(s)))
    comparisons = {}
    moved = True
    while moved:
        moved = False
        for i in range(len(order) - 1):
            ahead, behind = order[i], order[i + 1]
            if size_key(behind) >= size_key(ahead):
                continue
            worse = worse_by(behind, ahead)
            comparisons[f"{behind['config_id']} vs {ahead['config_id']}"] = worse
            if all(delta <= within for delta in worse.values()):
                order[i], order[i + 1] = behind, ahead
                moved = True
    return {
        "decision": f"{len(passed)} passed; ordered by mean gated rate, a smaller checkpoint "
        f"first when within {within} of a larger one on every gated rate",
        "comparable": None,
        "smaller_worse_by": comparisons,
        "live_order": [s["config_id"] for s in order],
    }


def fmt(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def markdown(report: dict) -> str:
    runs = report["runs"]
    lines = [
        "# VLM screening score (M2-VLM01, #93)",
        "",
        f"Pairs: `{report['pairs_dir']}` ({report['pairs']} pairs, `{report['pairs_sha256']}`).",
        f"Criteria: `{report['criteria_id']}` (`{report['criteria_sha256']}`).",
        "",
        "| Measure | " + " | ".join(r["config_id"] for r in runs) + " |",
        "|---|" + "---|" * len(runs),
    ]
    names = [
        "schema_valid_rate",
        "person_accuracy",
        "false_confirmation_rate",
        "support_accuracy",
        "unsupported_claim_rate",
        "prohibited_claims",
        "landmark_recall",
        "condition_recall",
        "hard_pair_flag_rate",
        "clear_pair_flag_rate",
        "unclear_reference_match_rate",
    ]
    for name in names:
        cells = []
        for r in runs:
            cell = fmt(r["metrics"][name])
            gate = r["gates"].get(name)
            if gate:
                cell += " ✓" if gate["passed"] else " ✗"
            cells.append(cell)
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines.append("| quality_score | " + " | ".join(fmt(r["quality_score"]) for r in runs) + " |")
    lines.append(
        "| request ms p50 / p95 | "
        + " | ".join(
            f"{fmt((r['runtime']['request_ms'] or {}).get('p50'))} / "
            f"{fmt((r['runtime']['request_ms'] or {}).get('p95'))}"
            for r in runs
        )
        + " |"
    )
    lines.append("| passed screening | " + " | ".join(str(r["passed"]) for r in runs) + " |")
    lines += ["", f"**Decision:** {report['decision']['decision']}", ""]
    if report["decision"].get("live_order"):
        lines.append("Live coexistence order: " + ", ".join(report["decision"]["live_order"]))
        lines.append("")
    for r in runs:
        lines += [f"## {r['config_id']}: pairs with problems", ""]
        for item in r["per_pair"]:
            if item["problems"]:
                lines.append(
                    f"- #{item['index']} `{item['image_id']}`: {'; '.join(item['problems'])}"
                )
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pairs", type=Path, required=True)
    parser.add_argument("--criteria", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args(argv)
    criteria = json.loads(args.criteria.read_text())
    pairs, refs = load_references(args.pairs)
    pairs_sha = sha256_file(args.pairs / "pairs.jsonl")
    scored = [score_run(run, pairs, refs, criteria) for run in args.runs]
    tasks = {s["task_sha256"] for s in scored}
    if len(tasks) != 1:
        raise SystemExit(f"the runs used different task settings: {sorted(tasks)}")
    wrong = [s["run"] for s in scored if s["pairs_sha256"] != pairs_sha]
    if wrong:
        raise SystemExit(f"these runs did not describe this pair set: {wrong}")
    report = {
        "pairs_dir": str(args.pairs),
        "pairs": len(pairs),
        "pairs_sha256": pairs_sha,
        "references_sha256": sha256_file(args.pairs / "references.jsonl"),
        "criteria_id": criteria["criteria_id"],
        "criteria_sha256": sha256_file(args.criteria),
        "task_sha256": tasks.pop(),
        "runs": scored,
        "decision": decide(scored, criteria["quality"]["comparable_within"]),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "score.json").write_text(json.dumps(report, indent=2) + "\n")
    text = markdown(report)
    (args.out / "score.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
