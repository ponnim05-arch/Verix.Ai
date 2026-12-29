"""Does the file itself say that an AI tool made it?

Three places are read: signed Content Credentials (the C2PA standard, which ChatGPT and other tools write), the picture's own
description (XMP "digital source type"), and the settings that image generators leave in PNG files.

A label that is there is good evidence. A missing one is no evidence at all: saving again, converting or a screenshot removes it.
So this check never says "not made by an AI"; without a label it is inconclusive.
"""

import io
import json
import logging
import re
from dataclasses import dataclass, field

from PIL import Image

from app.forensics.model import Finding, Outcome, flagged

log = logging.getLogger("verix.forensics")
MADE_BY_AI, PARTLY_AI = "trainedAlgorithmicMedia", "compositeWithTrainedAlgorithmicMedia"  # IPTC digital source types
_MIME = {"jpeg": "image/jpeg", "png": "image/png", "pdf": "application/pdf"}
_GENERATORS = re.compile(
    r"midjourney|dall[-· ]?e|stable ?diffusion|comfyui|automatic1111|novelai|invokeai|gpt-?(?:4o|image)|chatgpt|openai|gemini|imagen|nano banana"
    r"|firefly|ideogram|leonardo\.ai|flux\.?1|black forest labs|recraft|bing image creator|designer image creator", re.IGNORECASE)
_SETTINGS = re.compile(r"\bSteps: \d+.*\bSampler: ", re.DOTALL)
NONE_FOUND = (
    "No label of an AI tool was found in the file. This does not show that no AI was used: most ways of saving or sending a picture remove the label, "
    "and VERIX cannot tell from the pixels alone."
)


@dataclass
class Credentials:
    """What the Content Credentials say, over every step they record."""

    state: str  # Invalid, Valid or Trusted, as the C2PA library gives it
    sources: set[str] = field(default_factory=set)
    tools: list[str] = field(default_factory=list)
    issuer: str | None = None
    at: str | None = None


def _walk(node: object, found: Credentials) -> None:
    if isinstance(node, dict):
        source = node.get("digitalSourceType")
        if isinstance(source, str):
            found.sources.add(source.rstrip("/").rsplit("/", 1)[-1])
        for value in node.values():
            _walk(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk(value, found)


def credentials(data: bytes, kind: str) -> Credentials | None:
    """The file's Content Credentials, or None when it has none. Raises when they are there and cannot be read."""
    if kind not in _MIME or (b"jumb" not in data and b"c2pa" not in data):
        return None
    import c2pa  # only for a file that carries some: the library takes 30 MB

    reader = c2pa.Reader.try_create(_MIME[kind], io.BytesIO(data))
    if reader is None:
        return None
    with reader:
        store = json.loads(reader.json())
        found = Credentials(state=str(reader.get_validation_state() or "Invalid"))
    for manifest in (store.get("manifests") or {}).values():
        names = [i.get("name") for i in manifest.get("claim_generator_info") or [] if isinstance(i, dict)] or [manifest.get("claim_generator")]
        found.tools += [str(n)[:60] for n in names if n and str(n)[:60] not in found.tools]
        _walk(manifest.get("assertions"), found)
    active = (store.get("manifests") or {}).get(store.get("active_manifest")) or {}
    signed = active.get("signature_info") or {}
    found.issuer, found.at = signed.get("issuer"), signed.get("time")
    return found


def _described(data: bytes) -> tuple[str | None, str | None]:
    """(what an AI tool wrote about itself, where): from the picture's XMP, PNG text and EXIF."""
    source = re.search(rb"DigitalSourceType[^A-Za-z]{1,12}(?:https?://[\w./-]*/)?(\w*[aA]lgorithmicMedia)", data)
    if source and source.group(1).decode() in (MADE_BY_AI, PARTLY_AI):
        return source.group(1).decode(), "the picture's description"
    try:
        with Image.open(io.BytesIO(data)) as image:
            texts = {str(k): str(v)[:4000] for k, v in image.info.items() if isinstance(v, str)}
            made_with = " ".join(str(image.getexif().get(tag, "")) for tag in (0x0131, 0x013B, 0x010E))  # Software, Artist, ImageDescription
    except Exception:  # not a picture, or one without readable details
        return None, None
    if _SETTINGS.search(texts.get("parameters", "")):
        return "image generator settings (Stable Diffusion)", "the PNG file's text"
    if any(k in texts and '"class_type"' in texts[k] for k in ("prompt", "workflow")):
        return "an image generator's workflow (ComfyUI)", "the PNG file's text"
    named = _GENERATORS.search(" ".join([made_with, *(texts.get(k, "") for k in ("Software", "software", "Source", "Author", "Comment", "Description"))]))
    return (named.group(), "the picture's details") if named else (None, None)


def check(data: bytes, kind: str, scanned: bool = True) -> tuple[Outcome, Credentials | None]:
    """`scanned`: the page is a picture. For a PDF of drawn text the label says which tool saved it, not that a picture was generated."""
    try:
        signed = credentials(data, kind)
    except Exception as exc:
        log.warning("content credentials could not be read: %s", type(exc).__name__)
        return Outcome("provenance", "not_run", "The file carries Content Credentials, but they could not be read."), None
    if signed is not None:
        tool = ", ".join(signed.tools[:3]) or "an unnamed tool"
        by = f", signed by {signed.issuer}" if signed.issuer else ""
        ai = MADE_BY_AI in signed.sources or PARTLY_AI in signed.sources
        if signed.state == "Invalid":
            return flagged("provenance", "The Content Credentials in the file do not fit it.", [Finding(
                check="provenance", strength="moderate", title="The file was changed after it was labelled",
                detail=f"Its Content Credentials ({tool}{by}) {'name an AI tool as its source and ' if ai else ''}no longer match the file.",
            )]), signed
        if ai and kind == "pdf" and not scanned:
            return flagged("provenance", f"An AI tool saved this PDF ({tool}).", [Finding(
                check="provenance", strength="moderate", title="The PDF was saved by an AI tool",
                detail=f"Its signed Content Credentials name {tool}{by}. Such a tool can also pass on a PDF without changing it, so ask the seller for the original.",
            )]), signed
        if ai:
            whole = MADE_BY_AI in signed.sources
            return flagged("provenance", f"The file's signed label says that an AI tool {'made' if whole else 'changed'} this picture ({tool}).", [Finding(
                check="provenance", strength="strong", title=f"An AI tool {'made' if whole else 'changed'} this picture",
                detail=f"The Content Credentials in the file name {tool}{by} and give its source as {'generated by AI' if whole else 'partly generated by AI'}.",
            )]), signed
        return Outcome("provenance", "passed", f"The file carries valid Content Credentials ({tool}{by}) that name no AI source."), signed
    if kind in ("jpeg", "png"):
        what, where = _described(data)
        if what in (MADE_BY_AI, PARTLY_AI):
            what = "generated by AI" if what == MADE_BY_AI else "partly generated by AI"
        if what:
            return flagged("provenance", f"The picture's own details point to an AI tool ({what}).", [Finding(
                check="provenance", strength="moderate", title="The picture's details name an AI tool",
                detail=f"Found in {where}: {what}. This label is not signed, so it could have been added or copied.",
            )]), None
    return Outcome("provenance", "inconclusive", NONE_FOUND), None
