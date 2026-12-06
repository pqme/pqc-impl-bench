// ACVP driver for V's x.crypto.mldsa module (FIPS 204 ML-DSA).
//
// Usage: driver keygen|siggen|sigver <prompt.json>
//
// Prints the ACVP response on stdout. Any error exits non-zero, which the
// harness records as ERROR.
module main

import crypto.sha3
import encoding.hex
import json
import os
import x.crypto.mldsa

// One prompt shape serves all three vector sets. Fields a set does not use
// keep their zero value.
struct Test {
	tc_id     int    @[json: 'tcId']
	seed      string
	sk        string
	pk        string
	message   string
	mu        string
	context   string
	rnd       string
	hash_alg  string @[json: 'hashAlg']
	signature string
}

struct Group {
	tg_id               int    @[json: 'tgId']
	parameter_set       string @[json: 'parameterSet']
	signature_interface string @[json: 'signatureInterface']
	pre_hash            string @[json: 'preHash']
	external_mu         bool   @[json: 'externalMu']
	deterministic       bool
	tests               []Test
}

struct Prompt {
	vs_id       int     @[json: 'vsId']
	test_groups []Group @[json: 'testGroups']
}

struct KeyGenResult {
	tc_id int @[json: 'tcId']
	pk    string
	sk    string
}

struct SigGenResult {
	tc_id     int @[json: 'tcId']
	signature string
}

struct SigVerResult {
	tc_id       int  @[json: 'tcId']
	test_passed bool @[json: 'testPassed']
}

struct ResponseGroup[T] {
mut:
	tg_id int @[json: 'tgId']
	tests []T
}

struct Response[T] {
mut:
	vs_id       int                @[json: 'vsId']
	test_groups []ResponseGroup[T] @[json: 'testGroups']
}

fn main() {
	if os.args.len != 3 {
		eprintln('usage: driver keygen|siggen|sigver <prompt.json>')
		exit(1)
	}
	output := run(os.args[1], os.args[2]) or {
		eprintln('ACVP driver: ${err}')
		exit(1)
	}
	println(output)
}

fn run(mode string, prompt_path string) !string {
	prompt := json.decode(Prompt, os.read_file(prompt_path)!)!
	match mode {
		'keygen' { return json.encode(answer[KeyGenResult](prompt, keygen_case)!) }
		'siggen' { return json.encode(answer[SigGenResult](prompt, siggen_case)!) }
		'sigver' { return json.encode(answer[SigVerResult](prompt, sigver_case)!) }
		else { return error('unknown mode ${mode}') }
	}
}

// answer solves every case in the prompt, keeping ACVP's group structure.
fn answer[T](prompt Prompt, solve fn (Group, Test) !T) !Response[T] {
	mut response := Response[T]{
		vs_id: prompt.vs_id
	}
	for group in prompt.test_groups {
		mut out := ResponseGroup[T]{
			tg_id: group.tg_id
		}
		for test in group.tests {
			result := solve(group, test) or {
				return error('tgId ${group.tg_id} tcId ${test.tc_id}: ${err}')
			}
			out.tests << result
		}
		response.test_groups << out
	}
	return response
}

// ML-DSA.KeyGen_internal from the 32-byte seed.
fn keygen_case(group Group, test Test) !KeyGenResult {
	sk := mldsa.PrivateKey.from_seed(decode('seed', test.seed)!, kind_of(group.parameter_set)!)!
	return KeyGenResult{
		tc_id: test.tc_id
		pk:    hex.encode(sk.public_key().bytes())
		sk:    hex.encode(sk.bytes())
	}
}

fn siggen_case(group Group, test Test) !SigGenResult {
	sk := mldsa.PrivateKey.from_bytes(decode('sk', test.sk)!, kind_of(group.parameter_set)!)!
	mu := mu_of(group, test, sk.public_key().tr())!
	// Deterministic signing is signing with an all-zero rnd (FIPS 204 Algorithm 2).
	rnd := if group.deterministic { []u8{len: 32} } else { decode('rnd', test.rnd)! }
	return SigGenResult{
		tc_id:     test.tc_id
		signature: hex.encode(sk.sign_mu(mu, rnd)!)
	}
}

fn sigver_case(group Group, test Test) !SigVerResult {
	// A public key the module rejects cannot verify anything.
	pk := mldsa.PublicKey.from_bytes(decode('pk', test.pk)!, kind_of(group.parameter_set)!) or {
		return SigVerResult{
			tc_id: test.tc_id
		}
	}
	mu := mu_of(group, test, pk.tr())!
	return SigVerResult{
		tc_id:       test.tc_id
		test_passed: pk.verify_mu(mu, decode('signature', test.signature)!)!
	}
}

// mu_of returns the 64-byte message representative that ML-DSA signs.
fn mu_of(group Group, test Test, tr []u8) ![]u8 {
	if group.signature_interface == 'internal' {
		if group.external_mu {
			return decode('mu', test.mu)!
		}
		// The message is M' itself, and mu = H(tr || M', 64) (FIPS 204
		// Algorithm 7, line 6). The module has no entry point that takes M', so
		// this one hash uses the base crypto.sha3 module.
		mut data := tr.clone()
		data << decode('message', test.message)!
		return sha3.shake256(data, 64)
	}
	if group.signature_interface != 'external' {
		return error('unknown signatureInterface ${group.signature_interface}')
	}
	message := decode('message', test.message)!
	context := decode('context', test.context)!.bytestr()
	if group.pre_hash == 'pure' {
		mu := mldsa.compute_mu(tr, message, context)
		return mu[..].clone()
	}
	if group.pre_hash == 'preHash' {
		mu := mldsa.compute_mu_prehash(tr, message, context, prehash_of(test.hash_alg)!)
		return mu[..].clone()
	}
	return error('unknown preHash ${group.pre_hash}')
}

fn kind_of(parameter_set string) !mldsa.Kind {
	match parameter_set {
		'ML-DSA-44' { return .ml_dsa_44 }
		'ML-DSA-65' { return .ml_dsa_65 }
		'ML-DSA-87' { return .ml_dsa_87 }
		else { return error('unknown parameterSet ${parameter_set}') }
	}
}

// prehash_of maps ACVP's hashAlg names onto the module's PreHash choices.
fn prehash_of(hash_alg string) !mldsa.PreHash {
	match hash_alg {
		'SHA2-224' { return .sha2_224 }
		'SHA2-256' { return .sha2_256 }
		'SHA2-384' { return .sha2_384 }
		'SHA2-512' { return .sha2_512 }
		'SHA2-512/224' { return .sha2_512_224 }
		'SHA2-512/256' { return .sha2_512_256 }
		'SHA3-224' { return .sha3_224 }
		'SHA3-256' { return .sha3_256 }
		'SHA3-384' { return .sha3_384 }
		'SHA3-512' { return .sha3_512 }
		'SHAKE-128' { return .shake_128 }
		'SHAKE-256' { return .shake_256 }
		else { return error('unknown hashAlg ${hash_alg}') }
	}
}

fn decode(field string, value string) ![]u8 {
	return hex.decode(value) or { error('decode ${field}: ${err}') }
}
