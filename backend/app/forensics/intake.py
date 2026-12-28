"""What the uploaded file really is: its type from its first bytes (never from its name) and its fingerprint."""

import hashlib
from pathlib import Path

from app.forensics.model import FileFacts, Finding, Outcome, flagged

_SIGNATURES = ((b"\xff\xd8\xff", "jpeg"), (b"\x89PNG\r\n\x1a\n", "png"))
_BY_SUFFIX = {".pdf": "pdf", ".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png"}


def file_type(data: bytes) -> str:
    for start, name in _SIGNATURES:
        if data.startswith(start):
            return name
    return "pdf" if b"%PDF-" in data[:1024] else "unknown"  # the header may follow a few bytes of junk


def examine(data: bytes, filename: str) -> tuple[FileFacts, Outcome]:
    kind = file_type(data)
    facts = FileFacts(sha256=hashlib.sha256(data).hexdigest(), size=len(data), type=kind, kind="unknown", pages=1)
    named = _BY_SUFFIX.get(Path(filename).suffix.lower())
    if kind != "unknown" and named and named != kind:
        return facts, flagged("file", f"The name says {named.upper()} but the file is {kind.upper()}.", [Finding(
            check="file", strength="weak", title="The file is not the type its name says",
            detail=f"The name ends like a {named.upper()} file, but the content is {kind.upper()}. Renamed files are often harmless.",
        )])
    return facts, Outcome("file", "passed", f"{kind.upper()} file, {len(data) / 1024:.0f} KB. Its fingerprint is recorded.")
