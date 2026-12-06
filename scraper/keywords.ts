/**
 * Keywords used to find GitHub pull requests about migrations to
 * post-quantum cryptography.
 *
 * This file is the single source of truth for both the search stage and the
 * downstream filter. Each keyword carries:
 *
 *   • `strength` — `"strong"` keywords are sufficient to keep a candidate
 *     during filtering; `"generic"` ones are too noisy on their own.
 *   • `requireBoundary` — only count a hit if the term appears at a word
 *     boundary. Required for short ambiguous tokens like `Kyber`, `Falcon`,
 *     `BIKE` so they don't substring-match `KyberSwap`, `MILLENNIUM Falcon`,
 *     `BIKER`, etc.
 *   • `requireContext` — extra co-occurrence requirement. The keyword is only
 *     credited as a match if at least one of the listed phrases ALSO appears
 *     somewhere in the haystack. Disambiguates Kyber-the-KEM from Kyber-the-DEX.
 *
 * Helpers exported below are used by `search_prs.ts` (during scrape) and
 * `filter_candidates.ts` (during attribute filtering) so the matching rules
 * never drift between the two.
 */

export type KeywordStrength = "strong" | "generic";

export type KeywordGroup =
	| "kem"
	| "signature"
	| "hybrid"
	| "library"
	| "code-symbol"
	| "generic";

export interface Keyword {
	term: string;
	group: KeywordGroup;
	strength: KeywordStrength;
	/** Match only at word boundaries. Required for short ambiguous tokens. */
	requireBoundary?: boolean;
	/**
	 * Extra context required: the term is only credited if at least one of
	 * these phrases also appears in the haystack (case-insensitive).
	 *
	 * Used to disambiguate names that overlap with non-PQC projects, e.g.
	 * `Kyber` (PQC KEM) vs `KyberSwap` / `Kyber Network` (DeFi DEX).
	 */
	requireContext?: string[];
}

/**
 * Co-occurrence vocabulary for ambiguous keywords. Including these phrases in
 * a PR's title/body/etc. is strong evidence that an ambiguous keyword refers
 * to the post-quantum thing.
 */
const PQC_CONTEXT = [
	"post-quantum",
	"post quantum",
	"postquantum",
	"quantum-safe",
	"quantum safe",
	"quantum-resistant",
	"quantum resistant",
	"post quantum cryptography",
	"pqc",
	"key encapsulation",
	"kem",
	"lattice",
	"crystals",
	"ml-kem",
	"mlkem",
	"ml-dsa",
	"mldsa",
	"liboqs",
	"oqs-provider",
	"oqs_kem",
	"oqs_sig",
	"fips 203",
	"fips 204",
	"fips 205",
	"signature scheme",
	"digital signature",
	"fips 206",
	"fn-dsa",
	"fndsa",
	"sntrup761",
	"frodokem",
	"pqclean",
	"classic mceliece",
	"signature",
	"signatures",
	"signing",
];

export const KEYWORDS: Keyword[] = [
	// --- KEMs ---
	{ term: "ML-KEM", group: "kem", strength: "strong" },
	{ term: "MLKEM", group: "kem", strength: "strong" },
	{ term: "ML-KEM-768", group: "kem", strength: "strong" },
	{
		term: "Kyber",
		group: "kem",
		strength: "strong",
		requireBoundary: true,
		// "Kyber" alone is ambiguous (KyberSwap, Kyber Network DeFi). Require
		// PQC context so we don't pollute the dataset with DeFi PRs.
		requireContext: PQC_CONTEXT,
	},

	// --- Additional KEMs ---
	{ term: "FrodoKEM", group: "kem", strength: "strong" },
	{ term: "sntrup761", group: "kem", strength: "strong" },
	{ term: "Classic McEliece", group: "kem", strength: "strong" },
	{ term: "ClassicMcEliece", group: "kem", strength: "strong" },
	{
		term: "BIKE",
		group: "kem",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{
		term: "HQC",
		group: "kem",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{
		term: "NTRU",
		group: "kem",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},

	// --- Hybrid TLS / key-exchange combos ---
	{ term: "X25519MLKEM768", group: "hybrid", strength: "strong" },
	{ term: "SecP256r1MLKEM768", group: "hybrid", strength: "strong" },
	{ term: "SecP384r1MLKEM1024", group: "hybrid", strength: "strong" },
	{ term: "X25519Kyber768", group: "hybrid", strength: "strong" },
	{ term: "hybrid key exchange", group: "hybrid", strength: "generic" },
	{ term: "TLS ML-KEM", group: "hybrid", strength: "strong" },
	{ term: "mlkem768x25519", group: "hybrid", strength: "strong" },
	{
		term: "X-Wing",
		group: "hybrid",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},

	// --- Signatures ---
	{
		term: "Dilithium",
		group: "signature",
		strength: "strong",
		// Dilithium is a Star Trek reference; require PQC context to avoid noise.
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{ term: "ML-DSA", group: "signature", strength: "strong" },
	{ term: "SLH-DSA", group: "signature", strength: "strong" },
	{ term: "SPHINCS+", group: "signature", strength: "strong" },
	{
		term: "SPHINCS",
		group: "signature",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{ term: "FN-DSA", group: "signature", strength: "strong" },
	{ term: "FNDSA", group: "signature", strength: "strong" },
	{
		term: "Falcon",
		group: "signature",
		strength: "strong",
		requireBoundary: true,
		// Falcon is a bird and a Star Wars ship; require PQC context.
		requireContext: PQC_CONTEXT,
	},
	{ term: "MLDSA", group: "signature", strength: "strong" },
	{ term: "SLHDSA", group: "signature", strength: "strong" },

	// --- NIST additional signature candidates ---
	{
		term: "FAEST",
		group: "signature",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{
		term: "HAWK",
		group: "signature",
		// HAWK is a common word, so keep it context-gated.
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{
		term: "MAYO",
		group: "signature",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{
		term: "MQOM",
		group: "signature",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{ term: "QR-UOV", group: "signature", strength: "strong" },
	{ term: "SDitH", group: "signature", strength: "strong", requireBoundary: true },
	{
		term: "SNOVA",
		group: "signature",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},
	{ term: "SQIsign", group: "signature", strength: "strong", requireBoundary: true },
	{
		term: "UOV",
		group: "signature",
		strength: "strong",
		requireBoundary: true,
		requireContext: PQC_CONTEXT,
	},

	// --- Libraries ---
	{ term: "oqs-provider", group: "library", strength: "strong" },
	{ term: "liboqs", group: "library", strength: "strong" },
	{ term: "pqclean", group: "library", strength: "strong" },
	{ term: "pqcrypto", group: "library", strength: "strong" },

	// --- Code-level symbols (high precision; safe without boundary/context) ---
	{ term: "OQS_KEM", group: "code-symbol", strength: "strong" },
	{ term: "OQS_SIG", group: "code-symbol", strength: "strong" },
	{ term: "EVP_PKEY_MLKEM", group: "code-symbol", strength: "strong" },
	{ term: "EVP_PKEY_MLDSA", group: "code-symbol", strength: "strong" },

	// --- FIPS standard identifiers ---
	{ term: "FIPS 203", group: "kem", strength: "strong" },
	{ term: "FIPS 204", group: "signature", strength: "strong" },
	{ term: "FIPS 205", group: "signature", strength: "strong" },
	{ term: "FIPS 206", group: "signature", strength: "strong" },

	// --- Generic phrases — kept for recall but not sufficient alone ---
	{ term: "post-quantum", group: "generic", strength: "generic" },
	{ term: "postquantum", group: "generic", strength: "generic" },
	{ term: "quantum-safe", group: "generic", strength: "generic" },
	{ term: "quantum-resistant", group: "generic", strength: "generic" },
	{ term: "PQC", group: "generic", strength: "generic", requireBoundary: true },
	{ term: "PQC certificate", group: "generic", strength: "generic" },
];

/** Final FIPS 203/204/205 terminology for the workshop collection profile. */
export const NIST_STANDARD_KEYWORDS = KEYWORDS.filter((keyword) =>
	["ML-KEM", "MLKEM", "ML-DSA", "MLDSA", "SLH-DSA", "SLHDSA", "FIPS 203", "FIPS 204", "FIPS 205"]
		.includes(keyword.term)
);

/** Convenience subsets — derived once so consumers stay in sync with KEYWORDS. */
export const STRONG_KEYWORDS = KEYWORDS.filter((k) => k.strength === "strong");
export const GENERIC_KEYWORDS = KEYWORDS.filter((k) => k.strength === "generic");

// ---------------------------------------------------------------------------
// Matching helpers
// ---------------------------------------------------------------------------

/**
 * Normalize text for matching:
 *   • lowercase
 *   • collapse runs of whitespace, hyphens, and underscores into a single
 *     space (so "post-quantum" and "Post Quantum" and "post_quantum" all
 *     compare equal)
 *
 * The same function is applied to both the haystack and each keyword term.
 * Keep this cheap — it is called once per (row × keyword) during filtering.
 */
export function normalizeForMatch(text: string): string {
	return text.toLowerCase().replace(/[\s\-_]+/g, " ");
}

function escapeRegex(text: string): string {
	return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Test whether a single keyword matches `haystack`. Honors `requireBoundary`
 * and `requireContext`. The haystack is expected to ALREADY be normalized via
 * `normalizeForMatch`; for one-off use, see {@link matchesKeyword}.
 */
export function matchesKeywordNormalized(
	normalizedHaystack: string,
	keyword: Keyword,
): boolean {
	const normalizedTerm = normalizeForMatch(keyword.term);

	const present = keyword.requireBoundary
		? new RegExp(`(^|[^\\w])${escapeRegex(normalizedTerm)}([^\\w]|$)`).test(normalizedHaystack)
		: normalizedHaystack.includes(normalizedTerm);
	if (!present) return false;

	if (keyword.requireContext && keyword.requireContext.length > 0) {
		const ctxHit = keyword.requireContext.some((ctx) =>
			normalizedHaystack.includes(normalizeForMatch(ctx))
		);
		if (!ctxHit) return false;
	}

	return true;
}

/** Convenience wrapper that normalizes the haystack for a single check. */
export function matchesKeyword(haystack: string, keyword: Keyword): boolean {
	return matchesKeywordNormalized(normalizeForMatch(haystack), keyword);
}

/** Return every keyword that matches `haystack`, preserving keyword order. */
export function matchedKeywordsIn(haystack: string, keywords: Keyword[] = KEYWORDS): Keyword[] {
	const normalized = normalizeForMatch(haystack);
	return keywords.filter((k) => matchesKeywordNormalized(normalized, k));
}
