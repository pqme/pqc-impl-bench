"""Source-bound catalog and overlay construction helpers."""

from __future__ import annotations

import difflib
import gzip
import hashlib
import json
import re
from pathlib import Path

from pqc_bench.individual_cases import fingerprint, text_hash, validate_catalog
from pqc_bench.paths import BENCH

INVENTORY = BENCH / "validation/test-granularity-20261110.sources.json"
EVENT_FILE = "/tmp/pqc-individual.events"


def block_end(source: str, opening: int) -> int:
    """Locate a C-family block while ignoring quoted text and comments."""
    tokens = re.compile(
        r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\\n])\'|[{}]'
    )
    depth = 0
    for token in tokens.finditer(source, opening):
        if token.group() == "{":
            depth += 1
        elif token.group() == "}":
            depth -= 1
            if depth == 0:
                return token.start()
    raise ValueError("unterminated source block")


def wrap_blocks(source: str, marker: str, before, after) -> str:
    matches = list(re.finditer(marker, source))
    if not matches:
        raise ValueError(f"adapter anchor missing: {marker}")
    for match in reversed(matches):
        opening = source.index("{", match.start(), match.end())
        end = block_end(source, opening)
        source = (
            source[: opening + 1]
            + "\n"
            + before(match)
            + source[opening + 1 : end]
            + after(match)
            + "\n"
            + source[end:]
        )
    return source


class Builder:
    def __init__(self, row: dict, root: Path, inventory: Path = INVENTORY):
        self.row, self.root = row, root
        self.iid = row["instance_id"]
        audit = next(
            x
            for x in json.loads(inventory.read_text())["instances"]
            if x["instance_id"] == self.iid
        )
        if audit["base_commit"] != row["base_commit"] or audit[
            "test_patch_sha256"
        ] != text_hash(row["test_patch"]):
            raise ValueError("frozen source inventory differs from manifest")
        self.files = {x["path"]: x["sha256"] for x in audit["extracted_source_files"]}
        self.used: dict[str, str] = {}
        self.edits: dict[str, str] = {}
        self.cases: list[dict] = []

    def bytes(self, path: str) -> bytes:
        raw = (self.root / path).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if self.files.get(path) != digest:
            raise ValueError(f"source inventory mismatch: {path}")
        self.used[path] = digest
        return raw

    def read(self, path: str) -> str:
        raw = self.bytes(path)
        return (gzip.decompress(raw) if path.endswith(".gz") else raw).decode()

    def json(self, path: str):
        return json.loads(self.read(path))

    def edit(self, path: str, content: str):
        self.read(path)
        self.edits[path] = (
            "\n".join(line.rstrip() for line in content.splitlines()) + "\n"
        )

    def add(
        self,
        key: str,
        parent: str,
        data,
        *,
        unit="vector",
        reproducibility="deterministic",
        **metadata,
    ):
        self.cases.append(
            dict(
                id=f"{self.iid}::{key}",
                parent_id=parent,
                unit=unit,
                reproducibility=reproducibility,
                input_fingerprint=fingerprint(data),
                **metadata,
            )
        )

    def vectors(self, path: str, parent, key=None, select=lambda g, c: True):
        document = self.json(path)
        for group in document["testGroups"]:
            attrs = {k: v for k, v in group.items() if k != "tests"}
            for case in group["tests"]:
                if not select(group, case):
                    continue
                mode = document.get("mode", Path(path).stem)
                case_key = (
                    key(group, case)
                    if key
                    else f"{mode}/TgID_{group['tgId']}/TcID_{case['tcId']}"
                )
                self.add(
                    case_key,
                    parent(group) if callable(parent) else parent,
                    [attrs, case],
                    fixture=path,
                    algorithm=document.get("algorithm"),
                    mode=mode,
                    operation=group.get("function", mode),
                    case_parameters={
                        k: case[k]
                        for k in ("hashAlg", "messageLength", "contextLength")
                        if k in case
                    },
                    group={
                        k: v
                        for k, v in attrs.items()
                        if k not in {"pk", "sk", "dk", "ek"}
                    },
                    tcId=case["tcId"],
                )

    def finish(self, adapter="events"):
        from .fixed_random import apply

        random_inputs = apply(self)
        patch = "".join(
            "".join(
                difflib.unified_diff(
                    self.read(path).splitlines(True),
                    value.splitlines(True),
                    fromfile="a/" + path,
                    tofile="b/" + path,
                )
            )
            for path, value in sorted(self.edits.items())
        )
        catalog = dict(
            schema_version=1,
            scope="pr_individual_cases",
            instance_id=self.iid,
            base_commit=self.row["base_commit"],
            test_patch_sha256=text_hash(self.row["test_patch"]),
            adapter_revision="workshop-pr-cases-v1",
            adapter=adapter,
            adapter_patch_sha256=text_hash(patch),
            source_files=self.used,
            selection_command=self.row["pqc_bench"]["execution"]["test_command"],
            cases=sorted(self.cases, key=lambda c: c["id"]),
        )
        if random_inputs:
            catalog["random_inputs"] = random_inputs
            catalog["adapter_revision"] = "workshop-pr-cases-fixed-inputs-v1"
        validate_catalog(catalog)
        return catalog, patch


def rust_helper(iid: str) -> str:
    return r"""
// Reporting only: the original checks and their panic behavior are preserved.
struct PqcCase { id: String, passed: bool }
impl PqcCase {
    fn event(&self, event: &str, status: &str) {
        use std::io::Write;
        let mut file = std::fs::OpenOptions::new().create(true).append(true)
            .open("/tmp/pqc-individual.events").expect("case event file");
        writeln!(file, "PQC_CASE_EVENT {{\"event\":\"{}\",\"id\":\"IID::{}\",\"status\":\"{}\"}}", event, self.id, status).expect("case event write");
    }
    fn new(id: String) -> Self {
        let case = Self { id, passed: false }; case.event("case_start", ""); case
    }
}
impl Drop for PqcCase {
    fn drop(&mut self) {
        self.event("case_result", if std::thread::panicking() { "FAILED" }
                   else if self.passed { "PASSED" } else { "SKIPPED" });
    }
}
""".replace("IID", iid)


def c_helper(iid: str) -> str:
    return r"""
/* Reporting only. Each terminal event is emitted at an existing verdict. */
#include <stdio.h>
#include <string.h>
static char pqc_active[1024];
static void pqc_event(const char *event, const char *id, const char *status) {
    FILE *f = fopen("/tmp/pqc-individual.events", "a");
    if (!f) { perror("case event file"); abort(); }
    fprintf(f, "PQC_CASE_EVENT {\"event\":\"%s\",\"id\":\"IID::%s\",\"status\":\"%s\"}\n", event, id, status);
    if (fclose(f)) abort();
}
static void pqc_begin(const char *id) {
    snprintf(pqc_active, sizeof(pqc_active), "%s", id);
    pqc_event("case_start", pqc_active, "");
}
static void pqc_end(const char *status) {
    if (*pqc_active) { pqc_event("case_result", pqc_active, status); *pqc_active = 0; }
}
""".replace("IID", iid)
