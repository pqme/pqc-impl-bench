"""Reproduce the two-task OpenSSL experiment from pinned upstream commits."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import tempfile
from pathlib import Path
import subprocess
import sys

BENCH = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BENCH))
from pqc_bench.individual_adapters.build import build

HERE = Path(__file__).resolve().parent
ORIGINAL = "openssl__openssl-26715"
BASE = "c8932aa94f8600cc6b11df1784f53e3ca6c2bdcc"
BOUNDARY = "1c2ac86c44e520114a884d33e1e7fbb0db7b7fba"
HEAD = "005d530e1e2f1139a947a1e6d5bf5cbcb0003a0c"
FAMILIES = {"ML-DSA": (BASE, BOUNDARY, 47, 615), "ML-KEM": (BOUNDARY, HEAD, 7, 435)}


# Task IDs follow upstream history order: ML-DSA landed first (a), then ML-KEM (b).
SUFFIX = {"ML-DSA": "-a", "ML-KEM": "-b"}


def git(repo, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "core.attributesFile=" + str(HERE / "binary.gitattributes"),
            "-C",
            str(repo),
            *args,
        ]
    )


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def task_issue(original, family, conformance=False):
    kem = family == "ML-KEM"
    source = original["acvp_issue" if conformance else "issue"]
    requirements = original["issue"]["requirements"]
    selected = [*range(1, 7), 20] if kem else [*range(7, 15), 16]
    names = [family + "-" + str(n) for n in ((512, 768, 1024) if kem else (44, 65, 87))]
    reqs = [
        "A normal build makes "
        + ", ".join(f"`{n}`" for n in names)
        + " available from the default provider."
    ]
    reqs += [requirements[i] for i in selected]
    reqs += [
        f"All three {family} parameter sets are available in a FIPS-enabled provider build, with power-up known-answer tests, pairwise consistency tests and self-test reporting.",
        f"{family} keys support raw, seed-only, expanded private-key, PKCS #8, SubjectPublicKeyInfo, text, import, export, encoder and decoder flows.",
        f"Command-line key-generation and public-key utility flows accept {family} and its documented options.",
        (
            "ML-KEM and its introduced hybrid groups work in the supported TLS configurations."
            if kem
            else "ML-DSA certificates and TLS signature-algorithm negotiation work with the registered IANA names."
        ),
        f"Temporary {family} private material is cleared when no longer needed, and imported private keys with inconsistent embedded public-key data fail validation.",
    ]
    if conformance:
        extra = source["requirements"][len(requirements) :]
        reqs += extra[:2] if kem else extra[2:]
    indexes = [1, 4, 6, 7, 8] if kem else [2, 3, 5, 6, 7, 9]
    provider = copy.deepcopy(source["interface"][0])
    provider["name"] = family + " provider algorithms"
    sizes = (
        "Public/private key, ciphertext and shared-secret lengths are respectively: ML-KEM-512: 800/1632/768/32 bytes; ML-KEM-768: 1184/2400/1088/32; ML-KEM-1024: 1568/3168/1568/32."
        if kem
        else "Public/private key and signature lengths are respectively: ML-DSA-44: 1312/2560/2420 bytes; ML-DSA-65: 1952/4032/3309; ML-DSA-87: 2592/4896/4627."
    )
    params = (
        ["OSSL_PKEY_PARAM_ML_KEM_SEED"]
        if kem
        else [
            "OSSL_PKEY_PARAM_ML_DSA_SEED",
            "OSSL_SIGNATURE_PARAM_DETERMINISTIC",
            "OSSL_SIGNATURE_PARAM_MESSAGE_ENCODING",
            "OSSL_SIGNATURE_PARAM_TEST_ENTROPY",
            "OSSL_SIGNATURE_PARAM_CONTEXT_STRING",
        ]
    )
    provider["description"] = (
        "Exact lookup names: "
        + ", ".join(f"`{n}`" for n in names)
        + ". "
        + sizes
        + " Expose the generated identifiers "
        + ", ".join(f"`{p}`" for p in params)
        + "."
    )
    interface = [provider] + [copy.deepcopy(source["interface"][i]) for i in indexes]
    for item in interface:
        if item["name"] == "EVP_PKEY key generation":
            item["description"] = (
                '`EVP_PKEY_keygen_init` on a context from `EVP_PKEY_CTX_new_from_name(NULL, "<parameter set>", NULL)` accepts the octet string `"seed"`: '
                + ("the 64-byte `d || z`." if kem else "the 32-byte seed.")
                + ' The generated key exports its raw public key as `"pub"` and expanded private key as `"priv"` through `EVP_PKEY_get_octet_string_param`.'
            )
        if item["name"] == "EVP_PKEY import":
            item["description"] = (
                '`EVP_PKEY_fromdata` accepts `"pub"`, `"priv"`, or `"seed"`. Public-key import rejects invalid FIPS 203 modulus encodings; expanded private-key import rejects an inconsistent embedded public-key hash.'
                if kem
                else '`EVP_PKEY_fromdata` accepts `"pub"` and `"priv"`. Reject inconsistent public/private material, wrong lengths and incompatible parameter types.'
            )
    statement = (
        f"# Integrate {family} into OpenSSL\n\nOpenSSL needs native final-standard {family} support through its provider and EVP interfaces. Implement all three parameter sets with consistent key management, "
        + ("encapsulation, decapsulation" if kem else "signing, verification")
        + ", and encoded-key handling. Preserve the declared API contracts and integrate provider, command-line and TLS support. FIPS-provider availability does not imply FIPS certification."
    )
    if kem:
        statement += " ML-DSA is already present at the starting commit; retain its existing behavior."
    statement += " After running `./Configure`, run `make errors` before compiling to regenerate the error definitions from the checked-out sources."
    return dict(problem_statement=statement, requirements=reqs, interface=interface)


def markdown(issue):
    return (
        issue["problem_statement"]
        + "\n\n## Requirements\n\n"
        + "\n\n".join("- " + r for r in issue["requirements"])
        + "\n\n## Interface\n\n"
        + "\n\n".join(
            f"### {i['name']}\n\nKind: {i['kind']}\nLocation: {i['location']}\n\n{i['description']}"
            for i in issue["interface"]
        )
        + "\n"
    )


def verify_trees(repo, rows):
    """Apply test and gold to a private index; require each exact upstream tree."""
    results = []
    for row in rows:
        with tempfile.TemporaryDirectory(prefix="openssl-split-index-") as directory:
            env = {**os.environ, "GIT_INDEX_FILE": directory + "/index"}

            def indexed(*args, content=None):
                return (
                    subprocess.check_output(
                        ["git", "-C", str(repo), *args], env=env, input=content
                    )
                    .decode()
                    .strip()
                )

            indexed("read-tree", row["base_commit"])
            for key in ("test_patch", "patch"):
                indexed(
                    "apply",
                    "--cached",
                    "--binary",
                    "--whitespace=nowarn",
                    "-",
                    content=row[key].encode(),
                )
            actual = indexed("write-tree")
            expected = indexed(
                "rev-parse", row["pqc_bench"]["derivation"]["upstream_head"] + "^{tree}"
            )
            if actual != expected:
                raise ValueError("Split does not reconstruct the upstream tree")
            results.append(
                {
                    "instance_id": row["instance_id"],
                    "tree": actual,
                    "exact_upstream_tree": True,
                }
            )
    dump(HERE / "tree_validation.json", results)


def prepare(repo, source_root, kem_image):
    original = next(
        json.loads(line)
        for line in (BENCH / "instances.jsonl").open()
        if json.loads(line)["instance_id"] == ORIGINAL
    )
    old_catalog = json.loads(
        (
            BENCH / "experiments/individual_cases/adapters" / ORIGINAL / "catalog.json"
        ).read_text()
    )
    rows, inventory, provenance = [], [], []
    for family, (base, head, pr_count, acvp_count) in FAMILIES.items():
        iid = ORIGINAL + SUFFIX[family]
        row = copy.deepcopy(original)
        row.update(
            instance_id=iid, base_commit=base, title=f"Integrate {family} into OpenSSL"
        )
        paths = git(repo, "diff", "--name-only", base, head).decode().splitlines()
        tests = [p for p in paths if p.startswith(("test/", "fuzz/"))]
        implementation = [p for p in paths if p not in tests]
        row["patch"] = git(
            repo, "diff", "--binary", base, head, "--", *implementation
        ).decode()
        row["test_patch"] = git(
            repo, "diff", "--binary", base, head, "--", *tests
        ).decode()
        row["acvp_patch"] = ""
        row["issue"] = task_issue(original, family)
        row["acvp_issue"] = task_issue(original, family, True)
        row["pr_body"] = row["issue"]["problem_statement"]
        # Fresh observations replace all inherited grading metadata after validation.
        row["FAIL_TO_PASS"], row["PASS_TO_PASS"] = [], []
        pb = row["pqc_bench"]
        for key in ("grading", "counts", "categories", "validated_at"):
            pb.pop(key, None)
        pb["algorithm_family"] = family
        selection = (
            "test_ml_dsa"
            if family == "ML-DSA"
            else "test_internal_ml_kem test_evp_extra_ml_kem"
        )
        guard = (
            "30-test_ml_dsa.t" if family == "ML-DSA" else "03-test_internal_ml_kem.t"
        )
        command = f"test -f test/recipes/{guard} && ./Configure no-shared no-docs && make errors && make -j4 && HARNESS_JOBS=4 make test TESTS='{selection}'"
        pb["execution"]["test_command"] = command
        pb["execution"].pop("recipe_digest", None)
        if family == "ML-KEM":
            pb["execution"]["base_image"] = kem_image
        pb["derivation"] = {
            "source_instance": ORIGINAL,
            "upstream_base": base,
            "upstream_head": head,
            "split": "sequential-upstream-history",
            "expected_pr_cases": pr_count,
            "published_acvp_cases": acvp_count,
        }
        selected_files = {
            p
            for p in old_catalog["source_files"]
            if ("ml_dsa" in p) == (family == "ML-DSA")
        }
        root = source_root / iid
        extracted = []
        for path in sorted(selected_files):
            raw = git(repo, "show", f"{head}:{path}")
            dst = root / path
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw)
            assert hashlib.sha256(raw).hexdigest() == old_catalog["source_files"][path]
            extracted.append({"path": path, "sha256": hashlib.sha256(raw).hexdigest()})
        inventory.append(
            {
                "instance_id": iid,
                "base_commit": base,
                "test_patch_sha256": hashlib.sha256(
                    row["test_patch"].encode()
                ).hexdigest(),
                "extracted_source_files": extracted,
            }
        )
        provenance.append(
            {
                "instance_id": iid,
                "base": base,
                "head": head,
                "implementation_paths": implementation,
                "test_paths": tests,
                "gold_sha256": hashlib.sha256(row["patch"].encode()).hexdigest(),
                "test_sha256": hashlib.sha256(row["test_patch"].encode()).hexdigest(),
            }
        )
        rows.append(row)
        for key in ("issue", "acvp_issue"):
            dest = HERE / "issues" / f"{iid}.{key}.md"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(markdown(row[key]))
    verify_trees(repo, rows)
    dump(HERE / "source_inventory.json", {"instances": inventory})
    dump(HERE / "provenance.json", provenance)
    for row in rows:
        iid = row["instance_id"]
        catalog, patch = build(row, source_root / iid, HERE / "source_inventory.json")
        assert (
            len(catalog["cases"]) == row["pqc_bench"]["derivation"]["expected_pr_cases"]
        )
        dump(HERE / "adapters" / iid / "catalog.json", catalog)
        (HERE / "adapters" / iid / "reporting.patch").write_text(patch)
    (HERE / "instances.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    )
    print("Prepared two experimental tasks; run validate.py before grading candidates.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument(
        "--kem-image",
        required=True,
        help="Local base image at the pinned ML-DSA-complete commit",
    )
    args = parser.parse_args()
    prepare(args.repo, args.source_root, args.kem_image)
