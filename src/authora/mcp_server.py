"""Authora over the Model Context Protocol — read-only prior-auth tools for a host.

Exposes the packet-assembly engine as MCP tools so another agent (or an MCP-aware
IDE) can pull a request's full reasoning scope, inspect a payer policy, search a
patient's de-identified chart, or fetch a drafted appeal — without touching the
database or re-implementing the loop. It is deliberately **read-only**: nothing here
attests medical necessity, files an appeal, or mutates a decision. Attestation stays
a clinician action in the console.

Optional — requires the ``[mcp]`` extra (``pip install -e '.[mcp]'``). Nothing in the
core demo / eval / console path imports this module, so the base install, tests, and
CI never depend on the MCP package.
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from authora.agent.context import RequestContext
from authora.agent.loop import build_auth_scope
from authora.db.session import session_scope
from authora.models.auth import Appeal, AuthRequest, ClinicalEvidence, Patient, PayerPolicy, PolicyCriterion

mcp = FastMCP("authora")


def _find_request(session, spec_key: str) -> AuthRequest | None:
    return session.scalars(select(AuthRequest).where(AuthRequest.spec_key == spec_key)).first()


@mcp.tool()
def list_requests() -> list[dict]:
    """List every prior-auth request with its status, band, action, and approval probability."""

    with session_scope() as s:
        rows = []
        for r in s.scalars(select(AuthRequest).order_by(AuthRequest.spec_key)):
            sc = r.scope_json or {}
            rows.append(
                {
                    "spec_key": r.spec_key,
                    "cpt": r.requested_cpt,
                    "status": r.status,
                    "band": r.predicted_band,
                    "approval_prob": r.predicted_prob,
                    "action": sc.get("decision_action"),
                    "complete": r.complete,
                }
            )
        return rows


@mcp.tool()
def get_request(spec_key: str) -> dict:
    """Return the full AuthScope (criteria, citations, band, probability, appeal) for one request.

    Recomputed from the agent loop so the trace is always consistent with the
    current policy + scoring — never a stale snapshot.
    """

    with session_scope() as s:
        req = _find_request(s, spec_key)
        if req is None:
            return {"error": f"request {spec_key} not found"}
        scope, facts = build_auth_scope(RequestContext.load(s, req.id))
        out = scope.model_dump_json_safe()
        out["routing_facts"] = facts
        return out


@mcp.tool()
def get_policy(payer: str, cpt: str) -> dict:
    """Return a payer's medical-necessity policy for a CPT, decomposed into criteria."""

    with session_scope() as s:
        pol = s.scalars(select(PayerPolicy).where(PayerPolicy.payer == payer, PayerPolicy.cpt_code == cpt)).first()
        if pol is None:
            return {"error": f"no policy for {payer}/{cpt}"}
        crits = s.scalars(
            select(PolicyCriterion).where(PolicyCriterion.policy_id == pol.id).order_by(PolicyCriterion.idx)
        )
        return {
            "payer": pol.payer,
            "cpt": pol.cpt_code,
            "policy_ref": pol.policy_ref,
            "title": pol.title,
            "approval_prior": pol.approval_prior,
            "criteria": [
                {"idx": c.idx, "text": c.text, "ctype": c.ctype, "group": c.group, "evidence_kind": c.evidence_kind}
                for c in crits
            ],
        }


@mcp.tool()
def search_evidence(patient_ref: str, kind: str | None = None) -> list[dict]:
    """Search a patient's de-identified clinical evidence, optionally filtered by kind."""

    with session_scope() as s:
        pat = s.scalars(select(Patient).where(Patient.ref == patient_ref)).first()
        if pat is None:
            return []
        q = select(ClinicalEvidence).where(ClinicalEvidence.patient_id == pat.id)
        rows = []
        for e in s.scalars(q):
            if kind and e.kind != kind:
                continue
            rows.append(
                {
                    "kind": e.kind,
                    "locator": e.locator,
                    "text": e.text,
                    "occurred_on": e.occurred_on.isoformat() if e.occurred_on else None,
                }
            )
        return rows


@mcp.tool()
def get_appeal(spec_key: str) -> dict:
    """Return the drafted, evidence-cited appeal for a denied request (if any)."""

    with session_scope() as s:
        req = _find_request(s, spec_key)
        if req is None:
            return {"error": f"request {spec_key} not found"}
        ap = s.scalars(select(Appeal).where(Appeal.auth_request_id == req.id)).first()
        if ap is None:
            return {"error": f"no appeal for {spec_key} (only overturnable denials draft one)"}
        return {
            "spec_key": spec_key,
            "failed_criterion_idx": ap.failed_criterion_idx,
            "failed_criterion_text": ap.failed_criterion_text,
            "narrative_md": ap.narrative_md,
            "citations": ap.citations,
            "status": ap.status,
        }


if __name__ == "__main__":
    mcp.run()
