#!/usr/bin/env python3
"""ACVP SLH-DSA driver for open-quantum-safe/liboqs.

Parses the ACVP prompt, sends one request per supported case to the compiled
liboqs helper (sig_helper.c), and prints an ACVP-shaped response.

liboqs registers every FIPS 205 parameter set under its own identifier, pure
and pre-hash alike, but OQS_SIG exposes no internal-interface signing or
verification. Internal groups are therefore not answered; the harness scopes
them out (see acvp/drivers/open-quantum-safe/liboqs.toml).

Protocol: argv = <mode> <prompt> <helper>, mode in keygen/siggen/sigver. Exit 0
with a response or the NOT_RUN sentinel; any failure exits non-zero.
"""

import json
import subprocess
import sys

# liboqs draws a fixed-size buffer of per-signature randomness and uses its
# first n bytes as FIPS 205 opt_rand. The driver always offers this many bytes;
# unused tail bytes are fine.
SIGNING_RANDOMNESS_BYTES = 32


def not_run(reason):
    print(json.dumps({"acvpStatus": "NOT_RUN", "reason": reason}))
    sys.exit(0)


def token(hex_text):
    return hex_text if hex_text else "-"


def parameter_suffix(parameter_set):
    """'SLH-DSA-SHA2-128s' -> 'SHA2_128S'."""
    return parameter_set.removeprefix("SLH-DSA-").upper().replace("-", "_")


def identifier(parameter_set, hash_alg=None):
    """The liboqs algorithm identifier for a parameter set and optional pre-hash."""
    suffix = parameter_suffix(parameter_set)
    if hash_alg is None:
        return f"SLH_DSA_PURE_{suffix}"
    digest = hash_alg.upper().replace("-", "_").replace("/", "_")
    return f"SLH_DSA_{digest}_PREHASH_{suffix}"


def case_identifier(group, test):
    if group.get("preHash") == "preHash":
        return identifier(group["parameterSet"], test["hashAlg"])
    return identifier(group["parameterSet"])


def signing_randomness(group, test):
    """opt_rand for a sigGen case, padded to the size liboqs draws.

    Deterministic FIPS 205 signing uses PK.seed as opt_rand; PK.seed is the
    third n-byte field of the 4n-byte secret key.
    """
    if group.get("deterministic"):
        sk = bytes.fromhex(test["sk"])
        n = len(sk) // 4
        rnd = sk[2 * n:3 * n]
    else:
        rnd = bytes.fromhex(test["additionalRandomness"])
    if len(rnd) > SIGNING_RANDOMNESS_BYTES:
        raise ValueError(f"tcId {test['tcId']}: opt_rand is longer than liboqs draws")
    return (rnd + bytes(SIGNING_RANDOMNESS_BYTES - len(rnd))).hex()


def supported(mode, group):
    return mode == "keygen" or group.get("signatureInterface") == "external"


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


def required_identifiers(mode, prompt):
    names = set()
    for group in prompt["testGroups"]:
        if not supported(mode, group):
            continue
        for test in group["tests"]:
            names.add(identifier(group["parameterSet"]) if mode == "keygen" else case_identifier(group, test))
    return sorted(names)


def main():
    mode, prompt_path, binary = sys.argv[1], sys.argv[2], sys.argv[3]
    if mode not in ("keygen", "siggen", "sigver"):
        raise SystemExit(f"unknown mode {mode!r}")
    with open(prompt_path, encoding="utf-8") as handle:
        prompt = json.load(handle)

    helper = Helper(binary)
    try:
        # The vector set is graded as a unit, so any missing identifier is
        # NOT_RUN rather than a helper failure later in the run.
        missing = [name for name in required_identifiers(mode, prompt) if helper.ask("AVAIL", name) != ["1"]]
        if missing:
            shown = ", ".join(missing[:4]) + (f" and {len(missing) - 4} more" if len(missing) > 4 else "")
            not_run(f"{len(missing)} SLH-DSA identifier(s) unavailable in this liboqs build: {shown}")

        response = {"vsId": prompt["vsId"], "testGroups": []}
        for group in prompt["testGroups"]:
            if not supported(mode, group):
                continue
            tests = []
            for test in group["tests"]:
                if mode == "keygen":
                    seeds = test["skSeed"] + test["skPrf"] + test["pkSeed"]
                    pk, sk = helper.ask("KEYGEN", identifier(group["parameterSet"]), seeds)
                    tests.append({"tcId": test["tcId"], "pk": pk, "sk": sk})
                elif mode == "siggen":
                    (signature,) = helper.ask(
                        "SIGN", case_identifier(group, test), test["sk"], token(test["message"]),
                        token(test.get("context", "")), signing_randomness(group, test),
                    )
                    tests.append({"tcId": test["tcId"], "signature": "" if signature == "-" else signature})
                else:
                    (verdict,) = helper.ask(
                        "VERIFY", case_identifier(group, test), test["pk"], token(test["message"]),
                        token(test.get("context", "")), token(test["signature"]),
                    )
                    tests.append({"tcId": test["tcId"], "testPassed": verdict == "1"})
            response["testGroups"].append({"tgId": group["tgId"], "tests": tests})
    finally:
        helper.close()

    print(json.dumps(response))


if __name__ == "__main__":
    main()
