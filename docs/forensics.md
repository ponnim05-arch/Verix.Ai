# The authenticity check: method, measured results, limits

VERIX looks at ONE uploaded invoice and asks: was it changed after it was made? It never compares it with a "good copy". It gives
evidence for a person to weigh, not proof.

## How it works

The upload is examined as it arrived, before it is deleted. (The page image VERIX keeps is a new rendering, which has lost every trace.)

| Check | What it looks for | Weight |
|---|---|---|
| Earlier versions inside the PDF | an amount, date or number that differs between two saved versions | strong |
| Covered or replaced text | a value still in the file under a filled shape, with another painted on top | strong |
| Notes laid over the page | a text note on top of a printed value | strong |
| Digital signature | signed part changed, or a signature that does not fit its certificate | strong |
| Copied digits (photo, scan) | two amounts that are one print, pixel for pixel | strong |
| E-invoice QR code | seller GSTIN, number, date or total differ from the page; the IRN is recomputed | strong / moderate |
| Fonts of the key values | a value alone in a font of its own | moderate |
| Print, and paper, of the amounts (photo, scan) | edges and ink, or background, unlike the neighbours | moderate (small print: weak) |
| Sums; amount in words; future date | contradictions on the page | moderate (hard to read: weak) |
| Invoice data inside a hybrid PDF | a total in the data file that is not on the page | moderate |
| GSTIN | form and check character; register only when one is connected | moderate |
| Editing program named in the file | Photoshop, Canva, iLovePDF and others | moderate |
| Earlier uploads | same file (a note only); same seller and number with another total | info / moderate |
| Pretrained detector (optional, off) | TruFor's map is high over one amount only | moderate |

Verdict: any strong finding -> **Potentially forged**; else a moderate one, or weak ones from two checks -> **Suspicious**; else **Likely
genuine** if every editing check for that kind of file ran, the main fields were read and one independent check agrees with the total;
else **Unverified**. The risk points (strong 60, moderate 25, weak 10, once per check, at most 100) are not a probability.

IRN = SHA-256 of seller GSTIN + financial year + document type + document number; the code reproduces the published worked example.

## Test data

`backend/scripts/forensics/dataset.py` fetches public files at fixed commits and forges one copy of each; `manifest.json` holds the
source, licence, checksum and the exact change.

- **Set 1:** 30 genuine files, 30 forgeries. 7 PDFs of invoice2data (MIT), 9 of the ZUGFeRD corpus (Apache-2.0; mostly sample invoices),
  14 receipts of SROIE (repository licence MIT). "Genuine" means: as published there.
- **Set 2** (`--second`): 24 receipts and 24 forgeries, made after the first evaluation and used only once.
- The forgeries are made by a program, not by real fraudsters. **No real-world fraud was available**, so these figures say how VERIX does on
  these edits, not on fraud in general. Only two of the files are Indian.

## Results (2026-12-28, Tesseract, no vision model, no optional detector)

"Caught" = Suspicious or Potentially forged. Brackets: 95 % interval; with so few files the true rate can be far from the measured one.

| | Forged files caught | Genuine files wrongly flagged |
|---|---|---|
| Set 1, PDFs | **14 of 16, 88 %** (64 to 97) | 1 of 16 |
| Set 1, photos and scans | **4 of 14, 29 %** (12 to 55) | 2 of 14 |
| Set 1, all | 18 of 30, 60 % (42 to 75) | 3 of 30, 10 % (3 to 26) |
| Set 2, photos and scans (before the reading was improved, not repeated) | **2 of 24, 8 %** (2 to 26); 12 files refused | 0 of 24; 12 files refused |

- No forged file was called "Likely genuine" (0 of 30 now, 0 of 54 before). Only 3 of 30 genuine files of set 1 are: since every file now
  needs its total and its number or date read, invoices in German stay "Unverified". The first version said it for 9.
- Set 1 was first measured before the reading was improved (`docs/reading.md`): 16 of 30 caught, 3 of 30 wrongly flagged.
- Missed PDFs: one edited and then flattened to a picture, and one retyped in the same font as the rest.
- Refused: scans of 4961 x 7016 pixels, above VERIX's 16-megapixel limit.

**What was changed after seeing set 1.** The first run flagged 6 of 30 genuine files. Three were a bug: foreign tax numbers, or a label read
as the number, were called invalid GSTINs. That was fixed, and small print was given a stricter limit from other receipts (026 to 099). The
caught files stayed 16 of 30 at that time. Set 1 is therefore no longer unseen for false alarms; set 2 is. The PDF checks were tried on the ZUGFeRD
corpus, which includes the 9 used here, while they were written (47 files, no false alarm from the version, cover, note and font checks).

## The optional detector

- **TruFor** (CVPR 2023) was tried on 7 development receipts. Its score for a whole page is useless here: about 0.98 for genuine and forged alike
  on the first receipt. Its map helps when only the amounts are looked at: with the limits now set, 9 of 29 forgeries were marked and 0 of 21
  genuine pages, on the same files the limits were set on, so expect less. It has **not** been measured on the test sets.
- Cost: 2.3 GB of memory, 26 to 36 s a page on two CPU cores. It does not fit Render's free plan. Licence: nonprofit use only.
- Not used: `docverify` (its input preparation is not published), IML-ViT (not tried), CAT-Net and MVSS-Net (research-only or no licence shown).

## Limits

- **Photos and scans: most edits are missed.** Ask for the original PDF. A chat app removes most traces.
- An invoice typed from scratch with correct sums leaves no trace. Only a signature or an official register exposes it.
- No GSTIN register is connected (there is no free official one for programs); VERIX does not get round the GST portal's captcha.
- A QR code's signature is verified only with the portal's certificate (`VERIX_IRP_CERTS`). It was tested with a stand-in key, not a real
  e-invoice. A PDF signer's identity (the certificate chain) is not checked.
- The recompression picture is for looking only. VERIX cannot tell reliably whether a picture was made by an AI.
- Memory while reading and checking one file, without the detector: 291 MB at most in three files tried. Not measured on Render itself.
- Fields are read in English only, so invoices in other languages are mostly "Unverified".
