import assert from "node:assert/strict";
import { join } from "@std/path";
import { parseArgs } from "./search_args.ts";
import { mergeRows, nodeToRow } from "./search_rows.ts";
import { buildDerivedMetadata, buildPatchBundle } from "./patch_bundle.ts";
import * as patches from "./patch_store.ts";
import * as issues from "./issue_store.ts";
import { readJsonlObjects } from "./checkpoint.ts";
import { hasEnoughQuota, resourceState, waitNeededForToken, zeroTimes } from "./github_state.ts";
import type { TokenState } from "./github_state.ts";
import {
	isAuthError,
	isRateLimitError,
	resourceFromError,
	retryDelayFromError,
} from "./github_errors.ts";
import type { CandidateRow } from "../models/dataset.ts";
import type { PullFile } from "../models/enrichment.ts";
import type { SearchPRNode } from "../models/github.ts";
import { IssueFileAccumulator } from "../analysis/issue_accumulator.ts";

Deno.test("search options validate limits and request pacing", () => {
	const args = parseArgs([
		"--limit=all",
		"--year=2024",
		"--search-page-size=1",
		"--graphql-delay-ms=0",
	]);
	assert.equal(args.limit, Infinity);
	assert.equal(args.fromYear, 2024);
	assert.equal(args.toYear, 2024);
	assert.equal(args.searchPageSize, 1);
	assert.equal(args.graphqlDelayMs, 0);
	for (const option of ["--limit=0", "--search-page-size=101", "--graphql-delay-ms=-1"]) {
		assert.throws(() => parseArgs([option]));
	}
});

Deno.test("search rows retain base-commit derivation and previously fetched detail", () => {
	const node: SearchPRNode = {
		__typename: "PullRequest",
		number: 1,
		title: "Add ML-KEM",
		url: "https://example/pr/1",
		createdAt: "2024-01-01",
		baseRefOid: "target",
		repository: {
			nameWithOwner: "example/crypto",
			url: "https://example/repo",
			owner: { login: "example" },
			isArchived: false,
			isFork: false,
			stargazerCount: 1,
			forkCount: 0,
			pushedAt: null,
			createdAt: "2024-01-01",
			updatedAt: "2024-01-01",
		},
		mergeCommit: { oid: "merge", parents: { nodes: [{ oid: "base" }, { oid: "head" }] } },
	};
	const merged = nodeToRow(node, ["ML-KEM"]);
	assert.ok(merged);
	assert.equal(merged.base_commit, "base");
	const squash = nodeToRow({
		...node,
		mergeCommit: { oid: "squash", parents: { nodes: [{ oid: "replayed" }] } },
	}, []);
	assert.ok(squash);
	assert.equal(squash.base_commit, "target");
	const combined = mergeRows({
		...merged,
		hints_text: "kept hints",
		labels: ["old"],
	}, { ...squash, labels: ["new"] });
	assert.equal(combined.base_commit, "target");
	assert.equal(combined.hints_text, "kept hints");
	assert.deepEqual(combined.labels, ["new", "old"]);
	assert.equal(nodeToRow({ __typename: "Issue" }, []), null);
});

Deno.test("patch bundles retain implementation/test routing and missing-file evidence", () => {
	const file = (filename: string): PullFile => ({
		filename,
		status: "modified",
		additions: 1,
		deletions: 1,
		changes: 2,
		sha: "x",
		patch: "@@ -1 +1 @@\n-old\n+new",
	});
	const missing = file("data.bin");
	delete missing.patch;
	const bundle = buildPatchBundle([file("src/kem.c"), file("tests/test_kem.c"), missing], true);
	assert.match(bundle.patch, /b\/src\/kem.c/);
	assert.doesNotMatch(bundle.patch, /tests\/test_kem/);
	assert.match(bundle.test_patch, /b\/tests\/test_kem.c/);
	assert.equal(bundle.patchFilesMissing, 1);
	assert.equal(bundle.filesTruncated, true);
	const metadata = buildDerivedMetadata({ repo: "example/crypto", number: 1 }, bundle);
	assert.equal(metadata.testFileCount, 1);
	assert.equal(metadata.hasTests, true);
	assert.equal(metadata.binaryOrMissingPatchFileCount, 1);
	assert.ok(!metadata.benchmarkSignals.includes("complete_file_patches"));
});

for (const kind of ["patches", "issues"] as const) {
	Deno.test(`${kind} resume uses the latest complete partial row and excludes unrelated input`, async () => {
		const dir = await Deno.makeTempDir();
		try {
			const input = join(dir, "input.jsonl");
			const output = join(dir, "output.jsonl");
			const complete = (number: number, value: string): CandidateRow => ({
				repo: "example/crypto",
				number,
				value,
				rawPullFiles: [{ filename: "raw" }],
				...(kind === "patches" ? { patch_fetch_complete: true } : {
					linkedIssues: [],
					linkedIssueCount: 0,
					fetchedLinkedIssueCount: 0,
					issue_fetch_complete: true,
				}),
			});
			const write = (path: string, rows: CandidateRow[]) =>
				Deno.writeTextFile(path, rows.map((r) => JSON.stringify(r)).join("\n") + "\n");
			await write(input, [1, 2, 3].map((number) => ({ repo: "example/crypto", number })));
			await write(output, [
				complete(1, "old"),
				complete(1, "newer"),
				complete(2, "kept"),
				complete(99, "unrelated"),
			]);
			await write(output + ".partial.jsonl", [
				complete(1, "partial-old"),
				complete(1, "partial-new"),
				{ repo: "example/crypto", number: 1, value: "incomplete" },
			]);
			const result = kind === "patches"
				? await patches.consolidateOutput(output, input, null, false)
				: await issues.consolidateOutput(output, input, null);
			assert.deepEqual(result, { written: 2, skipped: 1 });
			const rows: CandidateRow[] = [];
			for await (const row of readJsonlObjects<CandidateRow>(output)) rows.push(row);
			assert.deepEqual(rows.map((r) => [r.number, r.value]), [[2, "kept"], [1, "partial-new"]]);
			if (kind === "patches") assert.ok(rows.every((r) => !("rawPullFiles" in r)));
			assert.equal(
				await Deno.readTextFile(output + ".partial.jsonl").then((s) => s.includes("partial-new")),
				true,
			);
		} finally {
			await Deno.remove(dir, { recursive: true });
		}
	});
}

Deno.test("analytics separates duplicate rows from unique PRs and preserves empty summaries", async () => {
	const path = await Deno.makeTempFile();
	try {
		const stat = await Deno.stat(path);
		const accumulator = new IssueFileAccumulator();
		const empty = accumulator.toReport(path, stat, 25, null);
		assert.equal(empty.rows.total, 0);
		assert.equal(empty.totals.additions.mean, null);
		assert.deepEqual(empty.languageTotals, []);
		const row: CandidateRow = {
			repo: "example/crypto",
			number: 1,
			repoStars: 100,
			additions: 2,
			deletions: 1,
			issue_fetch_complete: true,
			linkedIssues: [],
			linkedIssueCount: 0,
			fetchedLinkedIssueCount: 0,
		};
		accumulator.add(row);
		accumulator.add(row);
		const report = accumulator.toReport(path, stat, 25, null);
		assert.equal(report.rows.total, 2);
		assert.equal(report.rows.uniquePrs, 1);
		assert.equal(report.rows.duplicatePrRows, 1);
		assert.equal(report.repoStars.rowsAboveThreshold, 2);
		assert.equal(report.repoStars.reposAboveThreshold, 1);
		assert.equal(report.totals.changedLines.sum, 6);
		assert.equal(report.top.repos[0].percent, 100);
	} finally {
		await Deno.remove(path);
	}
});

Deno.test("GitHub quota and error helpers preserve cooldown and retry decisions", () => {
	// The client is irrelevant to these pure calculations; no credentials or requests.
	const state = {
		index: 0,
		resources: resourceState(),
		lastRequestAtMs: zeroTimes(),
		cooldownUntilMs: zeroTimes(),
		disabled: false,
	} as TokenState;
	assert.equal(hasEnoughQuota(state, "core", 1, 1000), true);
	state.lastRequestAtMs.core = 900;
	assert.equal(waitNeededForToken(state, "core", 1, 1000, 750), 650);
	state.cooldownUntilMs.core = 3000;
	assert.equal(hasEnoughQuota(state, "core", 1, 1000), false);
	assert.equal(waitNeededForToken(state, "core", 1, 1000, 750), 2000);
	state.disabled = true;
	assert.equal(waitNeededForToken(state, "core", 1, 1000, 750), Infinity);
	assert.equal(isAuthError({ status: 401 }), true);
	assert.equal(isRateLimitError({ status: 429 }), true);
	assert.equal(resourceFromError({ response: { url: "/graphql" } }), "graphql");
	assert.equal(retryDelayFromError({ response: { headers: { "Retry-After": "2" } } }, 0), 3000);
	assert.equal(retryDelayFromError({}, 2), 16000);
});
