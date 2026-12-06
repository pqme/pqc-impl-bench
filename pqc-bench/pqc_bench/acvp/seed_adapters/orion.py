"""Adapt TR1 seed inputs using the candidate's declared key-generation API."""
from . import replace_once

REPLACEMENTS = (
    (
        '            let sk = bytes(test, "sk")?;',
        """            let sk = if group["keyFormat"] == "seed" {
                let seed = fixed::<SEED_SIZE>(test, "seed")?;
                match (dsa.keygen)(&seed) {
                    Some((_, sk)) => sk,
                    None => return Ok(json!({"tcId": tc_id, "signature": ""})),
                }
            } else { bytes(test, "sk")? };""",
    ),
)


def inject(source: str) -> str:
    for old, new in REPLACEMENTS:
        source = replace_once(source, old, new)
    return source


INJECTIONS = {'orion-rs/orion/dsa_driver/src/main.rs': inject}
