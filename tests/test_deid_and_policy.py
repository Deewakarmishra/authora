"""Unit tests for the Safe Harbor de-identifier and the generic policy engine."""

import pytest

from authora.policy.engine import evaluate_routing
from authora.security.deid import deidentify


@pytest.mark.unit
def test_deid_redacts_phi_and_keeps_clinical_terms():
    text = "Pt John Smith, seen 05/12/2026 (ssn 123-45-6789): completed 8 weeks of physical therapy."
    res = deidentify(text)
    assert "John Smith" not in res.text
    assert "123-45-6789" not in res.text
    assert "05/12/2026" not in res.text
    assert "physical therapy" in res.text  # clinical signal survives
    assert res.redactions >= 3
    assert "SSN" in res.labels


@pytest.mark.unit
def test_deid_aggregates_ages_over_89():
    res = deidentify("The patient is a 92 year old male with chest pain.")
    assert "[AGE>89]" in res.text
    assert "chest pain" in res.text
    # A plausible age is left intact.
    res2 = deidentify("The patient is a 54 year old female.")
    assert "[AGE>89]" not in res2.text


@pytest.mark.unit
def test_policy_first_match_and_operators():
    rules = [
        {"id": "denial", "when": {"has_denial": True, "overturn_likely": True}, "route": "auto", "reason": "appeal"},
        {"id": "lowconf", "when": {"confidence_below": 0.6}, "route": "hitl", "reason": "low conf"},
        {"id": "incomplete", "when": {"complete": False}, "route": "hitl", "reason": "incomplete"},
        {"id": "ready", "when": {"complete": True}, "route": "auto", "reason": "ready"},
        {"id": "def", "when": {}, "route": "hitl", "reason": "default"},
    ]
    # Denial + overturnable wins first.
    assert (
        evaluate_routing(rules, {"has_denial": True, "overturn_likely": True, "complete": True}).matched_rule_id
        == "denial"
    )
    # Low confidence routes to a human even if otherwise complete.
    assert evaluate_routing(rules, {"confidence": 0.2, "complete": True}).matched_rule_id == "lowconf"
    # Complete + confident → ready (auto).
    assert evaluate_routing(rules, {"confidence": 0.9, "complete": True}).route == "auto"
    # Incomplete → hitl.
    assert evaluate_routing(rules, {"confidence": 0.9, "complete": False}).matched_rule_id == "incomplete"
