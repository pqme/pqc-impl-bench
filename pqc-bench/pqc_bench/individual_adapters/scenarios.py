"""Native scenario/trial adapters. Original assertions remain authoritative."""

from collections import Counter
import re

from .common import Builder, block_end, c_helper, wrap_blocks


def records(text):
    """The fixture parsers use blank-line-delimited key/value records."""
    group, record = "", {}
    for line in text.splitlines() + [""]:
        line = line.strip()
        if line.startswith(("#", "//")):
            continue
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
        elif "=" in line:
            key, value = line.split("=", 1)
            record[key.strip()] = value.strip()
        elif not line and record:
            yield group, record
            record = {}


def botan(b: Builder):
    path = "src/tests/test_pubkey_pqc.h"
    source = b.read(path)
    specs = [
        ("PK_PQC_KEM_KAT_Test", "ml_kem", "roundtrip", "ml_kem_kat"),
        (
            "PK_PQC_KEM_ACVP_KAT_KeyGen_Test",
            "ml_kem_acvp_keygen",
            "keyGen",
            "ml_kem_acvp_kat_keygen",
        ),
        (
            "PK_PQC_KEM_ACVP_KAT_Encap_Test",
            "ml_kem_acvp_encap",
            "encapsulation",
            "ml_kem_acvp_kat_encap",
        ),
    ]
    for cls, fixture_name, operation, parent in specs:
        fixture = f"src/tests/data/pubkey/{fixture_name}.vec"
        counts = Counter()
        for params, record in records(b.read(fixture)):
            counts[params] += 1
            key = f"{operation}/{params}/Record_{counts[params]}"
            b.add(
                key,
                parent,
                [params, record],
                fixture=fixture,
                algorithm="ML-KEM",
                operation=operation,
                group={"parameterSet": params},
                record=counts[params],
            )
        start = source.index("class " + cls + " :")
        opening = source.index("{", start)
        end = block_end(source, opening)
        part = source[opening + 1 : end]
        begin = f'''static thread_local std::map<std::string, size_t> pqc_counts;
            auto pqc_id = std::string("{operation}/") + params + "/Record_" + std::to_string(++pqc_counts[params]);
            pqc_begin(pqc_id.c_str());
            try {{
'''
        # Emit before returning (a destructor would observe a moved-from Result).
        part = part.replace(
            "return result;",
            'pqc_end(result.tests_failed() == 0 ? "PASSED" : "FAILED"); return result;',
        )
        part = wrap_blocks(
            part,
            r"Test::Result run_one_test\([^\n]+\) final \{",
            lambda m: begin,
            lambda m: '\n} catch (...) { pqc_end("FAILED"); throw; }\n',
        )
        source = source[: opening + 1] + part + source[end:]
    helper = c_helper(b.iid).replace(
        "static char pqc_active", "static thread_local char pqc_active"
    )
    source = source.replace(
        "namespace Botan_Tests {", "namespace Botan_Tests {\n" + helper, 1
    )
    source = source.replace(
        '#include "test_pubkey.h"',
        '#include "test_pubkey.h"\n#include <map>\n#include <cstdlib>',
    )
    b.edit(path, source)
    return b.finish()


def oqs(b: Builder):
    path = "tests/test_sig.c"
    source = b.read(path)
    algorithms = re.findall(
        r"SLH_DSA_PURE_\w+",
        b.row["pqc_bench"]["execution"]["test_command"]
        .split("for m in ")[1]
        .split(";")[0],
    )
    contexts = (
        ["plain"]
        + [f"context_{n}" for n in (0, 61, 122, 183, 244, 255)]
        + ["null_context"]
    )
    for alg in algorithms:
        for ctx in contexts:
            b.add(
                f"{alg}/{ctx}/sign_verify",
                f"test_sig::{alg}",
                [b.files[path], alg, ctx],
                unit="trial",
                reproducibility="uncontrolled",
                algorithm="SLH-DSA",
                operation="sign_verify",
                group={"parameterSet": alg, "context": ctx},
            )
            for i in range(50):
                b.add(
                    f"{alg}/{ctx}/message_tamper/Trial_{i}",
                    f"test_sig::{alg}",
                    [b.files["tests/test_helpers.c"], alg, ctx, i],
                    unit="trial",
                    reproducibility="uncontrolled",
                    algorithm="SLH-DSA",
                    operation="message_tamper",
                    group={"parameterSet": alg, "context": ctx},
                )
        b.add(
            f"{alg}/oversized_context",
            f"test_sig::{alg}",
            [b.files[path], alg, 256],
            unit="trial",
            reproducibility="uncontrolled",
            algorithm="SLH-DSA",
            operation="context_rejection",
            group={"parameterSet": alg, "contextLength": 256},
        )
    source = source.replace(
        "static OQS_STATUS sig_test_correctness",
        c_helper(b.iid) + "\nstatic OQS_STATUS sig_test_correctness",
        1,
    )
    source = source.replace(
        "rc = OQS_SIG_sign(sig,",
        'char pqc_id[256];\n snprintf(pqc_id, sizeof(pqc_id), "%s/plain/sign_verify", method_name); pqc_begin(pqc_id);\n\trc = OQS_SIG_sign(sig,',
        1,
    )
    source = source.replace(
        "if (i % ctx_step == 0 || i == 255) {",
        'if (i % ctx_step == 0 || i == 255) {\n snprintf(pqc_id,sizeof(pqc_id),"%s/context_%zu/sign_verify",method_name,i); pqc_begin(pqc_id);',
    )
    source = source.replace(
        "rc = test_sig_bitflip(", 'pqc_end("PASSED");\n rc = test_sig_bitflip('
    )
    needle = "rc = OQS_SIG_sign_with_ctx_str(sig, signature, &signature_len, message, message_len, ctx, 256, secret_key);"
    source = source.replace(
        needle,
        'snprintf(pqc_id,sizeof(pqc_id),"%s/oversized_context",method_name); pqc_begin(pqc_id);\n'
        + needle,
    )
    source = source.replace(
        "\n\t} else {\n\t\trc = OQS_SIG_sign_with_ctx_str",
        '\n pqc_end("PASSED");\n\t} else {\n\t\trc = OQS_SIG_sign_with_ctx_str',
        1,
    )
    needle = "rc = OQS_SIG_sign_with_ctx_str(sig, signature, &signature_len, message, message_len, NULL, 0, secret_key);"
    source = source.replace(
        needle,
        'snprintf(pqc_id,sizeof(pqc_id),"%s/null_context/sign_verify",method_name); pqc_begin(pqc_id);\n'
        + needle,
    )
    source = source.replace("err:\n", 'err:\n pqc_end("FAILED");\n', 1)
    b.edit(path, source)
    path = "tests/test_helpers.c"
    source = b.read(path)
    start = source.index("OQS_STATUS test_sig_bitflip(")
    opening = source.index("{", start)
    end = block_end(source, opening)
    part = source[opening + 1 : end]
    before = """char pqc_id[256], pqc_context[64];
            if (!use_ctx) strcpy(pqc_context,"plain");
            else if (!ctx) strcpy(pqc_context,"null_context");
            else snprintf(pqc_context,sizeof(pqc_context),"context_%zu",ctx_i);
            snprintf(pqc_id,sizeof(pqc_id),"%s/%s/%s_tamper/Trial_%llu",sig->method_name,pqc_context,test == 0 ? "message" : "signature",(unsigned long long)i);
            pqc_begin(pqc_id);
"""
    part = part.replace("return OQS_ERROR;", 'pqc_end("FAILED"); return OQS_ERROR;')
    part = wrap_blocks(
        part,
        r"for \(uint64_t i = 0; i < bitflips_selected; i \+\+\) \{",
        lambda m: before,
        lambda m: '\npqc_end("PASSED");\n',
    )
    source = (
        source[:start]
        + c_helper(b.iid)
        + "\n"
        + source[start : opening + 1]
        + part
        + source[end:]
    )
    b.edit(path, source)
    return b.finish()


def openssl_dsa(b: Builder):
    path = "test/ml_dsa_test.c"
    source = b.read(path)
    b.read("test/ml_dsa.inc")
    functions = {
        "ml_dsa_keygen_test": 2,
        "ml_dsa_siggen_test": 2,
        "ml_dsa_sigver_test": 1,
        "ml_dsa_44_sign_verify_test": 12,
        "ml_dsa_65_sign_verify_test": 12,
        "ml_dsa_87_sign_verify_test": 12,
        "ml_dsa_key_dup_test": None,
        "ml_dsa_key_internal_test": None,
        "ml_dsa_keygen_drbg_test": None,
        "from_data_invalid_public_test": None,
        "from_data_bad_input_test": None,
        "ml_dsa_digest_sign_verify_test": None,
    }
    wrappers = ""
    for fn, count in functions.items():
        match = re.search(r"static int " + fn + r"\(([^)]*)\)\s*\{", source)
        if not match:
            raise ValueError(fn)
        source = source[: match.start()] + source[match.start() :].replace(
            fn + "(", fn + "_pqc_body(", 1
        )
        argument = "int pqc_index" if count is not None else "void"
        call = "pqc_index" if count is not None else ""
        makeid = (
            f'snprintf(id,sizeof(id),"{fn}/Case_%d",pqc_index);'
            if count is not None
            else f'snprintf(id,sizeof(id),"{fn}");'
        )
        wrappers += f'\nstatic int {fn}({argument}) {{ char id[256]; int ret; {makeid} pqc_begin(id); ret={fn}_pqc_body({call}); pqc_end(ret > 0 ? "PASSED" : ret < 0 ? "SKIPPED" : "FAILED"); return ret; }}\n'
        for i in range(count or 1):
            key = f"{fn}/Case_{i}" if count is not None else fn
            deterministic = fn in {
                "ml_dsa_keygen_test",
                "ml_dsa_siggen_test",
                "ml_dsa_sigver_test",
                "ml_dsa_key_dup_test",
                "ml_dsa_key_internal_test",
                "from_data_invalid_public_test",
                "from_data_bad_input_test",
            }
            b.add(
                key,
                "test_ml_dsa",
                [b.files[path], b.files["test/ml_dsa.inc"], fn, i],
                unit="scenario",
                reproducibility="deterministic" if deterministic else "uncontrolled",
                algorithm="ML-DSA",
                operation=fn,
                group={"test": fn},
            )
    source = source.replace(
        "int setup_tests(void)", wrappers + "\nint setup_tests(void)"
    )
    source = source.replace(
        "static int ml_dsa_create_keypair",
        c_helper(b.iid) + "\nstatic int ml_dsa_create_keypair",
        1,
    )
    b.edit(path, source)


def openssl_kem(b: Builder):
    for path, fn, variable, parent in [
        ("test/ml_kem_internal_test.c", "sanity_test", "ret2", "test_internal_ml_kem"),
        (
            "test/ml_kem_evp_extra_test.c",
            "test_non_derandomised_ml_kem",
            "res",
            "test_evp_extra_ml_kem",
        ),
    ]:
        source = b.read(path)
        start = source.index("static int " + fn + "(")
        opening = source.index("{", start)
        end = block_end(source, opening)
        part = source[opening + 1 : end]
        part = wrap_blocks(
            part,
            r"for \(i = 0; i < \(int\) OSSL_NELEM\(alg\); \+\+i\) \{",
            lambda m: (
                f'char pqc_id[256]; snprintf(pqc_id,sizeof(pqc_id),"{fn}/Parameter_%d",i); pqc_begin(pqc_id);\n'
            ),
            lambda m: "",
        )
        part = part.replace(
            "done:", f'done:\n pqc_end({variable} == 0 ? "PASSED" : "FAILED");', 1
        )
        source = (
            source[:start]
            + c_helper(b.iid)
            + "\n"
            + source[start : opening + 1]
            + part
            + source[end:]
        )
        for i, param in enumerate((512, 768, 1024)):
            b.add(
                f"{fn}/Parameter_{i}",
                parent,
                [b.files[path], fn, i],
                unit="scenario",
                algorithm="ML-KEM",
                operation="encapDecap",
                group={"parameterSet": f"ML-KEM-{param}"},
            )
        if "evp_extra" in path:
            # The second executable invocation exercises the native randomized path.
            fn2 = "test_ml_kem"
            source = source.replace(
                "static int test_ml_kem(void)",
                "static int test_ml_kem_pqc_body(void)",
                1,
            )
            wrapper = '\nstatic int test_ml_kem(void) { int ret; pqc_begin("test_ml_kem"); ret=test_ml_kem_pqc_body(); pqc_end(ret > 0 ? "PASSED" : "FAILED"); return ret; }\n'
            source = source.replace(
                "int setup_tests(void)", wrapper + "\nint setup_tests(void)"
            )
            b.add(
                fn2,
                parent,
                [b.files[path], fn2],
                unit="scenario",
                reproducibility="uncontrolled",
                algorithm="ML-KEM",
                operation="encapDecap",
                group={"test": fn2},
            )
        b.edit(path, source)


def openssl(b: Builder):
    family = b.row.get("pqc_bench", {}).get("algorithm_family")
    if family not in (None, "ML-KEM", "ML-DSA"):
        raise ValueError("unsupported OpenSSL algorithm family")
    if family in (None, "ML-DSA"):
        openssl_dsa(b)
    if family in (None, "ML-KEM"):
        openssl_kem(b)
    return b.finish()


def build(b):
    if b.iid.startswith("randombit"):
        return botan(b)
    if b.iid.endswith("liboqs-2175"):
        return oqs(b)
    if b.iid.startswith("openssl"):
        return openssl(b)
    if b.iid.startswith("vlang"):
        from .v_pascal import vlang

        return vlang(b)
    if b.iid.startswith("Xor-el"):
        from .v_pascal import pascal

        return pascal(b)
    raise ValueError("unsupported instance: " + b.iid)
