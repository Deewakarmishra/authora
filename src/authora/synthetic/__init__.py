"""Synthetic data: seeded clinic + prior-auth requests that double as eval ground truth."""

from authora.synthetic.generator import CASE_SPECS, POLICY_SPECS, seed_demo

__all__ = ["CASE_SPECS", "POLICY_SPECS", "seed_demo"]
