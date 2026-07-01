"""Run the backtest: replay the agent over seeded requests, score vs ground truth.

Eval is read-only over the agent (it builds the scope + routing decision without
persisting actions), so it is deterministic and side-effect free apart from the
EvalRun + EvalCase rows. Per-criterion ground truth comes straight from
``CASE_SPECS``, so the showcase and the backtest can never silently disagree.
"""

from __future__ import annotations

import datetime as _dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from authora.agent.context import RequestContext
from authora.agent.loop import build_auth_scope
from authora.agent.runner import _load_rules
from authora.config import get_settings
from authora.eval.metrics import compute_metrics
from authora.models.auth import AuthRequest
from authora.models.enums import CriterionStatus
from authora.models.evaluation import EvalCase, EvalRun
from authora.models.tenant import Tenant
from authora.policy.engine import evaluate_routing
from authora.synthetic.generator import CASE_SPECS

# Map a planted payer decision to a calibration label (1 = approved, 0 = denied).
_OUTCOME = {"approved": 1.0, "denied": 0.0}


def run_eval(session: Session, tenant_slug: str) -> tuple[dict, list[dict]]:
    tenant = session.scalars(select(Tenant).where(Tenant.slug == tenant_slug)).first()
    if tenant is None:
        raise ValueError(f"tenant {tenant_slug} not seeded — run `authora demo` first")
    rules = _load_rules(session, tenant.id)
    by_key = {s["key"]: s for s in CASE_SPECS}

    records: list[dict] = []
    for req in session.scalars(select(AuthRequest).where(AuthRequest.tenant_id == tenant.id)):
        spec = by_key.get(req.spec_key)
        if spec is None:
            continue
        gt = spec["ground_truth"]
        ctx = RequestContext.load(session, req.id)
        scope, facts = build_auth_scope(ctx)
        decision = evaluate_routing(rules, facts)

        # Per-criterion status comparison.
        gt_crit = {int(k): v for k, v in gt["criteria"].items()}
        crit_ok = sum(1 for c in scope.criteria if gt_crit.get(c.idx) == c.status.value)
        crit_total = len(scope.criteria)

        met = [c for c in scope.criteria if c.status == CriterionStatus.MET]
        met_cited = sum(1 for c in met if c.evidence)

        # Appeal correctness: targets the denied criterion + carries a citation.
        is_denial = gt["has_denial"]
        appeal_correct = False
        if is_denial:
            d = spec.get("decision") or {}
            denied_idx = d.get("denied_criterion_idx")
            ap = scope.appeal
            appeal_correct = bool(ap and ap.failed_criterion_idx == denied_idx and ap.citations)

        # Realized payer outcome for calibration (explicit is-not-None guard so an
        # empty decision dict cannot silently read as "no decision").
        dec_spec = spec.get("decision")
        outcome_label = _OUTCOME.get(dec_spec.get("decision")) if dec_spec is not None else None

        records.append(
            {
                "key": spec["key"],
                "pred_route": decision.route,
                "pred_action": scope.decision_action.value,
                "pred_band": scope.predicted_band.value,
                "pred_prob": scope.predicted_prob,
                "crit_ok": crit_ok,
                "crit_total": crit_total,
                "met_count": len(met),
                "met_cited": met_cited,
                "completeness": scope.completeness,
                "is_denial": is_denial,
                "is_decided": outcome_label is not None,
                "appeal_correct": appeal_correct,
                "outcome_label": outcome_label,
                "gt_route": gt["route"],
                "gt_action": gt["action"],
                "gt_band": gt["band"],
            }
        )

    metrics = compute_metrics(records, calibration_bins=get_settings().calibration_bins)
    run = EvalRun(started_at=_dt.datetime.now(_dt.UTC), dataset_name="synthetic-v1", metrics=metrics)
    session.add(run)
    session.flush()
    for r in records:
        session.add(
            EvalCase(
                eval_run_id=run.id,
                case_ref=r["key"],
                predictions={k: r[k] for k in ("pred_route", "pred_action", "pred_band", "pred_prob")},
                ground_truth={k: r[k] for k in ("gt_route", "gt_action", "gt_band")},
                scores={
                    "route_ok": r["pred_route"] == r["gt_route"],
                    "action_ok": r["pred_action"] == r["gt_action"],
                    "band_ok": r["pred_band"] == r["gt_band"],
                    "criteria_ok": r["crit_ok"] == r["crit_total"],
                    "appeal_correct": r["appeal_correct"],
                },
            )
        )
    session.flush()
    return metrics, records
