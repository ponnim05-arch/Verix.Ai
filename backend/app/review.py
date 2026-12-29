"""What a person decided about the RESULT of the automatic check. It stands beside that result and never changes it, and it has
nothing to do with the values read from the invoice: those cannot be corrected by anybody.
"""

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.db import Store

Decision = Literal["accepted", "rejected", "ask_seller"]
Status = Literal["none", "waiting", "accepted", "rejected", "ask_seller"]
LABELS: dict[str, str] = {
    "waiting": "Waiting for review", "accepted": "Accepted as genuine", "rejected": "Rejected as changed or fake", "ask_seller": "Ask the seller for the original",
}
MAX_ENTRIES = 50
KIND = "review"
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Decision
    note: Note = ""


class RequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: Note = ""


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: str
    by: str
    decision: Literal["waiting", "accepted", "rejected", "ask_seller"]
    label: str
    note: str
    automatic: str  # the automatic result at that moment, so the two can always be told apart


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status = "none"
    entries: Annotated[list[Entry], Field(max_length=MAX_ENTRIES)] = Field(default_factory=list)


class TooManyEntries(Exception):
    pass


class Reviews:
    def __init__(self, store: Store, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.store, self.now = store, now

    def get(self, workspace: str, doc_id: str) -> Review:
        return Review.model_validate(self.store.record(workspace, KIND, doc_id) or {})

    def statuses(self, workspace: str) -> dict[str, str]:
        return {doc_id: data.get("status", "none") for doc_id, data in self.store.records(workspace, KIND)}

    def add(self, workspace: str, doc_id: str, by: str, decision: str, note: str, automatic: str) -> Review:
        """One more entry. Earlier ones stay: a changed mind is a new line."""
        review = self.get(workspace, doc_id)
        if len(review.entries) >= MAX_ENTRIES:
            raise TooManyEntries
        entry = Entry(at=self.now().isoformat(timespec="seconds").replace("+00:00", "Z"), by=by, decision=decision, label=LABELS[decision], note=note, automatic=automatic)
        review = Review(status=decision, entries=[*review.entries, entry])
        self.store.save_records(workspace, KIND, [(doc_id, review.model_dump())])
        return review
