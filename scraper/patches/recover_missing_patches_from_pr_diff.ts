/**
 * Recover missing per-file patch bodies by fetching a PR's full .diff.
 *
 * GitHub's "List pull request files" REST endpoint sometimes omits
 * rawPullFiles[].patch for large, generated, binary, or truncated files. This
 * script fetches the full PR diff for rows with missing file patches, parses
 * `diff --git` sections, fills recoverable rawPullFiles[].patch values, and
 * rebuilds patch/test_patch/raw_patch from the updated file list.
 *
 * Run:
 *   deno run -A scraper/patches/recover_missing_patches_from_pr_diff.ts --in=filters/v7/input.jsonl --out=filters/v7/output.jsonl
 */

import { resolve } from "@std/path";
import { AtomicJsonlWriter, countJsonlObjects, readJsonlObjects } from "../lib/checkpoint.ts";
import { describeRateState, paceCore, setMinimumRequestGap, withRetry } from "../lib/github.ts";
import { testDetectionReasons } from "../lib/detect_tests.ts";
import { splitDiffRustAware } from "../lib/split_hunks.ts";
import type { CandidateRow } from "../models/dataset.ts";
import type { PatchFile, PullFile } from "../models/enrichment.ts";

interface CliArgs {
	inPath: string;
	outPath: string;
	limit: number | null;
	restDelayMs: number;
}

interface RowWithRawPullFiles extends CandidateRow {
	rawPullFiles?: PullFile[];
}

interface PatchBundle {
	patch: string;
	test_patch: string;
	raw_patch: string;
	files: PatchFile[];
	patchFilesMissing: number;
}

interface ParsedDiffFile {
	oldPath: string | null;
	newPath: string | null;
	patch: string;
}

function parseArgs(argv: string[]): CliArgs {
	let inPath = "";
	let outPath = "";
	let limit: number | null = null;
	let restDelayMs = 1000;

	for (const arg of argv) {
		if (arg.startsWith("--in=")) inPath = resolve(arg.slice("--in=".length));
		else if (arg.startsWith("--out=")) outPath = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--limit=")) limit = Number(arg.slice("--limit=".length));
		else if (arg.startsWith("--rest-delay-ms=")) {
			restDelayMs = Number(arg.slice("--rest-delay-ms=".length));
		} else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	if (!inPath || !outPath) throw new Error("Both --in=PATH and --out=PATH are required.");
	if (limit !== null && (!Number.isInteger(limit) || limit <= 0)) {
		throw new Error("--limit must be a positive integer.");
	}
	if (!Number.isFinite(restDelayMs) || restDelayMs < 0) {
		throw new Error("--rest-delay-ms must be a non-negative number.");
	}
	return { inPath, outPath, limit, restDelayMs };
}

function printHelp(): void {
	console.log(`Recover missing patches from PR .diff

Options:
  --in=PATH              Input JSONL containing rawPullFiles
  --out=PATH             Output JSONL with recovered rawPullFiles patches
  --limit=N              Process at most N rows
  --rest-delay-ms=N      Minimum wait between GitHub REST requests. Default: 1000.
`);
}

function splitRepo(repo: string): { owner: string; repoName: string } {
	const [owner, repoName] = repo.split("/");
	if (!owner || !repoName) throw new Error(`Invalid repo "${repo}". Expected "owner/name".`);
	return { owner, repoName };
}

function decodeDiffPath(raw: string): string {
	const trimmed = raw.trim();
	if (trimmed === "/dev/null") return trimmed;
	const withoutPrefix = trimmed.startsWith("a/") || trimmed.startsWith("b/")
		? trimmed.slice(2)
		: trimmed;
	if (!withoutPrefix.startsWith('"')) return withoutPrefix;
	try {
		return JSON.parse(withoutPrefix) as string;
	} catch {
		return withoutPrefix.slice(1, -1);
	}
}

function pathFromHeader(line: string, prefix: "---" | "+++"): string | null {
	if (!line.startsWith(`${prefix} `)) return null;
	const path = decodeDiffPath(line.slice(4).split("\t", 1)[0]);
	return path === "/dev/null" ? null : path;
}

function parseDiffFiles(diffText: string): ParsedDiffFile[] {
	const sections = diffText.split(/^diff --git .+$/m).slice(1);
	const parsed: ParsedDiffFile[] = [];

	for (const section of sections) {
		const lines = section.replace(/^\n/, "").split("\n");
		let oldPath: string | null = null;
		let newPath: string | null = null;
		let firstHunk = -1;

		for (let i = 0; i < lines.length; i++) {
			const line = lines[i];
			if (oldPath === null && line.startsWith("--- ")) oldPath = pathFromHeader(line, "---");
			if (newPath === null && line.startsWith("+++ ")) newPath = pathFromHeader(line, "+++");
			if (line.startsWith("@@ ")) {
				firstHunk = i;
				break;
			}
		}

		if (firstHunk < 0) continue;
		parsed.push({
			oldPath,
			newPath,
			patch: lines.slice(firstHunk).join("\n").replace(/\n$/, ""),
		});
	}

	return parsed;
}

function buildDiffPatchMap(diffText: string): Map<string, string> {
	const byPath = new Map<string, string>();
	for (const file of parseDiffFiles(diffText)) {
		const key = file.newPath ?? file.oldPath;
		if (key) byPath.set(key, file.patch);
		if (file.oldPath) byPath.set(file.oldPath, file.patch);
		if (file.newPath) byPath.set(file.newPath, file.patch);
	}
	return byPath;
}

function diffHeader(file: PullFile): string {
	const oldPath = file.previous_filename ?? file.filename;
	const newPath = file.filename;
	const lines = [`diff --git a/${oldPath} b/${newPath}`];

	if (file.status === "added") {
		lines.push("new file mode 100644");
		lines.push("--- /dev/null");
		lines.push(`+++ b/${newPath}`);
	} else if (file.status === "removed") {
		lines.push("deleted file mode 100644");
		lines.push(`--- a/${oldPath}`);
		lines.push("+++ /dev/null");
	} else if (file.status === "renamed") {
		lines.push(`rename from ${oldPath}`);
		lines.push(`rename to ${newPath}`);
		lines.push(`--- a/${oldPath}`);
		lines.push(`+++ b/${newPath}`);
	} else {
		lines.push(`--- a/${oldPath}`);
		lines.push(`+++ b/${newPath}`);
	}

	return lines.join("\n");
}

function fileToDiff(file: PullFile): string | null {
	if (!file.patch) return null;
	return `${diffHeader(file)}\n${file.patch}`;
}

function buildPatchBundle(files: PullFile[]): PatchBundle {
	const patchParts: string[] = [];
	const testPatchParts: string[] = [];
	const rawPatchParts: string[] = [];
	const enrichedFiles: PatchFile[] = [];
	let patchFilesMissing = 0;

	for (const file of files) {
		const testReasons = testDetectionReasons(file);
		const isTest = testReasons.length > 0;
		const diff = fileToDiff(file);

		let hunkSplit = false;
		if (diff) {
			// Shared Rust-aware classifier (see lib/split_hunks.ts) — keep recovery
			// output consistent with enrich/synthesize so a recovered Rust file is
			// hunk-split, not swept whole into one side.
			const routed = splitDiffRustAware(file.filename, diff, testReasons);
			if (routed.fix) patchParts.push(routed.fix);
			if (routed.test) testPatchParts.push(routed.test);
			hunkSplit = routed.hunkSplit;
			rawPatchParts.push(file.patch!);
		} else {
			patchFilesMissing++;
		}

		enrichedFiles.push({
			...file,
			is_test_file: isTest,
			test_detection_reasons: testReasons,
			patch_truncated: !file.patch,
			...(hunkSplit ? { hunk_split: true } : {}),
		});
	}

	return {
		patch: patchParts.join("\n\n"),
		test_patch: testPatchParts.join("\n\n"),
		raw_patch: rawPatchParts.join("\n\n"),
		files: enrichedFiles,
		patchFilesMissing,
	};
}

async function fetchPullDiff(repo: string, number: number): Promise<string> {
	const { owner, repoName } = splitRepo(repo);
	await paceCore();
	const response = await withRetry((client) =>
		client.request("GET /repos/{owner}/{repo}/pulls/{pull_number}", {
			owner,
			repo: repoName,
			pull_number: number,
			headers: { accept: "application/vnd.github.v3.diff" },
		})
	);
	return response.data as unknown as string;
}

function hasMissingPatch(files: PullFile[]): boolean {
	return files.some((file) => typeof file.patch !== "string");
}

function recoverFilePatches(files: PullFile[], diffByPath: Map<string, string>): {
	files: PullFile[];
	recovered: number;
	stillMissing: number;
} {
	let recovered = 0;
	let stillMissing = 0;
	const updated = files.map((file) => {
		if (typeof file.patch === "string") return file;
		const patch = diffByPath.get(file.filename) ??
			(file.previous_filename ? diffByPath.get(file.previous_filename) : undefined);
		if (!patch) {
			stillMissing++;
			return file;
		}
		recovered++;
		return { ...file, patch };
	});
	return { files: updated, recovered, stillMissing };
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	setMinimumRequestGap("core", args.restDelayMs);
	const total = await countJsonlObjects(args.inPath, args.limit);
	const writer = await AtomicJsonlWriter.create<RowWithRawPullFiles>(args.outPath);
	let rowsFetched = 0;
	let rowsSkipped = 0;
	let rowsWithoutRaw = 0;
	let totalRecovered = 0;
	let totalStillMissing = 0;

	console.log("=== Recover missing patches from PR .diff ===");
	console.log(`Input:      ${args.inPath}`);
	console.log(`Output:     ${args.outPath}`);
	console.log(`Rows:       ${total}`);
	console.log(`REST delay: ${args.restDelayMs}ms`);

	try {
		let i = 0;
		for await (const row of readJsonlObjects<RowWithRawPullFiles>(args.inPath, args.limit)) {
			i++;
			const rawFiles = Array.isArray(row.rawPullFiles) ? row.rawPullFiles : null;
			if (!rawFiles) {
				rowsWithoutRaw++;
				await writer.write(row);
				continue;
			}

			let files = rawFiles;
			let recovered = 0;
			let stillMissingBeforeBundle = rawFiles.filter((file) =>
				typeof file.patch !== "string"
			).length;

			if (hasMissingPatch(rawFiles)) {
				console.log(`[${i}/${total}] fetch .diff for ${row.repo}#${row.number}`);
				try {
					const diffByPath = buildDiffPatchMap(await fetchPullDiff(row.repo, row.number));
					const result = recoverFilePatches(rawFiles, diffByPath);
					files = result.files;
					recovered = result.recovered;
					stillMissingBeforeBundle = result.stillMissing;
					rowsFetched++;
					totalRecovered += result.recovered;
					totalStillMissing += result.stillMissing;
					console.log(
						`  recovered=${result.recovered} still_missing=${result.stillMissing} ${describeRateState()}`,
					);
				} catch (err) {
					console.warn(`  failed to fetch/parse .diff for ${row.repo}#${row.number}: ${err}`);
					totalStillMissing += stillMissingBeforeBundle;
				}
			} else {
				rowsSkipped++;
			}

			const bundle = buildPatchBundle(files);
			await writer.write({
				...row,
				rawPullFiles: files,
				patch: bundle.patch,
				test_patch: bundle.test_patch,
				raw_patch: bundle.raw_patch,
				files: bundle.files,
				patchFilesMissing: bundle.patchFilesMissing,
				patch_recovered_from_pr_diff:
					(row.patch_recovered_from_pr_diff as number | undefined ?? 0) +
					recovered,
				patch_recovery_still_missing: stillMissingBeforeBundle,
				patch_recovered_at: recovered > 0 ? new Date().toISOString() : row.patch_recovered_at,
				patch_synthesis_source: "rawPullFiles+pr_diff",
			});
		}
		await writer.commit();
	} catch (err) {
		writer.close();
		throw err;
	}

	console.log(
		`Done. wrote=${writer.count} rowsFetched=${rowsFetched} rowsSkipped=${rowsSkipped} ` +
			`rowsWithoutRaw=${rowsWithoutRaw} recovered=${totalRecovered} stillMissing=${totalStillMissing}`,
	);
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("recover_missing_patches_from_pr_diff failed:", err);
		Deno.exit(1);
	}
}
