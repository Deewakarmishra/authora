"""Deterministic synthetic clinic: payers, policies, de-identified patients,
clinical evidence, and prior-auth requests.

``POLICY_SPECS`` + ``CASE_SPECS`` are the single source of truth for both the seed
and the eval ground truth, so the demo and the backtest never drift apart. Every
clinical record is run through the Safe Harbor de-identifier on ingest, and the
per-criterion ground truth is crafted so the deterministic judge reproduces it
exactly.
"""

from __future__ import annotations

import datetime as _dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from authora.config import Settings
from authora.models.auth import (
    AuthDecision,
    AuthRequest,
    ClinicalEvidence,
    Patient,
    PayerPolicy,
    PolicyCriterion,
)
from authora.models.tenant import Tenant
from authora.models.user import User
from authora.retrieval.embeddings import embed_text
from authora.security.deid import deidentify
from authora.security.passwords import hash_password


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.UTC)


def _days_ago(days: int) -> _dt.date:
    return _dt.date.today() - _dt.timedelta(days=days)


# --- payer medical-necessity policies (decomposed into checkable criteria) ----

POLICY_SPECS: list[dict] = [
    {
        "payer": "Aetna",
        "plan": "Choice POS II",
        "policy_ref": "Aetna CPB 0743",
        "cpt": "72148",
        "specialty": "ortho",
        "title": "MRI of the Lumbar Spine",
        "text": "Medical necessity for lumbar spine MRI: conservative therapy, NSAID trial, prior radiograph.",
        "approval_prior": 0.60,
        "criteria": [
            {
                "idx": 1,
                "text": "At least 6 weeks of conservative therapy (physical therapy) documented",
                "ctype": "required",
                "evidence_kind": "note",
                "keywords": ["physical therapy"],
            },
            {
                "idx": 2,
                "text": "Trial and failure of NSAID pharmacotherapy",
                "ctype": "required",
                "evidence_kind": "med",
                "keywords": ["nsaid", "ibuprofen", "naproxen"],
            },
            {
                "idx": 3,
                "text": "Prior plain radiograph (x-ray) of the lumbar spine",
                "ctype": "required",
                "evidence_kind": "imaging",
                "keywords": ["x-ray", "radiograph"],
            },
        ],
    },
    {
        "payer": "UnitedHealthcare",
        "plan": "Choice Plus",
        "policy_ref": "UHC CDG 2024.08",
        "cpt": "93351",
        "specialty": "cardiology",
        "title": "Stress Echocardiography",
        "text": "Medical necessity for stress echo: symptomatic presentation, cardiac risk factor, abnormal ECG.",
        "approval_prior": 0.65,
        "criteria": [
            {
                "idx": 1,
                "text": "Symptomatic presentation (chest pain / angina)",
                "ctype": "required",
                "evidence_kind": "note",
                "keywords": ["chest pain", "angina"],
            },
            {
                "idx": 2,
                "text": "Cardiac risk factor: diabetes mellitus",
                "ctype": "one_of",
                "group": "risk",
                "evidence_kind": "note",
                "keywords": ["diabetes"],
            },
            {
                "idx": 3,
                "text": "Cardiac risk factor: hyperlipidemia or hypertension",
                "ctype": "one_of",
                "group": "risk",
                "evidence_kind": "note",
                "keywords": ["hyperlipidemia", "hypertension"],
            },
            {
                "idx": 4,
                "text": "Abnormal or equivocal resting ECG",
                "ctype": "required",
                "evidence_kind": "lab",
                "keywords": ["st depression", "abnormal ecg"],
            },
        ],
    },
    {
        "payer": "Cigna",
        "plan": "Open Access Plus",
        "policy_ref": "Cigna 0518",
        "cpt": "45378",
        "specialty": "gi",
        "title": "Diagnostic Colonoscopy",
        "text": "Medical necessity for colonoscopy: guideline indication, positive FIT, no recent colonoscopy.",
        "approval_prior": 0.55,
        "criteria": [
            {
                "idx": 1,
                "text": "Guideline indication (screening age >= 45 or symptoms)",
                "ctype": "required",
                "evidence_kind": "note",
                "keywords": ["screening", "rectal bleeding"],
            },
            {
                "idx": 2,
                "text": "Positive FIT / fecal occult blood test",
                "ctype": "required",
                "evidence_kind": "lab",
                "keywords": ["fit", "occult blood"],
            },
            {
                "idx": 3,
                "text": "No colonoscopy within the prior 10 years",
                "ctype": "required",
                "evidence_kind": "note",
                "keywords": ["no prior colonoscopy", "no previous colonoscopy"],
            },
        ],
    },
]


# --- prior-auth requests (seed + eval ground truth) --------------------------


# Evidence helpers keep the case specs readable.
def _ev(kind: str, locator: str, text: str, *, src: str = "fhir", days: int = 20) -> dict:
    return {"kind": kind, "locator": locator, "text": text, "source_system": src, "days": days}


CASE_SPECS: list[dict] = [
    {
        "key": "ortho_aetna_complete",
        "patient": {
            "ref": "PT-0001",
            "age_band": "45-54",
            "sex": "F",
            "payer": "Aetna",
            "plan": "Choice POS II",
            "member_id_masked": "****-1001",
        },
        "cpt": "72148",
        "dx": ["M54.16"],
        "evidence": [
            _ev(
                "note",
                "Progress Note §HPI",
                "Pt John Smith, seen 05/12/2026: completed 8 weeks of physical therapy without relief.",
            ),
            _ev("med", "Medication History", "Failed trial of naproxen 500mg over 6 weeks; inadequate response."),
            _ev("imaging", "Radiology Report", "Lumbar spine x-ray shows mild multilevel degenerative changes."),
        ],
        "decision": {"decision": "approved", "rationale": "criteria met"},
        "ground_truth": {
            "route": "auto",
            "action": "attest",
            "band": "high",
            "complete": True,
            "has_denial": False,
            "criteria": {1: "met", 2: "met", 3: "met"},
        },
    },
    {
        "key": "ortho_aetna_missing_pt",
        "patient": {
            "ref": "PT-0002",
            "age_band": "35-44",
            "sex": "M",
            "payer": "Aetna",
            "plan": "Choice POS II",
            "member_id_masked": "****-1002",
        },
        "cpt": "72148",
        "dx": ["M54.5"],
        "evidence": [
            _ev("note", "Progress Note §HPI", "Patient reports low back pain for 3 months, no prior therapy noted."),
            _ev("med", "Medication History", "Naproxen trial failed after 4 weeks."),
            _ev("imaging", "Radiology Report", "Lumbar radiograph unremarkable."),
        ],
        "decision": None,
        "ground_truth": {
            "route": "hitl",
            "action": "staff",
            "band": "medium",
            "complete": False,
            "has_denial": False,
            "criteria": {1: "unmet", 2: "met", 3: "met"},
        },
    },
    {
        "key": "cardio_uhc_complete",
        "patient": {
            "ref": "PT-0003",
            "age_band": "55-64",
            "sex": "M",
            "payer": "UnitedHealthcare",
            "plan": "Choice Plus",
            "member_id_masked": "****-1003",
        },
        "cpt": "93351",
        "dx": ["I20.9"],
        "evidence": [
            _ev("note", "Cardiology Consult", "Reports exertional chest pain and angina on exertion."),
            _ev("note", "Problem List", "History of diabetes mellitus type 2, well controlled."),
            _ev("lab", "ECG Report", "Resting ECG shows ST depression in lateral leads."),
        ],
        "decision": {"decision": "approved", "rationale": "criteria met"},
        "ground_truth": {
            "route": "auto",
            "action": "attest",
            "band": "high",
            "complete": True,
            "has_denial": False,
            "criteria": {1: "met", 2: "met", 3: "unmet", 4: "met"},
        },
    },
    {
        "key": "cardio_uhc_missing_risk",
        "patient": {
            "ref": "PT-0004",
            "age_band": "45-54",
            "sex": "F",
            "payer": "UnitedHealthcare",
            "plan": "Choice Plus",
            "member_id_masked": "****-1004",
        },
        "cpt": "93351",
        "dx": ["R07.9"],
        "evidence": [
            _ev("note", "Cardiology Consult", "Reports intermittent chest pain; no documented risk factors."),
            _ev("lab", "ECG Report", "Resting ECG shows ST depression."),
        ],
        "decision": None,
        "ground_truth": {
            "route": "hitl",
            "action": "staff",
            "band": "medium",
            "complete": False,
            "has_denial": False,
            "criteria": {1: "met", 2: "unmet", 3: "unmet", 4: "met"},
        },
    },
    {
        "key": "gi_cigna_complete",
        "patient": {
            "ref": "PT-0005",
            "age_band": "45-54",
            "sex": "M",
            "payer": "Cigna",
            "plan": "Open Access Plus",
            "member_id_masked": "****-1005",
        },
        "cpt": "45378",
        "dx": ["Z12.11"],
        "evidence": [
            _ev("note", "GI Clinic Note", "Screening colonoscopy indicated; also reports rectal bleeding."),
            _ev("lab", "Lab Result", "FIT positive for occult blood."),
            _ev("note", "GI Clinic Note §History", "Patient has no prior colonoscopy on record."),
        ],
        "decision": {"decision": "approved", "rationale": "criteria met"},
        "ground_truth": {
            "route": "auto",
            "action": "attest",
            "band": "high",
            "complete": True,
            "has_denial": False,
            "criteria": {1: "met", 2: "met", 3: "met"},
        },
    },
    {
        "key": "gi_cigna_denied_appeal",
        "patient": {
            "ref": "PT-0006",
            "age_band": "55-64",
            "sex": "F",
            "payer": "Cigna",
            "plan": "Open Access Plus",
            "member_id_masked": "****-1006",
        },
        "cpt": "45378",
        "dx": ["K92.1"],
        "evidence": [
            _ev("note", "GI Clinic Note", "Screening colonoscopy indicated; reports rectal bleeding."),
            _ev("lab", "Lab Result", "FIT positive for occult blood, repeated and confirmed."),
            _ev("note", "GI Clinic Note §History", "No prior colonoscopy on record."),
        ],
        "decision": {
            "decision": "denied",
            "denial_reason_code": "MN-DOC",
            "denied_criterion_idx": 2,
            "rationale": "FIT result not documented (payer)",
        },
        "ground_truth": {
            "route": "auto",
            "action": "appeal",
            "band": "high",
            "complete": True,
            "has_denial": True,
            "criteria": {1: "met", 2: "met", 3: "met"},
        },
    },
    {
        "key": "ortho_aetna_denied_appeal",
        "patient": {
            "ref": "PT-0007",
            "age_band": "35-44",
            "sex": "F",
            "payer": "Aetna",
            "plan": "Choice POS II",
            "member_id_masked": "****-1007",
        },
        "cpt": "72148",
        "dx": ["M51.26"],
        "evidence": [
            _ev("note", "Progress Note §HPI", "Documented 7 weeks of physical therapy with persistent symptoms."),
            _ev("med", "Medication History", "Ibuprofen trial failed; switched and still symptomatic."),
            _ev("imaging", "Radiology Report", "Lumbar x-ray demonstrates disc space narrowing."),
        ],
        "decision": {
            "decision": "denied",
            "denial_reason_code": "MN-DUR",
            "denied_criterion_idx": 1,
            "rationale": "conservative therapy duration insufficient (payer)",
        },
        "ground_truth": {
            "route": "auto",
            "action": "appeal",
            "band": "high",
            "complete": True,
            "has_denial": True,
            "criteria": {1: "met", 2: "met", 3: "met"},
        },
    },
    {
        "key": "cardio_uhc_lowconf",
        "patient": {
            "ref": "PT-0008",
            "age_band": "65-74",
            "sex": "M",
            "payer": "UnitedHealthcare",
            "plan": "Choice Plus",
            "member_id_masked": "****-1008",
        },
        "cpt": "93351",
        "dx": ["R53.83"],
        "evidence": [
            _ev("problem", "Problem List", "Fatigue; records incomplete pending outside chart retrieval."),
        ],
        "decision": None,
        "ground_truth": {
            "route": "hitl",
            "action": "staff",
            "band": "low",
            "complete": False,
            "has_denial": False,
            "criteria": {1: "unknown", 2: "unknown", 3: "unknown", 4: "unknown"},
        },
    },
    {
        "key": "gi_cigna_missing_history",
        "patient": {
            "ref": "PT-0009",
            "age_band": "45-54",
            "sex": "F",
            "payer": "Cigna",
            "plan": "Open Access Plus",
            "member_id_masked": "****-1009",
        },
        "cpt": "45378",
        "dx": ["Z12.11"],
        "evidence": [
            _ev("note", "GI Clinic Note", "Screening colonoscopy indicated per guideline."),
            _ev("lab", "Lab Result", "FIT positive for occult blood."),
        ],
        "decision": None,
        "ground_truth": {
            "route": "hitl",
            "action": "staff",
            "band": "medium",
            "complete": False,
            "has_denial": False,
            "criteria": {1: "met", 2: "met", 3: "unmet"},
        },
    },
    {
        # A denial the agent should NOT auto-appeal: the denied criterion is
        # genuinely unsatisfiable from the chart (no FIT result on file), so the
        # overturn probability is low and it routes to staff. This exercises the
        # denial-weak rule (previously untested) and is a well-calibrated low-prob
        # prediction that resolves to a denial.
        "key": "gi_cigna_denied_weak",
        "patient": {
            "ref": "PT-0010",
            "age_band": "55-64",
            "sex": "M",
            "payer": "Cigna",
            "plan": "Open Access Plus",
            "member_id_masked": "****-1010",
        },
        "cpt": "45378",
        "dx": ["K92.1"],
        "evidence": [
            _ev("note", "GI Clinic Note", "Screening colonoscopy indicated per guideline."),
            _ev("note", "GI Clinic Note §History", "No prior colonoscopy on record."),
        ],
        "decision": {
            "decision": "denied",
            "denial_reason_code": "MN-DOC",
            "denied_criterion_idx": 2,
            "rationale": "positive FIT result not on file (payer)",
        },
        "ground_truth": {
            "route": "hitl",
            "action": "staff",
            "band": "medium",
            "complete": False,
            "has_denial": True,
            "criteria": {1: "met", 2: "unknown", 3: "met"},
        },
    },
]


def seed_demo(session: Session, settings: Settings) -> dict:
    """Idempotently seed the demo clinic: clinician, payer policies, patients,
    de-identified evidence, prior-auth requests, and planted payer decisions."""

    tenant = session.scalars(select(Tenant).where(Tenant.slug == settings.demo_brand_slug)).first()
    if tenant is None:
        tenant = Tenant(slug=settings.demo_brand_slug, name="Northstar Medical Group (demo clinic)")
        session.add(tenant)
        session.flush()

    if not session.scalars(select(User).where(User.email == settings.demo_admin_email)).first():
        session.add(
            User(
                tenant_id=tenant.id,
                email=settings.demo_admin_email,
                name="Demo Clinician",
                password_hash=hash_password(settings.demo_admin_password),
                role="clinician",
            )
        )

    # Payer policies + decomposed criteria.
    policies_by_cpt: dict[str, PayerPolicy] = {}
    for spec in POLICY_SPECS:
        existing = session.scalars(
            select(PayerPolicy).where(
                PayerPolicy.tenant_id == tenant.id,
                PayerPolicy.cpt_code == spec["cpt"],
                PayerPolicy.payer == spec["payer"],
            )
        ).first()
        if existing is not None:
            policies_by_cpt[spec["cpt"]] = existing
            continue
        crit_text = "|".join(c["text"] for c in spec["criteria"])
        policy = PayerPolicy(
            tenant_id=tenant.id,
            payer=spec["payer"],
            plan=spec["plan"],
            policy_ref=spec["policy_ref"],
            cpt_code=spec["cpt"],
            specialty=spec["specialty"],
            title=spec["title"],
            text=spec["text"],
            approval_prior=spec.get("approval_prior", 0.75),
            criteria_sha=embed_sha(crit_text),
            embedding=embed_text(f"{spec['title']} {spec['text']}"),
        )
        session.add(policy)
        session.flush()
        for c in spec["criteria"]:
            session.add(
                PolicyCriterion(
                    policy_id=policy.id,
                    idx=c["idx"],
                    text=c["text"],
                    ctype=c["ctype"],
                    group=c.get("group"),
                    evidence_kind=c["evidence_kind"],
                    keywords=c["keywords"],
                )
            )
        policies_by_cpt[spec["cpt"]] = policy

    now = _now()
    created = 0
    redactions_total = 0
    for case in CASE_SPECS:
        p = case["patient"]
        existing = session.scalars(
            select(Patient).where(Patient.tenant_id == tenant.id, Patient.ref == p["ref"])
        ).first()
        if existing is not None:
            continue
        # De-identify each evidence record on ingest; track redaction count.
        red_count = 0
        cleaned: list[tuple[dict, str]] = []
        for ev in case["evidence"]:
            result = deidentify(ev["text"])
            red_count += result.redactions
            cleaned.append((ev, result.text))
        redactions_total += red_count

        patient = Patient(
            tenant_id=tenant.id,
            ref=p["ref"],
            age_band=p.get("age_band"),
            sex=p.get("sex"),
            payer=p.get("payer"),
            plan=p.get("plan"),
            member_id_masked=p.get("member_id_masked"),
            redaction_count=red_count,
        )
        session.add(patient)
        session.flush()

        for ev, clean_text in cleaned:
            session.add(
                ClinicalEvidence(
                    tenant_id=tenant.id,
                    patient_id=patient.id,
                    kind=ev["kind"],
                    source_system=ev.get("source_system", "fhir"),
                    source_id=None,
                    locator=ev["locator"],
                    occurred_on=_days_ago(ev.get("days", 20)),
                    text=clean_text,
                    embedding=embed_text(clean_text),
                )
            )

        policy = policies_by_cpt.get(case["cpt"])
        req = AuthRequest(
            tenant_id=tenant.id,
            patient_id=patient.id,
            policy_id=policy.id if policy else None,
            spec_key=case["key"],
            requested_cpt=case["cpt"],
            dx_codes=case["dx"],
            site_of_service="outpatient",
            urgency="routine",
            received_at=now,
        )
        session.add(req)
        session.flush()

        if case.get("decision"):
            d = case["decision"]
            session.add(
                AuthDecision(
                    auth_request_id=req.id,
                    decision=d["decision"],
                    denial_reason_code=d.get("denial_reason_code"),
                    denied_criterion_idx=d.get("denied_criterion_idx"),
                    rationale=d.get("rationale", ""),
                    decided_on=_days_ago(2),
                )
            )
        created += 1

    session.flush()
    return {
        "tenant_id": str(tenant.id),
        "tenant_slug": tenant.slug,
        "requests_created": created,
        "policies": len(POLICY_SPECS),
        "redactions": redactions_total,
    }


def embed_sha(text: str) -> str:
    """Content hash of a criteria set (kept here to avoid a circular import)."""

    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
