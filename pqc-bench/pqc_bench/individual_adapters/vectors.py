"""Adapters for PR tests which iterate JSON vectors."""

import re
import io
import json
import zipfile

from pqc_bench.individual_cases import pilot_catalog
from .common import Builder, rust_helper, wrap_blocks


def rust(b: Builder):
    crypto = b.iid.startswith("RustCrypto")
    for path in sorted(b.files):
        if not path.endswith(".rs") or (not crypto and "/nist_" not in path):
            continue
        source = b.read(path)
        if crypto:
            fixture = path[:-3] + ".json"
            mode = b.json(fixture)["mode"]
            parent = re.search(r"fn (acvp_\w+)\(", source)[1]
            marker = r"for tc in tg.tests(?:\.iter\(\))? \{"
            identity = f'format!("{mode}/TgID_{{}}/TcID_{{}}", tg.id, tc.id)'
            source = wrap_blocks(
                source,
                marker,
                lambda m: f"let mut pqc_case = PqcCase::new({identity});\n",
                lambda m: "\npqc_case.passed = true;\n",
            )
        else:
            fixture = next(p for p in b.files if p.endswith(".json") and p in source)
            mode = b.json(fixture)["mode"]
            parent = (
                path.removeprefix("tests/").removesuffix(".rs").replace("/", "::")
                + "::"
                + re.search(r"fn (test_\w+)\(", source)[1]
            )
            identity = (
                f'format!("{mode}/TgID_{{}}/TcID_{{}}", test_group.tgId, test.tcId)'
            )
            source = wrap_blocks(
                source,
                r"for test in test_group.tests.iter\(\) \{",
                lambda m: f"let mut pqc_case = PqcCase::new({identity});\n",
                lambda m: "",
            )
            source = source.replace(
                "tests_run += 1;", "tests_run += 1; pqc_case.passed = true;"
            )
        b.vectors(fixture, parent)
        b.edit(path, source + rust_helper(b.iid))
    return b.finish()


def go(b: Builder):
    if b.iid.endswith("-512"):
        catalog = pilot_catalog(b.row)
        by_id = {c["id"]: c for c in catalog["cases"]}
        for mode, title, operation in [
            ("keyGen", "Keygen", "keyGen"),
            ("sigGen", "Sign", "sigGen"),
            ("verify", "Verify", "sigVer"),
        ]:
            documents = {}
            for kind in ("prompt", "results"):
                fixture = f"sign/slhdsa/testdata/{mode}_{kind}.json.zip"
                with zipfile.ZipFile(io.BytesIO(b.bytes(fixture))) as archive:
                    members = [
                        name for name in archive.namelist() if name.endswith(".json")
                    ]
                    if len(members) != 1:
                        raise ValueError("ambiguous PR vector archive")
                    documents[kind] = json.loads(archive.read(members[0]))
            expected = {
                (g["tgId"], c["tcId"]): c
                for g in documents["results"]["testGroups"]
                for c in g["tests"]
            }
            group = next(g for g in documents["prompt"]["testGroups"] if g["tgId"] == 3)
            attrs = {k: v for k, v in group.items() if k != "tests"}
            for vector in group["tests"]:
                case = by_id[f"{b.iid}::TestACVP/{title}/TgID_3/TcID_{vector['tcId']}"]
                case.update(
                    operation=operation,
                    mode=operation,
                    algorithm="SLH-DSA",
                    group=attrs,
                    tcId=vector["tcId"],
                    fixture=f"sign/slhdsa/testdata/{mode}_prompt.json.zip",
                )
                from pqc_bench.individual_cases import fingerprint

                case["input_fingerprint"] = fingerprint(
                    [attrs, vector, expected[(3, vector["tcId"])]]
                )
        b.cases = catalog["cases"]
        b.read("sign/slhdsa/acvp_test.go")
        return b.finish("go")
    kem = b.iid.endswith("-470")
    directory = "kem/mlkem" if kem else "sign/mldsa"
    algorithm, standard = ("ML-KEM", "FIPS203") if kem else ("ML-DSA", "FIPS204")
    for mode in ("keyGen", "encapDecap") if kem else ("keyGen", "sigGen"):
        prefix = f"{directory}/testdata/{algorithm}-{mode}-{standard}/"
        prompt = b.json(prefix + "prompt.json.gz")
        expected = {
            c["tcId"]: c
            for g in b.json(prefix + "expectedResults.json.gz")["testGroups"]
            for c in g["tests"]
        }
        for group in prompt["testGroups"]:
            pkg = (
                directory
                if kem
                else directory + "/mldsa" + group["parameterSet"].rsplit("-", 1)[1]
            )
            attrs = {k: v for k, v in group.items() if k != "tests"}
            for case in group["tests"]:
                name = f"TestACVP/{mode}/TgID_{group['tgId']}/TcID_{case['tcId']}"
                key = name if kem else pkg.rsplit("/", 1)[1] + "/" + name
                b.add(
                    key,
                    f"github.com/cloudflare/circl/{pkg}::TestACVP/{mode}",
                    [attrs, case, expected[case["tcId"]]],
                    native_id=f"github.com/cloudflare/circl/{pkg}::{name}",
                    fixture=prefix + "prompt.json.gz",
                    algorithm=algorithm,
                    mode=mode,
                    operation=group.get("function", mode),
                    group=attrs,
                    tcId=case["tcId"],
                )
    paths = (
        [f"{directory}/acvp_test.go"]
        if kem
        else [f"{directory}/mldsa{x}/acvp_test.go" for x in (44, 65, 87)]
    )
    for path in paths:
        source = b.read(path).replace('"encoding/json"', '"encoding/json"\n"fmt"')
        source = wrap_blocks(
            source,
            r"for _, test := range group.Tests \{",
            lambda m: (
                't.Run(fmt.Sprintf("TgID_%d/TcID_%d", group.TgID, test.TcID), func(t *testing.T) {\n'
            ),
            lambda m: "\n})\n",
        )
        b.edit(path, source)
    return b.finish("go")


def java(b: Builder):
    algorithm = "ML-KEM" if b.iid.endswith("21478") else "ML-DSA"
    stem = algorithm.replace("-", "_") + "_Test"
    path = f"test/jdk/sun/security/provider/acvp/{stem}.java"
    for fixture in sorted(b.files):
        if fixture.endswith("internalProjection.json") and f"/{algorithm}-" in fixture:
            b.vectors(fixture, "test/jdk/sun/security/provider/acvp/Launcher.java")
    source = b.read(path)
    before = """String pqcId = kat.get("mode").asString() + "/TgID_" + t.get("tgId").asString() + "/TcID_" + c.get("tcId").asString();
                pqcEvent("case_start", pqcId, "");
                try {
"""
    after = """
                } catch (Exception | AssertionError e) {
                    pqcEvent("case_result", pqcId, "FAILED");
                    throw e;
                }
                pqcEvent("case_result", pqcId, "PASSED");
"""
    source = wrap_blocks(
        source,
        r'for \(var c : t.get\("tests"\).asArray\(\)\) \{',
        lambda m: before,
        lambda m: after,
    )
    helper = r"""
    static synchronized void pqcEvent(String event, String id, String status) throws java.io.IOException {
        java.nio.file.Files.writeString(java.nio.file.Path.of("/tmp/pqc-individual.events"),
            "PQC_CASE_EVENT {\"event\":\"" + event + "\",\"id\":\"IID::" + id + "\",\"status\":\"" + status + "\"}\n",
            java.nio.file.StandardOpenOption.CREATE, java.nio.file.StandardOpenOption.APPEND);
    }
""".replace("IID", b.iid)
    source = source.replace(
        f"public class {stem} {{", f"public class {stem} {{\n" + helper
    )
    b.edit(path, source)
    return b.finish()


def python_vectors(b: Builder):
    path = "tests/test_acvp_vectors.py"
    source = b.read(path)
    functions = {
        "keygen": "keyGen",
        "gen_deterministic": "sigGen",
        "gen_randomized": "sigGen",
        "ver": "sigVer",
    }
    for suffix, mode in functions.items():
        parent = f"tests/test_acvp_vectors.py::test_acvp_vec_sig_{suffix}"
        fixture = f"tests/ACVP_Vectors/ML-DSA-{mode}-FIPS204/internalProjection.json"
        b.vectors(
            fixture,
            lambda g: parent + "[" + g["parameterSet"] + "]",
            select=lambda g, c: (
                mode != "sigGen"
                or g["deterministic"] == (suffix == "gen_deterministic")
            ),
        )
        # Only the four selected signature functions are modified.
        start = source.index(f"def test_acvp_vec_sig_{suffix}(")
        end = source.find("\n@", start)
        end = len(source) if end < 0 else end
        part = source[start:end]
        lines = part.splitlines(True)
        for i in range(len(lines) - 1, -1, -1):
            if 'for testCase in variant["tests"]:' not in lines[i]:
                continue
            indent = len(lines[i]) - len(lines[i].lstrip()) + 4
            j = i + 1
            while j < len(lines) and (
                not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip()) >= indent
            ):
                j += 1
            body = [
                "    " + line if line.strip() else line for line in lines[i + 1 : j]
            ]
            header = (
                " " * indent
                + f'with _pqc_case("{mode}", variant["tgId"], testCase["tcId"]):\n'
            )
            lines[i + 1 : j] = [header] + body
        source = source[:start] + "".join(lines) + source[end:]
    helper = """
from contextlib import contextmanager

@contextmanager
def _pqc_case(mode, tg, tc):
    case_id = "IID::" + f"{mode}/TgID_{tg}/TcID_{tc}"
    def emit(event, status=""):
        with open("/tmp/pqc-individual.events", "a") as out:
            out.write("PQC_CASE_EVENT " + json.dumps(dict(event=event, id=case_id, status=status)) + "\\n")
    emit("case_start")
    try:
        yield
    except (AssertionError, Exception):
        emit("case_result", "FAILED")
        raise
    else:
        emit("case_result", "PASSED")
""".replace("IID", b.iid)
    b.edit(path, source + helper)
    return b.finish()
