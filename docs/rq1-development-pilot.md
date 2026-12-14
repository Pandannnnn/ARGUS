# RQ1 structured-evidence development pilot (#183)

This implements the bounded pilot approved after #180 and the additive contracts
in #182. It is an offline backend checking use case, not a mission tool or live
reconnaissance integration. See [the procedure](research/evidence-checking.md),
[record contracts](evidence-contracts.md) and [formal gates](experiment-plan.md).

## What is measured

The 30 constructed claim–inspection pairs cover presence, absence, minimum/exact
count, partial views, missing evidence, mismatched/unknown time/site, evidence not
yet available, processing failure and report-derived evidence. Inputs are stipulated
synthetic premises, not actual UAV perception. Five broad construction families
contain correlated examples; no independent-trial or held-out generalization claim
is justified. Atomic claims are supplied, so this pilot does not measure extraction.

Backend guards check input domain, site/clock/event overlap and availability,
processing, qualification, capture/time, shared ancestry, count availability, distinctness and
permitted coverage use. These development rules do not invent a numeric freshness
threshold. Disjoint intervals remain insufficient; broader temporal policies require
a later pilot. Known positive bounds may settle presence/lower bounds or contradict
an upper/exact count without total coverage. Negative/upper-bound/exact-total use
requires full clear total-count evidence. Unsupported multi-capture count reasoning
abstains conservatively. Real-data qualification is not bypassed by the synthetic
flag alone: the development-only opt-in is explicit, and this runner rejects real
inputs. No non-admitted VLM is promoted to decision evidence.

Unresolved required gates return a recorded insufficient relation without a model
call. Eligible pairs go to the pinned existing OpenClaw model through one permitted
function, with no mission actions. The model may still abstain. Backend output validation enforces permitted label directions: partial positive evidence cannot be used to support absence/an exact total or contradict a supported minimum. Invalid attempts are counted even if a retry succeeds. Output references
must name the supplied inspection; malformed output/errors are retained with no
label, bounded to two attempts per eligible pair, 30 seconds each by default
(maximum configurable 60 seconds), and 1,024 requested output tokens per call.
These are development budgets, not approved formal thresholds. Wrong semantic
labels are scored as returned; there is no answer-key repair or retry for accuracy.

## Review before evaluation

```bash
uv sync --frozen --all-packages
uv run --frozen python experiments/evidence/rq1.py export-review \
  --out data/evidence/rq1-dev-v1/review
```

Give only that directory to the independent annotator. `cases.md` renders the
stipulated inputs; `annotations.csv` has blank `label`/`rationale` columns and opaque
case IDs. Judge supports / contradicts / insufficient using the original claim,
site/time/availability, count scope, coverage, processing state and lineage. The
synthetic qualification exception is part of the logical development task, not a
statement about real-world model quality. Do not inspect `evaluation` files or
predictions. The exporter hashes inputs. These public development examples cannot
become a hidden held-out benchmark later merely by deleting their answer key.

After an actual completed independent review:

```bash
uv run --frozen python experiments/evidence/rq1.py import-labels \
  --review-dir data/evidence/rq1-dev-v1/review \
  --annotator-id <reviewer-pseudonym> --independent-review \
  --out data/evidence/rq1-dev-v1/reviewed-labels.json
```

The importer requires complete valid labels and rationales, matching input hash
and a human independence declaration. It cannot audit that declaration; do not use
it to claim review that did not occur. One annotator supplies no inter-annotator
agreement estimate. Retain label changes/reasons rather than changing cases until
they agree with the model. The developer oracle is provisional and separate from
operational inputs; neither the runner nor backend checker reads it.

## Run and score

Start the existing isolated ARGUS gateway using its documented setup. The following
uses its configured `openai/gpt-6-sol` pin and token file without printing tokens or
modifying global OpenClaw. Use the actual approved configured model if it changes;
a new pin requires a new named run, not a silent fallback.

```bash
uv run --frozen python experiments/evidence/rq1.py run \
  --gateway-url http://127.0.0.1:18790 --model openai/gpt-6-sol \
  --out data/evidence/rq1-dev-v1/run-01
uv run --frozen python experiments/evidence/rq1.py score \
  --labels data/evidence/rq1-dev-v1/reviewed-labels.json \
  --run-dir data/evidence/rq1-dev-v1/run-01
```

Each run must use a new directory. Retain raw responses, all attempts/errors,
configured pin, any provider-reported model/usage, wall inference timing, prompt,
request, source and input hashes. A response naming the gateway alias does not
independently prove the provider model; distinguish configured and reported identity.
Input, prompt and artifact provenance identify the source commit/dirty state.
Model execution requires no report feed, active run, principal or simulator and
cannot dispatch. Gateway/provider failure is an explicit failure, not an inferred
label. Request manifests do not contain bearer headers/token values.

Scoring includes all cases, failures as missed expected labels in recall, three
fixed labels (macro-F1), per-label support/precision/recall/F1 and a confusion
matrix with a failure column. Report guarded/model-assessed/failed counts and
model-attempted reference correctness separately; valid references alone do not
mean correct reasoning. Calls/time/usage come from real attempts; unavailable usage
stays unavailable in raw responses. Guard-only labels must not be described as LLM
predictions. The returned error list retains original wrong/failed predictions.

For an explicitly provisional engineering check only:

```bash
uv run --frozen python experiments/evidence/rq1.py score \
  --labels fixtures/research/rq1-development/evaluation/provisional-labels.json \
  --run-dir data/evidence/rq1-dev-v1/run-01 --allow-provisional-labels
```

This produces a separately named provisional report; default scoring rejects
unreviewed labels. It is not independently annotated RQ1 evidence. Even human-reviewed
synthetic results are developmental, not formal or image-to-decision performance.

## Verification and integration limits

```bash
uv run --frozen pytest apps/backend/tests/test_evidence_check.py packages/contracts/tests -q
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen python scripts/validate_plan.py
uv run --frozen python scripts/sync_decisions.py
```

Tests exercise guard enforcement, real-output parsing through scripted clients,
invalid references, bounded failures, scoring math and annotation separation. They
are not real-model evidence. Record actual gateway executions and their final
source commit in the PR/evidence record. Keep generated review/prediction/score
artifacts, credentials and weights outside Git. This slice does not establish
qualified perception, local Mac/Windows full workflows, no-SLAM capture, interactive
behavior, RQ2/RQ3 comparisons or formal research conclusions.

Unknown lineage independence remains an explicit uncertainty, without claiming independent corroboration. Known shared report ancestry blocks inference; this one-pair checker does not aggregate or multiply supporting sources. A dependent crop of an independent capture is not automatically discarded merely for having a capture parent.

The [first actual run record](evidence/evd-rq1-development.md) reports provisional diagnostics and unresolved annotation/fixture limitations. Preserve the first run if a later corpus/prompt version changes.
