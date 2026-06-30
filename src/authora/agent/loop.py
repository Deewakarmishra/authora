"""The agent loop: walk the steps, assemble an AuthScope. Pure (reads only).

retrieve_policy → decompose → judge (find_evidence + met/unmet/unknown) →
reflect (strip uncited 'met') → predict (band + confidence) → assemble (packet +
missing) → decide (attest / staff / appeal). Denials drive the appeal branch.
"""

from __future__ import annotations

from sqlalchemy import select

from authora.agent.context import RequestContext
from authora.agent.steps import (
    decide_action,
    is_complete,
    step_decompose,
    step_judge,
    step_reflect,
    step_retrieve_policy,
)
from authora.contracts.auth_scope import AuthScope
from authora.criteria import (
    assemble_packet,
    compute_confidence,
    draft_appeal,
    predict_approval,
)
from authora.models.auth import AuthDecision
from authora.models.enums import ApprovalBand, DecisionAction, PayerDecision, Specialty


def _cover_note(scope: AuthScope) -> str:
    if scope.decision_action == DecisionAction.ATTEST:
        return (
            f"Prior-auth packet for {scope.cpt} ({scope.payer}) is complete: "
            f"{scope.required_met}/{scope.required_total} criteria met and cited. "
            f"Predicted approval: {scope.predicted_band.value}. Pending clinician attestation."
        )
    if scope.decision_action == DecisionAction.APPEAL:
        return (
            f"Payer denied {scope.cpt} ({scope.payer}); the denied criterion is supported by the chart. "
            f"Evidence-cited appeal drafted — pending clinician attestation before submission."
        )
    return (
        f"Prior-auth packet for {scope.cpt} ({scope.payer}) is not yet submittable: "
        f"{len(scope.missing_items)} item(s) outstanding. Routed to staff."
    )


def _payer_decision(ctx: RequestContext) -> AuthDecision | None:
    return ctx.session.scalars(select(AuthDecision).where(AuthDecision.auth_request_id == ctx.request.id)).first()


def build_auth_scope(ctx: RequestContext) -> tuple[AuthScope, dict]:
    """Run the agent loop and return ``(scope, routing_facts)``."""

    policy, policy_conf = step_retrieve_policy(ctx)
    patient = ctx.patient

    scope = AuthScope(
        request_id=str(ctx.request.id),
        patient_ref=patient.ref if patient else "",
        cpt=ctx.request.requested_cpt,
        payer=(patient.payer if patient else "") or "",
        plan=(patient.plan if patient else None),
        dx_codes=ctx.request.dx_codes or [],
    )

    if policy is not None:
        scope.specialty = Specialty(policy.specialty)
        scope.policy_ref = policy.policy_ref
        criteria = step_decompose(ctx.session, policy)
        evals = step_reflect(step_judge(ctx, criteria))
        scope.criteria = evals

    scope.complete = is_complete(scope)
    scope.confidence = round(policy_conf * compute_confidence(scope.criteria), 2) if scope.criteria else 0.0
    band, prob = predict_approval(scope)
    scope.predicted_band = band if scope.criteria else ApprovalBand.LOW
    scope.predicted_prob = prob if scope.criteria else 0.0

    # Payer decision (planted) drives the appeal branch.
    decision = _payer_decision(ctx)
    overturn_likely = False
    if decision is not None and decision.decision == PayerDecision.DENIED.value:
        scope.payer_decision = PayerDecision.DENIED
        denied_idx = decision.denied_criterion_idx
        target = next((c for c in scope.criteria if c.idx == denied_idx), None)
        # Overturn is likely when the denied criterion is, in fact, met + cited.
        overturn_likely = bool(target and target.is_met and target.evidence)
        scope.overturn_likely = overturn_likely
        if denied_idx is not None and overturn_likely:
            scope.appeal = draft_appeal(
                scope, denied_idx, decision.rationale or decision.denial_reason_code or "denial"
            )

    packet, missing = assemble_packet(scope)
    scope.packet_items = packet
    scope.missing_items = missing

    action = decide_action(
        complete=scope.complete,
        confidence=scope.confidence,
        payer_decision=scope.payer_decision,
        overturn_likely=overturn_likely,
        min_conf=ctx.settings.auto_min_confidence,
    )
    scope.decision_action = action
    scope.cover_note = _cover_note(scope)
    return scope, scope.routing_facts()
