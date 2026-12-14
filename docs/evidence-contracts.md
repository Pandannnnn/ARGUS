# Evidence records (EVD-CON, #182)

`argus_contracts.evidence` defines immutable, extra-field-rejecting records for the
[approved procedure](research/evidence-checking.md). It carries data; it does not
perform extraction, model inference, verification or mission authorization.

| Record | Semantics |
|---|---|
| `AtomicClaim` | Original report text plus character span, source/item identity, extraction version, presence/absence/minimum/exact predicate, site and uncertain event interval, availability/receipt and lineage |
| `SiteInspection` | Run/UAV/site, capture and existing observation references, viewed-area references, descriptive coverage/visibility/sensor/processing state, model/qualification, visible count and scope, uncertainty and lineage |
| `EvidenceRelation` | Versioned claim/evidence references, three-way relation, comparability/use records, uncertainty and justification |
| `ClaimAssessment` | Versioned evidence-assessment state with supporting, contradicting and insufficient relation-version references, uncertainty, evidence cutoff and assessment availability |

IDs identify records, not truth. `synthetic` is explicit on claim/inspection inputs.
Captured artifacts can refer to managed original evidence; synthetic examples use
`synthetic://` references and do not pretend to have real image hashes or poses.
A nullable `CapturePoseRef` reuses the existing capture identity without changing
M2 observation semantics; missing pose/calibration has an explicit reason.

Nanosecond event, capture and availability times use the record's explicit
`clock_id`; receipt is a separate timezone-aware wall timestamp. A known event
interval has ordered bounds; an unknown one has neither and supplies a reason.
Site matching preserves matched, ambiguous and unresolved states. Reports retain
their text and extraction provenance even if extraction is wrong.

Counts are strict nonnegative integers; boolean and fractional counts are rejected.
A minimum-count claim must be positive; exact zero is distinct from a missing
count. `visible_count=0, count_scope=minimum` records no detections without asserting
absence. Failed/pending processing cannot supply a count; it retains uncertainty.
An inspection's claimed coverage needs viewed-area references, but these references
are not proof of adequate coverage. `total` and `qualified` are producer assertions
requiring later empirical/use checks, not admission granted by the schema.

Intrinsic consistency checks reject impossible representations, such as decisive
relations with failed required checks, conflicting relation groups with a
`supported` aggregate state, duplicate references or invalid predecessor versions.
They do not resolve references across records, verify historical predecessor
contents, aggregate evidence, enforce time freshness or validate semantic truth.
Those belong to the checker/use case and eventual persistence integration.

## Fixtures and evaluation separation

`fixtures/contracts/evidence/valid` contains operational examples. `invalid`
contains deliberately malformed inputs (including label injection). The separate
`evaluation/expected.json` records intended rejection reasons and illustrative
relation labels. These are developer-authored fixture expectations, not independent
human annotation or RQ1 results. Do not send the evaluator file, descriptive fixture
names or expected answers to a model.

```bash
uv run --frozen python scripts/export_contract_schemas.py
uv run --frozen pytest packages/contracts/tests -q
```

Four new JSON Schemas are committed; the existing nine observation schemas and M2
run requirements remain unchanged. Pydantic validators enforce cross-field rules
that JSON Schema alone does not express. The schema drift test checks generated
schemas, while valid/invalid tests check runtime parsing and intended rejection.
No HTTP routes, migrations, checking engine, live perception or flight behavior is
introduced. The separate developmental checker pilot is #183.

The assessment `evidence_cutoff_ns` freezes usable inputs independently of its later `available_at_ns`. Missing model metadata may accompany an explicitly uncertain, unqualified count. The evaluator-only `families.json` maps every example to its controlled scenario family; these derived examples are not independent research cases.
