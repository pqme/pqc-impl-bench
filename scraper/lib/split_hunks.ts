/**
 * Re-split a Rust PR's unified diff into fix vs test patches at hunk
 * granularity. This is a hand-maintained port of
 * pqc-bench/pqc_bench/languages/rust.py (with pqc_bench/diffs.py), which is the
 * authoritative copy: it is the one validated end-to-end in Docker. The two are
 * kept in step by hand, so a change to either needs a matching change to the
 * other. scraper/ otherwise depends on nothing outside itself.
 *
 * Rust keeps `#[cfg(test)] mod tests { … }` in the same source file as the
 * implementation, so a file-level test classifier mis-assigns whole files and
 * the downstream R2/R3 evaluation breaks. The breakage is subtle: the new tests
 * often need a *production* change to even COMPILE — e.g. a `#[derive(…, Debug)]`
 * on a struct so `assert_eq!` works. That derive is "test-support": production
 * code that belongs with the tests, not the logic fix. If it lands in
 * fix_patch, R2 (base + test_patch) fails to compile and FAIL_TO_PASS collapses
 * to 0 (confirmed on RustCrypto/signatures#895).
 *
 * So test_patch must receive (1) `#[cfg(test)]` hunks and (2) test-support
 * production hunks (trait derives), while fix_patch keeps only the genuine logic
 * change — peeling a derive out of a hunk that also contains logic (intra-hunk
 * split) when needed. Inputs/outputs are git unified-diff text with headers.
 */

import { languageForFile } from "./classify_files.ts";
import { isTestFile } from "./detect_tests.ts";

const DIFF_AT = /^(?=diff --git )/m;
const HUNK_AT = /^(?=@@ )/m;
const HUNK_HEADER = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/;

const HEADING_TEST =
	/\b(?:pub\s+)?mod\s+(?:\w+_)?tests?\b|#\[\s*cfg\s*\(\s*test\s*\)\s*\]|#\[\s*test\s*\]/;
const BODY_TEST =
	/^[-+ ].*(?:#\[\s*cfg\s*\(\s*test\s*\)\s*\]|#\[\s*(?:[\w:]+::)?test\b|\bmod\s+(?:\w+_)?tests?\s*\{|(?:_|\b)tests?::|\bproptest!|\bquickcheck!|\brstest\b)/;
// Test-support = production code that only affects compilation, never an
// assertion result: trait-derive edits. Narrow on purpose; the harness build is
// the soundness backstop for anything this misses.
const TEST_SUPPORT = /^#\[\s*derive\s*\(/;

function filePath(fileDiff: string): string {
	return fileDiff.match(/^diff --git a\/\S+ b\/(\S+)/m)?.[1] ?? "?";
}

// A test file by *location* (Rust integration tests, fuzz targets, …) is wholly
// test code even when a hunk carries no inline marker, so it's kept intact on
// the test side rather than hunk-split (which would mis-route helper hunks). We
// reuse `isTestFile` — the exact same path matcher that produces the "path"
// detection reason in detect_tests.ts — so the split decision here can never
// drift from how the dataset classifier labels the file.

function fileHeader(fileDiff: string): string {
	return fileDiff.split(HUNK_AT, 1)[0].replace(/\n+$/, "");
}

function hunksOf(fileDiff: string): string[] {
	return fileDiff.split(HUNK_AT).filter((p) => p.startsWith("@@"));
}

function headerParts(hunk: string): [number, number, number, number, string] {
	const m = hunk.split("\n", 1)[0].match(HUNK_HEADER);
	if (!m) throw new Error(`bad hunk header: ${hunk.slice(0, 60)}`);
	return [Number(m[1]), Number(m[2] ?? "1"), Number(m[3]), Number(m[4] ?? "1"), m[5]];
}

function isTestHunk(hunk: string): boolean {
	const m = hunk.split("\n", 1)[0].match(HUNK_HEADER);
	if (m && HEADING_TEST.test(m[5])) return true;
	return hunk.split("\n").some((line) => BODY_TEST.test(line));
}

interface Row {
	line: string;
	kind: string;
	cat: "test" | "fix" | null;
	old: number | null;
	new: number | null;
	// old/new cursor *before* this row, defined for every row so a pure-insertion
	// (or pure-deletion) segment can still anchor its header on the correct axis.
	oldBefore: number;
	newBefore: number;
}

// Split one production hunk into disjoint [category, hunkText] sub-hunks. When a
// hunk holds both a test-support derive change and logic, it is cut at the
// midpoint of the context run between the two change groups so each side gets a
// self-contained, cleanly-applying hunk (disjoint line ranges).
function splitMixedHunk(hunk: string): Array<["test" | "fix", string]> {
	const [oldStart, , newStart, , heading] = headerParts(hunk);
	const body = hunk.split("\n").slice(1);
	while (body.length && body[body.length - 1] === "") body.pop();

	let oldLn = oldStart;
	let newLn = newStart;
	const rows: Row[] = body.map((line, i) => {
		const kind = line.slice(0, 1);
		let cat: "test" | "fix" | null = null;
		if (kind === "+" || kind === "-") {
			cat = "fix";
			if (TEST_SUPPORT.test(line.slice(1).trim())) {
				// A `#[derive(...)]` is only test-support when it annotates
				// PRE-EXISTING code (the next line is context). The same derive
				// added above NEW (`+`) code is part of that new production item
				// and must stay with the fix; peeling it would orphan a fragment
				// inside the fix's added block and break the split.
				const next = body[i + 1] ?? "";
				cat = kind === "-" || next.slice(0, 1) === " " ? "test" : "fix";
			}
		}
		const row: Row = {
			line,
			kind,
			cat,
			old: kind === " " || kind === "-" ? oldLn : null,
			new: kind === " " || kind === "+" ? newLn : null,
			oldBefore: oldLn,
			newBefore: newLn,
		};
		if (kind === " " || kind === "-") oldLn++;
		if (kind === " " || kind === "+") newLn++;
		return row;
	});

	const changeCats = new Set(rows.filter((r) => r.cat).map((r) => r.cat));
	if (changeCats.size <= 1) {
		const cat = changeCats.has("test") ? "test" : "fix";
		return [[cat, hunk.endsWith("\n") ? hunk : `${hunk}\n`]];
	}

	// Assign each context line to the nearest change group, splitting context
	// runs between differing groups at their midpoint.
	const changeIdx = rows.map((r, i) => (r.cat ? i : -1)).filter((i) => i >= 0);
	rows.forEach((r, i) => {
		if (r.cat) return;
		const prev = [...changeIdx].reverse().find((j) => j < i);
		const next = changeIdx.find((j) => j > i);
		if (prev === undefined) r.cat = rows[next!].cat;
		else if (next === undefined) r.cat = rows[prev].cat;
		else if (rows[prev].cat === rows[next].cat) r.cat = rows[prev].cat;
		else r.cat = i - prev <= next - i ? rows[prev].cat : rows[next].cat;
	});

	const out: Array<["test" | "fix", string]> = [];
	let seg: Row[] = [];
	const flush = () => {
		if (!seg.length) return;
		const oLines = seg.filter((r) => r.kind === " " || r.kind === "-");
		const nLines = seg.filter((r) => r.kind === " " || r.kind === "+");
		// A segment with context/deletions starts at its first old line; a pure
		// insertion owns no old line, so anchor it after the preceding old line
		// (git's `-X,0` convention) via the old cursor at the segment start.
		// Symmetric for a pure deletion. The old fallback used the *other* axis's
		// number, yielding impossible headers like `@@ -158,0 …` that git rejects.
		const oStart = oLines.length ? oLines[0].old! : Math.max(seg[0].oldBefore - 1, 0);
		const nStart = nLines.length ? nLines[0].new! : Math.max(seg[0].newBefore - 1, 0);
		const hdr = `@@ -${oStart},${oLines.length} +${nStart},${nLines.length} @@${heading}`;
		out.push([seg[0].cat as "test" | "fix", `${hdr}\n${seg.map((r) => r.line).join("\n")}\n`]);
	};
	for (const r of rows) {
		if (seg.length && r.cat !== seg[0].cat) {
			flush();
			seg = [];
		}
		seg.push(r);
	}
	flush();
	return out;
}

/** Cargo build metadata is fix-side by default; instance exceptions live in recipes. */
function isCargoManifest(path: string): boolean {
	const base = path.split("/").pop() ?? path;
	return base === "Cargo.toml" || base === "Cargo.lock";
}

/** Split ONE Rust file's diff (with header) into [fixDiff, testDiff]. */
export function splitRustFile(fileDiff: string): [string | null, string | null] {
	const header = fileHeader(fileDiff);
	if (isAtomicFileChange(header)) {
		// A newly-created, deleted, or renamed source file cannot be divided
		// into independent test/fix hunks: both sides would try to perform the
		// same file-level operation.
		return [`${fileDiff.replace(/\n+$/, "")}\n`, null];
	}
	const fixHunks: string[] = [];
	const testHunks: string[] = [];
	for (const hunk of hunksOf(fileDiff)) {
		if (isTestHunk(hunk)) {
			testHunks.push(hunk.endsWith("\n") ? hunk : `${hunk}\n`);
			continue;
		}
		for (const [cat, sub] of splitMixedHunk(hunk)) {
			(cat === "test" ? testHunks : fixHunks).push(sub);
		}
	}
	// `git apply` requires a file's hunks in ascending old-line order; splitting a
	// mixed hunk can route interleaved fix/test segments out of order, so sort
	// each side by old start (stable: ties keep body order).
	const byOldStart = (a: string, b: string) => headerParts(a)[0] - headerParts(b)[0];
	fixHunks.sort(byOldStart);
	testHunks.sort(byOldStart);
	return [
		fixHunks.length ? `${header}\n${fixHunks.join("")}` : null,
		testHunks.length ? `${header}\n${testHunks.join("")}` : null,
	];
}

function isAtomicFileChange(header: string): boolean {
	const padded = `\n${header}\n`;
	return (
		padded.includes("\n--- /dev/null\n") || // newly created file
		padded.includes("\n+++ /dev/null\n") || // deleted file
		padded.includes("\nrename from ") // renamed file
	);
}

function mergeFileDiffs(diffs: string[]): string {
	if (diffs.length === 1) return diffs[0].replace(/\n+$/, "");
	const header = fileHeader(diffs[0]);
	const hunks = diffs.flatMap(hunksOf).sort((a, b) => headerParts(a)[0] - headerParts(b)[0]);
	const body = hunks.map((h) => (h.endsWith("\n") ? h : `${h}\n`)).join("").replace(/\n+$/, "");
	return `${header}\n${body}`;
}

/**
 * Re-split the union of a Rust PR's fix+test patches at hunk granularity. Files
 * present in both inputs are merged (hunks pooled and re-sorted) before
 * splitting. Cargo metadata is fix-side; other non-`.rs` files pass through on
 * the side they came in on.
 */
export function resplitRust(
	fixPatch: string,
	testPatch: string,
): [string, string] {
	const union = [fixPatch, testPatch].filter((p) => p && p.trim()).join("\n");
	const byPath = new Map<string, string[]>();
	const order: string[] = [];
	for (const fd of union.split(DIFF_AT)) {
		if (!fd.trim()) continue;
		const path = filePath(fd);
		if (!byPath.has(path)) {
			byPath.set(path, []);
			order.push(path);
		}
		byPath.get(path)!.push(fd);
	}

	const fixOut: string[] = [];
	const testOut: string[] = [];
	for (const path of order) {
		const diffs = byPath.get(path)!;
		const merged = mergeFileDiffs(diffs);
		if (isCargoManifest(path) && !isTestFile(path)) {
			// Cargo metadata may itself be the fix, so the generic splitter never
			// treats it as test support. Harness exceptions live in recipes.
			fixOut.push(merged);
			continue;
		}
		if (!path.endsWith(".rs") || isTestFile(path)) {
			const fromTest = !diffs.some((d) => d.trim() && (fixPatch ?? "").includes(d));
			(fromTest ? testOut : fixOut).push(merged);
			continue;
		}
		const [fixD, testD] = splitRustFile(merged);
		if (fixD) fixOut.push(fixD);
		if (testD) testOut.push(testD);
	}
	return [fixOut.join("\n"), testOut.join("\n")];
}

/**
 * Route one file's diff into fix/test the Rust-aware way — the single classifier
 * shared by every patch-building path (enrich, recover, synthesize) so they
 * cannot drift. A Rust source file that is not a test-by-location file is
 * hunk-split (logic → fix; `#[cfg(test)]` + test-support derives → test); a
 * file flagged a test by any reason (path or inline marker) goes wholly to test;
 * everything else goes wholly to fix.
 *
 * `reasons` is the output of `testDetectionReasons(file)`. `diff` is the file's
 * full unified diff (header + body), e.g. from the caller's `fileToDiff`.
 */
export function splitDiffRustAware(
	filename: string,
	diff: string,
	reasons: string[],
): { fix: string | null; test: string | null; hunkSplit: boolean } {
	const isRustSource = languageForFile(filename) === "Rust" && !reasons.includes("path");
	if (isRustSource) {
		const [fix, test] = splitRustFile(diff);
		return { fix, test, hunkSplit: fix !== null && test !== null };
	}
	if (reasons.length > 0) return { fix: null, test: diff, hunkSplit: false };
	return { fix: diff, test: null, hunkSplit: false };
}
