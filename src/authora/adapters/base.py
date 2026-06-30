"""Adapter protocols + a small info record for the connector inspector.

The agent never branches on connector implementation — it calls these protocols.
Mock implementations close the loop deterministically (no outbound calls); live
implementations wire real provider APIs behind the identical interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AdapterInfo:
    provider: str
    kind: str  # ehr | payer | notify
    mode: str  # mock | live
    note: str


class EHRAdapter(Protocol):
    """Read clinical evidence from an EHR (FHIR R4 / HL7v2)."""

    info: AdapterInfo

    def fetch_bundle(self, patient_ref: str) -> str: ...


class PayerAdapter(Protocol):
    """Submit a prior-auth packet to the payer portal / X12 278 gateway."""

    info: AdapterInfo

    def submit(self, request_ref: str, packet_ref: str) -> str: ...


class NotifyAdapter(Protocol):
    """Notify a clinician (to attest) or staff (to work a task)."""

    info: AdapterInfo

    def send(self, to: str, body: str) -> str: ...
