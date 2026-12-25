"""Answers from the records by code: what the assistant says without an AI key, and when the AI fails. No AI, no guessing:
it recognises what a question is about by its words and quotes the report; anything else gets no answer."""

import re
from decimal import Decimal

from app.business import DEFAULT_PROFILE, Judged
from app.dossier import about, day_name, months_asked, named_in, parties, party_of
from app.insights import explain, money, month_name

SHOWN = 8
TOPICS = {name: re.compile(rf"\b(?:{words})\b", re.IGNORECASE) for name, words in {
    "customers": r"customers?|clients?|buyers?",
    "suppliers": r"suppliers?|vendors?|from whom|buy|bought|purchas\w*",
    "profit": r"profits?|loss(?:es)?|earn\w*|margins?",
    "expenses": r"expenses?|rent|salar(?:y|ies)|spend|spent",
    "left_out": r"not (?:counted|verified|included)|left out|missing",
    "products": r"products?|items|goods|best.?selling|sells? best",
    "sales": r"sales?|sold|turnover|revenue",
}.items()}


def answer(question: str, judged: list[Judged], report: dict, profit: dict, profile: dict) -> list[str]:
    """Sentences and lines that answer the question, or []."""
    profile = {**DEFAULT_PROFILE, **profile}
    currency, label = report["currency"], report["label"]
    named = named_in(question, judged) or [j for j in judged if j.entry.id in about(question, judged)]
    if named:
        return [_invoice(j, currency) for j in named[:SHOWN]]
    asked = {name for name, words in TOPICS.items() if words.search(question)}
    out: list[str] = []

    if "customers" in asked or "suppliers" in asked:
        for topic, section, verb in (("customers", "sale", "sold"), ("suppliers", "purchase", "bought")):
            rows = parties(judged, section, profile["year_start_month"]).get(report["year"], []) if topic in asked else []
            if rows:
                out.append(f"Your {topic} in {label}, the largest first (before tax):")
                out += [f"{r['name']}: {money(r['net'], currency)} {verb} on {r['count']} {'invoice' if r['count'] == 1 else 'invoices'}." for r in rows[:SHOWN]]
    if "suppliers" in asked and profit["never_sold"]:
        out.append("Bought and never sold under the same name: " + ", ".join(f"{g['name']} ({money(g['value'], currency)})" for g in profit["never_sold"][:SHOWN]) + ".")
    sentences = [s["text"] for s in explain(judged, report, profit)]
    about_profit = [s for s in sentences if " made a " in s or s.startswith(("Profit in", "Loss in"))]
    months = [_month(m, currency) for m in profit["months"] if int(m["month"][5:7]) in months_asked(question) and m["state"] != "future"]
    if "profit" in asked:
        out += months or about_profit
    if "sales" in asked and not asked & {"customers", "profit"}:
        out += months or [s for s in sentences if s not in about_profit and "not counted" not in s]
    if "products" in asked:
        out += [f"{p['name']}: {money(p['sales'], currency)} sold in {label}." for p in profit["products"][:SHOWN]]
    if "expenses" in asked:
        out += [f"{e['category']}: {money(e['amount'], currency)}." for e in profit["expense_categories"]] or [f"No expenses are recorded for {label}."]
    if "left_out" in asked:
        out += [f"{x['filename']}: {x['reason']}." for x in report["left_out"][:SHOWN]] or ["Every document of this year is counted."]
    return list(dict.fromkeys(out))


def _month(m: dict, currency: str) -> str:
    made = Decimal(m["profit"])
    stock = f", change in unsold stock {money(m['stock'], currency)}" if Decimal(m["stock"]) else ""
    return (f"{month_name(m['month'])} made {'a loss' if made < 0 else 'a profit'} of {money(abs(made), currency)} (sales {money(m['sales'], currency)}, "
            f"purchases {money(m['purchases'], currency)}{stock}, expenses {money(m['expenses'], currency)}).")


def _invoice(j: Judged, currency: str) -> str:
    e = j.entry
    side = {"sale": "sale to", "purchase": "purchase from"}.get(e.section or "", "not sorted,")
    parts = [f"{side} {party_of(e) or 'unknown'}", day_name(e.date) if e.date else "date not read"]
    parts.append(f"{money(j.net, currency)} before tax and {money(j.tax, currency)} tax" if j.reason is None else f"not counted: {j.reason}")
    items = "; ".join(f"{name}{f' x {quantity}' if quantity else ''}" for name, quantity, *_ in e.items)
    return f"{e.number or e.filename}: {', '.join(parts)}.{f' Items: {items}.' if items else ''}"
