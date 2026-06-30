"""RequestContext — everything a single request run needs, loaded once.

The agent reads only from this context + the session (never a live EHR), so every
run is deterministic and replayable — which makes the backtest trivial.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from authora.config import Settings, get_settings
from authora.models.auth import AuthRequest, Patient


@dataclass
class RequestContext:
    session: Session
    request: AuthRequest
    patient: Patient | None
    settings: Settings = field(default_factory=get_settings)

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.request.tenant_id

    @classmethod
    def load(cls, session: Session, request_id: uuid.UUID) -> RequestContext:
        req = session.get(AuthRequest, request_id)
        if req is None:
            raise ValueError(f"auth request {request_id} not found")
        patient = session.get(Patient, req.patient_id) if req.patient_id else None
        return cls(session=session, request=req, patient=patient, settings=get_settings())
