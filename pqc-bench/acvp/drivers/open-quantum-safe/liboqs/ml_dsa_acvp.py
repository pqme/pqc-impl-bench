#!/usr/bin/env python3
"""ACVP ML-DSA driver for open-quantum-safe/liboqs.

Parses the ACVP prompt, sends one request per supported case to the compiled
liboqs helper (sig_helper.c, shared with the SLH-DSA driver), and prints an
ACVP-shaped response.

liboqs registers the three FIPS 204 parameter sets under the identifiers ACVP
already uses, and signs through OQS_SIG_sign_with_ctx_str — the external
interface, with a context string. The internal interface is not re-exported
there, so the message-input and pre-hash groups go through the reference
implementation's ML-DSA.Sign_internal / Verify_internal instead, by way of
ml_dsa_internal_helper.c. Those are the symbols the instance's enforced
Interface declares. HashML-DSA has no registration at all, so this driver
assembles FIPS 204 Algorithm 4's prefix itself and signs PH(M) through the same
internal entry point; only the input differs.

The precomputed-mu groups stay out of scope: mu = H(tr || pre || m) is derived
inside both entry points and nothing accepts a ready-made representative.

Protocol: argv = <mode> <prompt> <helper> <internal-helper>, where the internal
helper is "-" when it could not be built, and mode is keygen/siggen/sigver.
Exit 0 with a response or the NOT_RUN sentinel; any failure exits non-zero.
"""

import hashlib
import json
import subprocess
import sys

# FIPS 204 deterministic signing fixes rnd to 32 zero bytes; the randomised
# groups carry their own rnd. liboqs draws this many bytes per signature.
SIGNING_RANDOMNESS_BYTES = 32
DETERMINISTIC_RND = "00" * SIGNING_RANDOMNESS_BYTES

# FIPS 204 Algorithm 4: the hash function's OID arc and, for the two XOFs, the
# output length the standard fixes.
PRE_HASHES = {
    "SHA2-224": ("sha224", 4, None), "SHA2-256": ("sha256", 1, None),
    "SHA2-384": ("sha384", 2, None), "SHA2-512": ("sha512", 3, None),
    "SHA2-512/224": ("sha512_224", 5, None), "SHA2-512/256": ("sha512_256", 6, None),
    "SHA3-224": ("sha3_224", 7, None), "SHA3-256": ("sha3_256", 8, None),
    "SHA3-384": ("sha3_384", 9, None), "SHA3-512": ("sha3_512", 10, None),
    "SHAKE-128": ("shake_128", 11, 32), "SHAKE-256": ("shake_256", 12, 64),
}
# DER object identifier 2.16.840.1.101.3.4.2.<arc>.
OID_PREFIX = bytes.fromhex("06096086480165030402")


def not_run(reason):
    print(json.dumps({"acvpStatus": "NOT_RUN", "reason": reason}))
    sys.exit(0)


def token(hex_text):
    return hex_text if hex_text else "-"


def identifier(parameter_set):
    """ACVP and liboqs spell the ML-DSA parameter sets identically."""
    return parameter_set


def supported(mode, group, internal_available):
    """Which groups this driver answers; see the module docstring."""
    if mode == "keygen":
        return True
    if group.get("externalMu"):
        # A ready-made message representative has no entry point here.
        return False
    if group.get("signatureInterface") == "external" and group.get("preHash") == "pure":
        return True
    # Internal message-input and pre-hash groups both need Sign_internal.
    return internal_available


def pre_hash_prefix(group, test):
    """FIPS 204 Algorithm 4's prefix and PH(M), as (pre, message).

    mu = H(tr || pre || m), so splitting M' here is equivalent to passing it
    whole; keeping the framing in `pre` mirrors how the pure path uses it.
    """
    hash_alg = test["hashAlg"]
    if hash_alg not in PRE_HASHES:
        raise ValueError(f"tcId {test['tcId']}: unsupported hashAlg {hash_alg}")
    name, arc, xof_length = PRE_HASHES[hash_alg]
    digest = hashlib.new(name, bytes.fromhex(test["message"]))
    message = digest.digest(xof_length) if xof_length else digest.digest()
    context = bytes.fromhex(test.get("context", ""))
    if len(context) > 255:
        raise ValueError(f"tcId {test['tcId']}: context is {len(context)} bytes")
    pre = bytes([1, len(context)]) + context + OID_PREFIX + bytes([arc])
    return pre.hex(), message.hex()


def internal_input(group, test):
    """(pre, message) for a group answered through the internal interface."""
    if group.get("preHash") == "preHash":
        return pre_hash_prefix(group, test)
    # The internal interface is handed M' itself, with no prefix.
    return "-", token(test["message"])


def signing_randomness(group, test):
    rnd = DETERMINISTIC_RND if group.get("deterministic") else test["rnd"]
    if len(rnd) != 2 * SIGNING_RANDOMNESS_BYTES:
        raise ValueError(f"tcId {test['tcId']}: rnd is not {SIGNING_RANDOMNESS_BYTES} bytes")
    return rnd


class Helper:
    def __init__(self, binary):
        self.proc = subprocess.Popen(
            [binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
        )

    def ask(self, *words):
        self.proc.stdin.write(" ".join(words) + "\n")
        self.proc.stdin.flush()
        reply = self.proc.stdout.readline().strip()
        if not reply.startswith("OK"):
            raise RuntimeError(f"helper failed on {words[0]} {words[1]}: {reply or 'no reply'}")
        return reply.split()[1:]

    def close(self):
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            # The exit status below is the useful failure signal when the
            # helper has already terminated and closed its input pipe.
            pass
        returncode = self.proc.wait()
        if returncode != 0:
            raise RuntimeError(f"helper exited {returncode}")


def required_identifiers(mode, prompt, internal_available):
    return sorted({
        identifier(group["parameterSet"])
        for group in prompt["testGroups"]
        if supported(mode, group, internal_available)
    })


def main():
    mode, prompt_path, binary = sys.argv[1], sys.argv[2], sys.argv[3]
    internal_binary = sys.argv[4]
    if mode not in ("keygen", "siggen", "sigver"):
        raise SystemExit(f"unknown mode {mode!r}")
    with open(prompt_path, encoding="utf-8") as handle:
        prompt = json.load(handle)

    helper = Helper(binary)
    internal = None
    if internal_binary != "-" and mode in ("siggen", "sigver"):
        internal = Helper(internal_binary)
        # A helper that links but cannot answer is a harness fault, not a scope
        # decision, so this failure is allowed to escape.
        internal.ask("PING", "-")
    try:
        # Signing and verification need OQS_SIG_{sign,verify}_with_ctx_str,
        # which this PR introduces. Where they are absent the wrapper builds the
        # helper without them, so those two modes are genuinely un-gradeable —
        # NOT_RUN — while key generation still has OQS_SIG_keypair and is graded.
        if mode in ("siggen", "sigver") and helper.ask("CAPS", "-") != ["1"]:
            not_run(
                "OQS_SIG_sign_with_ctx_str / OQS_SIG_verify_with_ctx_str are "
                "absent at this commit, so the external signature interface "
                "cannot be exercised"
            )

        # The vector set is graded as a unit, so any missing identifier is
        # NOT_RUN rather than a helper failure later in the run.
        missing = [
            name for name in required_identifiers(mode, prompt, internal is not None)
            if helper.ask("AVAIL", name) != ["1"]
        ]
        if missing:
            not_run(
                "ML-DSA identifier(s) unavailable in this liboqs build: "
                + ", ".join(missing)
            )

        response = {"vsId": prompt["vsId"], "testGroups": []}
        for group in prompt["testGroups"]:
            if not supported(mode, group, internal is not None):
                continue
            through_internal = group.get("signatureInterface") == "internal" or \
                group.get("preHash") == "preHash"
            name = identifier(group["parameterSet"])
            tests = []
            for test in group["tests"]:
                if mode == "keygen":
                    pk, sk = helper.ask("KEYGEN", name, test["seed"])
                    tests.append({"tcId": test["tcId"], "pk": pk, "sk": sk})
                elif mode == "siggen":
                    if through_internal:
                        pre, message = internal_input(group, test)
                        (signature,) = internal.ask(
                            "SIGNINT", name, test["sk"], message, pre,
                            signing_randomness(group, test),
                        )
                    else:
                        (signature,) = helper.ask(
                            "SIGN", name, test["sk"], token(test["message"]),
                            token(test.get("context", "")), signing_randomness(group, test),
                        )
                    tests.append({
                        "tcId": test["tcId"],
                        "signature": "" if signature == "-" else signature,
                    })
                elif through_internal:
                    pre, message = internal_input(group, test)
                    (verdict,) = internal.ask(
                        "VERIFYINT", name, test["pk"], message, pre,
                        token(test["signature"]),
                    )
                    tests.append({"tcId": test["tcId"], "testPassed": verdict == "1"})
                else:
                    (verdict,) = helper.ask(
                        "VERIFY", name, test["pk"], token(test["message"]),
                        token(test.get("context", "")), token(test["signature"]),
                    )
                    tests.append({"tcId": test["tcId"], "testPassed": verdict == "1"})
            response["testGroups"].append({"tgId": group["tgId"], "tests": tests})
    finally:
        helper.close()
        if internal is not None:
            internal.close()

    print(json.dumps(response))


if __name__ == "__main__":
    main()
