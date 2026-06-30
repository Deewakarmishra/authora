"""Adapter registry: assemble the right bundle for the configured mode."""

from __future__ import annotations

from dataclasses import dataclass

from authora.adapters.base import AdapterInfo, EHRAdapter, NotifyAdapter, PayerAdapter
from authora.adapters.live import LiveEHR, LiveNotify, LivePayer
from authora.adapters.mock import MockEHR, MockNotify, MockPayer
from authora.config import Settings, get_settings


@dataclass(frozen=True)
class AdapterBundle:
    ehr: EHRAdapter
    payer: PayerAdapter
    notify: NotifyAdapter


def build_adapters(settings: Settings | None = None) -> AdapterBundle:
    s = settings or get_settings()
    if s.is_mock:
        return AdapterBundle(MockEHR(), MockPayer(), MockNotify())
    return AdapterBundle(LiveEHR(), LivePayer(), LiveNotify())


def list_adapter_info(settings: Settings | None = None) -> list[AdapterInfo]:
    b = build_adapters(settings)
    return [b.ehr.info, b.payer.info, b.notify.info]
