// ACVP ML-KEM encapDecap driver for cloudflare/circl.
//
// Covers the three quarters of ML-KEM that keyGen alone does not reach:
// encapsulation (AFT), decapsulation (VAL), and the two key-check modes that
// must REJECT malformed keys. Most of this set's cases are rejection cases,
// which is where an implementation that returns something plausible for
// anything would otherwise pass unnoticed.
//
// Serves both encapDecap revisions. FIPS203-tr1 adds keyFormat "seed"
// decapsulation groups, which supply d and z instead of an expanded dk; those
// are handled by deriving the key, exercising the seed expansion itself.
//
// Calls the base-defined schemes.ByName registry and kem.Scheme interface, but
// depends on the ML-KEM names, deterministic inputs, and key encodings declared
// in the enforced, model-visible issue Interface. It is therefore a strong
// prompt-contract driver.
//
// Protocol: read the prompt named in argv[1], write the response to stdout,
// exit 0. NOT_RUN is a sentinel object on stdout, never an exit code.
package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"

	"github.com/cloudflare/circl/kem"
	"github.com/cloudflare/circl/kem/schemes"
)

// ACVP function names within an encapDecap vector set.
const (
	funcEncapsulation        = "encapsulation"
	funcDecapsulation        = "decapsulation"
	funcEncapsulationKeyChk  = "encapsulationKeyCheck"
	funcDecapsulationKeyChk  = "decapsulationKeyCheck"
)

type notRunDocument struct {
	Status string `json:"acvpStatus"`
	Reason string `json:"reason"`
}

type promptTest struct {
	TcID int    `json:"tcId"`
	Ek   string `json:"ek"`
	Dk   string `json:"dk"`
	M    string `json:"m"`
	C    string `json:"c"`
	// FIPS203-tr1 decapsulation groups with keyFormat "seed" supply the
	// 32-byte d and z halves instead of an expanded dk.
	D string `json:"d"`
	Z string `json:"z"`
}

type promptGroup struct {
	TgID         int          `json:"tgId"`
	ParameterSet string       `json:"parameterSet"`
	Function     string       `json:"function"`
	TestType     string       `json:"testType"`
	Tests        []promptTest `json:"tests"`
}

type prompt struct {
	VsID       int           `json:"vsId"`
	TestGroups []promptGroup `json:"testGroups"`
}

// responseTest carries only the fields relevant to its group's function;
// omitempty keeps a key-check answer from also emitting empty c/k strings,
// which the grader would then compare against an absent expected value.
type responseTest struct {
	TcID       int    `json:"tcId"`
	C          string `json:"c,omitempty"`
	K          string `json:"k,omitempty"`
	TestPassed *bool  `json:"testPassed,omitempty"`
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

func mustDecode(label string, tcID int, value string) []byte {
	raw, err := hex.DecodeString(value)
	if err != nil {
		fail("tcId %d: bad %s: %v", tcID, label, err)
	}
	return raw
}

// encapsulate reproduces an AFT case: the supplied encapsulation key and the
// supplied message m must yield exactly NIST's ciphertext and shared secret.
func encapsulate(scheme kem.Scheme, test promptTest) responseTest {
	publicKey, err := scheme.UnmarshalBinaryPublicKey(mustDecode("ek", test.TcID, test.Ek))
	if err != nil {
		fail("tcId %d: cannot import ek: %v", test.TcID, err)
	}
	ciphertext, shared, err := scheme.EncapsulateDeterministically(
		publicKey, mustDecode("m", test.TcID, test.M))
	if err != nil {
		fail("tcId %d: encapsulation failed: %v", test.TcID, err)
	}
	return responseTest{
		TcID: test.TcID,
		C:    hex.EncodeToString(ciphertext),
		K:    hex.EncodeToString(shared),
	}
}

// decapsulationKey returns the private key for a case in either format.
//
// FIPS 203 permits a decapsulation key to be stored as its 64-byte (d, z) seed
// and expanded on use; the tr1 vector set exercises that with keyFormat
// "seed". Deriving the key here rather than importing it tests the expansion
// itself, which an expanded-only vector set cannot reach.
func decapsulationKey(scheme kem.Scheme, test promptTest) kem.PrivateKey {
	if test.Dk != "" {
		privateKey, err := scheme.UnmarshalBinaryPrivateKey(mustDecode("dk", test.TcID, test.Dk))
		if err != nil {
			fail("tcId %d: cannot import dk: %v", test.TcID, err)
		}
		return privateKey
	}
	if test.D == "" || test.Z == "" {
		fail("tcId %d: case supplies neither dk nor a d/z seed pair", test.TcID)
	}
	d := mustDecode("d", test.TcID, test.D)
	z := mustDecode("z", test.TcID, test.Z)
	seed := make([]byte, 0, len(d)+len(z))
	seed = append(seed, d...)
	seed = append(seed, z...)
	if got, want := len(seed), scheme.SeedSize(); got != want {
		fail("tcId %d: d||z is %d bytes, scheme wants %d", test.TcID, got, want)
	}
	_, privateKey := scheme.DeriveKeyPair(seed)
	return privateKey
}

// decapsulate reproduces a VAL case. ML-KEM decapsulation never reports
// failure: an invalid ciphertext yields an implicit-rejection secret, and the
// expected value covers that, so an error here is a driver problem.
func decapsulate(scheme kem.Scheme, test promptTest) responseTest {
	privateKey := decapsulationKey(scheme, test)
	shared, err := scheme.Decapsulate(privateKey, mustDecode("c", test.TcID, test.C))
	if err != nil {
		fail("tcId %d: decapsulation failed: %v", test.TcID, err)
	}
	return responseTest{TcID: test.TcID, K: hex.EncodeToString(shared)}
}

// keyCheck answers the two rejection modes: does importing this key succeed?
// A conforming implementation must reject malformed keys, so the verdict is
// exactly whether the library's own import accepts them.
func keyCheck(scheme kem.Scheme, test promptTest, encapsulation bool) responseTest {
	var err error
	if encapsulation {
		_, err = scheme.UnmarshalBinaryPublicKey(mustDecode("ek", test.TcID, test.Ek))
	} else {
		_, err = scheme.UnmarshalBinaryPrivateKey(mustDecode("dk", test.TcID, test.Dk))
	}
	accepted := err == nil
	return responseTest{TcID: test.TcID, TestPassed: &accepted}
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
			switch group.Function {
			case funcEncapsulation:
				rg.Tests = append(rg.Tests, encapsulate(scheme, test))
			case funcDecapsulation:
				rg.Tests = append(rg.Tests, decapsulate(scheme, test))
			case funcEncapsulationKeyChk:
				rg.Tests = append(rg.Tests, keyCheck(scheme, test, true))
			case funcDecapsulationKeyChk:
				rg.Tests = append(rg.Tests, keyCheck(scheme, test, false))
			default:
				fail("group %d: unsupported function %q", group.TgID, group.Function)
			}
		}
		out.TestGroups = append(out.TestGroups, rg)
	}

	encoder := json.NewEncoder(os.Stdout)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(out); err != nil {
		fail("cannot write response: %v", err)
	}
}
