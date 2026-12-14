# EVD-RQ1 developmental checker run (#183)

Status: actual gateway execution completed on 2026-12-13; **independent human
annotation pending**. These are synthetic structured-evidence development results,
not formal RQ1 or image-to-decision reliability findings. #182 supplies the records;
[the pilot guide](../rq1-development-pilot.md) defines commands and limitations.

## Frozen source and actual execution

- Run source: `eb47bff4c1674605d9e90740a76ae4cdc288876f`, clean working tree.
- Inputs: 30 constructed pairs in `fixtures/research/rq1-development/inputs/cases.jsonl`,
  with family metadata and the separate developer-provisional oracle. No report
  extraction, real images, detector/VLM or flight was involved.
- Existing ARGUS profile, cached OpenClaw **2026.11.1**, Node **24.22.2**, loopback
  gateway **18790**. Global installation and the service on **18789** were retained.
  The ARGUS gateway was started for this run and left available for local follow-up.
- Configured model pin: `openai/gpt-6-sol`; responses identify `openclaw/argus`.
  This distinguishes the requested/configured model from the returned gateway alias;
  provider model identity/version is not independently established by that alias.
- Real tool-forwarding readiness probe passed before the run (separate from the
  case-run request count below). No mission tools or dispatch endpoints were used.
- Budget: at most two gateway requests per eligible pair, 30 s each, 1,024 requested
  output tokens per request. No fallback or answer-key repair. No retries were needed.

```bash
uv run --frozen python -u experiments/evidence/rq1.py run \
  --gateway-url http://127.0.0.1:18790 --model openai/gpt-6-sol \
  --out data/evidence/rq1-dev-v1/run-01
uv run --frozen python experiments/evidence/rq1.py score \
  --labels fixtures/research/rq1-development/evaluation/provisional-labels.json \
  --run-dir data/evidence/rq1-dev-v1/run-01 --allow-provisional-labels
```

## Provisional engineering diagnostics

| Measure | Actual result |
|---|---:|
| Completed cases | 30 |
| Model-assessed cases / real gateway requests | 20 / 20 |
| Guarded insufficient cases, no model call | 10 |
| Failed cases / invalid attempts / provider-error attempts | 0 / 0 / 0 |
| Model-attempted reference correctness | 20/20 (reference validity, not semantic truth) |
| Agreement with developer-provisional labels | 25/30 |
| Macro-F1 against developer-provisional labels | 0.8374727669 |
| Sum of inference request wall durations | 139.879893 s |
| Provider-reported input/output/total tokens | 64,471 / 3,305 / 67,776 |

Confusion matrix **against provisional labels**; the ten expected-insufficient
cases are guard-only, not LLM predictions:

| Provisional reference | supports | contradicts | insufficient | failed |
|---|---:|---:|---:|---:|
| supports | 7 | 0 | 3 | 0 |
| contradicts | 0 | 8 | 2 | 0 |
| insufficient | 0 | 0 | 10 | 0 |

All five disagreements are model abstentions. Its justifications question whether
coverage establishes a site-wide total/absence, or whether the synthetic count
is qualified evidence. In particular, some records declare full/total coverage
while their viewed-area reference names the west roof. This is a **fixture/rubric
ambiguity to review**, not proof that these five model answers are wrong. The
original corpus, prompt, provisional labels and responses remain unchanged; no
threshold/prompt/data tuning was done to improve this score after seeing it.

These small, correlated, rule-authored examples test the procedure and plumbing.
They do not establish generalization, the semantic checker's standalone three-label
performance, qualified visual inference, causal benefit over baselines, or formal
research success. A human-reviewed score may differ; even then it remains a
structured synthetic development result, not a held-out study.

## Artifacts and human review

Local ignored artifacts live under the #183 worktree's
`data/evidence/rq1-dev-v1/`:

- `review-rendered/cases.md`, `cases.jsonl`, `annotations.csv`, `review.json`: blinded
  review inputs and initially blank labels, exported before predictions. Give this
  directory only to the independent annotator; do not share the oracle/predictions.
- `run-01/manifest.json`, `results.jsonl`, `provisional-report.json`: run provenance,
  every raw request/response/attempt, and explicit provisional scoring.
- Reviewed labels/report: not yet available. The owner confirmed an independent
  reviewer would complete the CSV tonight; no identity, completion or independence
  beyond that statement has been invented. Import only after actual completion,
  using the guide's command and an actual reviewer pseudonym. Score saved predictions
  without rerunning/tuning the model or rewriting the original run.

SHA-256 values identify the ignored original artifacts:

| Artifact | SHA-256 |
|---|---|
| manifest.json | `d59fd62117f80641ab101f662014b7abe965fe1b9166471460273cb792c1f666` |
| results.jsonl | `7578710f42e0ea099b880aa10963862c0fb8cae9be88264074b7084146193549` |
| provisional-report.json | `1a16e00df1ebf2b3a5674d0f63357a86345b12cc83c5af1a98777d921fbce80b` |

The review package's input hash matches the run manifest. Generated data and
credentials remain outside Git. The run manifest records source-file hashes and
actual run source; later documentation/test-only commits do not change that source.

## Checks and review

- Backend/contracts regression run: **782 passed** with five existing warnings,
  before the final default-scoring/annotation-import test additions.
- Final focused checker/contracts checks, lint/format, offline planning/reference
  validation and diff checks are recorded in the PR from its final commit.
- Separate scope and standards reviews resolved directional-use enforcement,
  shared-ancestry blocking and invalid-attempt accounting. One nonblocking suggestion
  remains: typed result/attempt records could replace internal mutable dictionaries.
- #182's earlier full Python run had six failures that also reproduce on unchanged
  main on this Mac (missing `flock`, existing Zstandard replay failures). This
  slice does not modify those simulator/replay components. Dashboard, ROS, flights,
  qualified perception and full Windows/Mac workflows were not tested here.
