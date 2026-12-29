"""The audit trail of a workspace: who did what to which invoice, and when. Lines are only ever added.

Each line carries the SHA-256 of the line before it, so a line that was changed or taken out afterwards breaks the chain and
`intact` says so. A line names an invoice by its id and file fingerprint, never by its file name: the name is looked up when the trail is
shown, and once an invoice is deleted nothing about its content is left here.
"""

import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Literal

from app.db import Store

Action = Literal[
    "uploaded", "checked", "check_failed", "report_downloaded", "evidence_exported", "review_requested", "review_decided", "deleted", "all_deleted",
    "organization_created", "organization_renamed", "member_invited", "member_joined", "member_declined", "member_role_changed", "member_removed",
]
LABELS: dict[str, str] = {
    "uploaded": "Invoice sent for checking", "checked": "Automatic check finished", "check_failed": "Automatic check failed",
    "report_downloaded": "Report downloaded", "evidence_exported": "Evidence exported", "review_requested": "Sent for review",
    "review_decided": "Reviewer's decision", "deleted": "Invoice deleted", "all_deleted": "All invoices deleted",
    "organization_created": "Organization created", "organization_renamed": "Organization renamed", "member_invited": "Person invited",
    "member_joined": "Person joined", "member_declined": "Invitation declined", "member_role_changed": "Role changed", "member_removed": "Person removed",
}
KIND, HEAD, HEAD_ID = "audit", "audit_head", "0" * 32
START = "0" * 64
_lock = threading.Lock()  # one process, like the save lock: two lines never follow the same one


def _digest(line: dict) -> str:
    return hashlib.sha256(json.dumps({k: v for k, v in line.items() if k != "hash"}, sort_keys=True).encode()).hexdigest()


class Trail:
    def __init__(self, store: Store, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.store, self.now = store, now

    def add(self, workspace: str, by: str, action: Action, *, document: str | None = None, sha256: str | None = None, detail: str = "", at: str | None = None) -> None:
        with _lock:
            head = self.store.record(workspace, HEAD, HEAD_ID) or {"hash": START, "count": 0}
            line = {
                "number": head["count"] + 1, "at": at or self.now().isoformat(timespec="seconds").replace("+00:00", "Z"), "by": by, "action": action,
                "document": document, "sha256": sha256, "detail": detail[:300], "previous": head["hash"],
            }
            line["hash"] = _digest(line)
            self.store.save_records(workspace, KIND, [(uuid.uuid4().hex, line)])
            self.store.save_records(workspace, HEAD, [(HEAD_ID, {"hash": line["hash"], "count": line["number"]})])

    def absorb(self, source: str, target: str) -> None:
        """At sign-in: the browser's lines are added to the account's trail, with the time they were made."""
        for line in self.lines(source):
            self.add(target, line["by"], line["action"], document=line["document"], sha256=line["sha256"], detail=line["detail"], at=line["at"])
        for record_id, _ in self.store.records(source, KIND):
            self.store.delete_record(source, KIND, record_id)
        self.store.delete_record(source, HEAD, HEAD_ID)

    def lines(self, workspace: str) -> list[dict]:
        """Oldest first."""
        return sorted((data for _, data in self.store.records(workspace, KIND)), key=lambda d: d["number"])

    def intact(self, workspace: str) -> bool:
        """Every line is there, unchanged and in order, up to the last one that was written."""
        previous, count = START, 0
        for line in self.lines(workspace):
            count += 1
            if line["number"] != count or line["previous"] != previous or line["hash"] != _digest(line):
                return False
            previous = line["hash"]
        head = self.store.record(workspace, HEAD, HEAD_ID) or {"hash": START, "count": 0}
        return (head["hash"], head["count"]) == (previous, count)
