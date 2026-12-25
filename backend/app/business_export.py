"""The business report as a PDF, the invoices behind it as CSV (one row each, signed, so a column adds up), and the profit and
loss statement as both."""

import csv
import io
from calendar import month_name
from decimal import Decimal

from reportlab.platypus import Spacer

from app.business import Judged, invoices_of
from app.export import neutralise
from app.pdf_report import H1, H2, NOTE, _heading, _table, build_pdf, para

CSV_COLUMNS = (
    "counted", "section", "kind", "date", "invoice_number", "other_party", "currency", "before_tax", "tax", "total",
    "file", "note",
)


def to_csv(judged: list[Judged], profile: dict | None, year: int) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for j in invoices_of(judged, profile, year):
        e = j.entry
        amounts = (str(j.net), str(j.tax), str(j.net + j.tax)) if j.reason is None else ("", e.tax or "", e.total or "")
        text = (e.section or "", e.kind, e.date or "", e.number or "", (e.buyer if e.section == "sale" else e.seller) or "",
                e.currency or "")
        writer.writerow([
            "yes" if j.reason is None else "no", *(neutralise(t) for t in text), *amounts,  # amounts are ours: a leading
            neutralise(e.filename), neutralise(j.reason or j.warning or ""),                # minus stays a number
        ])
    return out.getvalue()


def _month(iso: str) -> str:
    return f"{month_name[int(iso[5:7])]} {iso[:4]}"


def _amount(text: str) -> str:
    return f"{Decimal(text):,.2f}"


def _percent(text: str | None) -> str:
    return "" if text is None else f"{Decimal(text):+}%"


def to_pdf(report: dict, generated: str) -> bytes:
    totals, before, currency = report["totals"], report["previous_year"], report["currency"]
    title = f"{report['business'] or 'Business'}: {totals['label']}"
    story: list = [
        para(title, H1), para(f"Generated {generated}. All amounts in {currency}, before tax unless a column says tax.", NOTE),
        para("The year", H2),
        _table(
            ["", "Sales", "Purchases", "Sales minus purchases", "Tax on sales", "Tax on purchases"],
            [[para(s["label"]), para(_amount(s["sales"]["net"])), para(_amount(s["purchases"]["net"])),
              para(_amount(s["difference"])), para(_amount(s["sales"]["tax"])), para(_amount(s["purchases"]["tax"]))]
             for s in (totals, before)],
            [80, 110, 110, 130, 110, 110],
        ),
        Spacer(0, 6),
        para("Sales minus purchases is not profit: unsold stock and expenses such as rent are not in it. "
             "The tax columns add up what the invoices print; they are not a tax return.", NOTE),
        *_heading("Month by month"),
        _table(
            ["Month", "Sales", "vs month before", "vs last year", "Purchases", "vs month before", "vs last year",
             "Sales minus purchases", "Invoices"],
            [[para(_month(m["month"]) + (" (so far)" if m["state"] == "current" else "")),
              para(_amount(m["sales"]["net"])), para(_percent(m["sales"]["change"]["previous_month"])),
              para(_percent(m["sales"]["change"]["last_year"])), para(_amount(m["purchases"]["net"])),
              para(_percent(m["purchases"]["change"]["previous_month"])), para(_percent(m["purchases"]["change"]["last_year"])),
              para(_amount(m["difference"])), para(m["sales"]["count"] + m["purchases"]["count"])]
             for m in report["months"] if m["state"] != "future"],
            [110, 80, 70, 70, 80, 70, 70, 100, 50],
        ),
        *_heading("Not included"),
    ]
    if report["left_out"]:
        story.append(_table(["File", "Section", "Why"], [
            [para(x["filename"]), para(x["section"] or "not sorted"), para(x["reason"])] for x in report["left_out"]
        ], [220, 90, 400]))
    else:
        story.append(para("Every document of this year is included.", NOTE))
    if report["warnings"]:
        story += [*_heading("Included, but worth a look"), _table(["File", "Section", "Note"], [
            [para(x["filename"]), para(x["section"]), para(x["warning"])] for x in report["warnings"]
        ], [220, 90, 400])]
    return build_pdf(story, title, generated, "VERIX — Business Report", "Added up from the invoices VERIX could read and check.")


FORMULA = "Profit = sales - purchases + change in unsold stock - expenses. All before tax."


def _statement(row: dict) -> list[str]:
    return [row[k] for k in ("sales", "purchases", "stock", "expenses", "profit")]


def profit_to_csv(made: dict) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(("period", "sales", "purchases", "change_in_unsold_stock", "expenses", "profit_or_loss"))
    writer.writerows([_month(m["month"]), *_statement(m)] for m in made["months"] if m["state"] != "future")
    writer.writerows([f"Year {y['label']}", *_statement(y)] for y in made["years"])
    return out.getvalue()


def profit_to_pdf(made: dict, generated: str) -> bytes:
    title = f"{made['business'] or 'Business'}: profit and loss {made['label']}"
    columns, widths = ["Sales", "Purchases", "Change in unsold stock", "Expenses", "", "Profit or loss"], [130, 100, 100, 130, 100, 50, 110]

    def row(name: str, r: dict) -> list:
        word = "Loss" if Decimal(r["profit"]) < 0 else "Profit" if Decimal(r["profit"]) > 0 else ""
        *parts, result = map(_amount, _statement(r))
        return [para(name), *map(para, parts), para(word), para(result)]

    story: list = [
        para(title, H1), para(f"Generated {generated}. All amounts in {made['currency']}. {FORMULA}", NOTE),
        para("By year", H2), _table(["Year", *columns], [row(y["label"], y) for y in made["years"]], widths),
        *_heading(f"By month, {made['label']}"),
        _table(["Month", *columns], [row(_month(m["month"]) + (" (so far)" if m["state"] == "current" else ""), m)
                                     for m in made["months"] if m["state"] != "future"], widths),
        Spacer(0, 6),
        para("Unsold stock is what the goods still in the shop had cost. It is taken from the item lists of the invoices, and only for "
             "goods that are also sold under the same name; every other purchase is counted fully as a cost.", NOTE),
    ]
    for heading, rows in (("Expenses", [(e["category"], e["amount"]) for e in made["expense_categories"]]),
                          ("Bought, but never sold under the same name (counted as a cost)", [(g["name"], g["value"]) for g in made["never_sold"]])):
        if rows:
            story += [*_heading(heading), _table(["", made["currency"]], [[para(n), para(_amount(v))] for n, v in rows], [400, 120])]
    return build_pdf(story, title, generated, "VERIX — Profit and Loss", "Added up from the invoices VERIX could read and check.")
