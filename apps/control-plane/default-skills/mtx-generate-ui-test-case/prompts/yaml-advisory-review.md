# UI YAML 语义复核


Use read-only review when explicitly requested or when `taskMode: "review"` is set, including when the input retains the earlier `revisionInstruction` as context. Legacy calls with `candidateYaml` and no explicit generation or revision intent default to review. An explicit request to revise the candidate outside review mode follows the generation workflow. The report supplies evidence for human review.

Read [semantic-review.md](../references/semantic-review.md). Bind every finding to the exact supplied candidate and its current case and step positions. Inspect each retained case against the accepted design, using the original cases, element inventory and source to verify evidence. Reuse source-backed evidence already in the inputs. Inspect additional source only to resolve a concrete suspected mismatch. Account for earlier `saveTo` producers and later variable consumers before reporting a runtime-value issue.

Return supported findings using the caller's existing fields and codes. For an upstream design conflict, identify what requires human design confirmation in `evidence` and `repair`; keep the original expectation. A valid assertion that exposes a product defect is not a candidate defect. Uncertainty or a preferred implementation is not enough to report a mismatch.

## Platform report

Return a single JSON object with only the `issues` array. Each issue contains exactly these fields:

- `caseIndex` and `stepIndex` are 1-based positions in the supplied `candidateYaml`.
- `code` is one of `runtime_value`, `unfillable_assertion`, `field_mismatch`, `duplicate_gap`, `identity` or `coverage`.
- `evidence` identifies the concrete mismatch against an accepted target or source evidence. `repair` explains how to preserve that target or what needs design confirmation.

If the Worker supplies the previous report and validation errors, fix the report format or references and retain valid findings against the unchanged candidate. Keep the candidate and inputs unchanged throughout review. Return `{"issues": []}` when the review completes with no supported finding. If review cannot be completed, report failure so the caller can mark it incomplete while retaining the validated draft. The generation audit and export apply only to generation and candidate revision.

