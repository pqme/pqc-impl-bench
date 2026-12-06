#!/usr/bin/env python3
"""ACVP ML-KEM encapDecap driver for randombit/botan.

Parses the ACVP prompt, sends one request per supported case to the compiled
Botan helper (ml_kem_helper.cpp), and prints an ACVP-shaped response.

Botan stores an ML-KEM private key as its 64-byte (d, z) seed and has no public
API that imports or produces the expanded decapsulation key. Cases that supply
or expect an expanded key are therefore not answered here; the harness scopes
them out (see acvp/drivers/randombit/botan.toml). Answering them would mean
guessing, and guessed "reject" answers would score as correct.

Protocol: argv[1] is the prompt path, argv[2] the helper binary. Exit 0 with a
response or the NOT_RUN sentinel; any failure exits non-zero.
"""

import json
import subprocess
import sys


def not_run(reason):
    print(json.dumps({"acvpStatus": "NOT_RUN", "reason": reason}))
    sys.exit(0)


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
        self.proc.stdin.close()
        self.proc.wait()


def supported(group):
    function = group.get("function")
    if function in ("encapsulation", "encapsulationKeyCheck"):
        return True
    # Only the seed form of decapsulation is reachable through Botan's API.
    return function == "decapsulation" and group.get("keyFormat") == "seed"


def unavailable_parameter_sets(helper, prompt):
    """Return every parameter set the helper cannot provide.

    The vector set is graded as one unit, so partial availability is NOT_RUN.
    Otherwise a missing mode would fail later as a helper protocol error and
    incorrectly look like a harness failure.
    """
    param_sets = {group["parameterSet"] for group in prompt["testGroups"]}
    return [
        param_set
        for param_set in sorted(param_sets)
        if helper.ask("AVAIL", param_set) != ["1"]
    ]


def main():
    prompt_path, binary = sys.argv[1], sys.argv[2]
    with open(prompt_path, encoding="utf-8") as handle:
        prompt = json.load(handle)

    helper = Helper(binary)
    try:
        unavailable = unavailable_parameter_sets(helper, prompt)
        if unavailable:
            not_run(
                "ML-KEM parameter set(s) unavailable in this Botan build: "
                + ", ".join(unavailable)
            )

        response = {"vsId": prompt["vsId"], "testGroups": []}
        for group in prompt["testGroups"]:
            if not supported(group):
                continue
            param_set, function = group["parameterSet"], group["function"]
            tests = []
            for test in group["tests"]:
                if function == "encapsulation":
                    c, k = helper.ask("ENC", param_set, test["ek"], test["m"])
                    tests.append({"tcId": test["tcId"], "c": c, "k": k})
                elif function == "encapsulationKeyCheck":
                    (verdict,) = helper.ask("EKCHECK", param_set, test["ek"])
                    tests.append({"tcId": test["tcId"], "testPassed": verdict == "1"})
                else:  # seed-form decapsulation
                    (k,) = helper.ask("DECSEED", param_set, test["d"] + test["z"], test["c"])
                    tests.append({"tcId": test["tcId"], "k": k})
            response["testGroups"].append({"tgId": group["tgId"], "tests": tests})
    finally:
        helper.close()

    print(json.dumps(response))


if __name__ == "__main__":
    main()
