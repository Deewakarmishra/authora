"""JSON-stable string enums shared across the API + DB + agent layers."""

from __future__ import annotations

from enum import Enum


class Specialty(str, Enum):
    ORTHO = "ortho"
    CARDIOLOGY = "cardiology"
    GI = "gi"
    OTHER = "other"


class EvidenceKind(str, Enum):
    NOTE = "note"  # clinical / progress notes
    LAB = "lab"  # lab results
    IMAGING = "imaging"  # prior imaging reports
    MED = "med"  # medication history
    PROBLEM = "problem"  # problem list / diagnoses
    PROCEDURE = "procedure"  # procedure history


class CriterionType(str, Enum):
    REQUIRED = "required"  # must be met
    ONE_OF = "one_of"  # at least one in the group must be met
    THRESHOLD = "threshold"  # a quantitative bar (encoded in keywords)


class CriterionStatus(str, Enum):
    MET = "met"  # satisfied + at least one bound citation
    UNMET = "unmet"  # data of the right kind exists, criterion not satisfied
    UNKNOWN = "unknown"  # no data of the right kind to judge


class ApprovalBand(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DecisionAction(str, Enum):
    ATTEST = "attest"  # complete + cited → queue for clinician attestation
    STAFF = "staff"  # missing evidence / low confidence → staff task
    APPEAL = "appeal"  # payer denied → draft an evidence-cited appeal


class PayerDecision(str, Enum):
    APPROVED = "approved"
    DENIED = "denied"
    RFI = "rfi"  # request for information
    NONE = "none"  # not yet adjudicated


class AuthStatus(str, Enum):
    NEW = "new"
    READY = "ready"  # assembled + ready for clinician attestation
    STAFF = "staff"  # routed to a staff work queue
    APPEAL = "appeal"  # appeal drafted
    ATTESTED = "attested"  # clinician attested (post-HITL)


class ReviewStatus(str, Enum):
    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"
    EDITED = "edited"


class Actor(str, Enum):
    AGENT = "agent"
    HUMAN = "human"
