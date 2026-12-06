// This file is copied into sign/slhdsa only while ACVP validation runs.
// Its package placement is intentional: FIPS 205 internal-interface vectors
// exercise the two package-local functions declared in the model-visible issue.
package slhdsa

import (
	"bytes"
	"crypto"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"testing"

	"github.com/cloudflare/circl/xof"
	_ "golang.org/x/crypto/sha3"
)

type driverKeyGenTest struct {
	SkSeed string `json:"skSeed"`
	SkPrf  string `json:"skPrf"`
	PkSeed string `json:"pkSeed"`
	TcID   int    `json:"tcId"`
}

type driverKeyGenGroup struct {
	TgID         int                `json:"tgId"`
	ParameterSet string             `json:"parameterSet"`
	Tests        []driverKeyGenTest `json:"tests"`
}

type driverKeyGenPrompt struct {
	VsID       int                 `json:"vsId"`
	TestGroups []driverKeyGenGroup `json:"testGroups"`
}

type driverKeyGenResponseTest struct {
	TcID int    `json:"tcId"`
	Pk   string `json:"pk"`
	Sk   string `json:"sk"`
}

type driverKeyGenResponseGroup struct {
	TgID  int                        `json:"tgId"`
	Tests []driverKeyGenResponseTest `json:"tests"`
}

type driverKeyGenResponse struct {
	VsID       int                         `json:"vsId"`
	TestGroups []driverKeyGenResponseGroup `json:"testGroups"`
}

type driverSigGenTest struct {
	HashAlg              string `json:"hashAlg"`
	Sk                   string `json:"sk"`
	Message              string `json:"message"`
	Context              string `json:"context"`
	AdditionalRandomness string `json:"additionalRandomness"`
	TcID                 int    `json:"tcId"`
}

type driverSigGenGroup struct {
	TgID               int                `json:"tgId"`
	ParameterSet       string             `json:"parameterSet"`
	SignatureInterface string             `json:"signatureInterface"`
	PreHash            string             `json:"preHash"`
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
	HashAlg   string `json:"hashAlg"`
	Pk        string `json:"pk"`
	Message   string `json:"message"`
	Context   string `json:"context"`
	Signature string `json:"signature"`
	TcID      int    `json:"tcId"`
}

type driverSigVerGroup struct {
	TgID               int                `json:"tgId"`
	ParameterSet       string             `json:"parameterSet"`
	SignatureInterface string             `json:"signatureInterface"`
	PreHash            string             `json:"preHash"`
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
	mode := os.Getenv("ACVP_DRIVER_MODE")
	path := os.Getenv("ACVP_DRIVER_PROMPT")

	var (
		response any
		err      error
	)
	switch mode {
	case "keygen":
		response, err = driverRunKeyGen(path)
	case "siggen":
		response, err = driverRunSigGen(path)
	case "sigver":
		response, err = driverRunSigVer(path)
	default:
		err = fmt.Errorf("unknown ACVP driver mode %q", mode)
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
	data, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("read prompt: %w", err)
	}
	if err := json.Unmarshal(data, value); err != nil {
		return fmt.Errorf("decode prompt: %w", err)
	}
	return nil
}

func driverDecode(label string, tgID, tcID int, value string) ([]byte, error) {
	out, err := hex.DecodeString(value)
	if err != nil {
		return nil, fmt.Errorf("tgId %d tcId %d: decode %s: %w", tgID, tcID, label, err)
	}
	return out, nil
}

func driverRunKeyGen(path string) (driverKeyGenResponse, error) {
	var prompt driverKeyGenPrompt
	if err := driverReadPrompt(path, &prompt); err != nil {
		return driverKeyGenResponse{}, err
	}
	response := driverKeyGenResponse{VsID: prompt.VsID}
	for _, group := range prompt.TestGroups {
		id, err := IDByName(group.ParameterSet)
		if err != nil {
			return response, fmt.Errorf("tgId %d: parameter set %q: %w", group.TgID, group.ParameterSet, err)
		}
		outGroup := driverKeyGenResponseGroup{TgID: group.TgID}
		for _, test := range group.Tests {
			skSeed, err := driverDecode("skSeed", group.TgID, test.TcID, test.SkSeed)
			if err != nil {
				return response, err
			}
			skPrf, err := driverDecode("skPrf", group.TgID, test.TcID, test.SkPrf)
			if err != nil {
				return response, err
			}
			pkSeed, err := driverDecode("pkSeed", group.TgID, test.TcID, test.PkSeed)
			if err != nil {
				return response, err
			}
			entropy := make([]byte, 0, len(skSeed)+len(skPrf)+len(pkSeed))
			entropy = append(entropy, skSeed...)
			entropy = append(entropy, skPrf...)
			entropy = append(entropy, pkSeed...)
			pk, sk, err := GenerateKey(bytes.NewReader(entropy), id)
			if err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: GenerateKey: %w", group.TgID, test.TcID, err)
			}
			pkBytes, err := pk.MarshalBinary()
			if err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: marshal public key: %w", group.TgID, test.TcID, err)
			}
			skBytes, err := sk.MarshalBinary()
			if err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: marshal private key: %w", group.TgID, test.TcID, err)
			}
			outGroup.Tests = append(outGroup.Tests, driverKeyGenResponseTest{
				TcID: test.TcID,
				Pk:   hex.EncodeToString(pkBytes),
				Sk:   hex.EncodeToString(skBytes),
			})
		}
		response.TestGroups = append(response.TestGroups, outGroup)
	}
	return response, nil
}

func driverRunSigGen(path string) (driverSigGenResponse, error) {
	var prompt driverSigGenPrompt
	if err := driverReadPrompt(path, &prompt); err != nil {
		return driverSigGenResponse{}, err
	}
	response := driverSigGenResponse{VsID: prompt.VsID}
	for _, group := range prompt.TestGroups {
		id, err := IDByName(group.ParameterSet)
		if err != nil {
			return response, fmt.Errorf("tgId %d: parameter set %q: %w", group.TgID, group.ParameterSet, err)
		}
		outGroup := driverSigGenResponseGroup{TgID: group.TgID}
		for _, test := range group.Tests {
			skBytes, err := driverDecode("sk", group.TgID, test.TcID, test.Sk)
			if err != nil {
				return response, err
			}
			sk := PrivateKey{ID: id}
			if err := sk.UnmarshalBinary(skBytes); err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: import private key: %w", group.TgID, test.TcID, err)
			}
			message, err := driverDecode("message", group.TgID, test.TcID, test.Message)
			if err != nil {
				return response, err
			}

			var signature []byte
			switch group.SignatureInterface {
			case "internal":
				var addRand []byte
				if group.Deterministic {
					if len(skBytes)%4 != 0 {
						return response, fmt.Errorf("tgId %d tcId %d: invalid private-key length %d", group.TgID, test.TcID, len(skBytes))
					}
					n := len(skBytes) / 4
					addRand = skBytes[2*n : 3*n]
				} else {
					addRand, err = driverDecode("additionalRandomness", group.TgID, test.TcID, test.AdditionalRandomness)
					if err != nil {
						return response, err
					}
				}
				signature, err = slhSignInternal(&sk, message, addRand)
			case "external":
				context, decodeErr := driverDecode("context", group.TgID, test.TcID, test.Context)
				if decodeErr != nil {
					return response, decodeErr
				}
				wrapped, wrapErr := driverBuildMessage(group.PreHash, test.HashAlg, message)
				if wrapErr != nil {
					return response, fmt.Errorf("tgId %d tcId %d: %w", group.TgID, test.TcID, wrapErr)
				}
				if group.Deterministic {
					signature, err = SignDeterministic(&sk, wrapped, context)
				} else {
					addRand, decodeErr := driverDecode("additionalRandomness", group.TgID, test.TcID, test.AdditionalRandomness)
					if decodeErr != nil {
						return response, decodeErr
					}
					signature, err = SignRandomized(&sk, bytes.NewReader(addRand), wrapped, context)
				}
			default:
				return response, fmt.Errorf("tgId %d: unsupported signatureInterface %q", group.TgID, group.SignatureInterface)
			}
			if err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: sign: %w", group.TgID, test.TcID, err)
			}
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
	for _, group := range prompt.TestGroups {
		id, err := IDByName(group.ParameterSet)
		if err != nil {
			return response, fmt.Errorf("tgId %d: parameter set %q: %w", group.TgID, group.ParameterSet, err)
		}
		outGroup := driverSigVerResponseGroup{TgID: group.TgID}
		for _, test := range group.Tests {
			pkBytes, err := driverDecode("pk", group.TgID, test.TcID, test.Pk)
			if err != nil {
				return response, err
			}
			pk := PublicKey{ID: id}
			if err := pk.UnmarshalBinary(pkBytes); err != nil {
				return response, fmt.Errorf("tgId %d tcId %d: import public key: %w", group.TgID, test.TcID, err)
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
			switch group.SignatureInterface {
			case "internal":
				passed = slhVerifyInternal(&pk, message, signature)
			case "external":
				context, decodeErr := driverDecode("context", group.TgID, test.TcID, test.Context)
				if decodeErr != nil {
					return response, decodeErr
				}
				wrapped, wrapErr := driverBuildMessage(group.PreHash, test.HashAlg, message)
				if wrapErr != nil {
					return response, fmt.Errorf("tgId %d tcId %d: %w", group.TgID, test.TcID, wrapErr)
				}
				passed = Verify(&pk, wrapped, signature, context)
			default:
				return response, fmt.Errorf("tgId %d: unsupported signatureInterface %q", group.TgID, group.SignatureInterface)
			}
			outGroup.Tests = append(outGroup.Tests, driverSigVerResponseTest{
				TcID: test.TcID, TestPassed: passed,
			})
		}
		response.TestGroups = append(response.TestGroups, outGroup)
	}
	return response, nil
}

func driverBuildMessage(kind, hashAlg string, message []byte) (*Message, error) {
	if kind == "pure" {
		return NewMessage(message), nil
	}
	if kind != "preHash" {
		return nil, fmt.Errorf("unsupported preHash mode %q", kind)
	}

	var (
		prehash *PreHash
		err     error
	)
	switch hashAlg {
	case "SHA2-224":
		prehash, err = NewPreHashWithHash(crypto.SHA224)
	case "SHA2-256":
		prehash, err = NewPreHashWithHash(crypto.SHA256)
	case "SHA2-384":
		prehash, err = NewPreHashWithHash(crypto.SHA384)
	case "SHA2-512":
		prehash, err = NewPreHashWithHash(crypto.SHA512)
	case "SHA2-512/224":
		prehash, err = NewPreHashWithHash(crypto.SHA512_224)
	case "SHA2-512/256":
		prehash, err = NewPreHashWithHash(crypto.SHA512_256)
	case "SHA3-224":
		prehash, err = NewPreHashWithHash(crypto.SHA3_224)
	case "SHA3-256":
		prehash, err = NewPreHashWithHash(crypto.SHA3_256)
	case "SHA3-384":
		prehash, err = NewPreHashWithHash(crypto.SHA3_384)
	case "SHA3-512":
		prehash, err = NewPreHashWithHash(crypto.SHA3_512)
	case "SHAKE-128":
		prehash, err = NewPreHashWithXof(xof.SHAKE128)
	case "SHAKE-256":
		prehash, err = NewPreHashWithXof(xof.SHAKE256)
	default:
		return nil, fmt.Errorf("unsupported hashAlg %q", hashAlg)
	}
	if err != nil {
		return nil, fmt.Errorf("initialize %s: %w", hashAlg, err)
	}
	if _, err := prehash.Write(message); err != nil {
		return nil, fmt.Errorf("prehash message: %w", err)
	}
	wrapped, err := prehash.BuildMessage()
	if err != nil {
		return nil, fmt.Errorf("build prehash message: %w", err)
	}
	return wrapped, nil
}
