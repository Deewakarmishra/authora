"""Mock adapters: deterministic, no outbound calls. The demo path."""

from __future__ import annotations

import hashlib

from authora.adapters.base import AdapterInfo


def _ref(prefix: str, *parts: str) -> str:
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:8].upper()
    return f"{prefix}-{digest}"


class MockEHR:
    info = AdapterInfo("ehr", "ehr", "mock", "Deterministic mock EHR (FHIR R4 bundle shape).")

    def fetch_bundle(self, patient_ref: str) -> str:
        return _ref("BUNDLE", patient_ref)


class MockPayer:
    info = AdapterInfo("payer", "payer", "mock", "Submission recorded, not sent (clinician-attest gated upstream).")

    def submit(self, request_ref: str, packet_ref: str) -> str:
        return _ref("SUB", request_ref, packet_ref)


class MockNotify:
    info = AdapterInfo("notify", "notify", "mock", "Clinician / staff notifications recorded, not sent.")

    def send(self, to: str, body: str) -> str:
        return _ref("MSG", to, body[:32])
