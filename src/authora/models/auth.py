"""Prior-authorization data model.

The flow: a **payer policy** (per CPT) decomposes into ordered **policy criteria**;
a de-identified **patient** carries **clinical evidence** (notes, labs, imaging,
meds); an **auth request** is judged criterion-by-criterion into **auth criteria**,
each MET status backed by an **auth criterion evidence** citation (locator + quote).
A planted **payer decision** drives the denial → **appeal** branch.

Citation is first-class: a criterion can be ``met`` only with at least one row in
``auth_criterion_evidence`` — the join table *is* the guardrail.
"""

from __future__ import annotations

import datetime as _dt
import uuid

from sqlalchemy import Boolean, Date, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from authora.db.base import Base
from authora.models.enums import (
    ApprovalBand,
    AuthStatus,
    CriterionStatus,
    CriterionType,
    PayerDecision,
)
from authora.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Patient(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A de-identified patient (Safe Harbor). No direct identifiers are stored."""

    __tablename__ = "patients"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ref: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # de-identified token, e.g. PT-0001
    age_band: Mapped[str | None] = mapped_column(String(16), nullable=True)  # e.g. "45-54"; ages > 89 aggregated
    sex: Mapped[str | None] = mapped_column(String(8), nullable=True)
    payer: Mapped[str | None] = mapped_column(String(64), nullable=True)
    plan: Mapped[str | None] = mapped_column(String(64), nullable=True)
    member_id_masked: Mapped[str | None] = mapped_column(String(32), nullable=True)  # e.g. ****-1234
    redaction_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # PHI tokens scrubbed on ingest


class ClinicalEvidence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A de-identified clinical record the agent may cite (FHIR / HL7v2 / chart)."""

    __tablename__ = "clinical_evidence"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # EvidenceKind
    source_system: Mapped[str] = mapped_column(String(16), default="fhir", nullable=False)  # fhir | hl7v2 | chart
    source_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # e.g. FHIR DocumentReference id
    locator: Mapped[str] = mapped_column(String(160), nullable=False)  # human-citable anchor, e.g. "Progress Note §HPI"
    occurred_on: Mapped[_dt.date | None] = mapped_column(Date, nullable=True)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)  # de-identified content
    embedding: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)


class PayerPolicy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A payer's medical-necessity policy for one procedure (CPT)."""

    __tablename__ = "payer_policies"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    payer: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    plan: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_ref: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g. "Aetna CPB 0743"
    cpt_code: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    specialty: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    approval_prior: Mapped[float] = mapped_column(
        Float, default=0.75, nullable=False
    )  # payer's approval rate on complete charts (feeds the calibrated probability)
    criteria_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)  # content hash of the criteria set
    embedding: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)


class PolicyCriterion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One decomposed, individually-checkable line of a payer policy."""

    __tablename__ = "policy_criteria"

    policy_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payer_policies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)  # display order
    text: Mapped[str] = mapped_column(Text, nullable=False)
    ctype: Mapped[str] = mapped_column(String(16), default=CriterionType.REQUIRED.value, nullable=False)
    group: Mapped[str | None] = mapped_column(String(32), nullable=True)  # ONE_OF members share a group
    evidence_kind: Mapped[str] = mapped_column(String(16), default="note", nullable=False)
    keywords: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)


class AuthRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A single prior-authorization request, judged into a typed AuthScope."""

    __tablename__ = "auth_requests"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    policy_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payer_policies.id", ondelete="SET NULL"), nullable=True
    )
    spec_key: Mapped[str | None] = mapped_column(String(64), nullable=True)  # links seed → eval ground truth
    requested_cpt: Mapped[str] = mapped_column(String(8), nullable=False)
    dx_codes: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)  # ICD-10
    site_of_service: Mapped[str | None] = mapped_column(String(32), nullable=True)
    urgency: Mapped[str] = mapped_column(String(16), default="routine", nullable=False)
    received_at: Mapped[_dt.datetime] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(16), default=AuthStatus.NEW.value, nullable=False)
    predicted_band: Mapped[str] = mapped_column(String(8), default=ApprovalBand.LOW.value, nullable=False)
    predicted_prob: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    complete: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    escalation_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scope_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # AuthScope snapshot


class AuthCriterion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A policy criterion as judged for one request."""

    __tablename__ = "auth_criteria"

    auth_request_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("auth_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    ctype: Mapped[str] = mapped_column(String(16), default=CriterionType.REQUIRED.value, nullable=False)
    group: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default=CriterionStatus.UNKNOWN.value, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)


class AuthCriterionEvidence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The citation join: a MET criterion bound to the evidence proving it."""

    __tablename__ = "auth_criterion_evidence"

    auth_criterion_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("auth_criteria.id", ondelete="CASCADE"), nullable=False, index=True
    )
    clinical_evidence_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("clinical_evidence.id", ondelete="CASCADE"), nullable=False
    )
    locator: Mapped[str] = mapped_column(String(160), nullable=False)
    quote: Mapped[str] = mapped_column(Text, default="", nullable=False)


class AuthDecision(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A payer adjudication (planted in the demo to drive the appeal branch)."""

    __tablename__ = "auth_decisions"

    auth_request_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("auth_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision: Mapped[str] = mapped_column(String(12), default=PayerDecision.NONE.value, nullable=False)
    denial_reason_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    denied_criterion_idx: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    decided_on: Mapped[_dt.date | None] = mapped_column(Date, nullable=True)


class Appeal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An agent-drafted, evidence-cited appeal of a denial."""

    __tablename__ = "appeals"

    auth_request_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("auth_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    failed_criterion_idx: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failed_criterion_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    narrative_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    citations: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="drafted", nullable=False)


class Attestation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The non-skippable clinician gate. The agent never asserts medical necessity."""

    __tablename__ = "attestations"

    auth_request_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("auth_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    clinician_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    attested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    statement: Mapped[str] = mapped_column(Text, default="", nullable=False)
    attested_at: Mapped[_dt.datetime | None] = mapped_column(nullable=True)
