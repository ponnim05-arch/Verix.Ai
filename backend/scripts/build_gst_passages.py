"""Build app/gst/passages.json and app/gst/vectors.npy from saved copies of the official pages.

    python scripts/build_gst_passages.py FOLDER      (needs beautifulsoup4, pdftotext and the search model)

FOLDER holds the files named in SOURCES, saved from the addresses given there. Update them when the rules change: save
the pages again, change `as_of`, run this, and run tests/test_gst.py. The texts are Government of India publications and
are quoted unchanged, apart from leaving out the amendment footnotes of the Act and the Rules; [...] marks left-out words.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.embed import embed  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "app" / "gst"
SAVED = "2026-12-23"  # the day the law and portal pages were saved
ACT = "https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/acts/2017_CGST_act/active"
RULES = "https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active"
PORTAL = "https://tutorial.gst.gov.in/userguide/returns"
MAX_WORDS = 170
MAX_LEAD = 110

SOURCES = [
    *((f"s{n}.html", f"{ACT}/chapter{c}/section{n}_v1.00.html", f"CGST Act, section {n}", SAVED, "law") for n, c in (
        (9, 3), (10, 3), (12, 4), (15, 4), (16, 5), (17, 5), (22, 6), (23, 6), (24, 6), (25, 6), (31, 7), (34, 7), (35, 8),
        (36, 8), (47, 9), (50, 10))),
    ("r46.html", f"{RULES}/chapter6/rule46_v1.00.html", "CGST Rules, rule 46", SAVED, "law"),
    ("r49.html", f"{RULES}/chapter6/rule49_v1.00.html", "CGST Rules, rule 49", SAVED, "law"),
    ("r53.html", f"{RULES}/chapter6/rule53_v1.00.html", "CGST Rules, rule 53", SAVED, "law"),
    ("r138.html", f"{RULES}/chapter16/rule138_v1.00.html", "CGST Rules, rule 138 (e-way bill)", SAVED, "law"),
    ("g3b.html", f"{PORTAL}/GSTR3B.htm", "GST portal, FAQs on Form GSTR-3B", SAVED, "faq"),
    ("p_GSTR_1.html", f"{PORTAL}/GSTR_1.htm", "GST portal, FAQs on Form GSTR-1", SAVED, "faq"),
    ("p_FAQs_change_profile.html", f"{PORTAL}/FAQs_change_profile.htm", "GST portal, FAQs on the QRMP scheme", SAVED, "faq"),
    ("p_FAQs_SMS.html", f"{PORTAL}/FAQs_SMS.htm", "GST portal, FAQs on Form CMP-08", SAVED, "faq"),
    ("faq.pdf", "https://gstcouncil.gov.in/sites/default/files/2025-09/faq.pdf", "Ministry of Finance, FAQs on the 56th GST Council", "2025-09-03", "faq"),
    ("pib_faq2.html", "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2167151", "Ministry of Finance, FAQs-2 on the 56th GST Council", "2025-09-16", "faq"),
    ("pib_nine.html", "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2279318", "PIB, Nine Years of GST", "2026-06-30", "article"),
]
QUESTION = re.compile(r"\n\s*(?:Q\s*)?(\d{1,3})\.\s+(?=[A-Z])")
FOOTNOTES = re.compile(r"\n\s*(?:\*+\s*(?:Enforced|Brought)|\*\s*\n?\s*Enforced|1\.\s*\n?\s*(?:Substituted|Inserted|Omitted))", re.I)


def text_of(path: Path) -> str:
    if path.suffix == ".pdf":
        raw = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
        raw = re.sub(r"\n[^\n]*(?:PressReleasePage\.aspx|Press Release:Press Information Bureau)[^\n]*", "\n", raw)
    else:
        from bs4 import BeautifulSoup

        raw = BeautifulSoup(path.read_text(errors="replace"), "html.parser").get_text("\n")
    return "\n".join(line for line in (" ".join(x.split()) for x in raw.replace("\u200b", "").split("\n")) if line)


def pieces(text: str) -> list[str]:
    """Cut at sentences into parts of at most MAX_WORDS words."""
    out, now = [], []
    for sentence in re.split(r"(?<=[.;:?])\s+", text):
        words = sentence.split()
        if now and len(now) + len(words) > MAX_WORDS:
            out.append(" ".join(now))
            now = []
        now += words
    return [*out, " ".join(now)] if now else out


def whole(part: str) -> list[str]:
    """The pieces of one sub-section. A piece that goes on inside a list starts with the words that open the list: without
    "if he is not-" the item "(d) a manufacturer" says the opposite of the law."""
    first, *rest = pieces(part)
    opening = re.match(r".*?(?=\s\((?:a|i)\)\s|:\s*-)", part)
    lead = " ".join(opening.group(0).split()[-MAX_LEAD:]) if opening else ""
    return [first, *(p if p.startswith(("Provided", "Explanation")) or not lead else f"{lead} [...] {p}" for p in rest)]


def law(text: str) -> list[tuple[str, str]]:
    text = FOOTNOTES.split(text, 1)[0].replace("\n", " ")
    text = re.sub(r"(?:\b\d{1,2}\s*)?\[\s*(?=[A-Z(\"a-z*])|\]", " ", text)  # marks of an amendment: '3 [ ... ]'
    text = re.sub(r"\s+([,.;:)])", r"\1", " ".join(text.replace("*", " ").split()))
    found = re.match(r".*?(?:Section|Rule)\s*\d+[A-Z]?\s*\.\s*(.{5,120}?)\s*\.\s*-\s*(.*)", text)
    heading, body = (found.group(1), found.group(2)) if found else ("", text)
    return [(heading, p) for part in re.split(r"\s(?=\(\d{1,2}[A-Z]?\)\s+[A-Z])", body) for p in whole(part)]


def faq(text: str) -> list[tuple[str, str]]:
    parts = QUESTION.split("\n" + text)
    out = []
    for body in parts[2::2]:
        body = " ".join(body.split())
        if "?" not in body[:400]:
            continue
        question, answer = body.split("?", 1)
        answer = re.sub(r"^\s*(?:\(.{0,80}?\)\s*)?(?:Answer|Ans)?\s*[:.]?\s*", "", answer.strip())
        out += [(question.strip() + "?", p) for p in pieces(answer) if len(p.split()) > 3]
    return out


def article(text: str) -> list[tuple[str, str]]:
    start, end = text.index("GST: A Milestone"), text.index("References")
    return [("", p) for p in pieces(text[start:end].replace("\n", " "))]


def main(folder: Path) -> None:
    passages = []
    for name, url, source, as_of, kind in SOURCES:
        found = {"law": law, "faq": faq, "article": article}[kind](text_of(folder / name))
        print(f"{len(found):4} {source}")
        passages += [{"source": source, "url": url, "as_of": as_of, "heading": h, "text": t} for h, t in found if len(t.split()) >= 6]
    OUT.mkdir(exist_ok=True)
    (OUT / "passages.json").write_text(json.dumps(passages, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    vectors = embed([f"{p['heading']} {p['text']}" for p in passages])
    if vectors is None:
        raise SystemExit("The search model is not installed: run scripts/fetch_model.py first.")
    np.save(OUT / "vectors.npy", vectors.astype(np.float16))
    print(len(passages), "passages")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
