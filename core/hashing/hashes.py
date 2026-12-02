"""The three hashes. chunk_hash is exactly docs/02-schema.md: sha256(text 0x1F stable_path)."""

import hashlib

SEPARATOR = "\x1f"  # unit separator; bare concatenation is ambiguous ("ab"+"c" vs "a"+"bc")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def raw_hash(data: bytes) -> str:
    return _sha256(data)


def content_hash(normalised_text: str) -> str:
    return _sha256(normalised_text.encode("utf-8"))


def chunk_hash(normalised_text: str, stable_path: str) -> str:
    """`stable_path` has no ordinals, so a chunk that merely moved keeps its hash."""
    return _sha256(f"{normalised_text}{SEPARATOR}{stable_path}".encode())
