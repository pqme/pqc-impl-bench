/**
 * Enrich candidate PR rows with file patches.
 *
 * Input rows come from `search_prs.ts`. For each PR, this script calls
 * GitHub's REST "List pull request files" endpoint, builds full diff text,
 * splits test files into `test_patch`, and writes JSONL rows.
 *
 * Resumability:
 *   Each successfully enriched row is durably appended to a sibling
 *   `<out>.partial.jsonl` log immediately after it is written. On startup we
 *   read both the previous final output and the partial log to know which
 *   PRs have already been processed, so a Ctrl-C between checkpoints never
 *   loses more than the in-flight row.
 *
 *   On graceful completion the partial log is rolled into the atomic final
 *   output and removed. On Ctrl-C we let the in-flight row finish, write
 *   what we have, and exit 0 — re-running picks up where we left off.
 *
 * Run:
 *   deno run -A scraper/pipeline/enrich_patches.ts --in=data/test_candidates.jsonl
 *   deno run -A scraper/pipeline/enrich_patches.ts --in=data/pqc_candidates_filtered.jsonl --limit=50
 */

import { join, resolve } from "@std/path";
import { DATA_DIR } from "../lib/paths.ts";
import { describeRateState, paceCore, setMinimumRequestGap, withRetry } from "../lib/github.ts";
import { installTimestampedConsole } from "../lib/logging.ts";
import {
	appendJsonlLine,
	countJsonlObjects,
	formatDuration,
	installInterruption,
	readJsonlObjects,
} from "../lib/checkpoint.ts";
import type { CandidateRow } from "../models/dataset.ts";
import type { PullFile } from "../models/enrichment.ts";
import { buildDerivedMetadata, buildPatchBundle } from "../lib/patch_bundle.ts";

import {
	addFetchedKeys,
	consolidateOutput,
	hasFetchedPatchData,
	normalizeFetchedRow,
	partialPathFor,
	rowKey,
} from "../lib/patch_store.ts";

installTimestampedConsole();

const DEFAULT_IN_PATH = join(DATA_DIR, "pqc_candidates_filtered.jsonl");
const DEFAULT_OUT_PATH = join(DATA_DIR, "pqc_candidates_with_patches.jsonl");
const FILES_PER_PAGE = 100;
const MAX_FILE_PAGES = 30; // GitHub documents a 3000-file cap for this endpoint.

interface CliArgs {
	inPath: string;
	outPath: string;
	limit: number | null;
	force: boolean;
	keepRaw: boolean;
	restDelayMs: number;
}

function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		inPath: DEFAULT_IN_PATH,
		outPath: DEFAULT_OUT_PATH,
		limit: null,
		force: false,
		keepRaw: false,
		restDelayMs: 750,
	};

	for (const arg of argv) {
		if (arg.startsWith("--in=")) args.inPath = resolve(arg.slice("--in=".length));
		else if (arg.startsWith("--out=")) args.outPath = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--limit=")) args.limit = Number(arg.slice("--limit=".length));
		else if (arg.startsWith("--checkpoint-every=")) {
			// Backwards-compat: ignored. Per-row durable append + end-of-run
			// consolidate replaced periodic full-file rewrites; the option is
			// accepted silently so old wrapper scripts don't break.
		} else if (arg.startsWith("--rest-delay-ms=")) {
			args.restDelayMs = Number(arg.slice("--rest-delay-ms=".length));
		} else if (arg === "--force") args.force = true;
		else if (arg === "--keep-raw") args.keepRaw = true;
		else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	if (args.limit !== null && (!Number.isInteger(args.limit) || args.limit <= 0)) {
		throw new Error("--limit must be a positive integer.");
	}
	if (!Number.isFinite(args.restDelayMs) || args.restDelayMs < 0) {
		throw new Error("--rest-delay-ms must be a non-negative number.");
	}
	return args;
}

function printHelp(): void {
	console.log(`PQC patch enrichment

Options:
  --in=PATH        Input JSONL from search_prs.ts. Default: ${DEFAULT_IN_PATH}
  --out=PATH       Output enriched JSONL. Default: ${DEFAULT_OUT_PATH}
  --limit=N        Enrich at most N rows, useful for smoke tests.
  --force          Re-fetch patches even when a row already has fetched patch data.
  --keep-raw       Also store the raw pull-files REST response. Off by default.
  --rest-delay-ms=N
                   Minimum wait between REST requests. Default: 750.
`);
}

function splitRepo(repo: string): { owner: string; repoName: string } {
	const [owner, repoName] = repo.split("/");
	if (!owner || !repoName) {
		throw new Error(`Invalid repo "${repo}". Expected "owner/name".`);
	}
	return { owner, repoName };
}

async function fetchPullFiles(repo: string, number: number): Promise<{
	files: PullFile[];
	truncated: boolean;
}> {
	const { owner, repoName } = splitRepo(repo);
	const files: PullFile[] = [];

	for (let page = 1; page <= MAX_FILE_PAGES; page++) {
		await paceCore();
		const response = await withRetry((client) =>
			client.request("GET /repos/{owner}/{repo}/pulls/{pull_number}/files", {
				owner,
				repo: repoName,
				pull_number: number,
				per_page: FILES_PER_PAGE,
				page,
			})
		);

		files.push(...(response.data as PullFile[]));
		if (response.data.length < FILES_PER_PAGE) {
			return { files, truncated: false };
		}
	}

	return { files, truncated: true };
}

interface EnrichOptions {
	keepRaw: boolean;
}

async function enrichRow(row: CandidateRow, options: EnrichOptions): Promise<CandidateRow> {
	const { files, truncated } = await fetchPullFiles(row.repo, row.number);
	const bundle = buildPatchBundle(files, truncated);
	const derived = buildDerivedMetadata(row, bundle);
	const fetchedAt = new Date().toISOString();

	const enriched: CandidateRow = {
		...row,
		patch: bundle.patch,
		test_patch: bundle.test_patch,
		raw_patch: bundle.raw_patch,
		files: bundle.files,
		filesTruncated: bundle.filesTruncated,
		patchFilesMissing: bundle.patchFilesMissing,
		...derived,
		patches_fetched_at: fetchedAt,
		patch_fetch_complete: true,
		needs_patch_fetch: false,
	};

	if (options.keepRaw) {
		enriched.rawPullFiles = files;
	}

	return enriched;
}

/**
 * Heuristics for distinguishing "this PR is gone" (skip-and-continue) from
 * "transient error" (let withRetry handle it; if it still throws, log and
 * continue). 404 means the PR or repo was deleted/made-private since we
 * indexed it; 410 means the resource is gone permanently; 451 is takedown.
 */
function isMissingPrError(err: unknown): boolean {
	if (!err || typeof err !== "object") return false;
	const status = (err as { status?: number }).status;
	return status === 404 || status === 410 || status === 451;
}

interface ProgressTracker {
	maybeLog(processed: number, total: number, reused: number, failed: number): void;
}

function makeProgressTracker(intervalMs = 60_000): ProgressTracker {
	const startMs = Date.now();
	let lastLogMs = 0;
	return {
		maybeLog(processed: number, total: number, reused: number, failed: number) {
			const now = Date.now();
			if (now - lastLogMs < intervalMs) return;
			lastLogMs = now;
			const done = processed + reused + failed;
			const elapsedMs = now - startMs;
			const rate = processed / Math.max(1, elapsedMs / 1000); // rows/sec, fetches only
			const remaining = Math.max(0, total - done);
			// ETA assumes the remaining rows hit the network at the current
			// fetch rate. If many rows are reused, this overestimates time.
			const etaMs = rate > 0 ? (remaining / rate) * 1000 : 0;
			console.log(
				`  [progress] ${done}/${total} (${processed} fetched, ${reused} reused, ${failed} failed)  ` +
					`elapsed=${formatDuration(elapsedMs)}  rate=${rate.toFixed(2)} fetches/s  eta≈${
						formatDuration(etaMs)
					}  ${describeRateState()}`,
			);
		},
	};
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	setMinimumRequestGap("core", args.restDelayMs);
	const wasInterrupted = installInterruption();

	const totalRows = await countJsonlObjects(args.inPath, args.limit);

	// Resume sources, in priority order:
	//   1. Partial append-only log (most recent durable writes — survives Ctrl-C)
	//   2. Final output file (previous successful run)
	const partialPath = partialPathFor(args.outPath);
	const doneKeys = new Set<string>();
	const finalDone = args.force ? 0 : await addFetchedKeys(args.outPath, doneKeys);
	const partialDone = args.force ? 0 : await addFetchedKeys(partialPath, doneKeys);

	let processed = 0;
	let reused = 0;
	let failed = 0;
	let missing = 0;
	const progress = makeProgressTracker();

	console.log("=== PQC patch enrichment ===");
	console.log(`Input:        ${args.inPath}`);
	console.log(`Output:       ${args.outPath}`);
	console.log(`Partial log:  ${partialPath}`);
	console.log(`Rows:         ${totalRows}`);
	console.log(`Resumable from final=${finalDone} partial=${partialDone}`);
	console.log(`REST delay:   ${args.restDelayMs}ms`);
	console.log(`Keep raw pull-files response: ${args.keepRaw ? "yes" : "no"}`);

	let i = 0;
	for await (const row of readJsonlObjects<CandidateRow>(args.inPath, args.limit)) {
		i++;
		if (wasInterrupted()) {
			console.log(`Interrupted after ${i - 1} of ${totalRows} input rows.`);
			break;
		}

		const key = rowKey(row);
		const label = `${row.repo}#${row.number}`;
		const existingDone = doneKeys.has(key);
		const alreadyDone = hasFetchedPatchData(row) && !args.force;

		if (existingDone && !args.force) {
			reused++;
			console.log(`[${i}/${totalRows}] reuse ${label}`);
			progress.maybeLog(processed, totalRows, reused, failed);
			continue;
		}

		if (alreadyDone) {
			await appendJsonlLine(partialPath, normalizeFetchedRow(row, args.keepRaw));
			doneKeys.add(key);
			reused++;
			console.log(`[${i}/${totalRows}] skip ${label}`);
			progress.maybeLog(processed, totalRows, reused, failed);
			continue;
		}

		console.log(`[${i}/${totalRows}] fetch files for ${label}`);
		try {
			const enriched = await enrichRow(row, { keepRaw: args.keepRaw });
			// Durable per-row write: if the script dies after this point we
			// don't refetch this PR on resume.
			await appendJsonlLine(partialPath, enriched);
			doneKeys.add(key);
			processed++;
			console.log(
				`  patch=${String(enriched.patch ?? "").length} chars  test_patch=${
					String(enriched.test_patch ?? "").length
				} chars  ${describeRateState()}`,
			);
		} catch (err) {
			if (isMissingPrError(err)) {
				missing++;
				const status = (err as { status?: number }).status;
				console.warn(`  ${label}: PR unavailable (HTTP ${status}); skipping`);
				const emptyBundle = buildPatchBundle([], false);
				const tombstone: CandidateRow = {
					...row,
					patch: "",
					test_patch: "",
					files: [],
					filesTruncated: false,
					patchFilesMissing: 0,
					...buildDerivedMetadata(row, emptyBundle),
					patches_fetched_at: new Date().toISOString(),
					patch_fetch_complete: true,
					needs_patch_fetch: false,
					enrichment_error: `http_${status}`,
				};
				await appendJsonlLine(partialPath, tombstone);
				doneKeys.add(key);
				continue;
			}
			failed++;
			console.error(`  ${label}: enrichment failed; will retry on next run:`, err);
			// Don't update knownDone — the row stays unprocessed and will be
			// retried on the next run.
		}

		progress.maybeLog(processed, totalRows, reused, failed);
	}

	// Single end-of-run consolidation. The atomic rename below is the only
	// time `outPath` is touched during the whole run, so even multi-day jobs
	// pay the serialize-everything cost exactly once.
	const { written, skipped } = await consolidateOutput(
		args.outPath,
		args.inPath,
		args.limit,
		args.keepRaw,
	);

	if (!wasInterrupted() && failed === 0) {
		try {
			await Deno.remove(partialPath);
		} catch {
			/* ignore — partial log may not exist if everything was reused */
		}
	}

	console.log(
		`\nDone. wrote=${written} skipped_for_retry=${skipped} processed=${processed} ` +
			`reused=${reused} failed=${failed} missing=${missing} -> ${args.outPath}`,
	);
	if (wasInterrupted() || failed > 0) {
		console.log(`Partial log retained at ${partialPath}; rerun this command to resume.`);
	}
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("enrich_patches failed:", err);
		Deno.exit(1);
	}
}
