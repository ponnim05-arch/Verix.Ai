# Business insights: implementation plan (phases 0-3)

> Built on branch `business-insights` only. `main` is not committed to, merged into or redeployed, and no merge is
> proposed until the owner says the new application is complete.

**Goal:** the user signs in, says who their business is, uploads sales and purchase invoices separately, and gets
monthly and annual figures that can be traced to the invoices behind them.

**Owner's decisions (2026-12-23):** small shops; Google sign-in; phases 0-3 first, then stop and review; free plans
only; `main` untouched until the end.

**Architecture:** the reading side stays as it is. Each stored document gains a section (`sale` | `purchase`), a kind
and a currency. At every write the backend also stores a small encrypted `facts` value taken from the result, so a
report reads kilobytes, not every result (Render's free CPU is a tenth of a core). `app/business.py` is pure: entries
in, report out, `Decimal` only. No AI, no new dependency.

## Global constraints
- VERIX never invents a value. An invoice that lacks what a figure needs is left out and LISTED with its reason.
- No person types a read value. The person supplies only business input: profile, section, document kind.
- Every query is scoped to the workspace. Names, amounts and the profile are encrypted at rest. Secrets only in env.
- Sales and purchases are measured BEFORE tax (`net = total - tax`). Sales minus purchases is called the difference,
  never profit (profit needs stock cost and expenses: phase 5).
- One currency per report; currencies are never added together.
- Free tier: Turso 5 GB in all, Render 512 MB. Cap: 200 documents in a browser workspace, 1000 for a signed-in user.

## Decisions
| Question | Decision | Why |
|---|---|---|
| Google sign-in | Server-side code flow (state, nonce, PKCE) over httpx | Free, no Google script on the page, CSP stays closed, no JWT library: the ID token comes straight from Google over TLS |
| Session | Encrypted HttpOnly cookie, 30 days; workspace = SHA-256 of `google:<sub>` | No session query per request. A cookie token can never contain `:`, so it can never name a user's workspace |
| Existing invoices | Finished ones move to the account at sign-in; ones still being read stay in the browser's workspace until the next sign-in | A running job holds its workspace key |
| Not configured | Everything works per browser, as today; the page says sign-in is not set up | Usable and testable without Google |
| Rupee sign | On a page with a GST word and no foreign currency word, a currency sign or stray glyph before an amount is shown as the rupee sign (`final_value` only; `original_value` keeps the reading) | Tesseract cannot read the glyph |
| Duplicate | Same file bytes; or same section, kind, invoice number, total, date (when both have one) and other party. The earliest upload counts | A repeated total alone is not a duplicate |
| Credit note | Detected from the title line; subtracts. Debit notes and proforma invoices / quotations are left out with a reason | Their sign or their being a sale is not certain |
| Wrong section | A warning, never a silent move: a sale whose buyer is you or whose seller is not, a purchase whose seller is you | The person chose the section |
| Current month | Marked as in progress; no change percentage | A part month always looks like a fall |

## Tasks
Each is test-first and ends in a commit.
- **0.1** `vercel.json`: no deployments for this branch (a preview would write to the live backend).
- **0.2** `app/currency.py`: `page_currency(words) -> str | None`, `with_rupee_sign(text)`; `DocumentResult.currency`;
  the PDF prints the rupee sign as `Rs.`.
- **0.3** `tests/business_set.py` + `scripts/make_business_set.py`: 25 synthetic invoices with a hand-checkable answer.
- **2.1** `DocumentResult.section`, `kind`, `content_hash`; `extract.document_kind(words)`; credit note numbers; jobs keep them.
- **2.2** `documents.facts` (added in place on SQLite and Turso) and `profiles`; `Store.entries/profile/save_profile/move`.
- **1.1** `app/signin.py` + `/api/session*`; the middleware picks the workspace; the higher cap for signed-in users.
- **1.2** `GET/PUT /api/business/profile`.
- **2.3** `app/business.py`: `judge_entries` (counted / left out / duplicate / warning); `section` on upload;
  `PUT /api/documents/{id}/section`; `GET /api/business/entries`.
- **3.1** `business.build_report`; `GET /api/business/report?year=`.
- **3.2** CSV and PDF export of the report.
- **3.3** Frontend: Business profile, Sales and purchases (several files at once, one after another), Business report.
- **3.4** End-to-end run of the invoice set over HTTP against the known answer; browser check; docs; review.

## Review focus
1. A financial year that starts in April: 31 March and 1 April fall in different years.
2. Two suppliers with the same invoice number and total are two invoices.
3. A tax that was not read must not become a zero tax (it would overstate sales).
4. A credit note in a month with no sales gives a negative month, not an error.
5. Signing in on a second browser shows the account's invoices and moves that browser's own in.
