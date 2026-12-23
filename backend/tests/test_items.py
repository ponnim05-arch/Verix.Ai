"""Item lists: read from tables of different shapes, and used only when they add up."""

import tempfile
from datetime import date
from pathlib import Path

import pytest

from app.items import read_table, settle
from app.pipeline import run_document
from docfactory import not_recoverable, verified
from item_tables import PAGES, render
from test_document_kinds import page as words_of
from app.schema import DocumentResult

TODAY = date(2026, 12, 23)


def read(name):
    path = Path(tempfile.mkdtemp()) / f"{name}.png"
    render(name).save(path)
    return run_document(path, today=TODAY)[0]


@pytest.mark.parametrize("name", list(PAGES))
def test_item_tables(name):
    result, expected = read(name), PAGES[name].items
    got = [(i.name, i.quantity, i.net) for i in result.items]
    if expected is None:
        assert got == [] and result.items_note
    else:
        assert got == [tuple(e) for e in expected], result.items_note
        assert result.items_note is None


def result_with(**amounts):
    fields = [verified(k, v) if v is not None else not_recoverable(k, "smudge") for k, v in amounts.items()]
    return DocumentResult(id="a" * 32, filename="a.png", fields=fields, rule_results=[])


def spaced(*lines):
    """Words of lines whose cells are separated by '|' at fixed columns."""
    from app.ocr import Word
    out = []
    for row, line in enumerate(lines):
        for col, cell in enumerate(line.split("|")):
            x = 40 + 420 * col
            for text in cell.split():
                out.append(Word(text, 0.95, (x, 40 + 50 * row, x + 12 * len(text), 64 + 50 * row)))
                x += 12 * len(text) + 8
    return out


TABLE = ("Item | Qty | Rate | Amount", "Rice | 2 | 50.00 | 100.00", "Oil | 1 | 80.00 | 80.00", "Subtotal | | | 180.00")


def names(lines, **amounts):
    items, note = settle([read_table(spaced(*lines))], result_with(**amounts))
    return [(i.name, i.quantity, i.net) for i in items], note


def test_a_misread_amount_drops_the_whole_list():
    wrong = (TABLE[0], "Rice | 2 | 50.00 | 160.00", *TABLE[2:])
    got, note = names(wrong, subtotal="180.00", tax="9.00", total="189.00")
    assert got == [] and note == "The item amounts add up to 240.00, which is not an amount of this invoice, so the list is not used."


def test_a_misread_quantity_drops_only_the_quantity():
    got, _ = names((TABLE[0], "Rice | 7 | 50.00 | 100.00", *TABLE[2:]), subtotal="180.00", tax="9.00", total="189.00")
    assert got == [("Rice", None, "100.00"), ("Oil", "1", "80.00")]


@pytest.mark.parametrize("amounts, note", [
    ({"subtotal": None, "tax": None, "total": None}, "The invoice amounts could not be read, so the item list cannot be checked."),
    ({"subtotal": "180.00", "discount": None, "tax": "9.00", "total": "189.00"}, "The invoice amounts could not be read, so the item list cannot be checked."),
])
def test_nothing_certain_to_compare_with(amounts, note):
    assert names(TABLE, **amounts) == ([], note)


def test_an_unread_amount_drops_the_list():
    got, note = names((TABLE[0], "Rice | 2 | 50.00 | 1O0.O0", *TABLE[2:]), subtotal="180.00", tax="9.00", total="189.00")
    assert got == [] and note.startswith("A line of the item table could not be read")


def test_tax_inside_the_amounts_needs_one_known_rate():
    amounts = {"subtotal": "171.43", "tax": "8.57", "total": "180.00"}
    assert names(TABLE, **amounts)[0] == []  # the lines may carry different rates
    assert names(TABLE, **amounts, tax_rate="5%")[0] == [("Rice", "2", "95.24"), ("Oil", "1", "76.19")]


def test_shares_add_up_to_the_paisa():
    lines = ("Item | Amount", "A | 1.00", "B | 1.00", "C | 1.00", "Subtotal | 3.00")
    got, _ = names(lines, subtotal="3.00", discount="0.01", tax="0.00", total="2.99")
    assert sum(float(n) for *_, n in got) == pytest.approx(2.99) and len(got) == 3
