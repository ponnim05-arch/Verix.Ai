"""Live check of the Supabase storage: run it once against your project to prove it works.

Run from backend/ with the server-only service key in the environment (never paste it into a
file, a chat or a command history you share):

    SUPABASE_URL=https://<project-ref>.supabase.co SUPABASE_SERVICE_KEY=... \
        python scripts/check_supabase.py

It saves one small result and PNG under a fresh id, reads both back, lists, checks that an unknown
id gives no image, then removes its own row and object. One `ok` or `FAIL` line per step. Exit 0
only if every step passed. It prints no URL or key, and only the class name of an unexpected error.
"""

import io
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

from app.db import StorageUnavailable  # noqa: E402
from app.schema import DocumentResult, FieldRecord, FieldStatus  # noqa: E402
from app.supabase_backend import TABLE, StorageNotConfigured, SupabaseBackend, make_store  # noqa: E402

failures = 0


def step(name: str, passed: bool, note: str = "") -> bool:
    global failures
    if not passed:
        failures += 1
    print(f"{'ok  ' if passed else 'FAIL'} {name}" + (f" ({note})" if note and not passed else ""))
    return passed


def attempt(name: str, check) -> None:
    """Run one step; any error is a FAIL that names only the error class, never its text."""
    try:
        step(name, bool(check()))
    except StorageUnavailable as error:
        step(name, False, str(error))
    except Exception as error:
        step(name, False, type(error).__name__)


def sample_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (30, 90, 160)).save(buffer, format="PNG")
    return buffer.getvalue()


def main() -> int:
    try:
        store = make_store(os.environ)
    except StorageNotConfigured as error:
        print(f"FAIL configuration: {error}")
        return 1
    backend = store.backend
    if not isinstance(backend, SupabaseBackend):
        print("FAIL configuration: make_store did not return a Supabase store")
        return 1

    doc_id = uuid.uuid4().hex
    png = sample_png()
    result = DocumentResult(
        id=doc_id,
        filename="check_supabase.pdf",
        fields=[
            FieldRecord(
                field="invoice_number",
                original_value="CHK-1",
                final_value="CHK-1",
                status=FieldStatus.VERIFIED,
                verification="live storage check",
            )
        ],
        rule_results=[],
    )

    try:
        attempt("save (image, then row)", lambda: store.save(result, png) or True)
        attempt("read result back and compare", lambda: store.get(doc_id) == result)
        attempt("read image back and compare", lambda: store.image_bytes(doc_id) == png)

        def listed() -> bool:
            row = next((r for r in store.list() if r.id == doc_id), None)
            return row is not None and (row.verified, row.recovered, row.needs_review) == (1, 0, 0)

        attempt("list finds the new id with its counts", listed)
        attempt("unknown id has no image", lambda: store.image_bytes(uuid.uuid4().hex) is None)
        attempt("unknown id has no result", lambda: store.get(uuid.uuid4().hex) is None)
    finally:
        # Always remove what this run created, whatever happened above. The image and the row
        # are removed independently: a failure of one must not skip the other.
        failed = []
        try:
            backend.delete_image(doc_id)
        except Exception as error:
            failed.append(("image", type(error).__name__))
        try:
            backend.client.table(TABLE).delete().eq("id", doc_id).execute()
        except Exception as error:
            failed.append(("row", type(error).__name__))
        for what, error_name in failed:
            print(f"cleanup FAILED to remove the {what} ({error_name}): remove it by hand, id {doc_id}")

        def gone(read) -> bool:
            try:
                return read(doc_id) is None
            except Exception:
                return False

        image_gone = gone(store.image_bytes)
        row_gone = gone(store.get)
        attempt("cleanup removed row and image", lambda: not failed and image_gone and row_gone)
        if failed or not (image_gone and row_gone):
            # Never masks an earlier failure: failures already counted stay counted.
            for what, is_gone in (("image", image_gone), ("row", row_gone)):
                if not is_gone:
                    print(f"still present after cleanup: the {what}, id {doc_id}: remove it by hand")

    print("all checks passed" if failures == 0 else f"{failures} check(s) failed")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
