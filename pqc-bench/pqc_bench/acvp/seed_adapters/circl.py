"""Adapt TR1 seed inputs using the candidate's declared key-generation API."""
from . import replace_once

REPLACEMENTS = (
    (
        '\tSk      string `json:"sk"`',
        """	Sk      string `json:"sk"`
	Seed    string `json:"seed"`""",
    ),
    (
        'type driverSigGenGroup struct {',
        """type driverSigGenGroup struct {
	KeyFormat string `json:"keyFormat"`""",
    ),
    (
        '\t\t\tskBytes, err := driverDecode("sk", group.TgID, test.TcID, test.Sk)',
        """			if group.KeyFormat == "seed" {
				seed, err := driverDecode("seed", group.TgID, test.TcID, test.Seed)
				if err != nil { return response, err }
				if len(seed) != scheme.SeedSize() { return response, fmt.Errorf("invalid seed length %d", len(seed)) }
				_, key := scheme.DeriveKey(seed)
				encoded, err := key.MarshalBinary()
				if err != nil { return response, err }
				test.Sk = hex.EncodeToString(encoded)
			}
			skBytes, err := driverDecode("sk", group.TgID, test.TcID, test.Sk)""",
    ),
)


def inject(source: str) -> str:
    for old, new in REPLACEMENTS:
        source = replace_once(source, old, new)
    return source


INJECTIONS = {'cloudflare/circl/mldsa_acvp_test.go': inject}
