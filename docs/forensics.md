# The authenticity check: method, measured results, limits

VERIX looks at ONE uploaded invoice and asks: was it changed after it was made? It never compares it with a "good copy". It gives
evidence for a person to weigh, not proof.

## How it works

The upload is examined as it arrived, before it is deleted. (The page image VERIX keeps is a new rendering, which has lost every trace.)

The check runs 24 tests in ten groups. `backend/app/forensics/model.py` (`ABOUT`) holds, for each one, what it looks at, how reliable it is and
what it cannot do; the website and the PDF report show those words. A test ends as passed, failed, suspicious, inconclusive or not available.

| Group | What it looks for | Weight |
|---|---|---|
| PDF structure | an amount, date or number that differs between two saved versions; a value under a filled shape; a text note over a value | strong |
| | a value alone in a font of its own; a hidden layer or invisible text; a total in the PDF's data file that is not on the page | moderate |
| Image manipulation | two amounts that are one print, pixel for pixel | strong |
| | edges and ink, or paper, of an amount unlike its neighbours (small print: weak); an area the AI model marks | moderate |
| AI-generated content | the file's own label: signed Content Credentials (C2PA), the IPTC source type, names of AI tools | decides "AI-generated" |
| Digital signature | the signed part changed, or the signature does not fit its certificate; who signed, when root certificates are set | strong; weak |
| QR code and IRN | seller GSTIN, number, date or total differ from the page; the IRN is recomputed; the portal's signature when its key is set | strong / moderate |
| Sums, words and dates | contradictions on the page; a date that has not come yet | moderate (hard to read: weak) |
| GST number | form and check character; the register only when a provider is connected | moderate |
| File details; earlier uploads | an editing program named in the file; same seller and number with another total | moderate |

Result, in this order:
1. any strong finding, or two different tests that point to the same value (or one of them and a sum that does not fit) -> **Edited / Manipulation Detected**
2. the file's own AI label -> **Potentially AI-Generated or Reconstructed**
3. one moderate finding, or weak ones from two tests -> **Suspicious / Requires Investigation**
4. every editing test for that kind of file passed (for a photo also the AI model), the main fields were read, and one independent test agrees with
   the total -> **Likely Genuine**
5. otherwise -> **Unverified / Insufficient Evidence**

The stored risk points (strong 60, moderate 25, weak 10, once per test, at most 100) are not a probability and are not shown on the website.

IRN = SHA-256 of seller GSTIN + financial year + document type + document number; the code reproduces the published worked example.

## Test data

`backend/scripts/forensics/dataset.py` fetches public files at fixed commits and forges one copy of each; `manifest.json` holds the
source, licence, checksum and the exact change.

- **Set 1:** 30 genuine files, 30 forgeries. 7 PDFs of invoice2data (MIT), 9 of the ZUGFeRD corpus (Apache-2.0; mostly sample invoices),
  14 receipts of SROIE (repository licence MIT). "Genuine" means: as published there.
- **Set 2** (`--second`): 24 receipts and 24 forgeries, made after the first evaluation.
- The forgeries are made by a program, not by real fraudsters. **No real-world fraud was available**, so these figures say how VERIX does on
  these edits, not on fraud in general. Only two of the files are Indian.

## Results (2026-12-29, Tesseract, no vision model)

"Caught" = Edited, Potentially AI-generated or Suspicious. Precision: of the files VERIX flagged, how many were really changed. Recall: of the changed
files, how many it flagged. False-positive rate: of the genuine files, how many it flagged. Brackets: 95 % interval; with so few files the
true rate can be far from the measured one.

| | Precision | Recall (caught) | F1 | False-positive rate |
|---|---|---|---|---|
| **With the AI model**, both sets | 91 % (43 of 47) | **80 %, 43 of 54** (67 to 88) | 0.85 | **7 %, 4 of 54** (3 to 18) |
| Set 1 | 90 % | 27 of 30 | 0.90 | 3 of 30 |
| Set 2 (photos and scans only) | 94 % | 16 of 24 | 0.78 | 1 of 24 |
| **Without it**, both sets | 88 % (22 of 25) | 41 %, 22 of 54 (29 to 54) | 0.56 | 6 %, 3 of 54 (2 to 15) |
| Set 1 | 86 % | 18 of 30 | 0.71 | 3 of 30 |
| Set 2 | 100 % | 4 of 24 | 0.29 | 0 of 24 |

| Kind of file | With the AI model | Without it |
|---|---|---|
| PDFs (set 1) | 14 of 16 | 14 of 16 |
| Photos and scans (both sets) | **29 of 38, 76 %** (61 to 87) | 8 of 38 |

- **No forged file was called "Likely genuine"** (0 of 54, with and without the model). The price: only 4 of 54 genuine files are called that (2 without
  the model). Most genuine test files stay "Unverified", because they are receipts or foreign invoices on which nothing confirms the total. Three clean,
  made-up Indian GST invoices that were tried by hand did come out "Likely genuine".
- Missed with the model: a PDF retyped in its own font, a PDF flattened to a picture, and in photos mostly retyped (4 of 6 in set 2) and copied digits.
- Wrongly flagged: a PDF whose data file holds another total than the page (that is really so in the published file), and two receipts with uneven print;
  in set 2 one receipt on which the AI model marked an amount.
- Time per file on two CPU cores, reading included: 11 s (set 1) and 32 s (set 2) in the middle, 61 s at most; without the model 5 to 6 s.

**How far these numbers can be trusted**
- The forgeries were made by a program, not by fraudsters. On real fraud VERIX may do worse.
- The AI model was trained by its authors on "a mix of real and synthetic data" that they do not list. Public receipts like these may be part of it, so
  it may do worse on invoices it has never seen.
- Set 1 had been looked at before (see below). Set 2 had been scored once, on 2026-12-28 (2 of 24 caught, 24 files refused as too large). No limit was set
  on it, but reading large scans was added because it showed that need.
- The limits of the AI model were set on 72 other receipt pictures. The sums and dates tests were made stricter on 160 further development pictures:
  8 of 80 genuine ones were wrongly flagged there before, 3 of 80 after.

**What was changed after seeing set 1 in its first run (2026-12-28).** It flagged 6 of 30 genuine files. Three were a bug: foreign tax numbers, or a label
read as the number, were called invalid GSTINs. That was fixed, and small print was given a stricter limit from other receipts (026 to 099).

## The AI model

- **DiffNet** (M. Dhouib, ECCV 2026; code MIT, weights CC BY-NC 4.0, non-commercial) marks changed areas in document pictures. VERIX runs it as ONNX on
  squares of 512 pixels around the printed amounts, dates and numbers: a whole page took 50 s and 3.5 GB. By itself it can make an invoice "Suspicious";
  "Edited" needs a second test that agrees.
- It needs about 1.2 GB of memory and does not fit a free 512 MB host.
- Replaced: TruFor (nonprofit licence, 2.3 GB; 9 of 29 on development files). Not used: `docverify` (its code is not published).

## Limits

- **Without the AI model most edits in photos and scans are missed.** Ask for the original PDF. A chat app removes most traces.
- An invoice typed from scratch with correct sums leaves no trace. Only a signature or an official register exposes it.
- **AI-made pictures are found only by the label in the file**, and most lose it when they are edited, converted or photographed. "No label" is
  shown as inconclusive. The public collections of AI-made receipts are locked behind an account, so nothing was measured here.
- The GST register client was tested with a stand-in server only. There is no free official register for programs; VERIX does not get round the
  GST portal's captcha.
- A QR code's signature is verified only with the portal's key (`VERIX_IRP_CERTS`), and was tested with a made-up key, not with a real e-invoice.
  A signer is checked only against `VERIX_SIGN_ROOTS`, and not whether the certificate was withdrawn.
- The recompression picture is for looking only.
- Memory while reading and checking a 12-megapixel photo, Tesseract included and without the AI model: 453 MB at most. Not measured on Render.
- Fields are read in English only, so invoices in other languages are mostly "Unverified".
- Sign-in, organizations and roles were tested with a stand-in for Google.
