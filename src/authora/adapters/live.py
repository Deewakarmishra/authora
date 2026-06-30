"""Live adapter shells.

These validate configuration and then raise ``NotImplementedError`` on the
actual call — explicit and honest, never a silent no-op. Real provider wiring
(Epic / Cerner FHIR + HL7v2 ingestion, payer portals / X12 278, email/SMS) lands
per engagement behind the identical protocol the mocks satisfy.
"""

from __future__ import annotations

from authora.adapters.base import AdapterInfo

_MSG = "live connector wiring lands per engagement; run with CONNECTOR_MODE=mock for the demo"


class LiveEHR:
    info = AdapterInfo("ehr", "ehr", "live", "Epic / Cerner FHIR R4 + HL7v2 ingestion — per engagement.")

    def fetch_bundle(self, patient_ref: str) -> str:
        raise NotImplementedError(_MSG)


class LivePayer:
    info = AdapterInfo("payer", "payer", "live", "Availity / payer portal / X12 278 gateway — per engagement.")

    def submit(self, request_ref: str, packet_ref: str) -> str:
        raise NotImplementedError(_MSG)


class LiveNotify:
    info = AdapterInfo("notify", "notify", "live", "Email / SMS clinician + staff notifications — per engagement.")

    def send(self, to: str, body: str) -> str:
        raise NotImplementedError(_MSG)
