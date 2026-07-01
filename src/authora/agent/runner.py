"""Runner: build the scope, route it, act, and audit.

On the ``auto`` route the agent either (a) assembles a complete, cited packet and
opens a **clinician attestation** task — the non-skippable gate; the agent never
asserts medical necessity — or (b) drafts an evidence-cited **appeal** of a payer
denial. On ``hitl`` it opens a **staff task** (missing evidence / low confidence /
weak-grounds denial). Every criterion's MET status is persisted with its citation
join row, and every outcome writes a hash-chained audit row.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from authora.adapters import build_adapters
from authora.agent.context import RequestContext
from authora.agent.loop import build_auth_scope
from authora.contracts.auth_scope import AuthScope
from authora.models.auth import (
    Appeal,
    Attestation,
    AuthCriterion,
    AuthCriterionEvidence,
    AuthRequest,
)
from authora.models.enums import AuthStatus, CriterionStatus, DecisionAction, ReviewStatus
from authora.models.policy import PolicyDefinition, PolicyVersion
from authora.models.review import ReviewTask
from authora.models.user import User
from authora.policy.engine import evaluate_routing
from authora.services.audit import write_audit

# Default routing used when a tenant has no PolicyDefinition yet. Mirrors
# policies/routing.yaml. First match wins; an empty `when` is the default.
DEFAULT_RULES: list[dict] = [
    {
        "id": "denial-overturnable",
        "when": {"has_denial": True, "overturn_likely": True},
        "route": "auto",
        "reason": "payer denial with charted grounds — draft evidence-cited appeal",
    },
    {
        "id": "denial-weak",
        "when": {"has_denial": True},
        "route": "hitl",
        "reason": "payer denial, weak overturn odds — staff decides",
    },
    {
        "id": "low-confidence",
        "when": {"confidence_below": 0.6},
        "route": "hitl",
        "reason": "low confidence (sparse chart) — staff review",
    },
    {
        "id": "incomplete-packet",
        "when": {"complete": False},
        "route": "hitl",
        "reason": "missing required evidence — staff task",
    },
    {
        "id": "ready-to-attest",
        "when": {"complete": True},
        "route": "auto",
        "reason": "all criteria met + cited — queue for clinician attestation",
    },
    {"id": "default-review", "when": {}, "route": "hitl", "reason": "needs human review"},
]


@dataclass
class ResolveResult:
    scope: AuthScope
    route: str
    matched_rule_id: str
    reason: str
    outcome: str
    refs: dict = field(default_factory=dict)


def _load_rules(session: Session, tenant_id: uuid.UUID) -> list[dict]:
    pd = session.scalars(select(PolicyDefinition).where(PolicyDefinition.tenant_id == tenant_id)).first()
    if pd is None:
        return DEFAULT_RULES
    pv = session.scalars(
        select(PolicyVersion).where(PolicyVersion.policy_id == pd.id, PolicyVersion.version == pd.active_version)
    ).first()
    return pv.rules if pv and pv.rules else DEFAULT_RULES


def _persist_criteria(session: Session, request_id: uuid.UUID, scope: AuthScope) -> None:
    for ce in scope.criteria:
        ac = AuthCriterion(
            auth_request_id=request_id,
            idx=ce.idx,
            text=ce.text,
            ctype=ce.ctype.value,
            group=ce.group,
            status=ce.status.value,
            rationale=ce.rationale,
        )
        session.add(ac)
        session.flush()
        # The citation join — the guardrail made durable.
        if ce.status == CriterionStatus.MET:
            for cite in ce.evidence:
                session.add(
                    AuthCriterionEvidence(
                        auth_criterion_id=ac.id,
                        clinical_evidence_id=uuid.UUID(cite.evidence_id),
                        locator=cite.locator,
                        quote=cite.quote,
                    )
                )


def resolve_request(session: Session, request_id: uuid.UUID) -> ResolveResult:
    ctx = RequestContext.load(session, request_id)
    scope, facts = build_auth_scope(ctx)
    rules = _load_rules(session, ctx.tenant_id)
    decision = evaluate_routing(rules, facts)

    adapters = build_adapters(ctx.settings)
    refs: dict = {}

    req: AuthRequest = ctx.request
    _persist_criteria(session, req.id, scope)

    clinician = session.scalars(select(User).where(User.tenant_id == ctx.tenant_id)).first()

    if scope.decision_action == DecisionAction.ATTEST:
        packet_ref = adapters.ehr.fetch_bundle(scope.patient_ref)
        session.add(
            Attestation(
                auth_request_id=req.id,
                clinician_id=clinician.id if clinician else None,
                attested=False,
                statement="Awaiting clinician attestation of medical necessity.",
            )
        )
        refs["packet"] = packet_ref
        refs["notify"] = adapters.notify.send("clinician", "Prior-auth packet ready for attestation.")
        outcome = AuthStatus.READY.value
    elif scope.decision_action == DecisionAction.APPEAL:
        appeal = scope.appeal
        session.add(
            Appeal(
                auth_request_id=req.id,
                failed_criterion_idx=appeal.failed_criterion_idx if appeal else None,
                failed_criterion_text=appeal.failed_criterion_text if appeal else "",
                narrative_md=appeal.narrative_md if appeal else "",
                citations=[c.model_dump(mode="json") for c in appeal.citations] if appeal else [],
                status="drafted",
            )
        )
        session.add(
            Attestation(
                auth_request_id=req.id,
                clinician_id=clinician.id if clinician else None,
                attested=False,
                statement="Appeal drafted — awaiting clinician attestation before submission.",
            )
        )
        refs["notify"] = adapters.notify.send("clinician", "Appeal drafted for denied prior-auth.")
        outcome = AuthStatus.APPEAL.value
    else:  # STAFF
        kind = "low_conf" if scope.confidence < ctx.settings.auto_min_confidence else "staff"
        if scope.payer_decision.value == "denied":
            kind = "denial"
        session.add(ReviewTask(request_id=req.id, kind=kind, status=ReviewStatus.OPEN.value, reason=decision.reason))
        refs["notify"] = adapters.notify.send("staff", decision.reason)
        outcome = AuthStatus.STAFF.value

    scope.escalation_reason = decision.reason if decision.route == "hitl" else None
    req.status = outcome
    req.predicted_band = scope.predicted_band.value
    req.predicted_prob = scope.predicted_prob
    req.confidence = scope.confidence
    req.complete = scope.complete
    req.escalation_reason = scope.escalation_reason
    req.scope_json = scope.model_dump_json_safe()

    write_audit(
        session,
        tenant_id=ctx.tenant_id,
        case_id=req.id,
        action=f"auth.{decision.route}",
        actor="agent",
        after={
            "cpt": scope.cpt,
            "payer": scope.payer,
            "complete": scope.complete,
            "required": f"{scope.required_met}/{scope.required_total}",
            "band": scope.predicted_band.value,
            "approval_prob": scope.predicted_prob,
            "overturn_prob": scope.overturn_prob,
            "action": scope.decision_action.value,
            "route": decision.route,
            "rule": decision.matched_rule_id,
            "outcome": outcome,
            "refs": refs,
        },
        meta={"reason": decision.reason, "policy_ref": scope.policy_ref},
    )
    session.flush()
    return ResolveResult(
        scope=scope,
        route=decision.route,
        matched_rule_id=decision.matched_rule_id,
        reason=decision.reason,
        outcome=outcome,
        refs=refs,
    )
