"""Approval prediction, packet assembly, and appeal drafting — pure functions.

Kept deterministic and free of I/O so the backtest is exact. ``predict_approval``
turns the cited criteria coverage into a calibrated-ish band; ``assemble_packet``
lists what goes in the submission and what is still missing; ``draft_appeal``
writes an evidence-cited rebuttal of a specific denied criterion.
"""

from __future__ import annotations

from authora.contracts.auth_scope import AppealDraft, AuthScope, Citation, CriterionEval
from authora.models.enums import ApprovalBand, CriterionStatus


def predict_approval(scope: AuthScope) -> tuple[ApprovalBand, float]:
    """Map required-criteria coverage to an approval band + probability.

    Probability is anchored at the policy's covered fraction; the band is the
    business-facing bucket the console and routing use.
    """

    coverage = scope.completeness
    prob = round(0.10 + 0.85 * coverage, 2)
    if coverage >= 0.999:
        band = ApprovalBand.HIGH
    elif coverage >= 0.5:
        band = ApprovalBand.MEDIUM
    else:
        band = ApprovalBand.LOW
    return band, prob


def compute_confidence(criteria: list[CriterionEval]) -> float:
    """Confidence = fraction of criteria we could judge (not ``unknown``)."""

    if not criteria:
        return 0.0
    judged = sum(1 for c in criteria if c.status != CriterionStatus.UNKNOWN)
    return round(judged / len(criteria), 2)


def assemble_packet(scope: AuthScope) -> tuple[list[str], list[str]]:
    """Return ``(packet_items, missing_items)`` for the submission."""

    packet: list[str] = []
    missing: list[str] = []
    for c in scope.criteria:
        if c.is_met and c.evidence:
            cite = c.evidence[0]
            packet.append(f"{c.text} — cited: {cite.locator}")
        elif c.status == CriterionStatus.UNMET:
            missing.append(f"{c.text} (no qualifying record found)")
        elif c.status == CriterionStatus.UNKNOWN:
            missing.append(f"{c.text} (no records on file to judge)")
    return packet, missing


def draft_appeal(scope: AuthScope, denied_idx: int, rationale: str) -> AppealDraft:
    """Draft an evidence-cited appeal targeting the payer's denied criterion."""

    target: CriterionEval | None = next((c for c in scope.criteria if c.idx == denied_idx), None)
    citations: list[Citation] = list(target.evidence) if target else []
    text = target.text if target else "the cited medical-necessity criterion"

    lines = [
        f"## Appeal — {scope.cpt} ({scope.payer})",
        "",
        f"We respectfully appeal the denial (reason: {rationale}). The denied "
        f"criterion — **{text}** — is in fact satisfied by the documentation below.",
        "",
        "### Supporting evidence",
    ]
    if citations:
        for cite in citations:
            lines.append(f"- *{cite.locator}*: “{cite.quote}”")
    else:
        lines.append("- (no bound citation — escalate to clinician before submission)")
    lines += [
        "",
        "The record demonstrates the criterion was met at the time of the request. "
        "We request the prior authorization be approved.",
    ]
    return AppealDraft(
        failed_criterion_idx=denied_idx,
        failed_criterion_text=text,
        narrative_md="\n".join(lines),
        citations=citations,
    )
