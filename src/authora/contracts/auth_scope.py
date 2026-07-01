"""`AuthScope` — the single typed artifact the agent produces per request.

The loop assembles it; the policy engine routes on it; the console renders it;
the eval harness scores it. The hard guardrail lives in the type: a criterion is
``met`` only if its ``evidence`` list is non-empty (at least one bound citation),
and ``reflect`` strips any ``met`` that lost its citation.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from authora.models.enums import (
    ApprovalBand,
    CriterionStatus,
    CriterionType,
    DecisionAction,
    PayerDecision,
    Specialty,
)


class Citation(BaseModel):
    evidence_id: str
    kind: str
    locator: str
    quote: str


class CriterionEval(BaseModel):
    idx: int
    text: str
    ctype: CriterionType = CriterionType.REQUIRED
    group: str | None = None
    status: CriterionStatus = CriterionStatus.UNKNOWN
    rationale: str = ""
    evidence: list[Citation] = Field(default_factory=list)

    @property
    def is_met(self) -> bool:
        return self.status == CriterionStatus.MET


class AppealDraft(BaseModel):
    failed_criterion_idx: int | None = None
    failed_criterion_text: str = ""
    narrative_md: str = ""
    citations: list[Citation] = Field(default_factory=list)


class AuthScope(BaseModel):
    request_id: str
    patient_ref: str = ""
    specialty: Specialty = Specialty.OTHER
    cpt: str = ""
    payer: str = ""
    plan: str | None = None
    policy_ref: str | None = None
    dx_codes: list[str] = Field(default_factory=list)
    criteria: list[CriterionEval] = Field(default_factory=list)
    missing_items: list[str] = Field(default_factory=list)
    packet_items: list[str] = Field(default_factory=list)
    complete: bool = False
    predicted_band: ApprovalBand = ApprovalBand.LOW
    predicted_prob: float = 0.0
    confidence: float = 0.0
    policy_confidence: float = 0.0
    judged_fraction: float = 0.0
    payer_prior: float = 0.0
    payer_decision: PayerDecision = PayerDecision.NONE
    overturn_likely: bool = False
    overturn_prob: float = 0.0
    appeal: AppealDraft | None = None
    decision_action: DecisionAction = DecisionAction.STAFF
    cover_note: str = ""
    escalation_reason: str | None = None

    # ---- derived helpers ----

    @property
    def required_total(self) -> int:
        """Required 'slots': each REQUIRED criterion, plus one per ONE_OF group."""

        groups = {c.group for c in self.criteria if c.ctype == CriterionType.ONE_OF and c.group}
        singles = sum(1 for c in self.criteria if c.ctype != CriterionType.ONE_OF)
        return singles + len(groups)

    @property
    def required_met(self) -> int:
        groups_met = {c.group for c in self.criteria if c.ctype == CriterionType.ONE_OF and c.group and c.is_met}
        singles_met = sum(1 for c in self.criteria if c.ctype != CriterionType.ONE_OF and c.is_met)
        return singles_met + len(groups_met)

    @property
    def completeness(self) -> float:
        return round(self.required_met / self.required_total, 4) if self.required_total else 0.0

    def model_dump_json_safe(self) -> dict:
        return self.model_dump(mode="json")

    def routing_facts(self) -> dict:
        """Flat fact dict the (generic) policy engine matches rules against."""

        return {
            "action": self.decision_action.value,
            "band": self.predicted_band.value,
            "complete": self.complete,
            "has_denial": self.payer_decision == PayerDecision.DENIED,
            "overturn_likely": self.overturn_likely,
            "confidence": self.confidence,
            "policy_confidence": self.policy_confidence,
            "judged_fraction": self.judged_fraction,
        }
