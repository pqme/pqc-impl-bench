// ACVP ML-DSA keyGen driver for cloudflare/circl.
//
// Calls the base-defined sign/schemes registry and sign.Scheme interface, but
// depends on the ML-DSA registry names, derivation seed, and FIPS encodings
// declared in the enforced, model-visible issue Interface. It is therefore a
// strong prompt-contract driver.
//
// Protocol: read the prompt named in argv[1], write the response to stdout,
// exit 0. NOT_RUN is a sentinel object on stdout, never an exit code.
package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"

	"github.com/cloudflare/circl/sign/schemes"
)

type notRunDocument struct {
	Status string `json:"acvpStatus"`
	Reason string `json:"reason"`
}

type promptTest struct {
	TcID int    `json:"tcId"`
	Seed string `json:"seed"`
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
	Pk   string `json:"pk"`
	Sk   string `json:"sk"`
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
		scheme := schemes.ByName(group.ParameterSet)
		if scheme == nil {
			notRun("scheme %q is not registered", group.ParameterSet)
		}

		rg := responseGroup{TgID: group.TgID}
		for _, test := range group.Tests {
			seed, err := hex.DecodeString(test.Seed)
			if err != nil {
				fail("tcId %d: bad seed: %v", test.TcID, err)
			}
			if got, want := len(seed), scheme.SeedSize(); got != want {
				fail("tcId %d: seed is %d bytes, scheme wants %d", test.TcID, got, want)
			}

			publicKey, privateKey := scheme.DeriveKey(seed)
			pk, err := publicKey.MarshalBinary()
			if err != nil {
				fail("tcId %d: cannot encode public key: %v", test.TcID, err)
			}
			sk, err := privateKey.MarshalBinary()
			if err != nil {
				fail("tcId %d: cannot encode private key: %v", test.TcID, err)
			}
			rg.Tests = append(rg.Tests, responseTest{
				TcID: test.TcID,
				Pk:   hex.EncodeToString(pk),
				Sk:   hex.EncodeToString(sk),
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
