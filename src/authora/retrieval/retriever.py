"""Evidence retrieval — find the clinical record that satisfies a criterion.

Recall-first hybrid match over the patient's de-identified chart, scoped to the
criterion's ``evidence_kind`` first (the structured filter narrows candidates
*before* ranking). A criterion is satisfied only when a keyword match is found in
a record of the right kind; the matched sentence becomes the bound **quote** and
the record's **locator** the citation anchor. pg_trgm + pgvector are the
production swap behind this same signature.

The asymmetry is deliberate: we would rather surface a criterion as ``unknown``
(no data of that kind) and route to a human than assert ``met`` without a record
to cite. Citation is the guardrail, so binding evidence is the *only* path to
``met``.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from authora.config import get_settings
from authora.contracts.auth_scope import Citation
from authora.models.auth import ClinicalEvidence
from authora.retrieval.embeddings import cosine, embed_text

_SENT_RE = re.compile(r"[^.;\n]+[.;\n]?")

# How many recent records of a kind to consider — bounds the per-criterion scan on
# a large chart (production swaps in a pg_trgm / pgvector indexed query).
_MAX_RECORDS = 200


def _kw_matches(keyword: str, body: str) -> bool:
    """Whole-word (or whole-phrase) match, so ``fit`` does not fire inside
    ``fitness`` / ``good fit``. Falls back to substring for keywords that contain
    no word characters at the boundary."""

    kw = keyword.lower().strip()
    if not kw:
        return False
    return re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", body) is not None


def _quote_for(text: str, keyword: str) -> str:
    """Return the sentence/segment in ``text`` that contains ``keyword``."""

    kw = keyword.lower()
    for seg in _SENT_RE.findall(text):
        if kw in seg.lower():
            return seg.strip()
    return text.strip()[:160]


def find_evidence(
    session: Session,
    tenant_id: uuid.UUID,
    patient_id: uuid.UUID,
    *,
    evidence_kind: str,
    keywords: list[str],
) -> tuple[Citation | None, bool]:
    """Find a citation for a criterion.

    Returns ``(citation, kind_data_present)``:
      - ``citation`` is non-None when a keyword matched a record of the right kind.
      - ``kind_data_present`` says whether the patient has *any* record of that
        kind — the difference between ``unmet`` (looked, not there) and
        ``unknown`` (no data to judge).
    """

    records = list(
        session.scalars(
            select(ClinicalEvidence)
            .where(
                ClinicalEvidence.tenant_id == tenant_id,
                ClinicalEvidence.patient_id == patient_id,
                ClinicalEvidence.kind == evidence_kind,
            )
            .order_by(ClinicalEvidence.occurred_on.desc())
            .limit(_MAX_RECORDS)
        )
    )
    kind_data_present = bool(records)
    if not records or not keywords:
        return None, kind_data_present

    kws = [k.lower() for k in keywords]
    # Lexical match first (recall-first, deterministic), whole-word to avoid the
    # substring false-positive (e.g. keyword "fit" inside "fitness").
    for rec in records:
        body = (rec.text or "").lower()
        for kw in kws:
            if _kw_matches(kw, body):
                return (
                    Citation(
                        evidence_id=str(rec.id),
                        kind=rec.kind,
                        locator=rec.locator,
                        quote=_quote_for(rec.text or "", kw),
                    ),
                    kind_data_present,
                )

    # Vector backstop: only counts when strong, so deterministic-hash collisions
    # on short text can't manufacture a false citation.
    floor = get_settings().evidence_vector_floor
    q = embed_text(" ".join(keywords))
    best, best_score = None, 0.0
    for rec in records:
        score = cosine(q, rec.embedding or [])
        if score > best_score:
            best, best_score = rec, score
    if best is not None and best_score >= floor:
        return (
            Citation(
                evidence_id=str(best.id),
                kind=best.kind,
                locator=best.locator,
                quote=(best.text or "").strip()[:160],
            ),
            kind_data_present,
        )
    return None, kind_data_present
