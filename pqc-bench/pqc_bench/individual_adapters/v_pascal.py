"""Instrument native V assertions and Pascal vector callbacks/trials."""

import re
from .common import Builder, block_end
from .scenarios import records


def vlang(b: Builder):
    path = "vlib/x/crypto/mldsa/mldsa_test.v"
    source = b.read(path)
    fixture = "vlib/x/crypto/mldsa/testdata/vectors.json"
    vectors = b.json(fixture)
    edits = []
    # Case boundaries follow the PR's input loops, not its coefficient assertions.
    for match in re.finditer(r"fn (test_\w+)\(\) \{", source):
        fn = match[1]
        opening = source.index("{", match.start(), match.end())
        end = block_end(source, opening)
        body = source[opening + 1 : end]
        parent = path + "::x.crypto.mldsa." + fn
        if fn == "test_keygen_sign_verify":
            marker = "for tv in test_vecs {"
            body = body.replace(marker, "for pqc_index, tv in test_vecs {")
            marker = "for pqc_index, tv in test_vecs {"
            cases = [(f"Vector_{i}", v) for i, v in enumerate(vectors)]
            identity = "'" + fn + "/Vector_${pqc_index}'"
        elif fn == "test_prehash_sign_verify":
            marker = "for ph in prehashes {"
            params = ["ml_dsa_44", "ml_dsa_65", "ml_dsa_87"]
            hashes = [
                "sha2_256",
                "sha2_384",
                "sha2_512",
                "sha3_256",
                "sha3_512",
                "shake_128",
                "shake_256",
            ]
            cases = [(f"{p}/{h}", [p, h]) for p in params for h in hashes]
            identity = "'" + fn + "/${kind}/${ph}'"
        elif "for kind in [" in body:
            marker = re.search(r"for kind in \[[^\]]+\] \{", body)[0]
            cases = [(p, p) for p in ["ml_dsa_44", "ml_dsa_65", "ml_dsa_87"]]
            identity = "'" + fn + "/${kind}'"
        elif "for val in [" in body:
            marker = re.search(r"for val in \[[^\]]+\] \{", body)[0]
            expressions = [
                v.strip() for v in marker.split("[", 1)[1].split("]", 1)[0].split(",")
            ]
            cases = [
                (f"ValueCase_{i}", {"expression": value})
                for i, value in enumerate(expressions)
            ]
            body = body.replace(
                marker, marker.replace("for val", "for pqc_value_index, val"), 1
            )
            marker = marker.replace("for val", "for pqc_value_index, val")
            identity = "'" + fn + "/ValueCase_${pqc_value_index}'"

        else:
            marker = None
            cases = [("scenario", fn)]
            identity = "'" + fn + "/scenario'"
        for key, data in cases:
            b.add(
                fn + "/" + key,
                parent,
                [b.files[path], data],
                unit="vector" if fn == "test_keygen_sign_verify" else "scenario",
                algorithm="ML-DSA"
                if "field_" not in fn and "ntt_" not in fn and "power2_" not in fn
                else "arithmetic",
                operation=fn,
                group={"test": fn},
                **(
                    {"case_parameters": {"value_expression": data["expression"]}}
                    if isinstance(data, dict) and "expression" in data
                    else {}
                ),
                **({"fixture": fixture} if fn == "test_keygen_sign_verify" else {}),
            )
        if marker:
            start = body.index(marker)
            first = body.index("{", start)
            last = block_end(body, first)
        else:
            first, last = -1, len(body)
        portion = body[first + 1 : last]

        def assertion(m):
            expr = m[1]
            depth = 0
            split = len(expr)
            quote = None
            escape = False
            for i, ch in enumerate(expr):
                if quote:
                    if escape:
                        escape = False
                    elif ch == "\\":
                        escape = True
                    elif ch == quote:
                        quote = None
                elif ch in "'\"":
                    quote = ch
                elif ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                elif ch == "," and depth == 0:
                    split = i
                    break
            return "assert pqc_check(" + expr[:split] + ", pqc_id)" + expr[split:]

        portion = re.sub(r"assert ([^\n]+)", assertion, portion)
        portion = (
            "\npqc_id := "
            + identity
            + '\npqc_event("case_start", pqc_id, "")\n'
            + portion
            + '\npqc_event("case_result", pqc_id, "PASSED")\n'
        )
        body = body[: first + 1] + portion + body[last:]
        edits.append((opening + 1, end, body))
    for start, end, text in reversed(edits):
        source = source[:start] + text + source[end:]
    source += r"""
fn pqc_event(event string, id string, status string) {
    mut file := os.open_append('/tmp/pqc-individual.events') or { panic(err) }
    file.writeln('PQC_CASE_EVENT {"event":"${event}","id":"IID::${id}","status":"${status}"}') or { panic(err) }
    file.close()
}
fn pqc_check(ok bool, id string) bool {
    if !ok { pqc_event('case_result', id, 'FAILED') }
    return ok
}
""".replace("IID", b.iid)
    # V strings use single quotes.
    source = source.replace(
        'pqc_event("case_start", pqc_id, "")', "pqc_event('case_start', pqc_id, '')"
    ).replace(
        'pqc_event("case_result", pqc_id, "PASSED")',
        "pqc_event('case_result', pqc_id, 'PASSED')",
    )
    b.edit(path, source)
    return b.finish()


def pascal(b: Builder):
    path = "CryptoLib.Tests/src/Crypto/MlDsaTests.pas"
    source = b.read(path)
    # Fixture callbacks retain their existing file identity and record order.
    fixture_parent = {}
    for m in re.finditer(
        r"procedure TTestMlDsa\.(Test\w+);([\s\S]*?)(?=\n(?:procedure|function) |\ninitialization)",
        source,
    ):
        fn, body = m[1], m[2]
        files = re.findall(r"(?:RunVectors|RunSignerKat)\('([^']+)'", body)
        for fixture in files:
            fixture_parent[fixture] = fn
    for fixture, parent in fixture_parent.items():
        full = "CryptoLib.Tests/Data/" + fixture
        for i, (_, record) in enumerate(records(b.read(full)), 1):
            random = record.get("checkRandomDistinct", "").lower() == "true"
            group = {"test": parent}
            for key in ("tgId", "testType", "parameterSet", "deterministic"):
                if key in record:
                    group[key] = int(record[key]) if key == "tgId" else record[key]
            if "parameterSet" not in group:
                param = re.search(r"ml[-_]?dsa[-_]?(44|65|87)", fixture, re.I)
                if param:
                    group["parameterSet"] = "ML-DSA-" + param[1]
            metadata = {"tcId": int(record["tcId"])} if "tcId" in record else {}
            if "mode" in record:
                metadata["mode"] = record["mode"]
            b.add(
                f"{fixture}/Record_{i}",
                f"TTestMlDsa.{parent}",
                [record, b.files[path]],
                reproducibility="uncontrolled" if random else "deterministic",
                fixture=full,
                algorithm="ML-DSA",
                operation=record.get("mode", parent),
                group=group,
                record=i,
                **metadata,
            )
    # These loops already run 241 message lengths, two keys and two signatures.
    for param in (44, 65, 87):
        fn = f"TestConsistency{param}"
        for length in list(range(128)) + list(range(128, 2049, 17)):
            for key in range(2):
                for signature in range(2):
                    b.add(
                        f"{fn}/Length_{length}/Key_{key}/Signature_{signature}",
                        f"TTestMlDsa.{fn}",
                        [b.files[path], param, length, key, signature],
                        unit="trial",
                        reproducibility="uncontrolled",
                        algorithm="ML-DSA",
                        operation="sign_verify",
                        group={
                            "parameterSet": f"ML-DSA-{param}",
                            "messageLength": length,
                        },
                    )
        source = source.replace(
            f"procedure TTestMlDsa.{fn};\nbegin",
            f"procedure TTestMlDsa.{fn};\nbegin\n PqcParent := '{fn}';",
        )
    marker = "for LJ := 0 to 1 do\n      begin"
    begin = "\n PqcBegin(PqcParent + '/Length_' + IntToStr(LMsgLen) + '/Key_' + IntToStr(LI) + '/Signature_' + IntToStr(LJ));\n try\n"
    source = source.replace(marker, marker + begin, 1)
    marker = (
        "CheckTrue(LSigner.VerifySignature(LSignature), 'consistency verify failed');"
    )
    source = source.replace(
        marker,
        marker + "\n except PqcEnd('FAILED'); raise; end;\n PqcEnd('PASSED');",
        1,
    )
    for fn in ("TestHashMlDsaRandomSig", "TestMlDsaRandomSig"):
        start = source.index("procedure TTestMlDsa." + fn + ";")
        opening = source.index("\nbegin", start)
        end = source.index("\nend;", opening)
        body = source[opening + 6 : end]
        source = (
            source[: opening + 6]
            + f"\n PqcBegin('{fn}');\n try"
            + body
            + "\n except PqcEnd('FAILED'); raise; end;\n PqcEnd('PASSED');"
            + source[end:]
        )
        b.add(
            fn,
            "TTestMlDsa." + fn,
            [b.files[path], fn],
            unit="trial",
            reproducibility="uncontrolled",
            algorithm="ML-DSA",
            operation="sign_verify",
            group={"test": fn},
        )
    b.edit(path, source)
    path = "CryptoLib.Tests/src/Utils/Parsers/RspTxtVectorParser.pas"
    source = b.read(path)
    declarations = """
var PqcParent: string;
procedure PqcBegin(const Id: string);
procedure PqcEnd(const Status: string);

"""
    helper = """
var PqcActive: string;
procedure PqcEvent(const Event, Id, Status: string);
var F: TextFile;
begin
  AssignFile(F, '/tmp/pqc-individual.events');
  if FileExists('/tmp/pqc-individual.events') then Append(F) else Rewrite(F);
  try
    WriteLn(F, 'PQC_CASE_EVENT {"event":"' + Event + '","id":"IID::' + Id + '","status":"' + Status + '"}');
  finally CloseFile(F); end;
end;
procedure PqcBegin(const Id: string);
begin PqcActive := Id; PqcEvent('case_start', Id, ''); end;
procedure PqcEnd(const Status: string);
begin PqcEvent('case_result', PqcActive, Status); PqcActive := ''; end;

""".replace("IID", b.iid)
    source = source.replace(
        "\nimplementation", declarations + "implementation\n" + helper, 1
    )
    source = source.replace(
        "LPair: TPair<string, string>;",
        "LPair: TPair<string, string>;\n  PqcRecord: Integer;",
        1,
    )
    source = source.replace(
        "LContent := TCryptoLibTestResourceLoader",
        "PqcRecord := 0;\n  LContent := TCryptoLibTestResourceLoader",
        1,
    )
    call = "ACallback.OnVector(ARelativePath, LCopy);"
    wrapped = """Inc(PqcRecord);
          PqcBegin(ARelativePath + '/Record_' + IntToStr(PqcRecord));
          try
            ACallback.OnVector(ARelativePath, LCopy);
          except PqcEnd('FAILED'); raise; end;
          PqcEnd('PASSED');"""
    if source.count(call) != 2:
        raise ValueError("Pascal callback anchors changed")
    source = source.replace(call, wrapped)
    b.edit(path, source)
    return b.finish()
