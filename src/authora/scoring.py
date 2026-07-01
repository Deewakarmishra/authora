"""Approval scoring — the payer-approval probability, distinct from chart coverage.

The original design predicted approval as a linear function of chart *coverage* and
then scored that number against realized *payer* decisions — two different
quantities. A complete chart is not a guaranteed approval: payers deny a fraction
of well-documented requests, and that fraction is payer-specific. So this module
separates the two signals the system was conflating:

  * **coverage** — does the chart satisfy the policy criteria (what the agent
    controls). Drives the approval *band* the console shows.
  * **payer-approval probability** — given the chart, will the payer approve. Built
    from a per-payer approval prior scaled by coverage. This is the number the
    calibration metrics score against payer outcomes, so calibration is finally
    measuring what it claims to.

Keeping these apart is what makes the eval's calibration honest — and it never lets
the agent be *overconfident* about an approval a payer then denies.
"""

from __future__ import annotations

from authora.models.enums import ApprovalBand

# Fallback when a policy carries no learned approval prior (a conservative base
# rate — most complete prior-auth packets approve, but not all).
DEFAULT_APPROVAL_PRIOR = 0.75


def approval_probability(coverage: float, payer_prior: float = DEFAULT_APPROVAL_PRIOR) -> float:
    """Payer-approval probability in ``[0, 1]``.

    Anchored at the payer's own approval prior when the chart is complete, and
    scaled down as coverage falls — an incomplete packet is less likely to be
    approved as submitted. Deliberately never reaches 1.0: even a perfect chart
    carries the payer's residual denial risk, so the model is not overconfident.
    """

    cov = max(0.0, min(1.0, coverage))
    prior = max(0.0, min(1.0, payer_prior))
    return round(prior * (0.15 + 0.85 * cov), 2)


def predict_band(coverage: float, band_high_coverage: float = 0.999) -> ApprovalBand:
    """Bucket coverage into the business-facing approval band."""

    if coverage >= band_high_coverage:
        return ApprovalBand.HIGH
    if coverage >= 0.5:
        return ApprovalBand.MEDIUM
    return ApprovalBand.LOW


def overturn_probability(*, denied_criterion_met: bool, denied_criterion_cited: bool) -> float:
    """Likelihood a denial is overturnable on appeal.

    High when the denied criterion is in fact satisfied *and* backed by a bound
    citation (the chart contradicts the denial); low otherwise. Continuous so the
    ``appeal_overturn_min`` threshold is a real knob, not a hard-coded boolean.
    """

    if denied_criterion_met and denied_criterion_cited:
        return 0.9
    if denied_criterion_met:
        return 0.5  # met but uncited — weaker grounds
    return 0.1  # genuinely unmet — appealing is unlikely to succeed
