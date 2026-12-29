"""The addresses for organizations, reviews and the audit trail. Who may use them: `team.allowed` (checked before any of these
runs) and, for the organization itself, `administrator` below."""

import csv
import io
import json
import logging
import zipfile
from collections.abc import Callable
from hashlib import sha256
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from app import team
from app.audit import LABELS as ACTIONS
from app.audit import Trail
from app.db import Store
from app.export import neutralise
from app.forensics.fusion import LABELS as VERDICTS
from app.review import LABELS as DECISIONS
from app.review import DecisionIn, RequestIn, Review, Reviews, TooManyEntries

log = logging.getLogger("verix.team")
SPACE_COOKIE = "verix_space"
THIS_BROWSER = "This browser"


class SpaceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    space: Literal["organization", "personal"]


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accept: bool


def who(request: Request) -> str:
    """The name under which an action is recorded."""
    session = request.state.session
    return (session or {}).get("email") or THIS_BROWSER


def settle_space(request: Request, teams: team.Teams) -> None:
    """Which workspace this request works in, and in which role. Called for every request, before the endpoint."""
    session = request.state.session
    org = teams.of(session["email"]) if session and session.get("email") else None
    member = org.member(session["email"]) if org else None
    request.state.organization, request.state.member, request.state.role = org, member, None
    if member is not None and member.state == "active" and request.cookies.get(SPACE_COOKIE) != "personal":
        request.state.workspace, request.state.role = org.workspace, member.role


def owner_of(store: Store, workspace: str, doc_id: str) -> str | None:
    return (store.record(workspace, "submission", doc_id) or {}).get("by")


def visible(request: Request, store: Store) -> Callable[[str], bool]:
    """Which invoices of the workspace this person may see in a list."""
    if request.state.role != "employee":
        return lambda doc_id: True
    mine = {doc_id for doc_id, d in store.records(request.state.workspace, "submission") if d.get("by") == who(request)}
    return mine.__contains__


def register(app: FastAPI, store: Store, teams: team.Teams, trail: Trail, reviews: Reviews, load_report, render_report, secure) -> None:
    def member_of(request: Request) -> tuple[team.Organization, team.Member]:
        org, member = request.state.organization, request.state.member
        if org is None or member is None or member.state != "active":
            raise HTTPException(404, "You do not belong to an organization.")
        return org, member

    def administrator(request: Request) -> team.Organization:
        org, member = member_of(request)
        if member.role != "administrator":
            raise HTTPException(403, "Only an administrator can do this.")
        return org

    def attempt(work: Callable[[], team.Organization]) -> team.Organization:
        try:
            return work()
        except team.TeamError as exc:
            raise HTTPException(409, str(exc)) from exc

    def shown(request: Request, org: team.Organization | None = None) -> dict:
        session = request.state.session
        email = (session or {}).get("email")
        org = org or request.state.organization
        member = org.member(email) if org and email else None
        out = {"signed_in": session is not None, "email": email, "roles": team.ROLES, "space": "organization" if request.state.role else "personal", "organization": None}
        if org is not None and member is not None:
            out["organization"] = {
                "name": org.name, "role": member.role, "state": member.state, "invited_by": member.invited_by,
                # the list of people is for those who manage or review; an employee sees who the administrators are
                "members": [m.model_dump() for m in org.members if member.state == "active" and (member.role != "employee" or m.role == "administrator" or m is member)],
            }
        return out

    @app.get("/api/team")
    def get_team(request: Request) -> dict:
        return shown(request)

    @app.post("/api/team", status_code=201)
    def create_team(request: Request, body: team.OrganizationIn) -> dict:
        session = request.state.session
        if not session or not session.get("email"):
            raise HTTPException(401, "Sign in with Google first. An organization needs to know who its members are.")
        org = attempt(lambda: teams.create(body.name, session["email"]))
        trail.add(org.workspace, who(request), "organization_created", detail=org.name)
        return {**shown(request, org), "space": "organization"}

    @app.put("/api/team")
    def rename_team(request: Request, body: team.OrganizationIn) -> dict:
        org = attempt(lambda: teams.rename(administrator(request), body.name))
        trail.add(org.workspace, who(request), "organization_renamed", detail=org.name)
        return shown(request, org)

    @app.put("/api/team/space", status_code=204)
    def choose_space(request: Request, body: SpaceIn) -> Response:
        """Work in the organization's workspace or in the person's own. Being a member is checked on every request, not here."""
        response = Response(status_code=204)
        response.set_cookie(SPACE_COOKIE, body.space, max_age=31536000, path="/", httponly=True, samesite="lax", secure=secure(request))
        return response

    @app.post("/api/team/invitation")
    def answer_invitation(request: Request, body: AnswerIn) -> dict:
        email = (request.state.session or {}).get("email")
        if not email:
            raise HTTPException(401, "Sign in with Google first.")
        org = attempt(lambda: teams.answer(email, body.accept))
        trail.add(org.workspace, email, "member_joined" if body.accept else "member_declined")
        return shown(request, org) if body.accept else {**shown(request), "organization": None}

    @app.post("/api/team/members", status_code=201)
    def invite(request: Request, body: team.MemberIn) -> dict:
        org = administrator(request)
        org = attempt(lambda: teams.invite(org, body.email, body.role, who(request)))
        trail.add(org.workspace, who(request), "member_invited", detail=f"{body.email} as {team.ROLES[body.role]}")
        return shown(request, org)

    @app.put("/api/team/members/{email}")
    def change_role(request: Request, email: str, body: team.RoleIn) -> dict:
        org = administrator(request)
        org = attempt(lambda: teams.set_role(org, email, body.role))
        trail.add(org.workspace, who(request), "member_role_changed", detail=f"{email.lower()} is now {team.ROLES[body.role]}")
        return shown(request, org)

    @app.delete("/api/team/members/{email}")
    def remove_member(request: Request, email: str) -> dict:
        """An administrator removes somebody, or a person leaves."""
        org, member = member_of(request)
        if email.lower() != member.email:
            administrator(request)
        org = attempt(lambda: teams.remove(org, email))
        trail.add(org.workspace, who(request), "member_removed", detail=email.lower())
        return shown(request, org)

    # --- the review of one result

    def document(request: Request, doc_id: str):
        found = store.get(request.state.workspace, doc_id)
        if found is None:
            raise HTTPException(404, "Document not found.")
        return found

    def record(request: Request, doc_id: str, decision: str, note: str, action: str) -> Review:
        found = document(request, doc_id)
        automatic = VERDICTS[load_report(request.state.workspace, doc_id).verdict]  # 404 when there is no result to decide on
        try:
            review = reviews.add(request.state.workspace, doc_id, who(request), decision, note, automatic)
        except TooManyEntries as exc:
            raise HTTPException(409, "This invoice has the most review entries that can be kept.") from exc
        trail.add(request.state.workspace, who(request), action, document=doc_id, sha256=found.content_hash, detail=DECISIONS[decision])
        return review

    @app.get("/api/documents/{doc_id}/review")
    def get_review(request: Request, doc_id: str) -> dict:
        document(request, doc_id)
        may = request.state.role != "employee" and not (request.state.role == "reviewer" and owner_of(store, request.state.workspace, doc_id) == who(request))
        return {**reviews.get(request.state.workspace, doc_id).model_dump(), "may_decide": may, "labels": DECISIONS}

    @app.post("/api/documents/{doc_id}/review/request", status_code=201)
    def request_review(request: Request, doc_id: str, body: RequestIn) -> Review:
        return record(request, doc_id, "waiting", body.note, "review_requested")

    @app.post("/api/documents/{doc_id}/review", status_code=201)
    def decide(request: Request, doc_id: str, body: DecisionIn) -> Review:
        if request.state.role == "reviewer" and owner_of(store, request.state.workspace, doc_id) == who(request):
            raise HTTPException(403, "You sent this invoice yourself. Another reviewer or an administrator has to decide on it.")
        return record(request, doc_id, body.decision, body.note, "review_decided")

    # --- the audit trail

    def lines(workspace: str, only: str | None = None) -> list[dict]:
        names = {s.id: s.filename for s in store.list(workspace)}
        return [
            {k: line[k] for k in ("number", "at", "by", "action", "document", "sha256", "detail")}
            | {"label": ACTIONS.get(line["action"], line["action"]), "filename": names.get(line["document"])}
            for line in reversed(trail.lines(workspace)) if only is None or line["document"] == only
        ]

    @app.get("/api/audit")
    def get_audit(request: Request, format: Literal["json", "csv"] = "json") -> Response:
        workspace = request.state.workspace
        rows = lines(workspace)
        if format == "json":
            return Response(json.dumps({"intact": trail.intact(workspace), "total": len(rows), "lines": rows[:500]}), media_type="application/json")
        out = io.StringIO()
        write = csv.writer(out)
        write.writerow(["Number", "Time (UTC)", "Who", "Action", "Detail", "Invoice", "File fingerprint (SHA-256)"])
        for r in rows:
            write.writerow([neutralise(str(v)) for v in (r["number"], r["at"], r["by"], r["label"], r["detail"], r["filename"] or r["document"] or "", r["sha256"] or "")])
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="verix-audit-trail.csv"'})

    @app.get("/api/documents/{doc_id}/audit")
    def get_document_audit(request: Request, doc_id: str) -> list[dict]:
        document(request, doc_id)
        return lines(request.state.workspace, doc_id)

    @app.get("/api/documents/{doc_id}/authenticity/evidence-pack")
    def evidence_pack(request: Request, doc_id: str) -> Response:
        """Everything the result rests on, in one ZIP file, with the fingerprint of every file in it."""
        workspace = request.state.workspace
        found = document(request, doc_id)
        report = load_report(workspace, doc_id)
        body, pictures = render_report(workspace, found, report)
        files = {
            "report.pdf": body, "result.json": report.model_dump_json(indent=2).encode(), "read-values.json": found.model_dump_json(indent=2).encode(),
            "review.json": reviews.get(workspace, doc_id).model_dump_json(indent=2).encode(), **{f"evidence-{name}.jpg": raw for name, raw in pictures.items()},
        }
        page = store.image_bytes(workspace, doc_id)
        if page:
            files["page.png"] = page
        if request.state.role != "employee":
            files["audit-trail.json"] = json.dumps(lines(workspace, doc_id), indent=2).encode()
        files["SHA256SUMS.txt"] = "".join(f"{sha256(raw).hexdigest()}  {name}\n" for name, raw in files.items()).encode()
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
            for name, raw in files.items():
                pack.writestr(name, raw)
        trail.add(workspace, who(request), "evidence_exported", document=doc_id, sha256=found.content_hash)
        return Response(out.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="verix-evidence-{doc_id[:8]}.zip"'})
