"""Agent steps: retrieve_policy → decompose → find_evidence → judge → reflect →
predict → assemble.

Each step is a pure function over the RequestContext (and the loaded policy),
returning a typed fragment of the AuthScope. The judging is deterministic and
inspectable; the hard guardrail is enforced in ``step_judge`` + ``step_reflect``:
a criterion reaches ``met`` *only* with a bound citation, and reflect deletes any
``met`` that lost its evidence. The agent never asserts medical necessity.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from authora.agent.context import RequestContext
from authora.contracts.auth_scope import AuthScope, CriterionEval
from authora.models.auth import PayerPolicy, PolicyCriterion
from authora.models.enums import (
    CriterionStatus,
    CriterionType,
    DecisionAction,
    PayerDecision,
)
from authora.providers.select import select_policy
from authora.retrieval.retriever import find_evidence

# ---- step 1: retrieve the governing policy ---------------------------------


def step_retrieve_policy(ctx: RequestContext) -> tuple[PayerPolicy | None, float]:
    payer = (ctx.patient.payer if ctx.patient else "") or ""
    return select_policy(
        ctx.session,
        ctx.tenant_id,
        payer=payer,
        cpt_code=ctx.request.requested_cpt,
        free_text=" ".join(ctx.request.dx_codes or []),
    )


# ---- step 2: decompose the policy into checkable criteria -------------------


def step_decompose(session: Session, policy: PayerPolicy) -> list[PolicyCriterion]:
    return list(
        session.scalars(
            select(PolicyCriterion).where(PolicyCriterion.policy_id == policy.id).order_by(PolicyCriterion.idx)
        )
    )


# ---- steps 3+4: find evidence, then judge (met/unmet/unknown) ---------------


def step_judge(ctx: RequestContext, criteria: list[PolicyCriterion]) -> list[CriterionEval]:
    patient_id = ctx.request.patient_id
    evals: list[CriterionEval] = []
    for pc in criteria:
        citation, kind_present = find_evidence(
            ctx.session,
            ctx.tenant_id,
            patient_id,
            evidence_kind=pc.evidence_kind,
            keywords=pc.keywords or [],
        )
        ce = CriterionEval(
            idx=pc.idx,
            text=pc.text,
            ctype=CriterionType(pc.ctype),
            group=pc.group,
        )
        if citation is not None:
            ce.status = CriterionStatus.MET
            ce.evidence = [citation]
            ce.rationale = f"Satisfied by {citation.locator}."
        elif kind_present:
            ce.status = CriterionStatus.UNMET
            ce.rationale = f"No qualifying {pc.evidence_kind} record found for this criterion."
        else:
            ce.status = CriterionStatus.UNKNOWN
            ce.rationale = f"No {pc.evidence_kind} records on file to judge this criterion."
        evals.append(ce)
    return evals


# ---- step 5: reflect — strip any uncited 'met' (the citation guardrail) ------


def step_reflect(evals: list[CriterionEval]) -> list[CriterionEval]:
    for ce in evals:
        if ce.status == CriterionStatus.MET and not ce.evidence:
            ce.status = CriterionStatus.UNKNOWN
            ce.rationale = "Downgraded: marked met without a bound citation (guardrail)."
    return evals


# ---- completeness: all required + every one_of group satisfied --------------


def is_complete(scope: AuthScope) -> bool:
    return scope.required_total > 0 and scope.required_met == scope.required_total


# ---- step 6 + decision: predict band, then choose the action ----------------


def decide_action(
    *,
    complete: bool,
    confidence: float,
    payer_decision: PayerDecision,
    overturn_likely: bool,
    min_conf: float,
) -> DecisionAction:
    if payer_decision == PayerDecision.DENIED and overturn_likely:
        return DecisionAction.APPEAL
    if payer_decision == PayerDecision.DENIED:
        return DecisionAction.STAFF  # weak grounds — human decides whether to appeal
    if confidence < min_conf:
        return DecisionAction.STAFF
    if not complete:
        return DecisionAction.STAFF
    return DecisionAction.ATTEST
