"""Offline development pilot. Export annotation first; run inputs without the oracle."""

import argparse
import csv
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from argus_backend.features.evidence.check import (
    INSTRUCTIONS,
    PROMPT_VERSION,
    CheckerInput,
    check_pair,
)
from argus_backend.integrations.openclaw import OpenClawClient

LABELS = ("supports", "contradicts", "insufficient")
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASES = ROOT / "fixtures/research/rq1-development/inputs/cases.jsonl"


def digest(value: bytes):
    return hashlib.sha256(value).hexdigest()


def load_cases(path):
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    seen = set()
    for row in rows:
        if set(row) != {"case_id", "inputs"} or row["case_id"] in seen:
            raise ValueError("input rows require unique case_id and inputs only")
        seen.add(row["case_id"])
        parsed = CheckerInput.model_validate(row["inputs"])
        if not (parsed.claim.synthetic and parsed.inspection.synthetic):
            raise ValueError("this runner accepts synthetic structured development inputs only")
    if not rows or len(rows) > 30:
        raise ValueError("development run requires 1–30 cases")
    return rows


def export_review(cases_path, destination):
    rows = load_cases(cases_path)
    destination.mkdir(parents=True, exist_ok=False)
    annotation = destination / "annotations.csv"
    with annotation.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["case_id", "label", "rationale"])
        writer.writeheader()
        writer.writerows({"case_id": r["case_id"], "label": "", "rationale": ""} for r in rows)
    (destination / "cases.jsonl").write_bytes(cases_path.read_bytes())
    lines = [
        "# Blinded synthetic development review",
        "",
        "Use the supplied synthetic count/coverage as stipulated premises for reasoning only. They are not real qualified perception. Judge supports, contradicts or insufficient for the atomic claim, considering site/time, count scope, occlusion, availability, failure and lineage. Do not inspect predictions or developer provisional labels. Fill annotations.csv with label and short rationale for every case. Multiple cases share families; these are development examples, not independent held-out trials.",
        "",
    ]
    for row in rows:
        c = row["inputs"]["claim"]
        lines += [
            "## " + row["case_id"],
            "",
            "Report: " + c["original_text"],
            "",
            "```json",
            json.dumps(row["inputs"], indent=2),
            "```",
            "",
        ]
    (destination / "cases.md").write_text("\n".join(lines))
    (destination / "review.json").write_text(
        json.dumps(
            {
                "cases_sha256": digest(cases_path.read_bytes()),
                "review_status": "pending",
                "independent_review": False,
                "annotator_id": None,
                "instructions": "Review cases without predictions or provisional labels. Fill label and rationale for every case. Run import-labels only after actual review.",
            },
            indent=2,
        )
    )
    print(f"Blinded review inputs and blank annotations: {destination}")


def import_labels(cases_path, review_dir, annotator_id, independent, output):
    expected = {r["case_id"] for r in load_cases(cases_path)}
    metadata = json.loads((review_dir / "review.json").read_text())
    if metadata["cases_sha256"] != digest(cases_path.read_bytes()):
        raise ValueError("annotation package does not match these inputs")
    labels, rationales = {}, {}
    with (review_dir / "annotations.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            if (
                row["case_id"] in labels
                or row["label"] not in LABELS
                or not row["rationale"].strip()
            ):
                raise ValueError("each unique case needs a valid label and nonempty rationale")
            labels[row["case_id"]] = row["label"]
            rationales[row["case_id"]] = row["rationale"]
    if set(labels) != expected or not independent or not annotator_id.strip():
        raise ValueError(
            "complete case coverage and an actual independent reviewer declaration required"
        )
    payload = {
        "labels": labels,
        "rationales": rationales,
        "review_status": "human_reviewed",
        "independent_review": True,
        "annotator_id": annotator_id,
        "cases_sha256": metadata["cases_sha256"],
        "reviewed_at": datetime.now(UTC).isoformat(),
    }
    with output.open("x") as f:
        json.dump(payload, f, indent=2)
    print(f"Imported declared human review: {output}; declaration is not independently audited")


def run(cases_path, out, url, token_file, model, agent, timeout_s, max_attempts):
    rows = load_cases(cases_path)
    if not model.strip():
        raise ValueError("an explicit existing model pin is required")
    out.mkdir(parents=True, exist_ok=False)
    client = OpenClawClient(url, token_file.read_text().strip(), agent, model)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True))
    manifest = {
        "scope": "synthetic structured-evidence development only",
        "source_sha256": {
            str(p.relative_to(ROOT)): digest(p.read_bytes())
            for p in [
                Path(__file__),
                ROOT / "apps/backend/src/argus_backend/features/evidence/check.py",
            ]
        },
        "commit": commit,
        "working_tree_dirty": dirty,
        "cases_sha256": digest(cases_path.read_bytes()),
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": digest(INSTRUCTIONS.encode()),
        "configured_model": model,
        "gateway_url": url,
        "agent": agent,
        "timeout_s": timeout_s,
        "max_attempts": max_attempts,
        "max_output_tokens": 1024,
        "started_at": datetime.now(UTC).isoformat(),
        "case_count": len(rows),
    }
    # No reference labels are read in this command. Each JSONL entry survives a later failure.
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    with (out / "results.jsonl").open("x") as f:
        for row in rows:
            inputs = CheckerInput.model_validate(row["inputs"])
            result = check_pair(
                inputs,
                client,
                synthetic_development=True,
                timeout_s=timeout_s,
                max_attempts=max_attempts,
            )
            result["case_id"] = row["case_id"]
            if "request" in result:
                result["request_sha256"] = digest(
                    json.dumps(result["request"], sort_keys=True).encode()
                )
            f.write(json.dumps(result) + "\n")
            f.flush()
            print(f"{row['case_id']}: {result['status']}", flush=True)
    print(f"Run artifacts: {out}")


def score(labels, results):
    ids = set(labels)
    if set(results) != ids:
        raise ValueError("results must account for exactly every labelled case")
    if any(value not in LABELS for value in labels.values()):
        raise ValueError("unsupported reference label")
    matrix = {truth: {p: 0 for p in (*LABELS, "failed")} for truth in LABELS}
    statuses = {s: 0 for s in ("guarded", "model_assessed", "failed")}
    for case_id, truth in labels.items():
        result = results[case_id]
        prediction = result.get("label")
        matrix[truth][prediction if prediction in LABELS else "failed"] += 1
        statuses[result["status"]] += 1
    per_label = {}
    for label in LABELS:
        tp = matrix[label][label]
        fp = sum(matrix[t][label] for t in LABELS if t != label)
        fn = sum(v for p, v in matrix[label].items() if p != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        per_label[label] = dict(
            precision=precision,
            recall=recall,
            f1=2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            support=sum(matrix[label].values()),
        )
    attempted = [r for r in results.values() if r.get("attempts")]
    model_results = {k: r for k, r in results.items() if r["status"] == "model_assessed"}
    attempts = [a for r in results.values() for a in r.get("attempts", [])]
    invalid = [a for a in attempts if a.get("error_kind") == "invalid_output"]
    return {
        "invalid_attempts": len(invalid),
        "invalid_output_cases": sum(
            any(a.get("error_kind") == "invalid_output" for a in r.get("attempts", []))
            for r in results.values()
        ),
        "provider_error_attempts": sum(
            a.get("error_kind") not in {None, "invalid_output"} for a in attempts
        ),
        "retried_cases": sum(len(r.get("attempts", [])) > 1 for r in results.values()),
        "by_status_confusion": {
            status: {
                truth: {
                    pred: sum(
                        labels[key] == truth
                        and (result.get("label") if result.get("label") in LABELS else "failed")
                        == pred
                        for key, result in results.items()
                        if result["status"] == status
                    )
                    for pred in (*LABELS, "failed")
                }
                for truth in LABELS
            }
            for status in statuses
        },
        "case_count": len(labels),
        "macro_f1": sum(v["f1"] for v in per_label.values()) / 3,
        "confusion_matrix": matrix,
        "per_label": per_label,
        "statuses": statuses,
        "model_attempted_cases": len(attempted),
        "model_reference_correct_cases": sum(bool(r.get("reference_correct")) for r in attempted),
        "model_reference_correct_rate": sum(bool(r.get("reference_correct")) for r in attempted)
        / len(attempted)
        if attempted
        else None,
        "model_assessed_cases": len(model_results),
        "total_calls": sum(len(r.get("attempts", [])) for r in results.values()),
        "inference_elapsed_s": sum(
            a["elapsed_s"] for r in results.values() for a in r.get("attempts", [])
        ),
    }


def score_run(cases_path, labels_path, run_dir, provisional):
    reference = json.loads(labels_path.read_text())
    reviewed = (
        reference.get("review_status") == "human_reviewed"
        and reference.get("independent_review") is True
    )
    if not reviewed and not provisional:
        raise ValueError(
            "reference labels lack independent human review; opt in explicitly to provisional engineering diagnostics"
        )
    if reviewed and reference.get("cases_sha256") != digest(cases_path.read_bytes()):
        raise ValueError("reviewed labels do not match these inputs")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    if manifest["cases_sha256"] != digest(cases_path.read_bytes()):
        raise ValueError("run does not match these inputs")
    rows = [json.loads(line) for line in (run_dir / "results.jsonl").read_text().splitlines()]
    if len({r["case_id"] for r in rows}) != len(rows):
        raise ValueError("duplicate result cases")
    if set(reference["labels"]) != {r["case_id"] for r in load_cases(cases_path)}:
        raise ValueError("reference labels do not cover input cases")
    report = score(reference["labels"], {r["case_id"]: r for r in rows})
    report.update(
        reference_status="human_reviewed" if reviewed else "developer_provisional",
        scope="synthetic structured development; not end-to-end visual reliability or held-out formal evidence",
        labels_sha256=digest(labels_path.read_bytes()),
        cases_sha256=manifest["cases_sha256"],
    )
    report["errors"] = [
        {
            "case_id": r["case_id"],
            "expected": reference["labels"][r["case_id"]],
            "predicted": r.get("label"),
            "status": r["status"],
        }
        for r in rows
        if r.get("label") != reference["labels"][r["case_id"]]
    ]
    destination = run_dir / ("reviewed-report.json" if reviewed else "provisional-report.json")
    with destination.open("x") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    commands = parser.add_subparsers(dest="command", required=True)
    review = commands.add_parser("export-review")
    review.add_argument("--out", type=Path, required=True)
    imports = commands.add_parser("import-labels")
    imports.add_argument("--review-dir", type=Path, required=True)
    imports.add_argument("--annotator-id", required=True)
    imports.add_argument("--independent-review", action="store_true")
    imports.add_argument("--out", type=Path, required=True)
    execute = commands.add_parser("run")
    execute.add_argument("--out", type=Path, required=True)
    execute.add_argument("--gateway-url", default="http://127.0.0.1:18790")
    execute.add_argument(
        "--token-file", type=Path, default=Path.home() / ".openclaw-argus/argus-gateway.token"
    )
    execute.add_argument("--model", required=True)
    execute.add_argument("--agent", default="argus")
    execute.add_argument("--timeout-s", type=float, default=30)
    execute.add_argument("--max-attempts", type=int, default=2)
    scoring = commands.add_parser("score")
    scoring.add_argument("--labels", type=Path, required=True)
    scoring.add_argument("--run-dir", type=Path, required=True)
    scoring.add_argument("--allow-provisional-labels", action="store_true")
    args = parser.parse_args()
    if args.command == "export-review":
        export_review(args.cases, args.out)
    elif args.command == "import-labels":
        import_labels(
            args.cases, args.review_dir, args.annotator_id, args.independent_review, args.out
        )
    elif args.command == "run":
        run(
            args.cases,
            args.out,
            args.gateway_url,
            args.token_file,
            args.model,
            args.agent,
            args.timeout_s,
            args.max_attempts,
        )
    elif args.command == "score":
        score_run(args.cases, args.labels, args.run_dir, args.allow_provisional_labels)


if __name__ == "__main__":
    main()
