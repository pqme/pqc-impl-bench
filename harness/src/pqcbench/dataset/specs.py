"""Final FIPS 203/204/205 documents, mapped per instance and locked by sha256."""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from pqcbench.io_atomic import sha256_file, write_json

LOCK_NAME = "specs.lock.json"
FINAL_FIPS = re.compile(r"^FIPS-20[345]-[A-Z-]+-final\.pdf$")


class SpecMissingError(LookupError):
    """An instance maps to a specification document that is not in the lock file."""


def load_spec_map(path: Path) -> dict[str, tuple[str, ...]]:
    """Instance id -> allowed document names. Only finalized FIPS standards are accepted."""
    data = tomllib.loads(path.read_text(encoding="utf-8")).get("documents", {})
    mapping: dict[str, tuple[str, ...]] = {}
    for instance_id, names in data.items():
        if not isinstance(names, list) or not names:
            raise ValueError(f"{path}: {instance_id} needs a non-empty list of documents")
        bad = [n for n in names if not isinstance(n, str) or not FINAL_FIPS.match(n)]
        if bad:
            raise ValueError(f"{path}: {instance_id}: not a finalized FIPS document: {bad}")
        mapping[instance_id] = tuple(names)
    return mapping


@dataclass(frozen=True)
class SpecDoc:
    name: str  # as written in spec_documents.toml, e.g. "FIPS-203-ML-KEM-final.pdf"
    pdf_path: Path
    pdf_sha256: str
    markdown_path: Path | None
    markdown_sha256: str | None

    @property
    def doc_id(self) -> str:
        """Identifier shared with the retrieval index: the file stem."""
        return Path(self.name).stem


@dataclass(frozen=True)
class SpecCatalog:
    root: Path
    docs: dict[str, SpecDoc]

    @classmethod
    def load(cls, root: Path) -> SpecCatalog:
        lock_path = root / LOCK_NAME
        if not lock_path.is_file():
            return cls(root=root, docs={})
        entries = json.loads(lock_path.read_text(encoding="utf-8"))["documents"]
        docs = {}
        for name, entry in entries.items():
            md = entry.get("markdown")
            docs[name] = SpecDoc(
                name=name,
                pdf_path=root / entry["pdf"],
                pdf_sha256=entry["pdf_sha256"],
                markdown_path=root / md if md else None,
                markdown_sha256=entry.get("markdown_sha256"),
            )
        return cls(root=root, docs=docs)

    def resolve(self, names: Sequence[str]) -> tuple[SpecDoc, ...]:
        missing = [name for name in names if name not in self.docs]
        if missing:
            raise SpecMissingError(f"specification documents not in {LOCK_NAME}: {missing}")
        return tuple(self.docs[name] for name in names)

    def verify(self) -> list[str]:
        """Return problems: missing files or hash mismatches (empty list means intact)."""
        problems = []
        for doc in self.docs.values():
            checks = [(doc.pdf_path, doc.pdf_sha256)]
            if doc.markdown_path is not None and doc.markdown_sha256:
                checks.append((doc.markdown_path, doc.markdown_sha256))
            for path, expected in checks:
                if not path.is_file():
                    problems.append(f"missing {path}")
                elif sha256_file(path) != expected:
                    problems.append(f"hash mismatch {path}")
        return problems


def import_specs(
    pdf_dirs: Iterable[Path], markdown_dirs: Iterable[Path], dest: Path
) -> dict[str, dict[str, str]]:
    """Copy the final FIPS PDFs (and Markdown conversions) into ``dest`` and write the lock.

    Identical names with different bytes stop the import. ``dest`` is replaced, not merged.
    """
    found: dict[str, Path] = {}
    for directory in pdf_dirs:
        for pdf in sorted(directory.glob("*.pdf")):
            if not FINAL_FIPS.match(pdf.name):
                continue
            previous = found.get(pdf.name)
            if previous is not None and sha256_file(previous) != sha256_file(pdf):
                raise ValueError(f"conflicting copies of {pdf.name}: {previous} and {pdf}")
            found.setdefault(pdf.name, pdf)
    if not found:
        raise ValueError("no finalized FIPS PDFs found in the source directories")
    markdown_sources = {md.stem: md for d in markdown_dirs for md in sorted(d.glob("*.md"))}

    dest.mkdir(parents=True, exist_ok=True)
    for stale in dest.iterdir():
        if stale.is_file() and stale.name != "README.md":
            stale.unlink()

    entries: dict[str, dict[str, str]] = {}
    for name, source in sorted(found.items()):
        target = dest / name
        shutil.copy2(source, target)
        entry = {"pdf": name, "pdf_sha256": sha256_file(target), "source": str(source)}
        markdown = markdown_sources.get(Path(name).stem)
        if markdown is not None:
            md_target = dest / markdown.name
            shutil.copy2(markdown, md_target)
            entry["markdown"] = markdown.name
            entry["markdown_sha256"] = sha256_file(md_target)
        entries[name] = entry
    write_json(dest / LOCK_NAME, {"documents": entries})
    return entries
