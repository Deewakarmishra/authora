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

from sqlalchemy import select
from sqlalchemy.orm import Session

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

    policies = list(session.scalars(select(PayerPolicy).where(PayerPolicy.tenant_id == tenant_id)))
    if not policies:
        return None, 0.0

    # Structured exact match: payer + CPT. The audited happy path.
    exact = [p for p in policies if p.cpt_code == cpt_code and p.payer.lower() == (payer or "").lower()]
    if exact:
        return exact[0], 0.98
    # CPT alone (payer-agnostic fallback policy).
    cpt_only = [p for p in policies if p.cpt_code == cpt_code]
    if cpt_only:
        return cpt_only[0], 0.9

    # Free-text hybrid fallback over the policy corpus.
    if free_text:
        q = embed_text(free_text)
        best, best_score = None, 0.0
        for p in policies:
            score = cosine(q, p.embedding or [])
            if score > best_score:
                best, best_score = p, score
        if best is not None and best_score >= 0.5:
            return best, round(best_score, 2)
    return None, 0.0
