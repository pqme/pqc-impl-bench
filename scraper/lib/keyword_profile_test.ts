import assert from "node:assert/strict";
import { KEYWORDS, NIST_STANDARD_KEYWORDS } from "../keywords.ts";
import {
	chunkKeywordTerms,
	makeChunksForWindow,
	subdivideChunk,
	windowsForArgs,
} from "./build_query.ts";
import { assertPrStateScope, reviveSubdivisions, snapshotChunkProgress } from "./search_state.ts";
import { parseArgs } from "./search_args.ts";

Deno.test("NIST profile searches only the three final workshop standards", () => {
	const terms = NIST_STANDARD_KEYWORDS.map((k) => k.term);
	assert.deepEqual(
		[...terms].sort(),
		["ML-KEM", "MLKEM", "ML-DSA", "MLDSA", "SLH-DSA", "SLHDSA", "FIPS 203", "FIPS 204", "FIPS 205"]
			.sort(),
	);
	const chunks = chunkKeywordTerms(NIST_STANDARD_KEYWORDS);
	assert.deepEqual(chunks.flatMap((c) => c.terms), terms);
	for (
		const chunk of makeChunksForWindow(chunks, {
			start: "2008-01-01",
			end: "2026-11-12",
			label: "snapshot",
			level: "year",
		})
	) {
		assert.match(chunk.query, /is:pr is:merged is:closed/);
		assert.match(chunk.query, /in:title,body,comments/);
		assert.match(chunk.query, /merged:2008-01-01\.\.2026-11-12/);
		assert.doesNotMatch(chunk.query, /Kyber|Dilithium|SPHINCS|Falcon|liboqs|PQC|FIPS 206/);
	}
	assert.deepEqual(chunkKeywordTerms().flatMap((c) => c.terms), KEYWORDS.map((k) => k.term));
});

Deno.test("keyword profile is explicit and rejects misspellings", () => {
	assert.equal(parseArgs([]).keywordProfile, "all");
	assert.equal(parseArgs(["--keyword-profile=nist-standard"]).keywordProfile, "nist-standard");
	assert.throws(() => parseArgs(["--keyword-profile=nist"]));
});

Deno.test("closed scope uses closure dates through subdivision and resume", () => {
	assert.equal(parseArgs([]).prState, "merged");
	assert.equal(parseArgs(["--pr-state=closed"]).prState, "closed");
	assert.throws(() => parseArgs(["--pr-state=open"]));
	const bases = chunkKeywordTerms(NIST_STANDARD_KEYWORDS, "closed");
	const windows = windowsForArgs(parseArgs(["--pr-state=closed", "--year=2024"]));
	let chunks = makeChunksForWindow(bases, windows[0]);
	for (let depth = 0; depth < 4; depth++) {
		for (const chunk of chunks) {
			assert.match(chunk.query, /is:pr is:closed/);
			assert.match(chunk.query, /closed:2024-/);
			assert.doesNotMatch(chunk.query, /is:merged|merged:/);
		}
		if (depth < 3) chunks = subdivideChunk(chunks[0]);
	}
	const state = { completedQueries: {} };
	snapshotChunkProgress(chunks, state);
	assertPrStateScope(state, "closed");
	assert.throws(() => assertPrStateScope(state, "merged"));
	assert.deepEqual(
		reviveSubdivisions(state, bases).map((c) => c.query),
		chunks.map((c) => c.query),
	);
	const openWindow = windowsForArgs(parseArgs([
		"--pr-state=closed",
		"--no-windowing",
		"--since=2024-01-01",
	]))[0];
	assert.match(makeChunksForWindow(bases, openWindow)[0].query, /closed:>=2024-01-01/);
});
