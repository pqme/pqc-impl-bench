// This file is copied into each sign/mldsa parameter package only while ACVP
// validation runs. mldsaMODE is replaced with mldsa44, mldsa65, or mldsa87.
package mldsaMODE

import (
	"crypto/sha256"
	"crypto/sha512"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"hash"
	"io"
	"os"
	"testing"

	"github.com/cloudflare/circl/internal/sha3"
	mldsainternal "github.com/cloudflare/circl/sign/mldsa/mldsaMODE/internal"
)

type driverSigGenTest struct {
	TcID    int    `json:"tcId"`
	Sk      string `json:"sk"`
	Message string `json:"message"`
	Mu      string `json:"mu"`
	Context string `json:"context"`
	Rnd     string `json:"rnd"`
	// ACVP varies hashAlg per test case, not per group.
	HashAlg string `json:"hashAlg"`
}

type driverSigGenGroup struct {
	TgID               int                `json:"tgId"`
	ParameterSet       string             `json:"parameterSet"`
	SignatureInterface string             `json:"signatureInterface"`
	PreHash            string             `json:"preHash"`
	ExternalMu         bool               `json:"externalMu"`
	Deterministic      bool               `json:"deterministic"`
	Tests              []driverSigGenTest `json:"tests"`
}

type driverSigGenPrompt struct {
	VsID       int                 `json:"vsId"`
	TestGroups []driverSigGenGroup `json:"testGroups"`
}

type driverSigGenResponseTest struct {
	TcID      int    `json:"tcId"`
	Signature string `json:"signature"`
}

type driverSigGenResponseGroup struct {
	TgID  int                        `json:"tgId"`
	Tests []driverSigGenResponseTest `json:"tests"`
}

type driverSigGenResponse struct {
	VsID       int                         `json:"vsId"`
	TestGroups []driverSigGenResponseGroup `json:"testGroups"`
}

type driverSigVerTest struct {
	TcID      int    `json:"tcId"`
	Pk        string `json:"pk"`
	Message   string `json:"message"`
	Mu        string `json:"mu"`
	Context   string `json:"context"`
	Signature string `json:"signature"`
	HashAlg   string `json:"hashAlg"`
}

type driverSigVerGroup struct {
	TgID               int                `json:"tgId"`
	ParameterSet       string             `json:"parameterSet"`
	SignatureInterface string             `json:"signatureInterface"`
	PreHash            string             `json:"preHash"`
	ExternalMu         bool               `json:"externalMu"`
	Tests              []driverSigVerTest `json:"tests"`
}

type driverSigVerPrompt struct {
	VsID       int                 `json:"vsId"`
	TestGroups []driverSigVerGroup `json:"testGroups"`
}

type driverSigVerResponseTest struct {
	TcID       int  `json:"tcId"`
	TestPassed bool `json:"testPassed"`
}

type driverSigVerResponseGroup struct {
	TgID  int                        `json:"tgId"`
	Tests []driverSigVerResponseTest `json:"tests"`
}

type driverSigVerResponse struct {
	VsID       int                         `json:"vsId"`
	TestGroups []driverSigVerResponseGroup `json:"testGroups"`
}

func TestACVPDriver(_ *testing.T) {
	var (
		response any
		err      error
	)
	switch os.Getenv("ACVP_DRIVER_MODE") {
	case "siggen":
		response, err = driverRunSigGen(os.Getenv("ACVP_DRIVER_PROMPT"))
	case "sigver":
		response, err = driverRunSigVer(os.Getenv("ACVP_DRIVER_PROMPT"))
	default:
		err = fmt.Errorf("unknown ACVP driver mode %q", os.Getenv("ACVP_DRIVER_MODE"))
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "ACVP driver: %v\n", err)
		os.Exit(1)
	}
	if err := json.NewEncoder(os.Stdout).Encode(response); err != nil {
		fmt.Fprintf(os.Stderr, "ACVP driver: encode response: %v\n", err)
		os.Exit(1)
	}
	os.Exit(0)
}

func driverReadPrompt(path string, value any) error {
	raw, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("read prompt: %w", err)
	}
	if err := json.Unmarshal(raw, value); err != nil {
		return fmt.Errorf("decode prompt: %w", err)
	}
	return nil
}

func driverDecode(label string, tgID, tcID int, value string) ([]byte, error) {
	raw, err := hex.DecodeString(value)
	if err != nil {
		return nil, fmt.Errorf("tgId %d tcId %d: decode %s: %w", tgID, tcID, label, err)
	}
	return raw, nil
}

func driverSupports(signatureInterface, preHash string, externalMu bool) bool {
	return signatureInterface == "external" ||
		signatureInterface == "internal" && !externalMu
}

// driverPreHash returns PH(M) and the final arc of the hash function's OID, as
// listed in FIPS 204 Algorithm 4. The SHAKE output lengths are fixed by the
// standard at 256 and 512 bits.
func driverPreHash(hashAlg string, message []byte) ([]byte, byte, error) {
	var h hash.Hash
	switch hashAlg {
	case "SHA2-256":
		h = sha256.New()
	case "SHA2-384":
		h = sha512.New384()
	case "SHA2-512":
		h = sha512.New()
	case "SHA2-224":
		h = sha256.New224()
	case "SHA2-512/224":
		h = sha512.New512_224()
	case "SHA2-512/256":
		h = sha512.New512_256()
	case "SHA3-224":
		state := sha3.New224()
		h = &state
	case "SHA3-256":
		state := sha3.New256()
		h = &state
	case "SHA3-384":
		state := sha3.New384()
		h = &state
	case "SHA3-512":
		state := sha3.New512()
		h = &state
	case "SHAKE-128", "SHAKE-256":
		state := sha3.NewShake128()
		digest := make([]byte, 32)
		oid := byte(11)
		if hashAlg == "SHAKE-256" {
			state = sha3.NewShake256()
			digest = make([]byte, 64)
			oid = 12
		}
		if _, err := state.Write(message); err != nil {
			return nil, 0, err
		}
		if _, err := io.ReadFull(&state, digest); err != nil {
			return nil, 0, err
		}
		return digest, oid, nil
	default:
		return nil, 0, fmt.Errorf("unsupported hashAlg %q", hashAlg)
	}
	oids := map[string]byte{
		"SHA2-256": 1, "SHA2-384": 2, "SHA2-512": 3, "SHA2-224": 4,
		"SHA2-512/224": 5, "SHA2-512/256": 6,
		"SHA3-224": 7, "SHA3-256": 8, "SHA3-384": 9, "SHA3-512": 10,
	}
	h.Write(message)
	return h.Sum(nil), oids[hashAlg], nil
}

// driverInternalMessage builds FIPS 204's M'. Internal groups supply it
// directly; external groups prepend the domain separator, the context, and —
// for HashML-DSA (Algorithms 4 and 5) — the hash OID and PH(M). The signing
// primitive itself is unchanged: it is handed M' either way.
func driverInternalMessage(
	signatureInterface, preHash, hashAlg string,
	context, message []byte,
) ([]byte, error) {
	if signatureInterface == "internal" {
		return message, nil
	}
	if len(context) > 255 {
		return nil, fmt.Errorf("context is %d bytes; maximum is 255", len(context))
	}
	if preHash != "preHash" {
		out := make([]byte, 0, 2+len(context)+len(message))
		out = append(out, 0, byte(len(context)))
		out = append(out, context...)
		out = append(out, message...)
		return out, nil
	}
	digest, oid, err := driverPreHash(hashAlg, message)
	if err != nil {
		return nil, err
	}
	// DER object identifier 2.16.840.1.101.3.4.2.<oid>.
	prefix := []byte{0x06, 0x09, 0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02}
	out := make([]byte, 0, 2+len(context)+len(prefix)+1+len(digest))
	out = append(out, 1, byte(len(context)))
	out = append(out, context...)
	out = append(out, prefix...)
	out = append(out, oid)
	out = append(out, digest...)
	return out, nil
}

func driverRunSigGen(path string) (driverSigGenResponse, error) {
	var prompt driverSigGenPrompt
	if err := driverReadPrompt(path, &prompt); err != nil {
		return driverSigGenResponse{}, err
	}
	response := driverSigGenResponse{VsID: prompt.VsID}
	scheme := Scheme()
	for _, group := range prompt.TestGroups {
		if group.ParameterSet != scheme.Name() ||
			!driverSupports(group.SignatureInterface, group.PreHash, group.ExternalMu) {
			continue
		}
		outGroup := driverSigGenResponseGroup{TgID: group.TgID}
		for _, test := range group.Tests {
			skBytes, err := driverDecode("sk", group.TgID, test.TcID, test.Sk)
			if err != nil {
				return response, err
			}
			genericKey, err := scheme.UnmarshalBinaryPrivateKey(skBytes)
			if err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: import private key: %w", group.TgID, test.TcID, err)
			}
			sk, ok := genericKey.(*PrivateKey)
			if !ok {
				return response, fmt.Errorf("tgId %d tcId %d: unexpected private-key type %T", group.TgID, test.TcID, genericKey)
			}
			message, err := driverDecode("message", group.TgID, test.TcID, test.Message)
			if err != nil {
				return response, err
			}
			context, err := driverDecode("context", group.TgID, test.TcID, test.Context)
			if err != nil {
				return response, err
			}
			internalMessage, err := driverInternalMessage(
				group.SignatureInterface, group.PreHash, test.HashAlg, context, message)
			if err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: %w", group.TgID, test.TcID, err)
			}
			var rnd [32]byte
			if !group.Deterministic {
				rawRnd, err := driverDecode("rnd", group.TgID, test.TcID, test.Rnd)
				if err != nil {
					return response, err
				}
				if len(rawRnd) != len(rnd) {
					return response, fmt.Errorf("tgId %d tcId %d: rnd is %d bytes; expected %d", group.TgID, test.TcID, len(rawRnd), len(rnd))
				}
				copy(rnd[:], rawRnd)
			}
			signature := sk.unsafeSignInternal(internalMessage, rnd)
			outGroup.Tests = append(outGroup.Tests, driverSigGenResponseTest{
				TcID: test.TcID, Signature: hex.EncodeToString(signature),
			})
		}
		response.TestGroups = append(response.TestGroups, outGroup)
	}
	return response, nil
}

func driverRunSigVer(path string) (driverSigVerResponse, error) {
	var prompt driverSigVerPrompt
	if err := driverReadPrompt(path, &prompt); err != nil {
		return driverSigVerResponse{}, err
	}
	response := driverSigVerResponse{VsID: prompt.VsID}
	scheme := Scheme()
	for _, group := range prompt.TestGroups {
		if group.ParameterSet != scheme.Name() ||
			!driverSupports(group.SignatureInterface, group.PreHash, group.ExternalMu) {
			continue
		}
		outGroup := driverSigVerResponseGroup{TgID: group.TgID}
		for _, test := range group.Tests {
			pkBytes, err := driverDecode("pk", group.TgID, test.TcID, test.Pk)
			if err != nil {
				return response, err
			}
			genericKey, err := scheme.UnmarshalBinaryPublicKey(pkBytes)
			if err != nil {
				outGroup.Tests = append(outGroup.Tests, driverSigVerResponseTest{TcID: test.TcID})
				continue
			}
			pk, ok := genericKey.(*PublicKey)
			if !ok {
				return response, fmt.Errorf("tgId %d tcId %d: unexpected public-key type %T", group.TgID, test.TcID, genericKey)
			}
			message, err := driverDecode("message", group.TgID, test.TcID, test.Message)
			if err != nil {
				return response, err
			}
			signature, err := driverDecode("signature", group.TgID, test.TcID, test.Signature)
			if err != nil {
				return response, err
			}
			var passed bool
			if group.SignatureInterface == "external" && group.PreHash != "preHash" {
				context, err := driverDecode("context", group.TgID, test.TcID, test.Context)
				if err != nil {
					return response, err
				}
				// Pure external groups keep going through the public API.
				passed = Verify(pk, message, context, signature)
			} else if group.SignatureInterface == "external" {
				context, err := driverDecode("context", group.TgID, test.TcID, test.Context)
				if err != nil {
					return response, err
				}
				// HashML-DSA has no public entry point here, so the driver
				// prepares M' and verifies it through the same primitive the
				// internal groups use.
				internalMessage, err := driverInternalMessage(
					group.SignatureInterface, group.PreHash, test.HashAlg, context, message)
				if err != nil {
					return response, fmt.Errorf("tgId %d tcId %d: %w", group.TgID, test.TcID, err)
				}
				passed = mldsainternal.Verify(
					(*mldsainternal.PublicKey)(pk),
					func(w io.Writer) { _, _ = w.Write(internalMessage) },
					signature,
				)
			} else {
				passed = mldsainternal.Verify(
					(*mldsainternal.PublicKey)(pk),
					func(w io.Writer) { _, _ = w.Write(message) },
					signature,
				)
			}
			outGroup.Tests = append(outGroup.Tests, driverSigVerResponseTest{
				TcID: test.TcID, TestPassed: passed,
			})
		}
		response.TestGroups = append(response.TestGroups, outGroup)
	}
	return response, nil
}
