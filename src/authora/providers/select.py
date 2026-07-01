"""Policy selection (mock-first).

Picks the governing payer policy for a request. The structured path matches on
``(payer, cpt_code)`` exactly — the deterministic, audited default. A free-text
fallback uses hybrid lexical + deterministic-vector retrieval over the policy
corpus for the messy real-world case where the CPT is missing or ambiguous.
Flipping ``USE_LLM`` routes the same call through a real retriever/model behind
the identical signature.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from authora.config import get_settings
from authora.models.auth import PayerPolicy
from authora.retrieval.embeddings import cosine, embed_text


def select_policy(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    payer: str,
    cpt_code: str,
    free_text: str = "",
) -> tuple[PayerPolicy | None, float]:
    """Return ``(policy, confidence)`` for the governing medical-necessity policy."""

    # Structured exact match: payer + CPT, pushed to the DB (indexed) rather than
    # loading the whole policy corpus into Python. The audited happy path.
    exact = session.scalars(
        select(PayerPolicy).where(
            PayerPolicy.tenant_id == tenant_id,
            PayerPolicy.cpt_code == cpt_code,
            func.lower(PayerPolicy.payer) == (payer or "").lower(),
        )
    ).first()
    if exact is not None:
        return exact, 0.98

    # CPT alone (payer-agnostic fallback policy) — also a scoped query.
    cpt_only = session.scalars(
        select(PayerPolicy).where(PayerPolicy.tenant_id == tenant_id, PayerPolicy.cpt_code == cpt_code)
    ).first()
    if cpt_only is not None:
        return cpt_only, 0.9

    # Free-text hybrid fallback over the policy corpus (only the messy case loads it).
    if free_text:
        policies = list(session.scalars(select(PayerPolicy).where(PayerPolicy.tenant_id == tenant_id)))
        floor = get_settings().policy_vector_floor
        q = embed_text(free_text)
        best, best_score = None, 0.0
        for p in policies:
            score = cosine(q, p.embedding or [])
            if score > best_score:
                best, best_score = p, score
        if best is not None and best_score >= floor:
            return best, round(best_score, 2)
    return None, 0.0
