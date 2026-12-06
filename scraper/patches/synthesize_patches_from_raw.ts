/**
 * Rebuild patch/test_patch fields from stored raw pull-file data.
 *
 * This is an offline synthesis step: it does not call GitHub. Rows that have
 * rawPullFiles with per-file patch bodies can be rebuilt into the current
 * patch/test_patch/raw_patch shape. Files whose raw entry has no patch body
 * remain marked as patch_truncated and counted in patchFilesMissing.
 *
 * Run:
 *   deno run -A scraper/patches/synthesize_patches_from_raw.ts --in=filters/v7/input.jsonl --out=filters/v7/output.jsonl
 */

import { resolve } from "@std/path";
import { AtomicJsonlWriter, countJsonlObjects, readJsonlObjects } from "../lib/checkpoint.ts";
import { testDetectionReasons } from "../lib/detect_tests.ts";
import { splitDiffRustAware } from "../lib/split_hunks.ts";
import type { CandidateRow } from "../models/dataset.ts";
import type { PatchFile, PullFile } from "../models/enrichment.ts";

interface CliArgs {
	inPath: string;
	outPath: string;
	limit: number | null;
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
	filesTruncated: boolean;
}

function parseArgs(argv: string[]): CliArgs {
	let inPath = "";
	let outPath = "";
	let limit: number | null = null;

	for (const arg of argv) {
		if (arg.startsWith("--in=")) inPath = resolve(arg.slice("--in=".length));
		else if (arg.startsWith("--out=")) outPath = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--limit=")) limit = Number(arg.slice("--limit=".length));
		else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	if (!inPath || !outPath) throw new Error("Both --in=PATH and --out=PATH are required.");
	if (limit !== null && (!Number.isInteger(limit) || limit <= 0)) {
		throw new Error("--limit must be a positive integer.");
	}
	return { inPath, outPath, limit };
}

function printHelp(): void {
	console.log(`Patch synthesis from stored rawPullFiles

Options:
  --in=PATH     Input JSONL containing rawPullFiles
  --out=PATH    Output JSONL with rebuilt patch/test_patch/raw_patch/files
  --limit=N     Process at most N rows
`);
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

function fileToDiff(file: PullFile, body?: string): string | null {
	const patchBody = body ?? file.patch;
	if (!patchBody) return null;
	return `${diffHeader(file)}\n${patchBody}`;
}

/**
 * A body-less 100%-similarity rename hunk in git's native format. A file the PR
 * only *renames* carries no `patch` from the GitHub API, so it would otherwise be
 * counted as truncated and dropped; emit the move in the exact shape `git apply`
 * accepts for a content-free rename (no `---`/`+++`/hunks).
 */
function pureRenameDiff(file: PullFile): string {
	const oldPath = file.previous_filename ?? file.filename;
	return [
		`diff --git a/${oldPath} b/${file.filename}`,
		"similarity index 100%",
		`rename from ${oldPath}`,
		`rename to ${file.filename}`,
	].join("\n");
}

function patchSource(row: RowWithRawPullFiles): PullFile[] | null {
	if (Array.isArray(row.rawPullFiles)) return row.rawPullFiles;
	if (Array.isArray(row.files)) return row.files as PullFile[];
	return null;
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

		if (!file.patch) {
			// A pure rename has no patch body but IS a real change — synthesize the
			// move so it is not lost, routing it by path like any other file. Any
			// other body-less entry is genuinely truncated → record it as missing.
			if (file.status === "renamed" && file.previous_filename) {
				const renameDiff = pureRenameDiff(file);
				rawPatchParts.push(renameDiff);
				if (isTest) testPatchParts.push(renameDiff);
				else patchParts.push(renameDiff);
				enrichedFiles.push({
					...file,
					is_test_file: isTest,
					test_detection_reasons: testReasons,
					patch_truncated: false,
				});
				continue;
			}
			patchFilesMissing++;
			enrichedFiles.push({
				...file,
				is_test_file: isTest,
				test_detection_reasons: testReasons,
				patch_truncated: true,
			});
			continue;
		}
		rawPatchParts.push(file.patch);

		// One Rust-aware classifier for every patch path (see split_hunks.ts):
		// a Rust source file is hunk-split so logic → patch and tests +
		// test-support derives → test_patch; a test-by-anything file goes wholly
		// to test_patch; everything else wholly to patch.
		const { fix, test, hunkSplit } = splitDiffRustAware(
			file.filename,
			fileToDiff(file)!,
			testReasons,
		);
		if (fix) patchParts.push(fix);
		if (test) testPatchParts.push(test);

		enrichedFiles.push({
			...file,
			is_test_file: isTest,
			test_detection_reasons: testReasons,
			patch_truncated: false,
			...(hunkSplit ? { hunk_split: true } : {}),
		});
	}

	return {
		patch: patchParts.join("\n\n"),
		test_patch: testPatchParts.join("\n\n"),
		raw_patch: rawPatchParts.join("\n\n"),
		files: enrichedFiles,
		patchFilesMissing,
		filesTruncated: false,
	};
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	const total = await countJsonlObjects(args.inPath, args.limit);
	const writer = await AtomicJsonlWriter.create<RowWithRawPullFiles>(args.outPath);
	let rowsWithRaw = 0;
	let rowsWithoutRaw = 0;
	let rowsWithMissingPatches = 0;

	console.log("=== Patch synthesis from rawPullFiles ===");
	console.log(`Input:  ${args.inPath}`);
	console.log(`Output: ${args.outPath}`);
	console.log(`Rows:   ${total}`);

	try {
		for await (const row of readJsonlObjects<RowWithRawPullFiles>(args.inPath, args.limit)) {
			const files = patchSource(row);
			if (!files) {
				rowsWithoutRaw++;
				await writer.write(row);
				continue;
			}

			const bundle = buildPatchBundle(files);
			if (bundle.patchFilesMissing > 0) rowsWithMissingPatches++;
			rowsWithRaw++;

			await writer.write({
				...row,
				patch: bundle.patch,
				test_patch: bundle.test_patch,
				raw_patch: bundle.raw_patch,
				files: bundle.files,
				patchFilesMissing: bundle.patchFilesMissing,
				filesTruncated: row.filesTruncated === true,
				patch_synthesized_at: new Date().toISOString(),
				patch_synthesis_source: Array.isArray(row.rawPullFiles) ? "rawPullFiles" : "files",
			});
		}
		await writer.commit();
	} catch (err) {
		writer.close();
		throw err;
	}

	console.log(
		`Done. wrote=${writer.count} rowsWithRaw=${rowsWithRaw} rowsWithoutRaw=${rowsWithoutRaw} ` +
			`rowsWithMissingPatches=${rowsWithMissingPatches}`,
	);
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("synthesize_patches_from_raw failed:", err);
		Deno.exit(1);
	}
}
