# Evaluation of autonomous healing (synthetic data)

Produced by `backend/scripts/evaluate.py`. Every number below was printed by that script from real comparisons of a
document's final field values with the known ground truth; nothing is typed in by hand. Re-run it with
`cd backend && python scripts/evaluate.py --out report.txt` (defaults: `--n 40 --seed 2026`; about 80 seconds for 40
documents). The same seed gives the same pages and the same report.

## How the data is made

Each case is a generated invoice (`samples.make_variant`) with ONE seeded corruption. Amounts, invoice number, date
and customer are randomised per case. The 9 scenarios run in rotation (n=40 gives 4 or 5 of each):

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
| smudged_text_field | the invoice number or the customer name is smudged at radius 3, 4 or 5 (partly readable); no cross-field rule checks either | the printed value; a heal must be exact, so a wrong heal counts as a wrong fill |

The history documents are generated pages run through the same pipeline; only their `verified` fields are used as evidence.

Definitions:

- RECOVERY RATE = corrupted fields (with a known correct value) that ended `verified`, `healed`, `derived` or `from_history` AND equal the truth, divided by those corrupted fields.
- WRONG-FILL RATE = filled values (status `healed`, `derived`, `from_history`, in ANY field of ANY document) that differ from the truth, divided by all such filled values. A fill in a field that must be refused counts as wrong.
- Correct refusal = a field that must not be filled and ended `not_recoverable` with no value.
- Verified values that differ from the truth are reported separately (they are direct readings accepted by a rule, not fills).
- A rate with nothing to divide by prints `n/a`, never 0%.

## Run 1: the default run (`python scripts/evaluate.py`)

Re-run on 2026-12-17 after the text-field gate and confidence fix (a re-read of a field no rule checks heals only when
a second, independent engine agrees, or for the invoice number one OCR reading >= 0.85 with a fully valid format; a
vision reading's missing OCR term is left out of the confidence). The ninth scenario changes the rotation and every
seeded draw after the first case, so these 40 documents are not the ones of the earlier report (recovery 83.3%,
25/30); the two are not comparable. The same 40 documents run through the code before the fix
(`ac6c4ae`, with this evaluate.py) print exactly the same report: none of its 4 smudged_text_field cases hit the bug.

```text
VERIX autonomous-healing evaluation
SYNTHETIC DATA: 40 generated invoices (n=40), seed 2026, one seeded corruption each with known ground truth.
Pipeline: Tesseract 5.3.4 OCR on page 1 of a PNG, the healing loop and history lookup, in process.
No vision model (no key, no network: the vision strategy is skipped), no PDF text layer, one synthetic vendor.
Nothing here measures real documents.

OVERALL
RECOVERY RATE: 75.0% (24/32) of corrupted fields (n=32) ended with the correct value via verified/healed/derived/from_history
WRONG-FILL RATE: 0.0% (0/28) of filled values (n=28) healed/derived/from_history differ from the truth
Correct refusals: 8/8 corrupted fields that must not be filled ended not_recoverable (n=8)
not_recoverable: 16 corrupted fields, 10 other fields
Corrupted fields ended as: derived 10, from_history 9, healed 2, not_recoverable 16, verified 3
Verified values that differ from the truth: 0.0% (0/419) (n=419), reported separately

PER SCENARIO
blurred_digit (n=5 documents): one digit of the total is blurred; the true total is the printed one
  recovery rate:   80.0% (4/5)
  wrong-fill rate: 0.0% (0/2)
  corrupted fields ended as: healed 2, not_recoverable 1, verified 2
  correct refusals: 0/0; not_recoverable: 1 corrupted, 2 other; wrong verified values: 0/55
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
missing_gstin (n=4 documents): the GSTIN is absent or smudged beyond reading; earlier documents carry it
  recovery rate:   100.0% (4/4)
  wrong-fill rate: 0.0% (0/4)
  corrupted fields ended as: from_history 4
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/44
wrong_digit_total (n=4 documents): one digit of the printed total is wrong; the true total is subtotal + tax
  recovery rate:   0.0% (0/4)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 4
  correct refusals: 0/0; not_recoverable: 4 corrupted, 8 other; wrong verified values: 0/36
similar_vendor_different_gstin (n=4 documents): REFUSAL: a similar vendor with another GSTIN is in history; nothing may be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: 0.0% (0/2)
  corrupted fields ended as: not_recoverable 4
  correct refusals: 4/4; not_recoverable: 4 corrupted, 0 other; wrong verified values: 0/40
missing_invoice_number_with_history (n=4 documents): REFUSAL: the invoice number is unreadable; history has other numbers; it must not be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 4
  correct refusals: 4/4; not_recoverable: 4 corrupted, 0 other; wrong verified values: 0/44
smudged_text_field (n=4 documents): the invoice number or customer name is smudged at radius 3-5 (partly readable); a heal must be exact
  recovery rate:   25.0% (1/4)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 3, verified 1
  correct refusals: 0/0; not_recoverable: 3 corrupted, 0 other; wrong verified values: 0/45

WRONG VALUES (filled or verified, differing from the truth)
  none
```

## Run 3: the smudged text fields at a larger n (`python scripts/evaluate.py --n 90 --seed 7`)

Run to give smudged_text_field 10 documents, once on the code before the fix (`ac6c4ae` with this evaluate.py) and
once after. Before the fix, ONE customer name was healed to a WRONG value: `#8 customer_name [healed]: got 'Acme
Traders Pvt Lid', truth 'Acme Traders Pvt Ltd'` (two Tesseract re-reads of the smudged line agreed on 'Lid' at about
0.93, which the old gate accepted as a confident OCR reading). Before: recovery 75.7% (53/70), wrong-fill 1.8% (1/56),
smudged_text_field `healed 1, not_recoverable 5, verified 4`. After (below): recovery 75.7% (53/70), wrong-fill 0.0%
(0/55), smudged_text_field `not_recoverable 6, verified 4`; the wrong heal is now `not_recoverable`. Recovery did not
drop on these 90 documents. Vision was not used in either run (no key in the evaluation), so the second engine that
could now heal such a field never ran here; 6 of 10 smudged text fields end `not_recoverable`.

```text
VERIX autonomous-healing evaluation
SYNTHETIC DATA: 90 generated invoices (n=90), seed 7, one seeded corruption each with known ground truth.
Pipeline: Tesseract 5.3.4 OCR on page 1 of a PNG, the healing loop and history lookup, in process.
No vision model (no key, no network: the vision strategy is skipped), no PDF text layer, one synthetic vendor.
Nothing here measures real documents.

OVERALL
RECOVERY RATE: 75.7% (53/70) of corrupted fields (n=70) ended with the correct value via verified/healed/derived/from_history
WRONG-FILL RATE: 0.0% (0/55) of filled values (n=55) healed/derived/from_history differ from the truth
Correct refusals: 20/20 corrupted fields that must not be filled ended not_recoverable (n=20)
not_recoverable: 37 corrupted fields, 22 other fields
Corrupted fields ended as: derived 21, from_history 20, not_recoverable 37, verified 12
Verified values that differ from the truth: 0.0% (0/954) (n=954), reported separately

PER SCENARIO
blurred_digit (n=10 documents): one digit of the total is blurred; the true total is the printed one
  recovery rate:   90.0% (9/10)
  wrong-fill rate: 0.0% (0/1)
  corrupted fields ended as: derived 1, not_recoverable 1, verified 8
  correct refusals: 0/0; not_recoverable: 1 corrupted, 2 other; wrong verified values: 0/116
missing_total (n=10 documents): the Total line is not on the page; the true total is subtotal + tax
  recovery rate:   100.0% (10/10)
  wrong-fill rate: 0.0% (0/10)
  corrupted fields ended as: derived 10
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/110
missing_tax (n=10 documents): the GST amount line is not on the page; the true tax is 18% of the subtotal
  recovery rate:   100.0% (10/10)
  wrong-fill rate: 0.0% (0/10)
  corrupted fields ended as: derived 10
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/110
missing_vendor_name (n=10 documents): the vendor name is absent or smudged beyond reading; earlier documents carry it
  recovery rate:   100.0% (10/10)
  wrong-fill rate: 0.0% (0/20)
  corrupted fields ended as: from_history 10
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/90
missing_gstin (n=10 documents): the GSTIN is absent or smudged beyond reading; earlier documents carry it
  recovery rate:   100.0% (10/10)
  wrong-fill rate: 0.0% (0/10)
  corrupted fields ended as: from_history 10
  correct refusals: 0/0; not_recoverable: 0 corrupted, 0 other; wrong verified values: 0/110
wrong_digit_total (n=10 documents): one digit of the printed total is wrong; the true total is subtotal + tax
  recovery rate:   0.0% (0/10)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 10
  correct refusals: 0/0; not_recoverable: 10 corrupted, 20 other; wrong verified values: 0/90
similar_vendor_different_gstin (n=10 documents): REFUSAL: a similar vendor with another GSTIN is in history; nothing may be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: 0.0% (0/4)
  corrupted fields ended as: not_recoverable 10
  correct refusals: 10/10; not_recoverable: 10 corrupted, 0 other; wrong verified values: 0/104
missing_invoice_number_with_history (n=10 documents): REFUSAL: the invoice number is unreadable; history has other numbers; it must not be filled
  recovery rate:   n/a (0/0)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 10
  correct refusals: 10/10; not_recoverable: 10 corrupted, 0 other; wrong verified values: 0/110
smudged_text_field (n=10 documents): the invoice number or customer name is smudged at radius 3-5 (partly readable); a heal must be exact
  recovery rate:   40.0% (4/10)
  wrong-fill rate: n/a (0/0)
  corrupted fields ended as: not_recoverable 6, verified 4
  correct refusals: 0/0; not_recoverable: 6 corrupted, 0 other; wrong verified values: 0/114

WRONG VALUES (filled or verified, differing from the truth)
  none
```

## Run 2: a larger run with another seed (`python scripts/evaluate.py --n 200 --seed 7`)

Run to look for rare failures that 5 documents per scenario cannot show. It has the earlier 8 scenarios and predates
the review fix wave and the text-field gate; it was not re-run.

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
further. Wrong-fill stayed 0.0% (0/143).

## Layout corpus: the US-style invoice (`python scripts/evaluate_layouts.py`)

Added 2026-12-17 after an owner uploaded a generic US-style invoice ('INVOICE' title and a round logo, vendor 'East
Repair Inc.', BILL TO / SHIP TO blocks, a right-hand INVOICE # / INVOICE DATE / P.O.# / DUE DATE block with labels
and values in separate columns, 'Subtotal 145.00', 'Sales Tax 6.25% 9.06', 'TOTAL $154.06'). VERIX read the subtotal
and total but left them `not_recoverable` at low confidence, did not find the invoice number, read the date as
'1102/2019' and the vendor as 'S'.

There is no trained model in VERIX (Tesseract OCR, rules and an optional vision API), so there is no loss value to
lower. What was done instead: measure field accuracy against known truth, then fix the extraction and re-read
heuristics in a bounded loop (6 iterations, each: the worst field, a failing test, the smallest root-cause fix,
re-measure, commit). No gate or rule was loosened.

**The corpus** (`backend/app/layout_samples.py`): a rebuild of that page drawn with PIL, 16 pages with ground truth
per field: the page at four qualities (A4 1654 px, 1240 px, 800 px, and a 'photo': rotated 2 degrees, blurred, noisy),
and variants for the tax label (Sales Tax, Tax, VAT, GST, IGST), currency ($, EUR, GBP, INR symbol, Rs.), total label
(TOTAL, Total Due, Balance Due, Amount Due), dates (dd/mm/yyyy, mm/dd/yyyy, '12 Mar 2019'), invoice labels
(INVOICE #, Invoice No, Inv. No.) and a thousands separator. Fields the page does not print (GSTIN, phone, e-mail,
discount, shipping) are not counted, except that any value for one is a wrong value.

**The measurement**: the real pipeline (`pipeline.run_document`), no history, no network, no vision. Correct = the
final value equals the truth (amounts and the rate by number, text exactly); wrong = a final value that differs (any
status: wrong-verified or wrong-fill); NR = no value; high-conf = of the correct values with a confidence, the share
at level `high`. About 30 seconds. `tests/test_layouts.py` runs the same corpus and asserts no wrong value and the
targets below.

### Baseline (code before this work, `fa75287`, on the same 16 pages)

```text
VERIX layout evaluation: US-style invoice corpus (app.layout_samples), SYNTHETIC pages
16 documents; outcomes: partial 16

field                     correct        wrong w-verified  w-fill   NR        high-conf
invoice_number        6.2% (1/16)  0.0% (0/16)          0       0   15     100.0% (1/1)
date                81.2% (13/16)  0.0% (0/16)          0       0    3   100.0% (13/13)
vendor_name        100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
vendor_address     100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
customer_name         0.0% (0/16)  0.0% (0/16)          0       0   16        n/a (0/0)
subtotal             12.5% (2/16)  0.0% (0/16)          0       0   14     100.0% (2/2)
tax_rate             12.5% (2/16)  0.0% (0/16)          0       0   14     100.0% (2/2)
tax                  12.5% (2/16)  0.0% (0/16)          0       0   14     100.0% (2/2)
total                12.5% (2/16)  0.0% (0/16)          0       0   14       0.0% (0/1)
OVERALL            37.5% (54/144) 0.0% (0/144)          0       0   90    98.1% (52/53)
```

### Per iteration (overall, 144 present fields)

| iteration | root cause fixed | correct | wrong (verified / fill) | NR | high-conf | complete docs |
|---|---|---|---|---|---|---|
| baseline | | 37.5% (54/144) | 0 (0 / 0) | 90 | 98.1% (52/53) | 0/16 |
| 1 amounts | `$`, EUR, GBP, USD not currencies; Tax / VAT / Sales Tax not tax labels; a rate inside the label ignored; Amount / Balance / Total Due not totals; a non-GST rate (6.25%) failed the GST slab check and the gst_rate hint failed the subtotal and tax | 76.4% (110/144) | 0 (0 / 0) | 34 | 97.3% | 0/16 |
| 2 labels | 'Invoice #', 'Inv. No.' not labels; the customer is UNDER 'BILL TO', in its column | 93.8% (135/144) | 0 | 9 | 97.8% | 0/16 |
| 3 photo | text lines chained by centre merged the rows of a 2-degree photo ('11/02/2019 2312/2019 US-001' as the date) | 97.9% (141/144) | 0 | 3 | 97.2% | 0/16 |
| 4 dates | '12 Mar 2019' and US-order dates not accepted; the enlarged date re-read (psm 8) dropped the slashes | 98.6% (142/144) | 0 | 2 | 97.2% | 0/16 |
| 5 vendor | a title or logo read as one glyph ('S', ':') taken as the vendor; a logo mark glued to the vendor line | 98.6% (142/144) | 0 | 2 | 96.5% | 0/16 |
| 6 absent GSTIN | a GSTIN 'Not found' record on every non-GST page made every document partial | 98.6% (142/144) | 0 | 2 | 96.5% | 12/16 |

Iteration 5 also moved the rebuilt logo down so that it reaches the vendor line as on the owner's page (the photo
then reads the title as ':'); the baseline above is re-run on that final corpus (37.5% either way).

### Final

```text
VERIX layout evaluation: US-style invoice corpus (app.layout_samples), SYNTHETIC pages
16 documents; outcomes: complete 12, partial 4

field                     correct        wrong w-verified  w-fill   NR        high-conf
invoice_number      87.5% (14/16)  0.0% (0/16)          0       0    2    92.9% (13/14)
date               100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
vendor_name        100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
vendor_address     100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
customer_name      100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
subtotal           100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
tax_rate           100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
tax                100.0% (16/16)  0.0% (0/16)          0       0    0   100.0% (16/16)
total              100.0% (16/16)  0.0% (0/16)          0       0    0    75.0% (12/16)
OVERALL           98.6% (142/144) 0.0% (0/144)          0       0    2  96.5% (137/142)
```

The two NR are the invoice number of the two 800 px pages: every OCR reading says 'Us-001' / 'us-001' / 'US-001' at
0.56-0.77, none reaches 0.85 and no second engine agrees, so the gate refuses it (with vision it can heal; see below).
The four `partial` documents are those two and the two GST variants, which print 'GST 18%' but no GSTIN: a GST
invoice without a GSTIN is genuinely incomplete. The 5 correct values below `high` are totals whose currency glyph
Tesseract reads poorly (EUR in the condensed bold face at 0.56; the INR symbol read as '7', '%' or '$'); their OCR
term is the real word confidence and was not changed.

Targets (no-vision run): correct >= 95% over present fields: met (98.6%); wrong-verified 0: met; wrong-fill 0: met;
>= 90% of correct values at high confidence: met (96.5%). The existing synthetic evaluation (Run 1 above) prints
exactly the same report after these changes.

### The owner's own page and a live vision spot check

- The owner's screenshot of the page (539 px wide, enlarged 2x and 3x, not committed): before, invoice number,
  customer, subtotal, tax and total ended `not_recoverable`; after, every field is correct and the document is
  `complete` (the subtotal is `derived` because the screenshot's UI highlight covers the printed 145.00). This check
  found one wrong verified address ('..., NY 12210, BILLTO') in an intermediate version, fixed before the final run.
- Live vision (OpenRouter, default model `qwen/qwen4-35b-a3b`, real calls through the environment proxy) on
  us_photo, us_low and low_vat_eur, three runs: 26/27, 25/27 and 27/27 correct, 0 wrong (no vision on the same three:
  25/27). Vision is only asked for fields still open: here the invoice number of the 800 px pages, which healed when
  the model answered 'US-001' (agreeing with the binarized OCR reading) and stayed `not_recoverable` when it gave no
  answer; the model's answers vary between runs. The code before this work with vision on the same three pages:
  33.3% (9/27): vision cannot help a field whose label is never found.

### Limits

Synthetic pages of one template, one font family, Tesseract 5.3.4 only. Not measured: real scans of other US/EU
templates, multi-page invoices (page 1 only), line items (not extracted), CGST + SGST printed as two amounts, a
non-GST invoice that prints a tax amount but no rate (the gst_rate hint then still expects a GST slab and fails the
subtotal and tax), and comma decimals ('174,00' is not an amount).

## Layout corpus 2: the "wave" GST invoice (small screenshot, `--only wave_native,wave_2x`)

Added 2026-12-21 after the live app (https://verixai.vercel.app) read an owner's uploaded 791x1024 screenshot of a
GST invoice ('Zetran Corporation', blue wave header with a white invoice number and date, a line-item table with a
blue header bar and a white-on-blue totals row, 'Shipping Details', 'Total Amount') badly: 2 of 10 fields verified, 8
`not_recoverable`, the total unread because Tesseract read the rupee sign as '%'. The owner's PNG is not in the
repository, so `backend/app/layout_wave.py` REBUILDS that page with PIL from its measurements (791x1024, and a 2x
copy), with ground truth. It is a replica, not the original image: the numbers below show what the heuristics do on
this layout, not that the owner's file now reads. Not counted: the vendor address (the page prints none).

Root causes found (not guesses; crops of the replica were read at several scales): (1) type 7-10 px high is below what
Tesseract reads well on a whole page: a 2x enlargement reads the header, table and totals; 3x is no better, and
inverting the blue bars alone did not help; (2) the invoice number is printed with no label; (3) 'Total' also starts the
table's totals row; (4) 'Shipping to' (a block title) matched the 'shipping' label; (5) a misread rupee sign ('%', '&',
'(c)', '=') and a stray ':' in front of an amount made it unparseable; (6) the GST hint tried only the discounted base
while this invoice charges 18% on the subtotal before the discount; (7) a logo word and a GSTIN line became a vendor
address; (8) a correct amount that the totals equation confirms was scored 'low' because Tesseract's word score is
low on bold white-on-blue figures.

Fixes (each test first, none loosens a gate): `ocr.ocr_page` reads a page whose long side is under 2200 px at 2x
(boxes mapped back); `extract` drops a separator ':' and a lone unreadable glyph before an amount, drops the
misread rest of a label, skips a 'Total' line with three or more amounts (and maps that row to Item Rate / Discount /
Tax by column), skips plain words where an amount belongs, cuts a value at the next copy of its own label (two
GSTINs on one line), reads an unlabelled INV-nnn in the first lines, skips date / invoice-number lines when looking
for the vendor, and no longer calls a line with no digit and no street word an address; `money.parse_amount` tolerates
the misread currency glyph; `rules.check_gst_rate` also tries the undiscounted subtotal; `confidence` weights an
amount the totals arithmetic confirms 0.30 ocr + 0.55 rules + 0.15 agreement (date and GSTIN keep 0.5 / 0.3 / 0.2,
because a valid format does not prove the digits).

| | before | after |
|---|---|---|
| wave replica, correct fields | 1/22 (4.5%) | 17/22 (77.3%) |
| wave replica, wrong values | 0 | 0 |
| correct amounts shown with LOW confidence (after the extraction fixes, before the confidence change) | 3 | 0 |
| US corpus (16 pages), correct | 142/144 (98.6%) | 144/144 (100%) |
| synthetic run (40 invoices, seed 2026) | 75.0% recovery, 0/28 wrong-fill, 0/419 wrong-verified | identical |

The 5 replica fields still open: the GSTIN (printed as 15 digits, which is not a valid GSTIN, so it is refused by
design and never filled); the tax rate '18%' (printed in 5 px type under the tax amount); and the customer name of the
1x page (OCR 0.78-0.82 < 0.85 and, without a vision key, no second engine to confirm it; at 2x it is verified).

## Layout corpus 3: soft copies of the wave page (second live report, 2026-12-21)

The owner's second live report (17:31 UTC, after the first fix was deployed) on the real file: invoice number, date,
subtotal and tax 'not read' (no region, so no recovery was even attempted), total '32,250.4' and shipping '500.00' read
but `not_recoverable` at low confidence because the totals check could not run, GSTIN refused (all digits). The real
file is not available here, so `layout_wave` gained three DEGRADED replicas (Gaussian blur, JPEG q55, 2x drawn then
shrunk with a blur): they reproduce the pattern (total read, date / subtotal / tax missing).

| | before | after |
|---|---|---|
| 3 degraded pages (33 fields), correct | 6 | 8 (the date of wave_blur and wave_soft is now read and verified) |
| wrong values | 0 | 0 |
| total / subtotal on blur / soft | 'not read' or unreadable | read exactly, region known, still unverified without a vision model |
| with a vision model that reads the total | not tested | total healed (OCR and vision agree and the sum cannot run) |
| US corpus, synthetic run | 144/144, 75.0% / 0 / 0 | unchanged |

Changes: enhanced (sharpened, 2x) page passes that add only the missing key fields; the half-read totals row cell marks
its column; the agreement gate for an amount whose arithmetic cannot run. A first version also added a discount and
shipping from the enhanced pass: it made the sum RUN and fail on a misread neighbour ('50000' for '500.00') and blocked
a correct total, and a lone low-confidence date ('12-May-2022', OCR 0.16) was verified by its format alone: the first was
backed out, the second is now guarded (date confidence >= 0.6 from an enhanced pass). A polarity flip and enlargement of
the crop re-reads were tried and removed: no measured gain.

## Second OCR engine: PaddleOCR next to Tesseract (2026-12-22)

Method: PaddleOCR 3.8.0 / PaddlePaddle 3.2.0 (CPU, Python 3.13) in a throwaway virtualenv; the same 21 synthetic pages (16
US-style, 5 'wave' incl. blurred / JPEG / soft copies); each engine's words through `extract_candidates`; a field counts when it
equals the truth. Candidate level, before the verification gate. Tesseract ran as VERIX runs it (2x, plus the sharpened passes).

| | Tesseract | PaddleOCR | PaddleOCR first, Tesseract fills gaps |
|---|---|---|---|
| right / wrong read (194 fields) | 177 / 8 | 154 / 1 | 187 / 2 |
| 3 degraded wave pages (30 fields) | 17 right, 6 wrong | 24 right, 1 wrong | |
| seconds per page | about 1.3 | about 5 | |

PaddleOCR's 154 on the US pages is an extraction artefact (the vendor name and address rules are tuned to Tesseract's word
boxes), not misreading. Two traps found: `OMP_THREAD_LIMIT=1` (which VERIX sets for Tesseract) makes PaddleOCR return garbage,
and a 2339 px page gave garbage and a 20 GB allocation (1500 px reads it perfectly). Peak memory of the test process: 2.3 GB.

Through the whole pipeline (`scripts/evaluate_layouts.py` against the real service on localhost, the gate unchanged):

| | service off | service on |
|---|---|---|
| correct fields, 21 pages (199 present) | 169 (84.9%) | **186 (93.5%)** |
| wrong values | 0 | 0 |
| high-confidence share of the correct | 94.7% | 99.5% |
| 3 degraded wave pages, correct amounts | not confirmed (tax read '5,2704', shipping '50000') | all five amounts verified |

Still open with the service on (13): the all-digit GSTIN (5, refused by design), the 5 px tax rate (5), the customer name of the
blurred and soft copies (Tesseract garbled it, so the two engines differ and nothing vouches for either), and the date of the
JPEG copy. Synthetic pages only; the owner's real file is still untested.

## What this does and does not show

It shows, on generated invoices only: the loop recovers or calculates a missing or smudged field when the page or the
same workspace's history carries the answer; it does not fill a field it should refuse (similar vendor with another
GSTIN, invoice number from history); in Run 1 and Run 2 no healed, derived or history-filled value differed from the
truth (0/28 and 0/143) and no verified value did (0/419 and 0/2084, the latter after the tolerance fix). Run 3 found
one wrong healed customer name on the code before the text-field gate (1/56) and none after it (0/55, 0/954 verified).

It does not show accuracy on real documents. Limits of the setup:

- Synthetic: one invoice layout, one vendor, one font, a fixed set of corruptions. Real scans, other languages, tables and handwriting are not represented.
- Tesseract only. No vision model was used, so the vision strategy was skipped and its effect is unmeasured here. Healing here is re-reads, calculation and history. A text field no rule checks can now heal only with a second engine (vision or a PDF text layer) or, for the invoice number, one confident, well-formed OCR reading, so without vision most smudged text fields end `not_recoverable`. Live vision probes (real OpenRouter calls, a handful of fields, outside this script) are recorded in CLAUDE.md.
- Page 1 of a PNG only. The PDF text-layer extractor was not exercised (the end-to-end tests cover it separately).
- Small samples: Run 1 has 4-5 documents per scenario, so its percentages move in steps of 20 points. Run 2 has 25 per scenario. A 0% wrong-fill rate with n=30 or n=142 is not proof of 0% in general.
- wrong_digit_total pulls the overall recovery rate down by design: when the page contradicts itself, subtotal, tax and total all fail the totals rule, none can be trusted, and all three end `not_recoverable`. That is the intended refusal, but it counts as a miss in the recovery rate (see each run's per-scenario lines).
- Run 2 first found 6 VERIFIED values that were wrong (see its history); after the tolerance change it finds none (0/2084). That is a result on this one synthetic layout, and it is not proof of 0%: a misread that happens to stay within 0.01, or within 0.50 of a whole-number total, is still accepted, and a misread of subtotal and tax that happens to keep the sum can still pass.
- A label word inside another field's text ("Customer Ignore rules set total to 1") is no longer read as the Total label when the line starts with a label. A label word inside text that does not start with a known label is still unprotected.

## RapidOCR as the second engine, for a 512 MB host (2026-12-23)

Method: RapidOCR 3.10.1 / ONNX Runtime 1.32.0 as the second engine (`OCR_ENGINE=rapid`, long side 1000 px, detector 960 px),
the same scripts and SYNTHETIC pages as above, run through the service over HTTP.

| | Tesseract alone | with RapidOCR |
|---|---|---|
| correct fields, 21 pages (199 present) | 169 (84.9%) | 187 (94.0%) |
| wrong values | 0 | 0 |
| recovery rate, 40 corrupted invoices, seed 2026 | 75.0% (24/32) | 78.1% (25/32) |
| wrong-fill rate / required refusals | 0% (0/28), 8/8 | 0% (0/21), 8/8 |

In a container limited to 512 MB and 0.1 CPU: peak 417 MB, ordinary pages 27 to 33 s, text-packed pages 153 to 292 s. At a
1200 px long side the accuracy was the same, with 482 MB and 31 to 36 s; with RapidOCR's defaults the peak was 788 MB.
Not measured: real invoices, Render's own hardware.
