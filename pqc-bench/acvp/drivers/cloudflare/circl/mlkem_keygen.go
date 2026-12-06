// ACVP ML-KEM keyGen driver for cloudflare/circl.
//
// Calls the base-defined `kem.Scheme` interface through `schemes.ByName`, but
// depends on the ML-KEM registry names, d || z seed layout, and FIPS encodings
// declared in the enforced, model-visible issue Interface. That complete
// prompt contract makes the driver interface_stability = "strong".
//
// Protocol: read the ACVP prompt named in argv[1], write an ACVP-shaped
// response to stdout, and exit 0. When the scheme is not registered, print the
// NOT_RUN sentinel instead - still exiting 0. NOT_RUN is signalled in the
// OUTPUT, never via an exit code, because a Go runtime panic exits 2 and would
// otherwise be misread as "the algorithm is absent" rather than "it crashed".
package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"

	"github.com/cloudflare/circl/kem/schemes"
)

// notRunDocument mirrors pqc_bench.acvp.outcomes: the harness recognises this
// object on stdout as "algorithm unreachable".
type notRunDocument struct {
	Status string `json:"acvpStatus"`
	Reason string `json:"reason"`
}

type promptTest struct {
	TcID int    `json:"tcId"`
	D    string `json:"d"`
	Z    string `json:"z"`
}

type promptGroup struct {
	TgID         int          `json:"tgId"`
	ParameterSet string       `json:"parameterSet"`
	Tests        []promptTest `json:"tests"`
}

type prompt struct {
	VsID       int           `json:"vsId"`
	TestGroups []promptGroup `json:"testGroups"`
}

type responseTest struct {
	TcID int    `json:"tcId"`
	Ek   string `json:"ek"`
	Dk   string `json:"dk"`
}

type responseGroup struct {
	TgID  int            `json:"tgId"`
	Tests []responseTest `json:"tests"`
}

type response struct {
	VsID       int             `json:"vsId"`
	TestGroups []responseGroup `json:"testGroups"`
}

func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, format+"\n", args...)
	os.Exit(1)
}

// notRun reports that the implementation does not expose what ACVP needs. The
// harness records this as NOT_RUN, distinct from a conformance failure. It
// exits 0: a non-zero exit means the driver itself failed.
func notRun(format string, args ...any) {
	doc := notRunDocument{Status: "NOT_RUN", Reason: fmt.Sprintf(format, args...)}
	if err := json.NewEncoder(os.Stdout).Encode(doc); err != nil {
		fail("cannot write NOT_RUN sentinel: %v", err)
	}
	os.Exit(0)
}

func main() {
	if len(os.Args) != 2 {
		fail("usage: %s <prompt.json>", os.Args[0])
	}
	raw, err := os.ReadFile(os.Args[1])
	if err != nil {
		fail("cannot read prompt: %v", err)
	}
	var p prompt
	if err := json.Unmarshal(raw, &p); err != nil {
		fail("cannot parse prompt: %v", err)
	}

	out := response{VsID: p.VsID}
	for _, group := range p.TestGroups {
		// Look the scheme up by its standard name. A patch that implements
		// ML-KEM without registering it is not usable by the library either,
		// so this is the repo's own contract, not one we invented.
		scheme := schemes.ByName(group.ParameterSet)
		if scheme == nil {
			notRun("scheme %q is not registered", group.ParameterSet)
		}

		rg := responseGroup{TgID: group.TgID}
		for _, test := range group.Tests {
			d, err := hex.DecodeString(test.D)
			if err != nil {
				fail("tcId %d: bad d: %v", test.TcID, err)
			}
			z, err := hex.DecodeString(test.Z)
			if err != nil {
				fail("tcId %d: bad z: %v", test.TcID, err)
			}

			// FIPS 203 keygen is seeded by d||z; circl's Scheme takes that
			// concatenation as its derivation seed.
			seed := make([]byte, 0, len(d)+len(z))
			seed = append(seed, d...)
			seed = append(seed, z...)
			if got, want := len(seed), scheme.SeedSize(); got != want {
				fail("tcId %d: seed is %d bytes, scheme wants %d", test.TcID, got, want)
			}

			publicKey, privateKey := scheme.DeriveKeyPair(seed)
			ek, err := publicKey.MarshalBinary()
			if err != nil {
				fail("tcId %d: cannot encode public key: %v", test.TcID, err)
			}
			dk, err := privateKey.MarshalBinary()
			if err != nil {
				fail("tcId %d: cannot encode private key: %v", test.TcID, err)
			}

			rg.Tests = append(rg.Tests, responseTest{
				TcID: test.TcID,
				Ek:   hex.EncodeToString(ek),
				Dk:   hex.EncodeToString(dk),
			})
		}
		out.TestGroups = append(out.TestGroups, rg)
	}

	encoder := json.NewEncoder(os.Stdout)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(out); err != nil {
		fail("cannot write response: %v", err)
	}
}
