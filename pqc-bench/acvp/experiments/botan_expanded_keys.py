#!/usr/bin/env python3
"""Diagnostic only: run randombit__botan-3893's expanded-decapsulation-key cases.

Applies the frozen gold patch, then acvp/patches/randombit__botan-3893/
expanded-private-keys.patch, which is randombit/botan#4817 — commit
`3197f51dcd80`, "ML-KEM: Support for expanded private keys" — with two context
lines adapted for cosmetic drift. At the pinned commit Botan stores an ML-KEM
private key only as its 64-byte `(d, z)` seed, so every case that supplies or
expects the expanded FIPS 203 encoding is out of reach: all of keyGen, the
expanded-key decapsulation groups, and both decapsulation-key checks.

The registered driver — its C++ helper and its Python adapter — is reused with
the substitutions below. Never registered as a driver; see key_handling.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from key_handling import BENCH, Experiment, run  # noqa: E402

HELPER = 'randombit/botan/ml_kem_helper.cpp'
ADAPTER = 'randombit/botan/ml_kem_acvp.py'

KEYGEN = 'ML-KEM-keyGen-FIPS203'
ENCAP_DECAP = ('ML-KEM-encapDecap-FIPS203', 'ML-KEM-encapDecap-FIPS203-tr1')
ALGORITHMS = (KEYGEN, *ENCAP_DECAP)

# FIPS 203: dk = dk_PKE(384k) ‖ ek(384k+32) ‖ H(ek)(32) ‖ z(32).
RANK = {'ML-KEM-512': 2, 'ML-KEM-768': 3, 'ML-KEM-1024': 4}

# keyGen has no registered command strings: the whole set is registered
# unsupported. The experiment supplies the encapDecap entry's own strings,
# which is the same script and the same build.
REGISTRY_OVERRIDES = {KEYGEN: {
    'source': 'randombit/botan/ml_kem_acvp.sh',
    'dest': '/repo/acvpdriver.sh',
    'build': '',
    'run': 'sh /repo/acvpdriver.sh {prompt}',
}}


def enabled(group: dict) -> bool:
    """Groups the expanded encoding makes reachable."""
    function = group.get('function')
    if function is None:
        return True  # keyGen: its expected dk is the expanded encoding
    if function == 'decapsulationKeyCheck':
        return True
    return function == 'decapsulation' and group.get('keyFormat') != 'seed'


def _flip(hex_value: str, offset: int) -> str:
    raw = bytearray.fromhex(hex_value)
    raw[offset] ^= 1
    return raw.hex()


def mutate(prompt: dict, control: str) -> dict:
    groups = []
    for group in prompt['testGroups']:
        function = group.get('function')
        tests = []
        for test in group['tests']:
            if control == 'changed_seed' and function is None:
                test = dict(test, d=_flip(test['d'], 0))
            elif control == 'damaged_key' and function == 'decapsulation':
                # Both secret halves at once, and neither is covered by H(ek),
                # so the key still imports. One is needed for each kind of
                # case ML-KEM decapsulation produces: damaging dk_PKE changes
                # the shared key of a case that decapsulates successfully,
                # while damaging z changes the implicit-rejection value a case
                # with a modified ciphertext returns. Damaging only one leaves
                # the other kind of case answering exactly as before.
                dk = bytearray.fromhex(test['dk'])
                test = dict(test, dk=_flip(_flip(test['dk'], 0), len(dk) - 1))
            elif control == 'damaged_hash' and function == 'decapsulationKeyCheck':
                dk = bytearray.fromhex(test['dk'])
                k = RANK[group['parameterSet']]
                if len(dk) != 768 * k + 96:
                    raise SystemExit(f"tcId {test['tcId']}: dk is {len(dk)} bytes")
                test = dict(test, dk=_flip(test['dk'], len(dk) - 64))
            tests.append(test)
        groups.append(dict(group, tests=tests))
    return dict(prompt, testGroups=groups)


def check(control, mode, expected, actual):
    if control == 'changed_seed':
        for name in ('ek', 'dk'):
            value = actual.get(name)
            if not (isinstance(value, str) and len(value) == len(expected[name])
                    and all(c in '0123456789abcdefABCDEF' for c in value)):
                return False, f'{name} must be a correctly sized hex string'
            if value.lower() == expected[name].lower():
                return False, f'a changed seed must change {name}'
        return True, ''
    if control == 'damaged_key':
        if 'k' not in expected:
            return None, ''  # This control leaves key-check groups alone.
        value = actual.get('k')
        if not (isinstance(value, str) and len(value) == 64
                and all(c in '0123456789abcdefABCDEF' for c in value)):
            return False, 'the shared key must be a 32-byte hex string'
        return (value.lower() != expected['k'].lower(),
                'a damaged private key must change the shared key')
    if control == 'damaged_hash':
        if 'testPassed' not in expected:
            return None, ''  # This control leaves decapsulation groups alone.
        if type(actual.get('testPassed')) is not bool:
            raise SystemExit(f'{control}: every case needs a boolean verdict')
        if not expected['testPassed']:
            # NIST already built this key to be rejected, without saying how.
            return None, ''
        return (actual['testPassed'] is False,
                'a damaged public-key hash must not pass the key check')
    raise SystemExit(control)


HELPER_PROTOCOL_OLD = """//   DECSEED <param-set> <d||z> <c>       -> OK <k>
"""
HELPER_PROTOCOL_NEW = """//   DECSEED <param-set> <d||z> <c>       -> OK <k>
//   KEYGEN  <param-set> <d||z>           -> OK <ek> <dk>        (EXPERIMENT)
//   DECEXP  <param-set> <dk> <c>         -> OK <k>              (EXPERIMENT)
//   DKCHECK <param-set> <dk>             -> OK 1 | OK 0         (EXPERIMENT)
"""

HELPER_OPS_OLD = """   if(op == "DECSEED") {
"""
HELPER_OPS_NEW = """   // EXPERIMENT ONLY: the three requests the patched expanded-key support
   // makes answerable. All of them go through the one constructor upstream
   // taught to accept both encodings.
   if(op == "KEYGEN") {
      std::string seed;
      in >> seed;
      const Botan::Kyber_PrivateKey private_key(unhex(seed), mode);
      const auto dk = private_key.private_key_bits_with_format(Botan::MlPrivateKeyFormat::Expanded);
      return "OK " + hex(private_key.raw_public_key_bits()) + " " + hex(dk);
   }

   if(op == "DECEXP") {
      std::string dk;
      std::string c;
      in >> dk >> c;
      const Botan::Kyber_PrivateKey private_key(unhex(dk), mode);
      Refusing_RNG rng;
      Botan::PK_KEM_Decryptor decryptor(private_key, rng, "Raw");
      const auto shared = decryptor.decrypt(unhex(c), 0 /* raw shared secret, no KDF */);
      return "OK " + hex(shared);
   }

   if(op == "DKCHECK") {
      std::string dk;
      in >> dk;
      // The verdict is whether Botan's own import accepts the key. Upstream's
      // expanded codec performs the FIPS 203 section 7.3 hash comparison
      // there, so a malformed key is rejected at construction. check_key is
      // not called: for a private key it would want randomness.
      try {
         const Botan::Kyber_PrivateKey private_key(unhex(dk), mode);
         return "OK 1";
      } catch(const Botan::Invalid_Argument&) {
         return "OK 0";
      } catch(const Botan::Decoding_Error&) {
         return "OK 0";
      }
   }

   if(op == "DECSEED") {
"""

ADAPTER_SUPPORTS_OLD = """def supported(group):
    function = group.get("function")
    if function in ("encapsulation", "encapsulationKeyCheck"):
        return True
    # Only the seed form of decapsulation is reachable through Botan's API.
    return function == "decapsulation" and group.get("keyFormat") == "seed"
"""
ADAPTER_SUPPORTS_NEW = """def supported(group):
    # EXPERIMENT ONLY: the patched build answers every group, including the
    # keyGen set, whose groups carry no "function" at all.
    return True
"""

ADAPTER_DISPATCH_OLD = """            param_set, function = group["parameterSet"], group["function"]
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
"""
ADAPTER_DISPATCH_NEW = """            param_set, function = group["parameterSet"], group.get("function")
            tests = []
            for test in group["tests"]:
                if function is None:  # keyGen
                    ek, dk = helper.ask("KEYGEN", param_set, test["d"] + test["z"])
                    tests.append({"tcId": test["tcId"], "ek": ek, "dk": dk})
                elif function == "encapsulation":
                    c, k = helper.ask("ENC", param_set, test["ek"], test["m"])
                    tests.append({"tcId": test["tcId"], "c": c, "k": k})
                elif function == "encapsulationKeyCheck":
                    (verdict,) = helper.ask("EKCHECK", param_set, test["ek"])
                    tests.append({"tcId": test["tcId"], "testPassed": verdict == "1"})
                elif function == "decapsulationKeyCheck":
                    (verdict,) = helper.ask("DKCHECK", param_set, test["dk"])
                    tests.append({"tcId": test["tcId"], "testPassed": verdict == "1"})
                elif group.get("keyFormat") == "seed":
                    (k,) = helper.ask("DECSEED", param_set, test["d"] + test["z"], test["c"])
                    tests.append({"tcId": test["tcId"], "k": k})
                else:  # expanded-key decapsulation
                    (k,) = helper.ask("DECEXP", param_set, test["dk"], test["c"])
                    tests.append({"tcId": test["tcId"], "k": k})
"""

HELPER_REPLACEMENTS = ((HELPER_PROTOCOL_OLD, HELPER_PROTOCOL_NEW),
                       (HELPER_OPS_OLD, HELPER_OPS_NEW))
ADAPTER_REPLACEMENTS = ((ADAPTER_SUPPORTS_OLD, ADAPTER_SUPPORTS_NEW),
                        (ADAPTER_DISPATCH_OLD, ADAPTER_DISPATCH_NEW))


def _apply(label, replacements):
    def inject(text: str) -> str:
        for old, new in replacements:
            if text.count(old) != 1:
                raise SystemExit(f'{label}: {text.count(old)} matches for '
                                 f'{old.strip().splitlines()[0]!r}')
            text = text.replace(old, new)
        return text
    return inject


if __name__ == '__main__':
    run(Experiment(
        instance='randombit__botan-3893',
        repo='randombit/botan',
        image='pqc-bench/randombit__botan-3893:v0',
        patch=BENCH / 'acvp/patches/randombit__botan-3893/expanded-private-keys.patch',
        algorithms=ALGORITHMS,
        enabled=enabled,
        controls={'changed_seed': (KEYGEN,),
                  'damaged_key': ENCAP_DECAP,
                  'damaged_hash': ENCAP_DECAP},
        mutate=mutate,
        check=check,
        registry_overrides=REGISTRY_OVERRIDES,
        injections={
            HELPER: _apply(HELPER, HELPER_REPLACEMENTS),
            ADAPTER: _apply(ADAPTER, ADAPTER_REPLACEMENTS),
        },
    ))
