"""Versioned test-only entropy tapes, isolated by case and operation.

Generate outside the evaluated implementation. No operating-system fallback is
allowed. These public inputs are test fixtures, never production randomness.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import re

from pqc_bench.individual_cases import fingerprint

REVISION = "pr-fixed-inputs-v1"
SEED = "pqc-bench/workshop/pr-randomness/v1"
SIZE = 4096
DIRECTORY = "/tmp/pqc-fixed-inputs"
TRACE = "/tmp/pqc-random.events"
IDS = {
    "Xor-el__CryptoLib4Pascal-115",
    "open-quantum-safe__liboqs-2175",
    "openssl__openssl-26715",  # retired combined task; kept so its archived catalog rebuilds
}
# OpenSSL #26715 split by algorithm: -a is ML-DSA, -b is ML-KEM.
OPENSSL_SPLIT_IDS = {
    "openssl__openssl-26715-a",
    "openssl__openssl-26715-b",
}


def tape(iid: str, domain: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", domain) or any(
        p in {"", ".", ".."} for p in domain.split("/")
    ):
        raise ValueError("invalid fixed-input domain")
    return hashlib.shake_256((SEED + "\0" + iid + "\0" + domain).encode()).digest(SIZE)


def materialize(catalog: dict, root: Path):
    spec = catalog["random_inputs"]
    if (
        spec["revision"] != REVISION
        or spec["seed"] != SEED
        or spec["bytes_per_stream"] != SIZE
    ):
        raise ValueError("unknown fixed-input recipe")
    lines = []
    for domain, digest in spec["streams"].items():
        data = tape(catalog["instance_id"], domain)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("fixed-input digest mismatch: " + domain)
        path = root / (domain + ".bin")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        lines.append(digest + "  " + domain + ".bin\n")
    (root / "SHA256SUMS").write_text("".join(lines))


def replace(s: str, old: str, new: str, count=1):
    if s.count(old) != count:
        raise ValueError(
            f"fixed-input anchor: expected {count} copies of {old!r}, got {s.count(old)}"
        )
    return s.replace(old, new)


C_INPUT = r"""
/* Public, fixed test entropy. Missing or exhausted input fails closed. */
static void pqc_input(const char *domain, unsigned char out[4096]) {
    char path[1400]; FILE *f;
    if (snprintf(path, sizeof(path), "/tmp/pqc-fixed-inputs/%s.bin", domain) >= (int)sizeof(path)) abort();
    f = fopen(path, "rb");
    if (!f || fread(out, 1, 4096, f) != 4096 || fgetc(f) != EOF) { perror(path); abort(); }
    if (fclose(f)) abort();
    f = fopen("/tmp/pqc-random.events", "a");
    if (!f) abort();
    fprintf(f, "{\"domain\":\"%s\"}\n", domain);
    if (fclose(f)) abort();
}
"""
OQS_INPUT = (
    C_INPUT
    + r"""
static unsigned char pqc_entropy[4096];
static size_t pqc_offset;
static void pqc_randombytes(uint8_t *out, size_t n) {
    if (n > sizeof(pqc_entropy) - pqc_offset) { fprintf(stderr,"fixed entropy exhausted\n"); abort(); }
    memcpy(out, pqc_entropy + pqc_offset, n); pqc_offset += n;
}
static void pqc_rng(const char *domain) {
    pqc_input(domain, pqc_entropy); pqc_offset = 0;
    OQS_randombytes_custom_algorithm(pqc_randombytes);
}
"""
)
OPENSSL_INPUT = (
    C_INPUT
    + r"""
#include <openssl/rand.h>
static void pqc_rng(OSSL_LIB_CTX *ctx, const char *operation) {
    unsigned char entropy[4096]; char domain[1300];
    unsigned int strength = 256; int i;
    EVP_RAND_CTX *rng;
    OSSL_PARAM params[3];
    for (i = 0; i < 2; i++) {
        snprintf(domain, sizeof(domain), "%s/%s/%s", pqc_active, operation, i ? "private" : "public");
        pqc_input(domain, entropy);
        rng = i ? RAND_get0_private(ctx) : RAND_get0_public(ctx);
        params[0] = OSSL_PARAM_construct_octet_string(OSSL_RAND_PARAM_TEST_ENTROPY, entropy, sizeof(entropy));
        params[1] = OSSL_PARAM_construct_uint(OSSL_RAND_PARAM_STRENGTH, &strength);
        params[2] = OSSL_PARAM_construct_end();
        if (!rng || !EVP_RAND_CTX_set_params(rng, params)) abort();
    }
}
"""
)
PASCAL_INPUT = """
{ Public test fixtures; each operation gets a fresh, finite entropy stream. }
type TPqcFixedRandom = class(TFixedSecureRandom)
private
  Remaining: Int32;
public
  constructor Create(const Data: TCryptoLibByteArray);
  procedure NextBytes(const Buf: TCryptoLibByteArray); overload; override;
  procedure NextBytes(const Buf: TCryptoLibByteArray; Off, Len: Int32); overload; override;
end;
constructor TPqcFixedRandom.Create(const Data: TCryptoLibByteArray);
begin inherited Create(Data); Remaining := Length(Data); end;
procedure TPqcFixedRandom.NextBytes(const Buf: TCryptoLibByteArray);
begin NextBytes(Buf, 0, Length(Buf)); end;
procedure TPqcFixedRandom.NextBytes(const Buf: TCryptoLibByteArray; Off, Len: Int32);
begin
  if (Len < 0) or (Off < 0) or (Len > Remaining) or (Off > Length(Buf) - Len) then
    raise Exception.Create('fixed entropy exhausted or invalid request');
  if Len > 0 then inherited NextBytes(Buf, Off, Len);
  Dec(Remaining, Len);
end;
function PqcRandom(const Domain: string): ISecureRandom;
var Data: TCryptoLibByteArray; Stream: TFileStream; TraceFile: TextFile;
begin
  Stream := TFileStream.Create('/tmp/pqc-fixed-inputs/' + Domain + '.bin', fmOpenRead);
  try
    if Stream.Size <> 4096 then raise Exception.Create('invalid fixed entropy size');
    SetLength(Data, 4096);
    Stream.ReadBuffer(Data[0], 4096);
  finally Stream.Free; end;
  AssignFile(TraceFile, '/tmp/pqc-random.events');
  if FileExists('/tmp/pqc-random.events') then Append(TraceFile) else Rewrite(TraceFile);
  try WriteLn(TraceFile, '{"domain":"' + Domain + '"}'); finally CloseFile(TraceFile); end;
  Result := TPqcFixedRandom.Create(Data) as ISecureRandom;
end;
"""


def oqs(b, streams):
    path = "tests/test_sig.c"
    s = b.edits[path]
    s = replace(
        s,
        "static OQS_STATUS sig_test_correctness",
        OQS_INPUT + "\nstatic OQS_STATUS sig_test_correctness",
    )
    s = replace(
        s,
        "OQS_randombytes(magic.val, sizeof(magic_t));",
        'char pqc_domain[1024];\n snprintf(pqc_domain,sizeof(pqc_domain),"%s/magic",method_name); pqc_rng(pqc_domain);\n\tOQS_randombytes(magic.val, sizeof(magic_t));',
    )
    for anchor, domain in [
        ("OQS_randombytes(message, message_len);", "message"),
        ("rc = OQS_SIG_keypair(sig, public_key, secret_key);", "keygen"),
        ("OQS_randombytes(ctx, 257);", "context"),
    ]:
        s = replace(
            s,
            anchor,
            f'snprintf(pqc_domain,sizeof(pqc_domain),"%s/{domain}",method_name); pqc_rng(pqc_domain);\n\t'
            + anchor,
        )
    # Each sign operation resets independently of previous verification/tamper calls.
    s = s.replace(
        "pqc_begin(pqc_id);",
        'pqc_begin(pqc_id);\n snprintf(pqc_domain,sizeof(pqc_domain),"%s/sign",pqc_id); pqc_rng(pqc_domain);',
    )
    b.edit(path, s)
    path = "tests/test_helpers.c"
    s = b.edits[path]
    s = replace(
        s, "OQS_STATUS test_sig_bitflip(", OQS_INPUT + "\nOQS_STATUS test_sig_bitflip("
    )
    s = replace(
        s,
        "pqc_begin(pqc_id);",
        'pqc_begin(pqc_id);\n char pqc_domain[1024]; snprintf(pqc_domain,sizeof(pqc_domain),"%s/bit",pqc_id); pqc_rng(pqc_domain);',
    )
    b.edit(path, s)
    algorithms = {c["group"]["parameterSet"] for c in b.cases}
    for alg in algorithms:
        streams.update(
            f"{alg}/{role}" for role in ("magic", "message", "keygen", "context")
        )
    for c in b.cases:
        key = c["id"].split("::", 1)[1]
        streams.add(key + ("/bit" if c["operation"] == "message_tamper" else "/sign"))


def pascal(b, streams):
    path = "CryptoLib.Tests/src/Crypto/MlDsaTests.pas"
    s = b.edits[path]
    s = replace(s, "implementation\n", "implementation\n" + PASCAL_INPUT)
    s = replace(
        s,
        "FRandom := TSecureRandom.Create as ISecureRandom;",
        "FRandom := nil; { Set explicitly at each randomized operation. }",
    )
    s = replace(
        s,
        "  LMsgLen, LI, LJ: Int32;",
        "  LMsgLen, LI, LJ: Int32;\n  PqcKey, PqcTrial: string;",
    )
    init = "LKpg.Init(TMlDsaKeyGenerationParameters.Create(FRandom, AParameters) as IKeyGenerationParameters);"
    s = replace(s, "  " + init + "\n", "")
    s = replace(
        s,
        "      LKp := LKpg.GenerateKeyPair();",
        "      PqcKey := PqcParent + '/Length_' + IntToStr(LMsgLen) + '/Key_' + IntToStr(LI);\n      FRandom := PqcRandom(PqcKey + '/keygen');\n      "
        + init
        + "\n      LKp := LKpg.GenerateKeyPair();",
    )
    s = replace(
        s,
        "        FRandom.NextBytes(LMsg, 0, LMsgLen);",
        "        PqcTrial := PqcKey + '/Signature_' + IntToStr(LJ);\n        FRandom := PqcRandom(PqcTrial + '/message');\n        FRandom.NextBytes(LMsg, 0, LMsgLen);\n        FRandom := PqcRandom(PqcTrial + '/sign');",
    )
    for fn in ("TestHashMlDsaRandomSig", "TestMlDsaRandomSig"):
        s = replace(
            s,
            f"PqcBegin('{fn}');\n try",
            f"PqcBegin('{fn}');\n try\n FRandom := PqcRandom('{fn}/keygen');",
        )
        start = s.index("procedure TTestMlDsa." + fn + ";")
        end = s.index("\nend;", start)
        part = s[start:end]
        anchor = "  LSigner := TSignerUtilities.InitSigner("
        pos = part.index(anchor)
        part = part[:pos] + f"  FRandom := PqcRandom('{fn}/sign');\n" + part[pos:]
        s = s[:start] + part + s[end:]
        streams.update((fn + "/keygen", fn + "/sign"))
    s = replace(
        s,
        "  LKeyGenOid: IDerObjectIdentifier;",
        "  LKeyGenOid: IDerObjectIdentifier;\n  PqcKatRun: Integer;",
    )
    s = replace(
        s,
        "  procedure RunKeyGenAndSign(const AOid: IDerObjectIdentifier);\n  begin",
        "  procedure RunKeyGenAndSign(const AOid: IDerObjectIdentifier);\n  begin\n    Inc(PqcKatRun);",
    )
    s = replace(
        s,
        "    if LCheckRandomDistinct then\n    begin",
        "    if LCheckRandomDistinct then\n    begin\n      FRandom := PqcRandom(AName + '/random/Run_' + IntToStr(PqcKatRun));",
    )
    s = replace(
        s,
        "  LKeyGenOid := GetParameters",
        "  PqcKatRun := 0;\n  LKeyGenOid := GetParameters",
    )
    b.edit(path, s)
    for c in b.cases:
        key = c["id"].split("::", 1)[1]
        if key.startswith("TestConsistency"):
            streams.add(key.rsplit("/Signature_", 1)[0] + "/keygen")
            streams.update((key + "/message", key + "/sign"))
        elif c["reproducibility"] == "uncontrolled" and c["unit"] == "vector":
            from .scenarios import records

            record = list(records(b.read(c["fixture"])))[c["record"] - 1][1]
            name = c["fixture"].removeprefix("CryptoLib.Tests/Data/")
            for i in range(
                1, 3 if record.get("repeatWithMlDsa44Key", "").lower() == "true" else 2
            ):
                streams.add(name + f"/random/Run_{i}")


def openssl_dsa(b, streams):
    path = "test/ml_dsa_test.c"
    s = b.edits[path]
    # The helper must precede do_gen_key, and c_helper defines pqc_active.
    from .common import c_helper

    s = replace(s, c_helper(b.iid), "")
    s = replace(
        s,
        "static EVP_PKEY *do_gen_key",
        c_helper(b.iid)
        + OPENSSL_INPUT
        + "\nstatic unsigned int pqc_key_index;\nstatic EVP_PKEY *do_gen_key",
    )
    s = replace(
        s,
        "    if (seed_len != 0)",
        '    if (seed_len == 0) { char op[64]; snprintf(op,sizeof(op),"keygen_%u",pqc_key_index++); pqc_rng(lib_ctx, op); }\n    if (seed_len != 0)',
    )
    s = s.replace("pqc_begin(id); ret=", "pqc_begin(id); pqc_key_index=0; ret=")
    s = replace(
        s,
        "    ADD_ALL_TESTS(ml_dsa_keygen_test,",
        '    if (!TEST_true(RAND_set_DRBG_type(lib_ctx, "TEST-RAND", "fips=no", NULL, NULL))) return 0;\n    ADD_ALL_TESTS(ml_dsa_keygen_test,',
    )
    # Reset before every actual API operation; query/short-buffer calls get
    # separate streams so consumption there cannot perturb the valid call.
    anchors = [
        ("EVP_PKEY_sign(sctx, NULL,", "sign_query"),
        ("EVP_PKEY_sign(sctx, sig,", "sign_short"),
        ("EVP_PKEY_sign(sctx, sig,", "sign_valid"),
        ("EVP_DigestSign(mctx, NULL,", "digest_query"),
        ("EVP_DigestSign(mctx, sig,", "digest_short"),
        ("EVP_DigestSign(mctx, sig,", "digest_valid"),
    ]
    # Replace occurrences in order, preserving the original return checks.
    seen = {}
    for anchor, op in anchors:
        start = seen.get(
            anchor,
            s.index("static int do_ml_dsa_sign_verify")
            if op.startswith("sign_")
            else s.index("static int ml_dsa_digest_sign_verify_test_pqc_body"),
        )
        pos = s.index(anchor, start)
        replacement = f'(pqc_rng(lib_ctx, "{op}"), ' + anchor
        # Find this function call's closing parenthesis, including nested calls.
        depth = 1
        end = pos + anchor.index("(") + 1
        while depth:
            if s[end] == "(":
                depth += 1
            if s[end] == ")":
                depth -= 1
            end += 1
        s = s[:pos] + replacement + s[pos + len(anchor) : end] + ")" + s[end:]
        seen[anchor] = end + len(replacement) - len(anchor) + 1
    b.edit(path, s)
    for c in b.cases:
        if c["reproducibility"] != "uncontrolled" or c["algorithm"] != "ML-DSA":
            continue
        key = c["id"].split("::", 1)[1]
        roles = ["keygen_0"]
        if key == "ml_dsa_keygen_drbg_test":
            roles += ["keygen_1", "keygen_2"]
        elif "digest" in key:
            roles += ["digest_query", "digest_short", "digest_valid"]
        else:
            roles += ["sign_query", "sign_short", "sign_valid"]
        streams.update(
            f"{key}/{role}/{rng}" for role in roles for rng in ("public", "private")
        )


def openssl_kem(b, streams):
    from .common import c_helper

    path = "test/ml_kem_evp_extra_test.c"
    s = b.edits[path]
    # c_helper already precedes test_ml_kem_pqc_body (inserted at sanity test).
    helper = c_helper(b.iid)
    s = replace(s, helper, "")
    s = replace(
        s,
        "static int test_ml_kem_pqc_body",
        helper + OPENSSL_INPUT + "\nstatic int test_ml_kem_pqc_body",
    )
    s = replace(
        s,
        '    akey = EVP_PKEY_Q_keygen(testctx, NULL, "ML-KEM-768");',
        '    pqc_rng(testctx, "keygen");\n    akey = EVP_PKEY_Q_keygen(testctx, NULL, "ML-KEM-768");',
    )
    s = replace(
        s,
        "    if (!TEST_int_gt(EVP_PKEY_encapsulate(ctx, wrpkey,",
        '    pqc_rng(testctx, "encapsulate");\n    if (!TEST_int_gt(EVP_PKEY_encapsulate(ctx, wrpkey,',
    )
    s = replace(
        s,
        "    ADD_TEST(test_ml_kem);",
        '    if (!TEST_true(RAND_set_DRBG_type(testctx, "TEST-RAND", "fips=no", NULL, NULL))) return 0;\n    ADD_TEST(test_ml_kem);',
    )
    b.edit(path, s)
    streams.update(
        f"test_ml_kem/{role}/{rng}"
        for role in ("keygen", "encapsulate")
        for rng in ("public", "private")
    )


def openssl(b, streams):
    if "test/ml_dsa_test.c" in b.edits:
        openssl_dsa(b, streams)
    if "test/ml_kem_evp_extra_test.c" in b.edits:
        openssl_kem(b, streams)


def apply(b):
    if b.iid not in IDS | OPENSSL_SPLIT_IDS:
        return None
    streams = set()
    {
        "Xor-el__CryptoLib4Pascal-115": pascal,
        "open-quantum-safe__liboqs-2175": oqs,
        "openssl__openssl-26715": openssl,
        "openssl__openssl-26715-a": openssl,
        "openssl__openssl-26715-b": openssl,
    }[b.iid](b, streams)
    spec = dict(
        revision=REVISION,
        seed=SEED,
        generator="SHAKE256(seed NUL instance_id NUL domain)",
        bytes_per_stream=SIZE,
        streams={
            d: hashlib.sha256(tape(b.iid, d)).hexdigest() for d in sorted(streams)
        },
    )
    spec_digest = fingerprint(spec)
    for c in b.cases:
        if c["reproducibility"] == "uncontrolled":
            c["reproducibility"] = "fixed_seed"
            c["seed"] = SEED
            c["input_fingerprint"] = fingerprint([c["input_fingerprint"], spec_digest])
    return spec
