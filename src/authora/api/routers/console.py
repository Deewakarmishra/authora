"""Operator console: dashboard, request inbox, the Auth Card, staff queue, eval, sources, audit."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from authora.adapters import list_adapter_info
from authora.api.dependencies import get_session
from authora.api.templating import templates
from authora.config import get_settings
from authora.models.audit import AuditLog
from authora.models.auth import (
    Appeal,
    AuthCriterion,
    AuthRequest,
    Patient,
)
from authora.models.enums import AuthStatus, ReviewStatus
from authora.models.evaluation import EvalCase, EvalRun
from authora.models.review import ReviewTask
from authora.models.tenant import Tenant
from authora.security.deid import SAFE_HARBOR_NOTE
from authora.services.audit import verify_chain, write_audit

router = APIRouter()


def _tenant(session: Session) -> Tenant | None:
    slug = get_settings().demo_brand_slug
    return session.scalars(select(Tenant).where(Tenant.slug == slug)).first()


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    tenant = _tenant(session)
    ctx: dict = {"request": request, "tenant": tenant, "safe_harbor": SAFE_HARBOR_NOTE}
    if tenant:
        total = (
            session.scalar(select(func.count()).select_from(AuthRequest).where(AuthRequest.tenant_id == tenant.id)) or 0
        )

        def _count(status: str) -> int:
            return (
                session.scalar(
                    select(func.count())
                    .select_from(AuthRequest)
                    .where(AuthRequest.tenant_id == tenant.id, AuthRequest.status == status)
                )
                or 0
            )

        ready = _count(AuthStatus.READY.value)
        appeal = _count(AuthStatus.APPEAL.value)
        staff = _count(AuthStatus.STAFF.value)
        complete = (
            session.scalar(
                select(func.count())
                .select_from(AuthRequest)
                .where(AuthRequest.tenant_id == tenant.id, AuthRequest.complete.is_(True))
            )
            or 0
        )
        redactions = (
            session.scalar(select(func.sum(Patient.redaction_count)).where(Patient.tenant_id == tenant.id)) or 0
        )
        ctx.update(
            total=total,
            ready=ready,
            appeal=appeal,
            staff=staff,
            complete=complete,
            redactions=int(redactions),
            complete_rate=round(100.0 * complete / total, 1) if total else 0.0,
            auto_rate=round(100.0 * (ready + appeal) / total, 1) if total else 0.0,
        )
    return templates.TemplateResponse(request, "console/dashboard.html", ctx)


@router.get("/inbox", response_class=HTMLResponse)
def inbox(request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    tenant = _tenant(session)
    rows = []
    if tenant:
        reqs = list(
            session.scalars(
                select(AuthRequest).where(AuthRequest.tenant_id == tenant.id).order_by(desc(AuthRequest.received_at))
            )
        )
        for req in reqs:
            patient = session.get(Patient, req.patient_id) if req.patient_id else None
            rows.append({"req": req, "patient": patient, "scope": req.scope_json or {}})
    return templates.TemplateResponse(
        request, "console/inbox.html", {"request": request, "tenant": tenant, "rows": rows}
    )


@router.get("/requests/{request_id}", response_class=HTMLResponse)
def request_card(request_id: uuid.UUID, request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    req = session.get(AuthRequest, request_id)
    if req is None:
        return HTMLResponse("request not found", status_code=404)
    patient = session.get(Patient, req.patient_id) if req.patient_id else None
    criteria = list(
        session.scalars(
            select(AuthCriterion).where(AuthCriterion.auth_request_id == req.id).order_by(AuthCriterion.idx)
        )
    )
    appeal = session.scalars(select(Appeal).where(Appeal.auth_request_id == req.id)).first()
    return templates.TemplateResponse(
        request,
        "console/request_card.html",
        {
            "request": request,
            "req": req,
            "patient": patient,
            "scope": req.scope_json or {},
            "criteria": criteria,
            "appeal": appeal,
        },
    )


@router.get("/review", response_class=HTMLResponse)
def review(request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    tenant = _tenant(session)
    rows = []
    if tenant:
        tasks = list(
            session.scalars(
                select(ReviewTask)
                .join(AuthRequest, ReviewTask.request_id == AuthRequest.id)
                .where(AuthRequest.tenant_id == tenant.id, ReviewTask.status == ReviewStatus.OPEN.value)
                .order_by(ReviewTask.created_at)
            )
        )
        for t in tasks:
            req = session.get(AuthRequest, t.request_id)
            rows.append({"task": t, "req": req})
    return templates.TemplateResponse(request, "console/review.html", {"request": request, "rows": rows})


@router.post("/review/{task_id}/approve")
def review_approve(task_id: uuid.UUID, session: Session = Depends(get_session)) -> RedirectResponse:
    task = session.get(ReviewTask, task_id)
    if task is not None and task.status == ReviewStatus.OPEN.value:
        task.status = ReviewStatus.APPROVED.value
        req = session.get(AuthRequest, task.request_id)
        if req is not None:
            before = {"status": req.status}
            req.status = AuthStatus.READY.value
            write_audit(
                session,
                tenant_id=req.tenant_id,
                case_id=req.id,
                action="review.approve",
                actor="human",
                before=before,
                after={"status": req.status},
                meta={"task_id": str(task_id)},
            )
        session.commit()
    return RedirectResponse(url="/review", status_code=303)


@router.get("/eval", response_class=HTMLResponse)
def eval_view(request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    run = session.scalars(select(EvalRun).order_by(desc(EvalRun.created_at)).limit(1)).first()
    cases_ = []
    if run:
        cases_ = list(session.scalars(select(EvalCase).where(EvalCase.eval_run_id == run.id)))
    return templates.TemplateResponse(request, "console/eval.html", {"request": request, "run": run, "cases": cases_})


@router.get("/sources", response_class=HTMLResponse)
def sources(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "console/sources.html",
        {"request": request, "adapters": list_adapter_info(), "safe_harbor": SAFE_HARBOR_NOTE},
    )


@router.get("/audit", response_class=HTMLResponse)
def audit(request: Request, session: Session = Depends(get_session)) -> HTMLResponse:
    tenant = _tenant(session)
    rows, ok = [], True
    if tenant:
        rows = list(
            session.scalars(
                select(AuditLog).where(AuditLog.tenant_id == tenant.id).order_by(desc(AuditLog.created_at)).limit(100)
            )
        )
        ok = verify_chain(session, tenant.id)
    return templates.TemplateResponse(request, "console/audit.html", {"request": request, "rows": rows, "chain_ok": ok})
