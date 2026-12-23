# Business insights: phases 4-8

> Same branch (`business-insights`), same rules: free plans only, `main` untouched, no merge proposed before the owner
> says the application is complete. The owner approved the phase list on 2026-12-23 and "start building the remaining phases".

## Decisions
| Question | Decision | Why |
|---|---|---|
| Meaning search | all-MiniLM-L6-v2, 8-bit, 22 MB (Apache-2.0), run in the backend with the ONNX Runtime it already has | Free, no key, no invoice text leaves VERIX. Without the model file everything falls back to matching words |
| Where vectors live | GST passages: a file shipped with the app (public, the same for everyone). Invoices: encrypted per document, compared in the backend | Encrypted vectors cannot be searched by the database; hundreds of documents are quick in memory |
| AI model | Optional: the person's own key from the Settings page, default model on a FREE variant. Every page works without one | Free; answers without AI come from code and from the documents' own words |
| What the AI sees | Totals, department and product names, and the question. Never an invoice, a customer or a supplier | Privacy promise of the plan |
| AI numbers | Every number in an answer must be in the figures it was given, or the answer is thrown away and the figures are shown | A model can get sums wrong |
| Item lists | Used only when they add up to the invoice (`subtotal`, less discount, or total with one tax rate) | "No wrong item is marked verified" |
| Item value | Its share of the invoice's amount before tax | Departments then add up to the sales figure; what is left is shown as "without an item list" |
| Cost of goods sold | Average purchase cost of the product up to the sale date | Simple, standard, explainable. A sold item with no known cost is listed, never taken as free |
| Spreadsheet import | One row per item (or per invoice); becomes ordinary documents with method `import` | Reuses duplicates, sections, reports, deletion |
| GST rates | 40% added (GST 2.0, from 22 September 2025); 12% and 28% stay for older invoices | PIB, 30 June 2026 |

## Phase 4: `embed.py`, `items.py`, `products.py`, `spreadsheet.py`; items on the document page; Products page
## Phase 5: departments, expenses, gross and net profit in `profit.py`; the shirt example gives 12,000
## Phase 6: `insights.py` (what changed, by code) and `assistant.py` (questions, optional AI, numbers checked)
## Phase 7: `gst.py` + `app/gst/passages.json` (official sources with dates), 30 test questions; invoice search by meaning
## Phase 8: full suites, accuracy against `main`, memory on 512 MB, Docker, browser, security pass, docs

## Trial data
The plan asked for 10 REAL invoices before item lists. None were provided, so the trial uses synthetic tables in several
layouts and says so wherever results are quoted.
