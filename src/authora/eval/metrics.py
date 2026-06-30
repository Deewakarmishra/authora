"""Eval metrics computed from per-request prediction/ground-truth records."""

from __future__ import annotations


def _safe_div(n: float, d: float) -> float:
    return round(n / d, 4) if d else 0.0


def compute_metrics(records: list[dict]) -> dict:
    """Aggregate the eval metrics from per-request records.

    Each record carries predicted vs ground-truth route/action/band, the
    per-criterion status comparison, the citation/guardrail flags, the packet
    completeness, the appeal-yield flag, and (when adjudicated) the predicted
    probability vs the realized payer outcome for calibration.
    """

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

    # Packet completeness (required-met fraction), averaged.
    completeness = _safe_div(sum(r["completeness"] for r in records), total)

    # Appeal yield: of denial cases, the fraction whose appeal targets the denied
    # criterion AND carries at least one citation.
    appeal_cases = [r for r in records if r["is_denial"]]
    appeal_hit = sum(1 for r in appeal_cases if r["appeal_correct"])

    # Calibration (Brier) over adjudicated requests.
    decided = [r for r in records if r["outcome_label"] is not None]
    brier = _safe_div(sum((r["pred_prob"] - r["outcome_label"]) ** 2 for r in decided), len(decided))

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
        "predicted_calibration_brier": brier,
    }
