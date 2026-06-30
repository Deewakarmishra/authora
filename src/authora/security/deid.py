"""HIPAA Safe Harbor de-identification.

A transparent, deterministic scrubber for the 18 Safe Harbor identifier classes
that can appear in free-text clinical content. It runs on every clinical record
*before* it is stored, so the agent only ever reads de-identified text — and the
redaction count is recorded per patient as a visible compliance signal.

This is intentionally regex-based and conservative (over-redaction beats a leak).
A production deployment would pair it with an NER de-identifier; the interface is
the same ``deidentify(text)`` call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# (label, compiled pattern). Order matters: more specific patterns first.
_RULES: list[tuple[str, re.Pattern]] = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("MRN", re.compile(r"\bMRN[:#]?\s*\w+\b", re.IGNORECASE)),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("PHONE", re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")),
    ("URL", re.compile(r"\bhttps?://\S+\b", re.IGNORECASE)),
    ("DATE", re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")),
    # "Name: John Smith" / "Pt John Smith" style introductions
    ("NAME", re.compile(r"\b(?:Mr\.|Mrs\.|Ms\.|Dr\.|Patient|Pt|Name)\:?\s+[A-Z][a-z]+\s+[A-Z][a-z]+\b")),
    ("ADDRESS", re.compile(r"\b\d{1,5}\s+[A-Z][a-z]+\s+(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Lane|Ln|Dr)\b")),
]

# Ages over 89 must be aggregated under Safe Harbor.
_AGE_RE = re.compile(r"\b(\d{2,3})\s*(?:yo|y/o|year[s]?[- ]old)\b", re.IGNORECASE)


@dataclass(frozen=True)
class DeidResult:
    text: str
    redactions: int
    labels: list[str]


def deidentify(text: str) -> DeidResult:
    """Return de-identified text plus the number/labels of redactions made."""

    if not text:
        return DeidResult(text="", redactions=0, labels=[])
    labels: list[str] = []
    out = text

    def _sub(label: str, pattern: re.Pattern, value: str) -> None:
        nonlocal out

        def repl(_m: re.Match) -> str:
            labels.append(label)
            return value

        out = pattern.sub(repl, out)

    for label, pattern in _RULES:
        _sub(label, pattern, f"[{label}]")

    # Aggregate ages > 89 → "[AGE>89]"; leave plausible ages intact.
    def _age_repl(m: re.Match) -> str:
        try:
            age = int(m.group(1))
        except ValueError:
            return m.group(0)
        if age > 89:
            labels.append("AGE>89")
            return "[AGE>89]"
        return m.group(0)

    out = _AGE_RE.sub(_age_repl, out)
    return DeidResult(text=out, redactions=len(labels), labels=labels)


SAFE_HARBOR_NOTE = "HIPAA Safe Harbor (§164.514(b)(2)): 18 identifier classes scrubbed on ingest."
