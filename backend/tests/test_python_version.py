"""VERIX runs on Python 3.11 (README). Newer Pythons accept f-strings that 3.11 cannot even load, so a server tested only
on 3.13 did not start on the owner's laptop. This check needs no second Python."""

import io
import sys
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = [ROOT / "start.py", *(ROOT / "backend").glob("app/**/*.py"), *(ROOT / "backend").glob("ocr_service/*.py"), *(ROOT / "backend").glob("scripts/*.py")]


def too_new(source: str) -> list[int]:
    """Lines with a quote inside {...} of an f-string that is also the quote around it, or with a backslash in there."""
    open_quotes, bad = [], []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        name = tokenize.tok_name[token.type]
        if name in ("STRING", "FSTRING_START"):
            quote = token.string.lstrip("rRbBfFuU")
            quote = quote[:3] if quote[:3] in ('"""', "'''") else quote[:1]
            if quote in open_quotes or (open_quotes and "\\" in token.string):
                bad.append(token.start[0])
            if name == "FSTRING_START":
                open_quotes.append(quote)
        elif name == "FSTRING_END":
            open_quotes.pop()
    return bad


@pytest.mark.skipif(sys.version_info < (3, 12), reason="an older Python refuses such a file by itself")
def test_every_file_loads_on_python_3_11():
    assert too_new("""x = f'{a}{f' {b}'}'\n""") and too_new("""x = f"{'\\n'.join(a)}"\n""")  # the check itself works
    assert too_new("""x = f"{', '.join(a)} {f' {b}'}"\n""") == []
    assert len(FILES) > 40
    assert {str(f.relative_to(ROOT)): lines for f in FILES if (lines := too_new(f.read_text(encoding="utf-8")))} == {}
