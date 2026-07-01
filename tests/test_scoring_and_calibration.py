"""Unit tests for approval scoring, calibration metrics, keyword matching, and MCP."""

import importlib.util

import pytest

from authora.eval.metrics import calibration_report
from authora.models.enums import ApprovalBand
from authora.retrieval.retriever import _kw_matches
from authora.scoring import approval_probability, overturn_probability, predict_band

# ---- payer-approval probability --------------------------------------------


@pytest.mark.unit
def test_approval_probability_is_anchored_and_monotonic():
    # Complete chart → the payer's own prior (never a blind ~1.0).
    assert approval_probability(1.0, 0.8) == 0.8
    # Monotonic in coverage.
    assert approval_probability(1.0, 0.8) > approval_probability(0.5, 0.8) > approval_probability(0.0, 0.8)
    # Monotonic in the payer prior.
    assert approval_probability(1.0, 0.9) > approval_probability(1.0, 0.5)
    # Never exceeds the prior — residual denial risk is preserved.
    assert approval_probability(1.0, 0.7) <= 0.7


@pytest.mark.unit
def test_predict_band_thresholds():
    assert predict_band(1.0) == ApprovalBand.HIGH
    assert predict_band(0.6) == ApprovalBand.MEDIUM
    assert predict_band(0.2) == ApprovalBand.LOW
    # The HIGH cutoff is tunable.
    assert predict_band(0.8, band_high_coverage=0.75) == ApprovalBand.HIGH


@pytest.mark.unit
def test_overturn_probability_ranks_grounds():
    strong = overturn_probability(denied_criterion_met=True, denied_criterion_cited=True)
    weak = overturn_probability(denied_criterion_met=True, denied_criterion_cited=False)
    none = overturn_probability(denied_criterion_met=False, denied_criterion_cited=False)
    assert strong > weak > none


# ---- calibration -----------------------------------------------------------


def _d(prob, label):
    return {"pred_prob": prob, "outcome_label": label}


@pytest.mark.unit
def test_calibration_flags_overconfident_wrong():
    # A 0.95 prediction that was denied is overconfident-wrong; a 0.6 one is not.
    bad = calibration_report([_d(0.95, 0.0)])
    assert bad["overconfident_wrong"] == 1
    ok = calibration_report([_d(0.6, 0.0), _d(0.6, 1.0)])
    assert ok["overconfident_wrong"] == 0


@pytest.mark.unit
def test_calibration_reliability_and_ece():
    decided = [_d(0.6, 1.0), _d(0.6, 0.0), _d(0.2, 0.0), _d(0.2, 0.0)]
    rep = calibration_report(decided, bins=5)
    # Bins are populated with mean predicted vs mean actual.
    assert rep["reliability"]
    assert 0.0 <= rep["ece"] <= 1.0
    assert 0.0 <= rep["brier"] <= 1.0
    # The 0.2 bin (both denied) is perfectly calibrated → gap 0.
    low_bin = next(b for b in rep["reliability"] if b["bin_lo"] == 0.2)
    assert low_bin["mean_actual"] == 0.0


@pytest.mark.unit
def test_calibration_empty_is_safe():
    rep = calibration_report([])
    assert rep["overconfident_wrong"] == 0
    assert rep["reliability"] == []


# ---- keyword matching (the "fit" substring bug) ----------------------------


@pytest.mark.unit
def test_keyword_matches_whole_word_only():
    assert _kw_matches("fit", "fit positive for occult blood")
    assert _kw_matches("physical therapy", "completed 8 weeks of physical therapy")
    assert _kw_matches("x-ray", "lumbar spine x-ray shows changes")
    # The bug: 'fit' must NOT fire inside 'fitness' or 'benefit'.
    assert not _kw_matches("fit", "fitness assessment completed")
    assert not _kw_matches("fit", "the treatment will benefit the patient")


# ---- MCP (optional extra) --------------------------------------------------


@pytest.mark.unit
def test_mcp_server_imports_when_extra_present():
    if importlib.util.find_spec("mcp") is None:
        pytest.skip("mcp extra not installed")
    from authora import mcp_server

    assert mcp_server.mcp is not None
