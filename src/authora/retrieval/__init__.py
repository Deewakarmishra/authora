"""Retrieval subsystem (deterministic embeddings + evidence matching)."""

from authora.retrieval.embeddings import cosine, embed_text
from authora.retrieval.retriever import find_evidence

__all__ = ["cosine", "embed_text", "find_evidence"]
