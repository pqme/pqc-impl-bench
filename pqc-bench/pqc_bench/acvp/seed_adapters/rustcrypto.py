"""Adapt TR1 seed inputs using the candidate's declared key-generation API."""
from . import replace_once

REPLACEMENTS = (
    (
        'fn answer<P: MlDsaParams>(mode: &str, group: &Value, test: &Value) -> Result<Value, String> {\n    let tc_id = &test["tcId"];',
        """fn answer<P: MlDsaParams>(mode: &str, group: &Value, test: &Value) -> Result<Value, String> {
    // Both message-input and external-mu signing use this candidate-derived key.
    let mut seeded;
    let test = if mode == "siggen" && group["keyFormat"] == "seed" {
        let seed = B32::try_from(bytes(test, "seed")?.as_slice())
            .map_err(|_| "seed must be 32 bytes".to_string())?;
        let pair = P::key_gen_internal(&seed);
        seeded = test.clone();
        seeded["sk"] = json!(hex::encode(pair.signing_key.encode().as_slice()));
        &seeded
    } else { test };
    let tc_id = &test["tcId"];""",
    ),
)


def inject(source: str) -> str:
    for old, new in REPLACEMENTS:
        source = replace_once(source, old, new)
    return source


INJECTIONS = {'RustCrypto/signatures/driver/src/main.rs': inject}
