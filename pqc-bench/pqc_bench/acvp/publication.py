"""Publish the opt-in ACVP task and reference modification without changing grading."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

from pqc_bench.model_visible_issue import BENCH_ROOT, load_issue_fields

ACVP_ROOT = BENCH_ROOT / "acvp"
# None explicitly means no implementation modification is required. Missing files
# for the other instances must fail publication, never silently become empty.
PATCH_FILES = {
    "RustCrypto__signatures-877": "external-mu.patch",
    "Xor-el__CryptoLib4Pascal-115": "external-mu.patch",
    "cloudflare__circl-470": "decapsulation-key-check.patch",
    "cloudflare__circl-480": "external-mu.patch",
    "cloudflare__circl-512": None,
    "open-quantum-safe__liboqs-1919": "external-mu.patch",
    "open-quantum-safe__liboqs-2175": None,
    "openjdk__jdk-21478": None,
    "openjdk__jdk-21364": "external-mu.patch",
    "openssl__openssl-26715-a": None,
    "openssl__openssl-26715-b": None,
    "orion-rs__orion-431": "decapsulation-key-bytes.patch",
    "orion-rs__orion-654": "internal-api.patch",
    "randombit__botan-3893": "expanded-private-keys.patch",
    "vlang__v-26711": None,
}


def load_acvp_fields(instance_id: str, acvp_root: Path = ACVP_ROOT) -> dict:
    """Load the separate full-scope task and incremental reference diff."""
    if instance_id not in PATCH_FILES:
        raise ValueError(f"{instance_id}: no reviewed ACVP publication mapping")
    issue = load_issue_fields(instance_id, acvp_root / "issues")
    if issue is None:
        raise ValueError(f"{instance_id}: no enforced ACVP issue to publish")
    filename = PATCH_FILES[instance_id]
    directory = acvp_root / "patches" / instance_id
    expected = {directory / filename} if filename else set()
    if set(directory.glob("*.patch")) != expected:
        raise ValueError(f"{instance_id}: ACVP patch files differ from the reviewed mapping")
    patch = (directory / filename).read_text(encoding="utf-8") if filename else ""
    if filename and (not patch.strip() or not patch.endswith("\n")):
        raise ValueError(f"{instance_id}: ACVP patch must be a nonempty newline-terminated diff")
    return {"acvp_issue": issue, "acvp_patch": patch}


def sync_acvp_fields(manifest: Path, acvp_root: Path = ACVP_ROOT) -> int:
    """Atomically refresh only ACVP fields, streaming the large manifest."""
    seen: set[str] = set()
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=manifest.parent, delete=False
    ) as output:
        temporary = Path(output.name)
        try:
            with manifest.open(encoding="utf-8") as source:
                for line in source:
                    if not line.strip():
                        output.write(line)
                        continue
                    row = json.loads(line)
                    if "_pqc_bench_artifact" in row:
                        raise ValueError("Restore a compact manifest before updating ACVP fields")
                    instance_id = row["instance_id"]
                    if instance_id in seen:
                        raise ValueError(f"{instance_id}: duplicate instance")
                    seen.add(instance_id)
                    row.update(load_acvp_fields(instance_id, acvp_root))
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
            output.close()
            temporary.replace(manifest)
        finally:
            temporary.unlink(missing_ok=True)
    return len(seen)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", type=Path, nargs="+")
    args = parser.parse_args()
    for manifest in args.manifests:
        print(f"{manifest}: updated {sync_acvp_fields(manifest)} instances")


if __name__ == "__main__":
    main()
