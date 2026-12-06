"""Seed-format ACVP adapters; always derive keys through the candidate implementation."""


def replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"seed adapter expected one anchor: {old[:100]!r}")
    return source.replace(old, new)
