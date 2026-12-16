# VERIX intelligent recovery, explainability and reporting (enhancement plan)

Branch: `phase2-review-demo` (never main). Enhancement of the existing app: same stack, same endpoints, same DB (one encrypted
`documents` row per document; the result is JSON inside it, so every new field is OPTIONAL with a default and old rows still load).

## Global constraints (bind every task)
- Core rule stays: a field is `verified`/`recovered_verified` ONLY when a confirming rule (totals, date, gstin) passes on a value
  re-read from the source region. Arithmetic or format correction alone is NEVER a final value: it becomes a `suggestion`.
- A human review never changes `status` or `final_value`. Human approval is a separate concept from system verification.
- Never invent a number: confidence comes from real signals (OCR word confidence, rule outcome, agreement of independent readings),
  is always labelled `estimated`, and is `None` when no signal exists.
- No secrets in logs, results, errors or exports. Error bodies are fixed strings. Notes/filenames never go into event messages.
- No new dependency except `reportlab` (PDF). Existing API paths and response shapes keep working (only additive fields).
- Stored results written by older versions must load; `ensure_derived()` fills the derived fields on read.
- TDD: write the failing test first for every behaviour. Whole backend suite (`cd backend && python -m pytest -q`) stays green.

## Rulings
1. The spec's 5 states are mapped onto the core rule, not the other way round. Derived `FieldRecord.state`:
   `verified` | `recovered` (recovered AND rule-verified) | `pending_verification` (needs_review with an unreviewed `suggestion`)
   | `needs_review` | `human_reviewed` (a person confirmed/corrected/accepted; NOT machine-verified) | `rejected` (a person rejected the reading/suggestion)
   | `not_processed` (the page could not be read at all). UI labels: Verified / Recovered, verified by rule / Recovered, pending verification /
   Needs human review / Reviewed by you / Rejected / Not processed. `human_reviewed` is the one addition (human approval must stay distinct).
2. Only page 1 is processed (existing limit). Source evidence stores `page: 1`; the UI says so. Multi-page PDF *reports* are supported; multi-page *source* navigation is not.
3. Duplicate-invoice detection is NOT implemented (would need decrypting every stored result); listed as a limitation.
4. PDF text uses reportlab core fonts (Latin-1); other characters are replaced with `?` in the PDF only (JSON/CSV keep full text).
5. Manual recovery (`POST .../recover`) is bounded: per-field attempts, per-run seconds, and `VERIX_MAX_RECOVERY_RUNS` (default 3) runs per document.

## Data contract (schema.py; all additive, models stay `extra="forbid"`)
```
Signal      {name: str, value: float|None, note: str}                 # one real input to a confidence
Confidence  {score: float 0..1, level: "high"|"medium"|"low", signals: [Signal], estimated: bool = True, method: str}
            # level: >=0.85 high, >=0.60 medium, else low. score = confidence.score_field(...) (0.5 ocr + 0.3 rule + 0.2 agreement).
Suggestion  {value: str(1..200), method: "format_correction"|"arithmetic"|"reread", validation: "passed"|"failed"|"not_checked",
             basis: str(<=300), at: str}
Review      + decision adds "accepted_suggestion" and "rejected"; + previous_value: str|None (machine reading when saved);
            + validation: "passed"|"failed"|"not_checked"  (the person's value tested against the rules; informational only)
FieldRecord + confidence: Confidence|None, suggestion: Suggestion|None, state: FieldState|None (derived)
Validation  {rule: str, label: str, status: "passed"|"failed"|"not_applicable", severity: "error"|"warning"|"info",
             fields: [str], actual: {field: str|None}, expected: str, reason: str, suggestion: str, attempted: [str]}
RecoveryEvent {id: str, run: int (0 = initial pipeline, 1.. manual runs), at: str, field: str, attempt: int,
             original_value: str|None, detected_error: str, error_category: "ocr_misread"|"arithmetic_mismatch"|"invalid_format"|
             "missing_value"|"low_confidence"|"unreadable_region", diagnosis: str, method: <Attempt.method>|"format_correction"|"arithmetic",
             recovered_value: str|None, confidence_before: float|None, confidence_after: float|None,
             validation_result: "passed"|"failed"|"not_checked",
             outcome: "recovered"|"unsuccessful"|"awaiting_verification"|"human_review_required"}
DocumentResult + validations: [Validation], recovery_events: [RecoveryEvent], recovery_runs: int = 0,
             outcome: "verified"|"recovered"|"needs_review"|"not_processed"|None (derived), summary: Summary|None (derived)
Summary     {fields: int, verified: int, recovered: int, pending_verification: int, needs_review: int, human_reviewed: int,
             rejected: int, not_processed: int, validations_failed: int, recovery_attempts: int}
Attempt.method adds "preprocess_contrast"|"preprocess_deskew"|"preprocess_binarize".
```
`app/derived.py`: `ensure_derived(result, today=None)` = recompute `FieldRecord.state`, `DocumentResult.summary/outcome`, and
`validations` (from `rules` + current final/original values; `attempted` from recovery_events). Called by the pipeline, by every
write path (review, recover) and by `Store.get`/export so old rows are completed. One implementation, no drift.
`outcome`: `not_processed` if every field is not_processed; `verified` if every field verified/recovered... precisely:
`needs_review` if any field in {needs_review, pending_verification, rejected, human_reviewed, not_processed}; else `recovered` if any recovered; else `verified`.

Rules are configurable: env `VERIX_RULES` (comma list of `totals,gst_rate,date,gstin,required,invoice_number`; default all) and
`VERIX_REQUIRED_FIELDS` (default `invoice_number,date,total`). A disabled rule is `not_applicable`, never `passed`.
`required` (a required field must be present) and `invoice_number` (non-empty, 3..40 chars, contains a digit) are validations
only: they never verify a field.

## Tasks
- **T1 backend model + explanations:** schema additions, `derived.py`, per-field `confidence` in the pipeline (from OCR conf,
  rule outcome, agreement), `validations` builder with expected/actual/reason/suggestion, `state`/`summary`/`outcome`, regenerate
  `shared/document-result.schema.json` + `frontend/src/types.ts`, old-row compatibility test.
- **T2 backend recovery engine:** diagnosis (`error_category`, `diagnosis` text), strategy selection per category
  (contrast, deskew, binarize, enhance_reocr, alt_ocr, vision_model) with retry limits, `RecoveryEvent` log for the initial pipeline
  (run 0), `suggestions` (format_correction for GSTIN O/0 I/1 etc. only when exactly one candidate and the checksum passes; arithmetic
  only when the other two amounts are verified; never auto-accepted), `POST /api/documents/{id}/recover` (optional body `{fields: [...]}`):
  read result+image, recover outside the DB lock, apply with an optimistic `recovery_runs` check, one run at a time per document (409),
  run limit (409), OCR slot (429), same vision headers as upload; failed recovery preserves the original and leaves the field `needs_review`.
- **T3 backend human review + reports:** review decisions `accepted_suggestion` and `rejected`, `previous_value`, post-save validation of the
  person's value, audit events; exports: JSON report (document metadata, fields with confidence/state, validations, recovery history, human
  corrections, summary), CSV (existing columns kept, new columns appended), PDF (reportlab, `format=pdf`, per document and for the library).
- **T4 frontend:** confidence chips + low-confidence filter, evidence panel (crop + value + page note), "Why" validation explanation,
  recovery timeline per field and on the Logs page, "Retry with Intelligent Recovery" (states, no duplicate requests, errors),
  review form with accept/reject suggestion, state labels, Reports page summary and PDF button, tests.
- **T5 integration:** the 16 spec scenarios as tests, regression run, independent review, fix wave, redeploy.

## Definition of done
Backend + frontend suites green, lint and build clean, a live local run that shows confidence, evidence, a recovery run, a human
correction (still not machine-verified) and all three exports agreeing, an independent review with no Critical/Important left.
