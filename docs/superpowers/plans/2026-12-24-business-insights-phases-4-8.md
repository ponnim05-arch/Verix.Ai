# Business insights: phases 4-8

> Same branch (`business-insights`), same rules: free plans only, `main` untouched, no merge proposed before the owner
> says the application is complete. The owner approved the phase list on 2026-12-23 and "start building the remaining phases".

## Decisions
| Question | Decision | Why |
|---|---|---|
| Meaning search | all-MiniLM-L6-v2, 8-bit, 22 MB (Apache-2.0), run in the backend with the ONNX Runtime it already has | Free, no key, no invoice text leaves VERIX. Without the model file everything falls back to matching words |
| Where vectors live | GST passages: a file shipped with the app (public, the same for everyone). Invoices: encrypted per document, compared in the backend | Encrypted vectors cannot be searched by the database; hundreds of documents are quick in memory |
| AI model | Optional: the person's own key from the Settings page, default model on a FREE variant. Every page works without one | Free; answers without AI come from code and from the documents' own words |
| What the AI sees | Since 2026-12-25: every report and document of the person who asks, as text (`dossier.py`). Never a page image, never another workspace. Before: totals only | Owner's decision: the assistant has full access to the files and reports |
| AI numbers | Every number in an answer must be in the figures it was given, or the answer is thrown away and the figures are shown | A model can get sums wrong |
| Item lists | Used only when they add up to the invoice (`subtotal`, less discount, or total with one tax rate) | "No wrong item is marked verified" |
| Item value | Its share of the invoice's amount before tax | Departments then add up to the sales figure; what is left is shown as "without an item list" |
| Cost of goods sold | Average purchase cost of the product up to the sale date | Simple, standard, explainable. A sold item with no known cost is listed, never taken as free |
| Spreadsheet import | One row per item (or per invoice); becomes ordinary documents with method `spreadsheet` | Reuses duplicates, sections, reports, deletion |
| GST rates | 40% added (GST 2.0, from 22 September 2025); 12% and 28% stay for older invoices | PIB, 30 June 2026 |

## Phase 4: `embed.py`, `items.py`, `products.py`, `spreadsheet.py`; items on the document page; Products page
## Phase 5: departments, expenses, gross and net profit in `profit.py`; the shirt example gives 12,000
## Phase 6: `insights.py` (what changed, by code) and `assistant.py` (questions, optional AI, numbers checked)
## Phase 7: `gst.py` + `app/gst/passages.json` (official sources with dates), 30 test questions; invoice search by meaning
## Phase 8: full suites, accuracy against `main`, memory on 512 MB, Docker, browser, security pass, docs

## Trial data
The plan asked for 10 REAL invoices before item lists. None were provided, so the trial uses synthetic tables in several
layouts and says so wherever results are quoted.

## Results (2026-12-23, SYNTHETIC invoices only)
- Shop of `tests/item_shop.py`, from pictures to profit: 11 of 11 item lists right, profit 36,050 gross and 23,550 net as added by
  hand, with Tesseract alone and in the Docker version with PaddleOCR. The older 25-invoice set still matches its hand sums.
- `evaluate_layouts.py` and `evaluate.py`: reports identical to the ones before phase 4.
- GST search: the right passage for 35 of 40 questions, nothing for 10 of 10 questions about something else.
- Real AI calls (NVIDIA, default model, invented figures): two kinds of wrong answer were found and fixed. A false sentence made of
  two real numbers is now refused (`untrue_changes`); a law passage cut inside a list lost its "not" (`whole` in the build
  script). A checked answer can still be wrong in words, so the passages and a disclaimer are always shown.
- Memory: 317 MB peak in one process with the search model loaded (Render free: 512 MB). Real libSQL server: passed.

## Not done
- Real shop invoices; Google sign-in with a real client; profit in the PDF and CSV report (it is on the page only).
- Before a merge: a backup of the live Turso database, because the new version adds a column (`facts`) and two tables (`profiles`, `records`) to it.

## Changes asked for by the owner on 2026-12-25
1. The Products page is gone (and with it departments). 2. "Profit and departments" became one Profit and loss statement by month
and year over all sales and purchases. 3. The Overview shows Invoices and Business (Sales, Purchases, Not verified). 4. Invoices can
be deleted, one or several, under Sales and purchases. Considered for 2: sales minus purchases alone (calls unsold stock a loss: the
shirt example would lose 18,000) and the earlier cost-of-goods report (says "not known" for every invoice without an item list).
