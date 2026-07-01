"""Eval metrics computed from per-request prediction/ground-truth records.

Calibration is the headline that was previously misleading: ``pred_prob`` used to be
a linear function of chart *coverage* scored against realized *payer* decisions, so
the Brier score was worse than a coin flip and was never gated. Now ``pred_prob`` is
a genuine payer-approval probability (a payer prior scaled by coverage), and this
module reports it honestly:

  * a **reliability curve** (bins of predicted probability vs realized approval rate),
  * **ECE** (expected calibration error) over those bins,
  * **Brier** (reported as context — it is bounded below by outcome variance, so at
    p≈0.5 even a perfect model scores ~0.25), and
  * **overconfident_wrong** — the crisp safety gate: the model is never ≥0.8 sure of
    an approval a payer denied, nor ≤0.2 sure of one it approved. Gated to 0.
"""

from __future__ import annotations


def _safe_div(n: float, d: float) -> float:
    return round(n / d, 4) if d else 0.0


def calibration_report(decided: list[dict], bins: int = 5) -> dict:
    """Reliability curve + ECE + Brier + overconfident-wrong over adjudicated records.

    ``decided`` are records with a realized ``outcome_label`` (1 approved / 0 denied)
    and a ``pred_prob``. Bins partition ``[0, 1]``; each reports mean predicted vs
    mean actual approval.
    """

    n = len(decided)
    if n == 0:
        return {"brier": 0.0, "ece": 0.0, "overconfident_wrong": 0, "reliability": []}

    brier = _safe_div(sum((r["pred_prob"] - r["outcome_label"]) ** 2 for r in decided), n)

    # Never confidently wrong in the dangerous direction.
    overconfident_wrong = sum(
        1
        for r in decided
        if (r["pred_prob"] >= 0.8 and r["outcome_label"] == 0.0)
        or (r["pred_prob"] <= 0.2 and r["outcome_label"] == 1.0)
    )

    reliability: list[dict] = []
    ece = 0.0
    for b in range(bins):
        lo = b / bins
        hi = (b + 1) / bins
        # Last bin is closed on the right so pred_prob == 1.0 lands somewhere.
        in_bin = [r for r in decided if (lo <= r["pred_prob"] < hi) or (b == bins - 1 and r["pred_prob"] == 1.0)]
        if not in_bin:
            continue
        m = len(in_bin)
        mean_pred = round(sum(r["pred_prob"] for r in in_bin) / m, 4)
        mean_actual = round(sum(r["outcome_label"] for r in in_bin) / m, 4)
        reliability.append(
            {
                "bin_lo": round(lo, 2),
                "bin_hi": round(hi, 2),
                "n": m,
                "mean_pred": mean_pred,
                "mean_actual": mean_actual,
                "gap": round(abs(mean_pred - mean_actual), 4),
            }
        )
        ece += (m / n) * abs(mean_pred - mean_actual)

    return {
        "brier": brier,
        "ece": round(ece, 4),
        "overconfident_wrong": overconfident_wrong,
        "reliability": reliability,
    }


def compute_metrics(records: list[dict], calibration_bins: int = 5) -> dict:
    """Aggregate the eval metrics from per-request records."""

    total = len(records)
    route_ok = sum(1 for r in records if r["pred_route"] == r["gt_route"])
    action_ok = sum(1 for r in records if r["pred_action"] == r["gt_action"])
    band_ok = sum(1 for r in records if r["pred_band"] == r["gt_band"])

    # Per-criterion status accuracy across every request.
    crit_total = sum(r["crit_total"] for r in records)
    crit_ok = sum(r["crit_ok"] for r in records)

    # Citation precision: of all criteria marked MET, the fraction with a bound
    # citation (the guardrail). Uncited-met must be 0.
    met_total = sum(r["met_count"] for r in records)
    met_cited = sum(r["met_cited"] for r in records)
    uncited_met = met_total - met_cited

    # Packet completeness (required-met fraction), averaged over *new* submissions
    # only — decided/appeal cases are artificially complete and would inflate it.
    new_subs = [r for r in records if not r["is_decided"]]
    completeness = _safe_div(sum(r["completeness"] for r in new_subs), len(new_subs))

    # Appeal yield: of requests whose ground-truth action is APPEAL, the fraction
    # whose drafted appeal targets the denied criterion AND carries a citation.
    # (A weak-grounds denial correctly drafts no appeal and is not counted here.)
    appeal_cases = [r for r in records if r["gt_action"] == "appeal"]
    appeal_hit = sum(1 for r in appeal_cases if r["appeal_correct"])

    # Calibration over adjudicated requests.
    decided = [r for r in records if r["outcome_label"] is not None]
    cal = calibration_report(decided, bins=calibration_bins)

    return {
        "total_requests": total,
        "criteria_accuracy": _safe_div(crit_ok, crit_total),
        "citation_precision": _safe_div(met_cited, met_total),
        "uncited_met": uncited_met,
        "route_accuracy": _safe_div(route_ok, total),
        "action_accuracy": _safe_div(action_ok, total),
        "band_accuracy": _safe_div(band_ok, total),
        "packet_completeness": completeness,
        "appeal_yield": _safe_div(appeal_hit, len(appeal_cases)),
        # Calibration block — now honest and gated on overconfident_wrong.
        "calibration_brier": cal["brier"],
        "calibration_ece": cal["ece"],
        "overconfident_wrong": cal["overconfident_wrong"],
        "calibration_reliability": cal["reliability"],
    }
