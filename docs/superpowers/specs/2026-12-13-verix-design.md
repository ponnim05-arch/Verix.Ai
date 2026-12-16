> **SUPERSEDED IN PART (2026-12-17).** `docs/superpowers/plans/2026-12-17-autonomous-healing.md` overrides every
> human-review part of this design: the `needs_review` status, review queue, review decisions, suggestions and manual
> recovery no longer exist. Fields now end `verified`, `healed`, `derived`, `from_history` or `not_recoverable`, and the
> agent heals them autonomously. The rule "never invent a value" and the security rules still hold. Read the rest of
> this file as design history; where it disagrees with the plan or `CLAUDE.md`, they win.

# VERIX design (approved approach: C, hybrid)

Date: 2026-12-13
Status: approach and design approved by the user ("go with C"). Plan comes next.

## Intent and why

VERIX is an agentic document-processing system, with invoices as the main case. It extracts fields, detects errors, recovers or corrects them, verifies the fix against the source, and reports the result with evidence.

It exists to show one claim: **VERIX detects an error, recovers it, proves the fix, and admits when it cannot.** It must not read as "another OCR or invoice extractor". The contribution is the self-healing, source-aware recovery loop.

The user wants it for a project demo or submission (my reading, not stated by them), where "does it actually work?" will be asked. So the pipeline has to really run on an uploaded document, not only play back canned data.

## Goals

- Real extraction, validation, confidence scoring and recovery on any uploaded invoice (PDF, JPG, JPEG, PNG).
- Every field ends in exactly one status: `verified`, `recovered_verified`, or `needs_review`. A value never changes state silently.
- Every change is logged: old value, new value, method, reason, source location.
- Honest escalation: if a value cannot be verified, it is `null` with `needs_review`. It is never guessed.
- A demo that works with or without a vision-model API key.
- Frontend and backend share one JSON schema.

## Non-goals

- Production-grade accuracy on every possible scan. Accuracy depends on the scan quality.
- Multi-tenant cloud hosting or billing.
- Training our own OCR or vision models.

## Anti-goals (a failure even if it technically runs)

- Inventing a missing value, or silently replacing an uncertain one.
- A recovered value accepted without an independent check.
- Retrying without a limit.
- A UI that shows green for something that was never verified.

## Constraints

- The earlier React website is not in this workspace. It is rebuilt with the same five pages (Overview, Upload, Library, Recovery Logs, Reports) unless the user attaches the original.
- The workspace has 2 CPU cores and no GPU. Tesseract and OpenCV fit; local vision models do not.
- The vision-model step needs an API key. Without one it must degrade to `needs_review`, never to a fake result.
- Network from the workspace is limited to package registries and GitHub.

## Approaches considered

- **A. Fully real.** Most convincing, but accuracy is scan-dependent and the vision step needs a key to work at all.
- **B. Simulated.** Full interface on canned data, no backend. Quick and demo-safe, but cannot process a new invoice.
- **C. Hybrid. Chosen by the user.** The deterministic parts are real (OCR, enhancement, validation rules, confidence, audit log, exports). The vision step is a plug-in that falls back to human review without a key. Demo mode (error injection and sample documents) works in both cases.

Why C: it keeps the "real" claim defensible and the demo reliable, without making the project depend on an API key.

## Design (decisions as approved)

**Stack (my calls; the user may change them):** React (Vite) frontend, FastAPI backend, SQLite, Tesseract via pytesseract, OpenCV for enhancement, pydantic for the shared schema.

**Field record (shared schema):**
- `field`, `original_value`, `final_value`
- `status`: `verified` | `recovered_verified` | `needs_review`
- `source`: page and bounding box
- `recovery_history`: list of attempts (method, result, confidence)
- `verification`: the rule or evidence that confirmed the value
- `reviewed_by`: set only when a human corrected the value

**Phase 1, core engine:** OCR and field extraction; cross-field rules (subtotal + GST = total, date validity, GSTIN format); per-field confidence from OCR confidence, rule results and method agreement; recovery chain (enhance, re-OCR, vision model) with a retry and time budget; consensus voting across methods.

**Phase 2, review and demo:** human review queue; click-to-source highlighting; live agent timeline; before/after view; explainability note per decision; error-injection toggle; sample document set (clean, blurry, skewed, messy).

**Phase 3, breadth:** line-item tables; receipts and purchase orders; rupee, lakh/crore and GSTIN handling; batch upload with a progress queue; export to JSON, CSV, Excel and PDF; duplicate and anomaly flags.

**Phase 4, trust:** evaluation dashboard on a labelled test set (accuracy before vs after recovery, recovery success rate, share sent to humans); audit trail; privacy masking and no retention by default; login with per-user workspaces; live progress updates over SSE.

Each phase is demoable on its own.

## Left to the builder

- Exact thresholds for auto-accept, retry and human review (start conservative, tune on the test set).
- Choice of second OCR engine for consensus voting, if installable.
- Which vision provider to wire in first.
- Layout details within the stated colour identity (dark navy, blue actions, neutral backgrounds, green and amber statuses).
