"""Organizations: one shared workspace for the people of a company, with three roles.

- Administrator: everything, and who belongs to the organization.
- Reviewer: sends invoices, sees every invoice of the organization and decides on the results.
- Employee: sends invoices, sees only his or her own, and can ask for a review.

A person is known by the verified e-mail address of the Google sign-in. An invitation counts only once that person accepts it, so
nobody can pull another person's uploads into an organization. `allowed` is the single place that says what a role may do: what is
not listed there is refused, so a new endpoint is closed to everybody but administrators until somebody opens it.
"""

import hashlib
import re
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.db import Store

Role = Literal["administrator", "reviewer", "employee"]
ROLES: dict[str, str] = {"administrator": "Administrator", "reviewer": "Reviewer", "employee": "Employee"}
MAX_MEMBERS = 100
INDEX = hashlib.sha256(b"organizations:index").hexdigest()  # a workspace nobody can have: every key is the hash of something else
KIND, ONLY = "organization", "0" * 32
CACHE_SECONDS = 15  # how long a removed person can still work on another server process; on this one it is at once
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class OrganizationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name


class MemberIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    role: Role


class RoleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


class TeamError(Exception):
    """str(exc) is what the person is told."""


class Member(BaseModel):
    email: str
    role: Role
    state: Literal["invited", "active"]
    since: str
    invited_by: str


class Organization(BaseModel):
    id: str
    name: str
    created_at: str
    members: list[Member]

    @property
    def workspace(self) -> str:
        return workspace_of(self.id)

    def member(self, email: str) -> Member | None:
        return next((m for m in self.members if m.email == email.lower()), None)


def workspace_of(org_id: str) -> str:
    return hashlib.sha256(f"organization:{org_id}".encode()).hexdigest()


def _key(email: str) -> str:
    return hashlib.sha256(f"member:{email.lower()}".encode()).hexdigest()[:32]


class Teams:
    def __init__(self, store: Store, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc), clock: Callable[[], float] = time.monotonic):
        self.store, self.now, self.clock = store, now, clock
        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, Organization | None]] = {}

    def _stamp(self) -> str:
        return self.now().isoformat(timespec="seconds").replace("+00:00", "Z")

    def _load(self, org_id: str) -> Organization | None:
        data = self.store.record(workspace_of(org_id), KIND, ONLY)
        return Organization.model_validate(data) if data else None

    def _save(self, org: Organization) -> None:
        self.store.save_records(org.workspace, KIND, [(ONLY, org.model_dump())])
        self._cache.clear()

    def of(self, email: str | None) -> Organization | None:
        """The organization this person belongs to or is invited to."""
        if not email:
            return None
        held = self._cache.get(email)
        if held and self.clock() - held[0] < CACHE_SECONDS:
            return held[1]
        pointer = self.store.record(INDEX, "member", _key(email))
        org = self._load(pointer["organization"]) if pointer else None
        if org is not None and org.member(email) is None:  # the index is only a pointer: the organization's own list decides
            org = None
        self._cache[email] = (self.clock(), org)
        return org

    def _point(self, email: str, org_id: str) -> None:
        self.store.save_records(INDEX, "member", [(_key(email), {"organization": org_id})])

    def create(self, name: str, email: str) -> Organization:
        with self._lock:
            if self.of(email) is not None:
                raise TeamError("You already belong to an organization or have an invitation to one.")
            stamp = self._stamp()
            org = Organization(id=uuid.uuid4().hex, name=name, created_at=stamp, members=[
                Member(email=email.lower(), role="administrator", state="active", since=stamp, invited_by=email.lower())])
            self._save(org)
            self._point(email, org.id)
            self._cache.clear()
            return org

    def rename(self, org: Organization, name: str) -> Organization:
        with self._lock:
            org = self._fresh(org)
            org.name = name
            self._save(org)
            return org

    def _fresh(self, org: Organization) -> Organization:
        current = self._load(org.id)
        if current is None:
            raise TeamError("This organization no longer exists.")
        return current

    def invite(self, org: Organization, email: str, role: Role, by: str) -> Organization:
        with self._lock:
            org = self._fresh(org)
            if org.member(email):
                raise TeamError("This person is already in the list.")
            if len(org.members) >= MAX_MEMBERS:
                raise TeamError(f"An organization can have at most {MAX_MEMBERS} people.")
            if self.of(email) is not None:
                raise TeamError("This person cannot be invited: the address already belongs to another organization.")
            org.members.append(Member(email=email.lower(), role=role, state="invited", since=self._stamp(), invited_by=by))
            self._save(org)
            self._point(email, org.id)
            return org

    def answer(self, email: str, accept: bool) -> Organization:
        with self._lock:
            org = self.of(email)
            member = (org := self._fresh(org)).member(email) if org else None
            if org is None or member is None or member.state != "invited":
                raise TeamError("There is no open invitation for you.")
            if accept:
                member.state, member.since = "active", self._stamp()
            else:
                org.members.remove(member)
                self.store.delete_record(INDEX, "member", _key(email))
            self._save(org)
            return org

    def _needs_an_administrator(self, org: Organization, without: Member) -> None:
        if without.role == "administrator" and not any(m is not without and m.role == "administrator" and m.state == "active" for m in org.members):
            raise TeamError("The organization needs at least one administrator.")

    def set_role(self, org: Organization, email: str, role: Role) -> Organization:
        with self._lock:
            org = self._fresh(org)
            member = org.member(email)
            if member is None:
                raise TeamError("This person is not in the list.")
            if role != "administrator":
                self._needs_an_administrator(org, member)
            member.role = role
            self._save(org)
            return org

    def remove(self, org: Organization, email: str) -> Organization:
        with self._lock:
            org = self._fresh(org)
            member = org.member(email)
            if member is None:
                raise TeamError("This person is not in the list.")
            self._needs_an_administrator(org, member)
            org.members.remove(member)
            self.store.delete_record(INDEX, "member", _key(email))
            self._save(org)
            return org


_DOC = r"/api/documents/([0-9a-f]{32})"
_OPEN = re.compile(r"/api/(?:health|session(?:/.*)?|status)")
# (method, path, who): "own" = an employee, for an invoice he or she sent.
_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = tuple((m, re.compile(p), who) for m, p, who in (
    ("GET", r"/api/team", "all"),
    ("POST", r"/api/team", "all"),
    ("PUT", r"/api/team/space", "all"),
    ("POST", r"/api/team/invitation", "all"),
    ("DELETE", r"/api/team/members/[^/]+", "all"),  # to leave; the endpoint refuses anybody else's name
    ("GET", r"/api/samples", "all"),
    ("POST", r"/api/samples/[\w-]+", "all"),
    ("POST", r"/api/documents", "all"),
    ("GET", r"/api/documents", "all"),  # an employee's list is cut to the own invoices by the endpoint
    ("GET", r"/api/authenticity", "all"),  # so is this one
    ("GET", _DOC, "own"),
    ("GET", _DOC + r"/(?:image|export|authenticity|authenticity/report|authenticity/evidence-pack|evidence/\w+|review)", "own"),
    ("POST", _DOC + r"/review/request", "own"),
    ("POST", _DOC + r"/review", "reviewer"),
    ("GET", _DOC + r"/audit", "reviewer"),
    ("GET", r"/api/stats", "reviewer"),
    ("GET", r"/api/export", "reviewer"),
    ("GET", r"/api/audit", "reviewer"),
    ("POST", r"/api/gst/ask", "all"),
))


def allowed(role: str, method: str, path: str, owns: Callable[[str], bool]) -> bool:
    """May this role do this? `owns` says whether the person sent the invoice with that id."""
    if not path.startswith("/api/") or _OPEN.fullmatch(path) or role == "administrator":
        return True
    method = "GET" if method == "HEAD" else method
    for verb, pattern, who in _RULES:
        if verb == method and (match := pattern.fullmatch(path)):
            if role == "reviewer":
                return True
            return role == "employee" and (who == "all" or (who == "own" and owns(match[1])))
    return False
