"""Build explicit test-only failure controls; never an implementation finding."""

import argparse
import copy
import difflib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from pqc_bench.individual_cases import read_json, text_hash, write_new


def make_control(bundle: Path, source: Path, output: Path):
    catalog = read_json(bundle / "catalog.json")
    iid = catalog["instance_id"]
    patch = (bundle / "reporting.patch").read_text()
    paths = re.findall(r"^\+\+\+ b/(.+)$", patch, re.M)
    if not paths:
        paths = ["sign/slhdsa/acvp_test.go"]
    with tempfile.TemporaryDirectory(prefix="pqc-case-control-") as tmp:
        root = Path(tmp)
        for path in paths:
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes((source / path).read_bytes())
        if patch:
            subprocess.run(
                ["git", "apply", "--whitespace=nowarn", "-"],
                input=patch,
                text=True,
                cwd=root,
                check=True,
                capture_output=True,
            )
        changed = False
        for path in paths:
            s = (root / path).read_text()
            new = s
            if iid.startswith("cloudflare") and not changed:
                if iid.endswith("512"):
                    new = s.replace(
                        "acvpKeygen(t, group.ParameterSet,",
                        'if ti == 0 { t.Fatal("individual case negative control") }; acvpKeygen(t, group.ParameterSet,',
                        1,
                    )
                else:
                    marker = "func(t *testing.T) {\n"
                    anchor = (
                        't.Run(fmt.Sprintf("TgID_%d/TcID_%d", group.TgID, test.TcID), '
                        + marker
                    )
                    new = s.replace(
                        anchor,
                        anchor
                        + 'if group.TgID == 1 && test.TcID == 1 { t.Fatal("individual case negative control") }\n',
                        1,
                    )
            elif iid.startswith(("RustCrypto", "orion-rs")) and not changed:
                new = re.sub(
                    r"(let mut pqc_case = PqcCase::new\([^\n]+;)",
                    r'\1\nassert!(false, "individual case negative control");',
                    s,
                    count=1,
                )
            elif iid.startswith("openjdk"):
                new = s.replace(
                    'pqcEvent("case_start", pqcId, "");\n                try {',
                    'pqcEvent("case_start", pqcId, "");\n                try {\n if (pqcId.equals("keyGen/TgID_1/TcID_1")) throw new AssertionError("individual case negative control");',
                    1,
                )
            elif iid.endswith("liboqs-1919"):
                new = s.replace(
                    "        yield\n",
                    '        if mode == "keyGen" and tg == 1 and tc == 1:\n            raise AssertionError("individual case negative control")\n        yield\n',
                    1,
                )
            elif iid.endswith("liboqs-2175") and path == "tests/test_sig.c":
                new = s.replace(
                    'if (rc != OQS_SUCCESS) {\n\t\tfprintf(stderr, "ERROR: OQS_SIG_sign failed',
                    'if (rc != OQS_SUCCESS || !strcmp(method_name, "SLH_DSA_PURE_SHA2_128S")) {\n\t\tfprintf(stderr, "ERROR: OQS_SIG_sign failed',
                    1,
                )
            elif iid.startswith("openssl") and path == "test/ml_dsa_test.c":
                new = s.replace(
                    "static int ml_dsa_keygen_test_pqc_body(int tst_id)\n{",
                    "static int ml_dsa_keygen_test_pqc_body(int tst_id)\n{\n    if (tst_id == 0) { TEST_true(0); return 0; }",
                    1,
                )
            elif iid.startswith("randombit"):
                anchor = 'Test::Result result(Botan::fmt("PQC KAT for {} with parameters {}", algo_name(), params));'
                new = s.replace(
                    anchor,
                    anchor
                    + '\n if (params == "ML-KEM-512" && pqc_counts[params] == 1) result.test_failure("individual case negative control");',
                    1,
                )
            elif iid.startswith("vlang"):
                new = s.replace(
                    "pqc_check(pk_hash[..] == expected_pk_hash,",
                    "pqc_check(pqc_index != 0 && pk_hash[..] == expected_pk_hash,",
                    1,
                )
            elif iid.startswith("Xor-el") and path.endswith("RspTxtVectorParser.pas"):
                anchor = "            ACallback.OnVector(ARelativePath, LCopy);"
                new = s.replace(
                    anchor,
                    "            if (PqcRecord = 1) and (ARelativePath = 'Crypto/Pqc/MlDsa/ML-DSA-keyGen.txt') then raise Exception.Create('individual case negative control');\n"
                    + anchor,
                    1,
                )
            if new != s:
                changed = True
                (root / path).write_text(new)
        if not changed:
            raise ValueError("negative control anchor was not found: " + iid)
        control = "".join(
            "".join(
                difflib.unified_diff(
                    (source / p).read_text().splitlines(True),
                    (root / p).read_text().splitlines(True),
                    fromfile="a/" + p,
                    tofile="b/" + p,
                )
            )
            for p in paths
        )
    catalog = copy.deepcopy(catalog)
    catalog["adapter_revision"] += "-negative-control"
    catalog["adapter_patch_sha256"] = text_hash(control)
    catalog["validation_control"] = (
        "Deliberately inject a failing check into the PR test; not an implementation bug or model result."
    )
    output.mkdir(parents=True, exist_ok=False)
    write_new(output / "catalog.json", catalog)
    (output / "reporting.patch").write_text(control)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle-root", type=Path, required=True)
    p.add_argument("--source-root", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    for bundle in sorted(args.bundle_root.iterdir()):
        if (bundle / "catalog.json").is_file():
            make_control(
                bundle, args.source_root / bundle.name, args.output / bundle.name
            )
            print(bundle.name, flush=True)


if __name__ == "__main__":
    main()
