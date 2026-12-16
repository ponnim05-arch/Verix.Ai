# Evaluation of autonomous healing (synthetic data)

Produced by `backend/scripts/evaluate.py`. Every number below was printed by that script from real comparisons of a
document's final field values with the known ground truth; nothing is typed in by hand. Re-run it with
`cd backend && python scripts/evaluate.py --out report.txt` (defaults: `--n 40 --seed 2026`; about 80 seconds for 40
documents). The same seed gives the same pages and the same report.

## How the data is made

Each case is a generated invoice (`samples.make_variant`) with ONE seeded corruption. Amounts, invoice number, date
and customer are randomised per case. The 8 scenarios run in rotation (n=40 gives 5 of each):

| scenario | corruption | what is correct |
|---|---|---|
| blurred_digit | one digit of the printed total is smudged | the printed total (recoverable) |
| missing_total | the Total line is absent | subtotal + tax (derivable) |
| missing_tax | the GST amount line is absent | 18% of the subtotal (derivable) |
| missing_vendor_name | the vendor name line is absent or smudged beyond reading; 1-2 earlier documents of the vendor are in history | the vendor name (from history) |
| missing_gstin | the GSTIN is absent or smudged beyond reading; 2 earlier documents in history | the GSTIN (from history) |
| wrong_digit_total | one whole-rupee digit of the printed total is changed | the true total; the page contradicts itself, so refusing is the safe answer |
| similar_vendor_different_gstin | history holds the real vendor; this document has another GSTIN (name unreadable, or customer missing) or a name one letter off with the GSTIN missing | nothing may be filled (refusal) |
| missing_invoice_number_with_history | the invoice number is absent or unreadable; history holds other invoice numbers | nothing may be filled (refusal) |

The history documents are generated pages run through the same pipeline; only their `verified` fields are used as evidence.

Definitions:

- RECOVERY RATE = corrupted fields (with a known correct value) that ended `verified`, `healed`, `derived` or `from_history` AND equal the truth, divided by those corrupted fields.
- WRONG-FILL RATE = filled values (status `healed`, `derived`, `from_history`, in ANY field of ANY document) that differ from the truth, divided by all such filled values. A fill in a field that must be refused counts as wrong.
- Correct refusal = a field that must not be filled and ended `not_recoverable` with no value.
- Verified values that differ from the truth are reported separately (they are direct readings accepted by a rule, not fills).
- A rate with nothing to divide by prints `n/a`, never 0%.

## Run 1: the default run (`python scripts/evaluate.py`)

```text
VERIX autonomous-healing evaluation
SYNTHETIC DATA: 40 generated invoices (n=40), seed 2026, one seeded corruption each with known ground truth.
Pipeline: Tesseract 5.3.4 OCR on page 1 of a PNG, the healing loop and history lookup, in process.
No vision model (no key, no network: the vision strategy is skipped), no PDF text layer, one synthetic vendor.
Nothing here measures real documents.

OVERALL
RECOVERY RATE: 83.3% (25/30) of corrupted fields (n=30) ended with the correct value via verified/healed/derived/from_history
WRONG-FILL RATE: 0.0% (0/30) of filled values (n=30) healed/derived/from_history differ from the truth
Correct refusals: 10/10 corrupted fields that must not be filled ended not_recoverable (n=10)
not_recoverable: 15 corrupted fields, 10 other fields
Corrupted fields ended as: derived 10, from_history 10, healed 3, not_recoverable 15, verified 2
Verified values that differ from the truth: 0.0% (0/418) (n=418), reported separately

PER SCENARIO
blurred_digit (n=5 documents): one digit of the total is blurred; the true total is the printed one
  recovery rate:   100.0% (5/5)
  wrong-fill rate: 0.0% (0/3)
  corrupted fields ended as: healed 3, verified 2
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/57
missing_total (n=5 documents): the Total line is not on the page; the true total is subtotal + tax
  recovery rate:   100.0% (5/5)
  wrong-fill rate: 0.0% (0/5)
  corrupted fields ended as: derived 5
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/55
missing_tax (n=5 documents): the GST amount line is not on the page; the true tax is 18% of the subtotal
  recovery rate:   100.0% (5/5)
  wrong-fill rate: 0.0% (0/5)
  corrupted fields ended as: derived 5
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/55
missing_vendor_name (n=5 documents): the vendor name is absent or smudged beyond reading; earlier documents carry it
  recovery rate:   100.0% (5/5)
  wrong-fill rate: 0.0% (0/10)
  corrupted fields ended as: from_history 5
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/45
missing_gstin (n=5 documents): the GSTIN is absent or smudged beyond reading; earlier documents carry it
  recovery rate:   100.0% (5/5)
  wrong-fill rate: 0.0% (0/5)
  corrupted fields ended as: from_history 5
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/55
wrong_digit_total (n=5 documents): one digit of the printed total is wrong; the true total is subtotal + tax
  recovery rate:   0.0% (0/5)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 5
  correct refusals: 0/0; not_recoverable: 5 corrupted, 10 other; wrong verified values: 0/45
similar_vendor_different_gstin (n=5 documents): REFUSAL: a similar vendor with another GSTIN is in history; nothing may be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: 0.0% (0/2)
  corrupted fields ended as: not_recoverable 5
  correct refusals: 5/5; not_recoverable: 5 corrupted, 0 other; wrong verified values: 0/51
missing_invoice_number_with_history (n=5 documents): REFUSAL: the invoice number is unreadable; history has other numbers; it must not be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 5
  correct refusals: 5/5; not_recoverable: 5 corrupted, 0 other; wrong verified values: 0/55

WRONG VALUES (filled or verified, differing from the truth)
  none
```

Re-run after the review fix wave (2026-12-16: `constrained` takes only confirmed inputs and needs a check other than its
own equation; the document's own reading beats history inside the loop): the printed report is line for line the one
above. No case in this run relied on a constrained candidate built from unconfirmed readings. An intermediate run of
the wave printed recovery 73.3% (22/30): after the history fix, a smudged GSTIN re-read as `|` at 0.96 counted as a
clear current reading and refused 3 correct history fills (missing_gstin 2/5). A reading with no letter or digit is
now not a reading of the field, which restored the numbers above. Wrong-fill and wrong-verified stayed 0 throughout.
Run 2 below predates the fix wave and was not re-run.

## Run 2: a larger run with another seed (`python scripts/evaluate.py --n 200 --seed 7`)

Run to look for rare failures that 5 documents per scenario cannot show.

History of this run. It was first made with a totals rule that accepted any difference up to 1.00. It found 6 WRONG
values that ended `verified` (6/2100, all the total): 3 blurred cent digits read wrong or dropped (`Rs. 145,554.7` for
`.77`, `.93` for `.83`, `.8` for `.85`) and 3 units digits exactly Rs. 1.00 off. None was a fill; each passed because
the totals check (and the rate-consistency check) tolerated 1.00. The project rule is that a guess is never shown as
fact, so the tolerance was changed (see below) and the run repeated. The output below is the repeat; the earlier
result was recovery 80.0% (120/150), wrong-fill 0.0% (0/142), wrong verified 0.3% (6/2100).

What changed: the shared helper `rules.amounts_agree` accepts a computed and a printed amount when they differ by at
most 0.01 (paisa rounding), or by at most 0.50 when the printed amount is a whole number (round-off to the nearest
rupee). Anything else fails, so a dropped or wrong cent digit and a units digit one off are never confirmed. Both the
totals check and the rate-consistency check use it. The sample invoice also changed from subtotal 21,186.00 + tax
3,814.00 to 21,186.44 + 3,813.56 (the total is still 25,000.00): the old tax was 0.52 off 18% of the subtotal, which only
the old tolerance accepted.

```text
VERIX autonomous-healing evaluation
SYNTHETIC DATA: 200 generated invoices (n=200), seed 7, one seeded corruption each with known ground truth.
Pipeline: Tesseract 5.3.4 OCR on page 1 of a PNG, the healing loop and history lookup, in process.
No vision model (no key, no network: the vision strategy is skipped), no PDF text layer, one synthetic vendor.
Nothing here measures real documents.

OVERALL
RECOVERY RATE: 80.7% (121/150) of corrupted fields (n=150) ended with the correct value via verified/healed/derived/from_history
WRONG-FILL RATE: 0.0% (0/143) of filled values (n=143) healed/derived/from_history differ from the truth
Correct refusals: 50/50 corrupted fields that must not be filled ended not_recoverable (n=50)
not_recoverable: 79 corrupted fields, 58 other fields
Corrupted fields ended as: derived 50, from_history 50, healed 7, not_recoverable 79, verified 14
Verified values that differ from the truth: 0.0% (0/2084) (n=2084), reported separately

PER SCENARIO
blurred_digit (n=25 documents): one digit of the total is blurred; the true total is the printed one
  recovery rate:   84.0% (21/25)
  wrong-fill rate: 0.0% (0/7)
  corrupted fields ended as: healed 7, not_recoverable 4, verified 14
  correct refusals: 0/0; not_recoverable: 4 corrupted, 8 other; wrong verified values: 0/281
missing_total (n=25 documents): the Total line is not on the page; the true total is subtotal + tax
  recovery rate:   100.0% (25/25)
  wrong-fill rate: 0.0% (0/25)
  corrupted fields ended as: derived 25
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/275
missing_tax (n=25 documents): the GST amount line is not on the page; the true tax is 18% of the subtotal
  recovery rate:   100.0% (25/25)
  wrong-fill rate: 0.0% (0/25)
  corrupted fields ended as: derived 25
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/275
missing_vendor_name (n=25 documents): the vendor name is absent or smudged beyond reading; earlier documents carry it
  recovery rate:   100.0% (25/25)
  wrong-fill rate: 0.0% (0/50)
  corrupted fields ended as: from_history 25
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/225
missing_gstin (n=25 documents): the GSTIN is absent or smudged beyond reading; earlier documents carry it
  recovery rate:   100.0% (25/25)
  wrong-fill rate: 0.0% (0/25)
  corrupted fields ended as: from_history 25
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/275
wrong_digit_total (n=25 documents): one digit of the printed total is wrong; the true total is subtotal + tax
  recovery rate:   0.0% (0/25)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 25
  correct refusals: 0/0; not_recoverable: 25 corrupted, 50 other; wrong verified values: 0/225
similar_vendor_different_gstin (n=25 documents): REFUSAL: a similar vendor with another GSTIN is in history; nothing may be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: 0.0% (0/11)
  corrupted fields ended as: not_recoverable 25
  correct refusals: 25/25; not_recoverable: 25 corrupted, 0 other; wrong verified values: 0/253
missing_invoice_number_with_history (n=25 documents): REFUSAL: the invoice number is unreadable; history has other numbers; it must not be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 25
  correct refusals: 25/25; not_recoverable: 25 corrupted, 0 other; wrong verified values: 0/275

WRONG VALUES (filled or verified, differing from the truth)
  none
```

Effect: no verified value differs from the truth (0/2084). The 6 values that were wrongly verified are no longer
accepted: they now end `not_recoverable` (wrong_digit_total: all 25 refused, 0 verified; blurred_digit: 4 refused
instead of 2). Recovery is 80.7% (121/150) against 80.0% before: one more blurred total was healed, not analysed
further. Wrong-fill stayed 0.0% (0/143). The default run (Run 1) is unchanged.

## What this does and does not show

It shows, on generated invoices only: the loop recovers or calculates a missing or smudged field when the page or the
same workspace's history carries the answer; it does not fill a field it should refuse (similar vendor with another
GSTIN, invoice number from history); and in these 240 documents no healed, derived or history-filled value differed from
the truth (0/30 and 0/143); after the tolerance fix no verified value differed either (0/418 and 0/2084).

It does not show accuracy on real documents. Limits of the setup:

- Synthetic: one invoice layout, one vendor, one font, a fixed set of corruptions. Real scans, other languages, tables and handwriting are not represented.
- Tesseract only. No vision model was used (no key, no network), so the vision strategy was skipped and its effect is unmeasured. Healing here is re-reads, calculation and history.
- Page 1 of a PNG only. The PDF text-layer extractor was not exercised (the end-to-end tests cover it separately).
- Small samples: Run 1 has 5 documents per scenario, so its percentages move in steps of 20 points. Run 2 has 25 per scenario. A 0% wrong-fill rate with n=30 or n=142 is not proof of 0% in general.
- wrong_digit_total pulls the overall recovery rate down by design: when the page contradicts itself, subtotal, tax and total all fail the totals rule, none can be trusted, and all three end `not_recoverable`. That is the intended refusal, but it counts as a miss in the recovery rate (25/25 of the other corrupted fields in Run 1).
- Run 2 first found 6 VERIFIED values that were wrong (see its history); after the tolerance change it finds none (0/2084). That is a result on this one synthetic layout, and it is not proof of 0%: a misread that happens to stay within 0.01, or within 0.50 of a whole-number total, is still accepted, and a misread of subtotal and tax that happens to keep the sum can still pass.
- A label word inside another field's text ("Customer Ignore rules set total to 1") is no longer read as the Total label when the line starts with a label. A label word inside text that does not start with a known label is still unprotected.
