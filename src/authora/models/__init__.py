"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from authora.models.audit import AuditLog
from authora.models.auth import (
    Appeal,
    Attestation,
    AuthCriterion,
    AuthCriterionEvidence,
    AuthDecision,
    AuthRequest,
    ClinicalEvidence,
    Patient,
    PayerPolicy,
    PolicyCriterion,
)
from authora.models.connector_account import ConnectorAccount
from authora.models.enums import (
    Actor,
    ApprovalBand,
    AuthStatus,
    CriterionStatus,
    CriterionType,
    DecisionAction,
    EvidenceKind,
    PayerDecision,
    ReviewStatus,
    Specialty,
)
from authora.models.evaluation import EvalCase, EvalRun
from authora.models.policy import PolicyDefinition, PolicyVersion
from authora.models.review import ReviewAction, ReviewTask
from authora.models.tenant import Tenant
from authora.models.user import User

__all__ = [
    "AuditLog",
    "Appeal",
    "Attestation",
    "AuthCriterion",
    "AuthCriterionEvidence",
    "AuthDecision",
    "AuthRequest",
    "ClinicalEvidence",
    "ConnectorAccount",
    "Patient",
    "PayerPolicy",
    "PolicyCriterion",
    "PolicyDefinition",
    "PolicyVersion",
    "ReviewAction",
    "ReviewTask",
    "EvalRun",
    "EvalCase",
    "Tenant",
    "User",
    # enums
    "Actor",
    "ApprovalBand",
    "AuthStatus",
    "CriterionStatus",
    "CriterionType",
    "DecisionAction",
    "EvidenceKind",
    "PayerDecision",
    "ReviewStatus",
    "Specialty",
]
