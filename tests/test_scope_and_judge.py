"""Unit tests for the AuthScope contract, prediction, the citation guardrail, and
the evidence retriever."""

import pytest

from authora.agent.steps import step_reflect
from authora.contracts.auth_scope import AuthScope, Citation, CriterionEval
from authora.criteria import assemble_packet, compute_confidence, predict_approval
from authora.models.enums import ApprovalBand, CriterionStatus, CriterionType


def _cited(idx: int, ctype=CriterionType.REQUIRED, group=None) -> CriterionEval:
    return CriterionEval(
        idx=idx,
        text=f"criterion {idx}",
        ctype=ctype,
        group=group,
        status=CriterionStatus.MET,
        evidence=[Citation(evidence_id="e", kind="note", locator="Note", quote="...")],
    )


@pytest.mark.unit
def test_required_slots_count_one_of_group_as_one():
    scope = AuthScope(
        request_id="r",
        criteria=[
            _cited(1),
            _cited(2, ctype=CriterionType.ONE_OF, group="risk"),
            CriterionEval(idx=3, text="c3", ctype=CriterionType.ONE_OF, group="risk", status=CriterionStatus.UNMET),
            _cited(4),
        ],
    )
    # Required slots: c1, the 'risk' group, c4 = 3; all satisfied (group via c2).
    assert scope.required_total == 3
    assert scope.required_met == 3
    assert scope.completeness == 1.0


@pytest.mark.unit
def test_predict_bands_track_coverage_and_prior():
    full = AuthScope(request_id="r", criteria=[_cited(1), _cited(2)])
    band, prob = predict_approval(full, payer_prior=0.8)
    assert band == ApprovalBand.HIGH
    # Probability is anchored at the payer prior for a complete chart (not ~1.0).
    assert prob == 0.8
    # A stingier payer yields a lower approval probability on the same complete chart.
    _, prob_low = predict_approval(full, payer_prior=0.5)
    assert prob_low < prob

    partial = AuthScope(
        request_id="r",
        criteria=[_cited(1), CriterionEval(idx=2, text="c2", status=CriterionStatus.UNMET)],
    )
    band2, prob2 = predict_approval(partial, payer_prior=0.8)
    assert band2 == ApprovalBand.MEDIUM
    # Incomplete coverage lowers the probability below the complete-chart anchor.
    assert prob2 < prob


@pytest.mark.unit
def test_reflect_strips_uncited_met():
    bad = CriterionEval(idx=1, text="c1", status=CriterionStatus.MET, evidence=[])  # met without a citation
    reflected = step_reflect([bad])
    assert reflected[0].status == CriterionStatus.UNKNOWN  # guardrail downgraded it


@pytest.mark.unit
def test_confidence_is_fraction_judged():
    crits = [
        _cited(1),
        CriterionEval(idx=2, text="c2", status=CriterionStatus.UNMET),
        CriterionEval(idx=3, text="c3", status=CriterionStatus.UNKNOWN),
    ]
    assert compute_confidence(crits) == round(2 / 3, 2)


@pytest.mark.unit
def test_assemble_packet_splits_met_and_missing():
    scope = AuthScope(
        request_id="r",
        criteria=[
            _cited(1),
            CriterionEval(idx=2, text="c2", status=CriterionStatus.UNMET),
            CriterionEval(idx=3, text="c3", status=CriterionStatus.UNKNOWN),
        ],
    )
    packet, missing = assemble_packet(scope)
    assert len(packet) == 1
    assert len(missing) == 2


@pytest.mark.unit
def test_find_evidence_kind_scope_and_quote():
    from authora.models.auth import ClinicalEvidence
    from authora.retrieval import retriever

    notes = [
        ClinicalEvidence(
            kind="note",
            locator="Progress Note",
            text="Completed 8 weeks of physical therapy without relief.",
            embedding=[],
        )
    ]

    class _Scalars:
        def __init__(self, rows):
            self._rows = rows

        def __iter__(self):
            return iter(self._rows)

    class _Sess:
        def scalars(self, *_a, **_k):
            return _Scalars(notes)

    cite, kind_present = retriever.find_evidence(_Sess(), "t", "p", evidence_kind="note", keywords=["physical therapy"])
    assert kind_present is True
    assert cite is not None
    assert "physical therapy" in cite.quote
    assert cite.locator == "Progress Note"

    # No matching keyword but data of the kind exists → no citation, kind present.
    cite2, kind_present2 = retriever.find_evidence(_Sess(), "t", "p", evidence_kind="note", keywords=["radiculopathy"])
    assert cite2 is None
    assert kind_present2 is True
