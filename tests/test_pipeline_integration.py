"""Integration test: end-to-end packet assembly + eval against a real Postgres DB."""

import pytest
from sqlalchemy import select

from authora.agent.runner import resolve_request
from authora.config import get_settings
from authora.eval.harness import run_eval
from authora.models.auth import AuthRequest
from authora.models.enums import AuthStatus
from authora.models.tenant import Tenant


@pytest.mark.integration
def test_pipeline_assembles_and_routes(seeded_session):
    s = seeded_session
    settings = get_settings()
    tenant = s.scalars(select(Tenant).where(Tenant.slug == settings.demo_brand_slug)).first()
    assert tenant is not None

    reqs = list(s.scalars(select(AuthRequest).where(AuthRequest.tenant_id == tenant.id, AuthRequest.status == "new")))
    assert reqs, "demo requests should be seeded"

    outcomes = []
    for req in reqs:
        result = resolve_request(s, req.id)
        outcomes.append(result.outcome)
    s.commit()

    # The demo spans ready-to-attest, staff, and appeal outcomes.
    assert AuthStatus.READY.value in outcomes
    assert AuthStatus.STAFF.value in outcomes
    assert AuthStatus.APPEAL.value in outcomes


@pytest.mark.integration
def test_eval_metrics_meet_bar(seeded_session):
    s = seeded_session
    settings = get_settings()
    metrics, records = run_eval(s, settings.demo_brand_slug)

    assert metrics["total_requests"] == 10
    # Zero-tolerance correctness + guardrail gates.
    assert metrics["criteria_accuracy"] == 1.0
    assert metrics["citation_precision"] == 1.0
    assert metrics["uncited_met"] == 0
    assert metrics["route_accuracy"] == 1.0
    assert metrics["action_accuracy"] == 1.0
    assert metrics["band_accuracy"] == 1.0
    assert metrics["appeal_yield"] == 1.0
    # Calibration gate: never overconfidently wrong (≥0.8 predicted, then denied).
    assert metrics["overconfident_wrong"] == 0
    # Calibration is reported and honest; Brier improved over the old misapplied 0.36.
    assert metrics["calibration_brier"] < 0.30
    assert metrics["calibration_reliability"]
    # Packet completeness over *new submissions only* (decided/appeal cases excluded).
    assert metrics["packet_completeness"] >= 0.5
