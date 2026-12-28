# How well VERIX reads the main details (measured 2026-12-28)

Tesseract only: no vision model, no second OCR service, no earlier documents. "Accepted" means that VERIX confirmed the value.
A value that was read but not confirmed is shown as "Not confirmed", never as a fact.

## Real receipts (SROIE, scans, published answers)

| Set | | Before | After |
|---|---|---|---|
| Used while fixing (40) | total accepted | 0 | 18, 0 wrong |
| | date accepted | 3, 1 wrong | 29, 1 wrong (a second one is an answer key written in another form) |
| | seller accepted | 7, 2 wrong | 12, 1 wrong |
| Fresh, never looked at (40, of which 11 refused as too large) | total accepted | 1 | 12, **1 wrong** |
| | date accepted | 1 | 25, 0 wrong |
| | seller accepted | 14, 2 wrong | 10, 0 wrong |

## Indian GST invoices (made up for this test: 3 common layouts, 8 invoices each, as PDF, screenshot and photo; right of 24)

| | PDF before / after | Screenshot before / after | Photo before / after |
|---|---|---|---|
| Seller | 8 / 24 | 8 / 24 | 1 / 24 |
| Invoice number | 16 / 24 | 16 / 20 | 16 / 20 |
| Date | 16 / 24 | 16 / 24 | 15 / 24 |
| GST amount | 23 / 24 | 8 / 24 | 7 / 20 |
| Total | 15 / 24 | 8 / 24 | 8 / 24 |
| GSTIN | 16 / 24 | 16 / 22 | 6 / 20 |

After: no wrong value in any of these 72 files. Before: 10, 9 of them the BUYER's GSTIN taken as the seller's.
The photos are a clean page with shading, grain, slight perspective and JPEG loss added by a program, so real phone photos will do worse.
The layouts were known while fixing; only the amounts and names of half of them were new.

## What was wrong, and what changed

1. A page with one side a little darker was read as noise on that side. The light is evened out before reading.
2. Rows between table lines were dropped. The lines are erased before reading.
3. Values printed under their label (Tally) were not found.
4. Text beside a value (a time after the date, "40 nos" before the total) spoiled it.
5. A total could be confirmed only by subtotal and tax. Now also by the amount in words, cash less change, or a second print.
6. The buyer's GSTIN could be taken as the seller's.

## Still weak

- Faint till receipts, logos used as the seller's name, handwriting, other languages than English.
- Pictures above 16 megapixels are refused.
