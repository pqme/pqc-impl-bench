/**
 * Search GitHub for merged PRs that look like migrations to post-quantum
 * cryptography and write SWE-bench-like candidate rows as JSONL.
 *
 * This intentionally does one GraphQL HTTP request per page. To avoid the old
 * keyword-by-keyword crawl, keywords are packed into a few GitHub OR searches
 * and sent as GraphQL aliases in the same request.
 *
 * Run:
 *   deno run -A scraper/pipeline/search_prs.ts
 *   deno run -A scraper/pipeline/search_prs.ts --limit=250 --since=2023-01-01
 *   deno run -A scraper/pipeline/search_prs.ts --limit=5000 --from-year=2018
 *   deno run -A scraper/pipeline/search_prs.ts --rich --limit=50
 */

import { dirname } from "@std/path";
import { DATA_DIR, ensureDir } from "../lib/paths.ts";
import { installTimestampedConsole } from "../lib/logging.ts";
import { describeRateState, setMinimumRequestGap, sleep } from "../lib/github.ts";
import {
	formatDuration,
	installInterruption,
	readJsonlMap,
	writeJsonlAtomic,
} from "../lib/checkpoint.ts";
import { SearchStore } from "../lib/search_store.ts";
import { KEYWORDS, NIST_STANDARD_KEYWORDS } from "../keywords.ts";
import {
	chunkKeywordTerms,
	makeChunksForWindow,
	subdivideChunk,
	windowsForArgs,
} from "../lib/build_query.ts";
import type { DatasetRow } from "../models/dataset.ts";
import type { SearchPage } from "../models/github.ts";
import type { SearchChunk, SearchState } from "../models/search.ts";
import {
	assertPrStateScope,
	reviveSubdivisions,
	snapshotChunkProgress,
} from "../lib/search_state.ts";

import { parseArgs } from "../lib/search_args.ts";
import { fetchSearchRound } from "../lib/search_api.ts";
import { mergeRows, nodeToRow } from "../lib/search_rows.ts";

installTimestampedConsole();

const RESULT_CAP_PER_QUERY = 1000;

async function writeJsonl(path: string, rows: DatasetRow[]): Promise<void> {
	await writeJsonlAtomic(path, rows);
}

async function loadExistingRows(path: string): Promise<Map<string, DatasetRow>> {
	return await readJsonlMap<DatasetRow>(path, (row) => `${row.repo}#${row.number}`);
}

async function loadState(path: string): Promise<SearchState> {
	try {
		const parsed = JSON.parse(await Deno.readTextFile(path)) as SearchState;
		return {
			completedQueries: parsed.completedQueries ?? {},
			chunkProgress: parsed.chunkProgress ?? {},
			subdivisionQueries: parsed.subdivisionQueries ?? [],
			queryWindows: parsed.queryWindows ?? {},
			queryTerms: parsed.queryTerms ?? {},
			refreshSince: parsed.refreshSince,
		};
	} catch {
		return {
			completedQueries: {},
			chunkProgress: {},
			subdivisionQueries: [],
			queryWindows: {},
			queryTerms: {},
		};
	}
}

async function saveState(path: string, state: SearchState): Promise<void> {
	await ensureDir(dirname(path));
	const tmp = `${path}.tmp`;
	await Deno.writeTextFile(tmp, JSON.stringify(state, null, 2));
	await Deno.rename(tmp, path);
}

/**
 * Snapshot the live chunk array into `state` so the next process can rebuild
 * exactly the same set of chunks (including any runtime-generated
 * subdivisions) and pick up at the saved cursors.
 */

async function checkpoint(
	outPath: string,
	statePath: string,
	rows: Map<string, DatasetRow> | SearchStore,
	state: SearchState,
	chunks: SearchChunk[],
): Promise<void> {
	snapshotChunkProgress(chunks, state);
	if (rows instanceof SearchStore) rows.checkpoint(state);
	else await writeJsonl(outPath, orderRows(rows));
	await saveState(statePath, state);
}

function orderRows(rows: Map<string, DatasetRow>): DatasetRow[] {
	return [...rows.values()].sort((a, b) => {
		if (a.repo !== b.repo) return a.repo.localeCompare(b.repo);
		return a.number - b.number;
	});
}

function applyCompletedState(chunks: SearchChunk[], state: SearchState): void {
	for (const chunk of chunks) {
		if (state.completedQueries[chunk.query]) {
			chunk.done = true;
			chunk.total = 0;
			continue;
		}
		const progress = state.chunkProgress?.[chunk.query];
		if (progress) {
			chunk.cursor = progress.cursor;
			chunk.total = progress.total;
			chunk.pageSize = progress.pageSize;
		}
	}
}

/**
 * Re-create runtime-generated subdivision chunks (quarters/months) that
 * existed in a previous run, using `queryWindows` + `queryTerms` snapshotted
 * in the state file. Without this, a Ctrl-C during a subdivided search
 * would lose the subdivisions on restart and the script would re-run the
 * year-level capped query, wasting search quota.
 */

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	const keywords = args.keywordProfile === "nist-standard" ? NIST_STANDARD_KEYWORDS : KEYWORDS;
	setMinimumRequestGap("graphql", args.graphqlDelayMs);
	const wasInterrupted = installInterruption();
	await ensureDir(DATA_DIR);

	const statePath = args.statePath ?? `${args.out}.state.json`;
	const rows = args.sqlite
		? await SearchStore.open(args.sqlite, args.out)
		: await loadExistingRows(args.out);
	const state = (rows instanceof SearchStore ? rows.loadState() : null) ??
		await loadState(statePath);
	assertPrStateScope(state, args.prState);
	if (args.refreshSince && state.refreshSince !== args.refreshSince) {
		if (!/^\d{4}-\d{2}-\d{2}$/.test(args.refreshSince)) {
			throw new Error("Invalid --refresh-since date");
		}
		let reset = 0;
		for (const [query, window] of Object.entries(state.queryWindows ?? {})) {
			if (window.end === null || window.end >= args.refreshSince) {
				delete state.completedQueries[query];
				delete state.chunkProgress?.[query];
				reset++;
			}
		}
		state.refreshSince = args.refreshSince;
		console.log(
			`[refresh] reset ${reset} queries intersecting ${args.refreshSince} onward; existing rows retained`,
		);
	}

	console.log("=== PQC SWE-bench candidate search ===");
	console.log(
		`Keyword profile: ${args.keywordProfile}; keywords: ${keywords.map((k) => k.term).join(", ")}`,
	);
	console.log(`PR state: ${args.prState}; date field: ${args.prState}`);
	const baseChunks = chunkKeywordTerms(keywords, args.prState);
	const windows = windowsForArgs(args);
	// Year-level (or "all") chunks from CLI args.
	const chunks = windows.flatMap((window) => makeChunksForWindow(baseChunks, window));
	// Quarter/month/day subdivisions discovered in a previous run — restored
	// here so a Ctrl-C mid-subdivision is fully recoverable.
	const revivedSubdivisions = reviveSubdivisions(state, baseChunks);
	chunks.push(...revivedSubdivisions);
	applyCompletedState(chunks, state);

	console.log(`Keyword chunks: ${baseChunks.length}`);
	console.log(`Date windows: ${windows.length}`);
	console.log(
		`Searches queued: ${chunks.length} (resumed subdivisions: ${revivedSubdivisions.length})`,
	);
	console.log(`Completed searches in state: ${Object.keys(state.completedQueries).length}`);
	console.log(`Existing rows loaded: ${rows.size}`);
	console.log(`Metadata: ${args.rich ? "rich" : "minimal"}`);
	console.log(`Searches per request: ${args.searchesPerRequest}`);
	console.log(`Search page size: ${args.searchPageSize}`);
	console.log(`GraphQL delay: ${args.graphqlDelayMs}ms`);
	console.log(`Limit: ${args.limit === Infinity ? "all accessible results" : args.limit}`);
	console.log(`Storage: ${args.sqlite ?? "memory"}`);
	console.log(`Output: ${args.out}`);
	console.log(`State: ${statePath}`);

	let round = 0;
	let stoppedEarly = false;
	let consecutiveFailures = 0;
	const MAX_CONSECUTIVE_FAILURES = 10;
	const startMs = Date.now();
	const initialRows = rows.size;
	let lastProgressLogMs = 0;

	try {
		while (rows.size < args.limit) {
			if (wasInterrupted()) {
				console.log("Interrupted between rounds; flushing and exiting.");
				stoppedEarly = true;
				break;
			}

			const activeChunks = chunks.filter((chunk) => !chunk.done).slice(0, args.searchesPerRequest);
			if (activeChunks.length === 0) break;

			round++;
			const remaining = args.limit - rows.size;
			const pageSize = Math.max(
				1,
				Math.min(args.searchPageSize, Math.ceil(remaining / activeChunks.length)),
			);
			console.log(`\n[round ${round}] fetching ${activeChunks.length} searches x ${pageSize}`);

			let response: Record<string, SearchPage>;
			try {
				response = await fetchSearchRound(activeChunks, pageSize, args.rich);
				consecutiveFailures = 0;
			} catch (err) {
				consecutiveFailures++;
				// Keep failing queries pending, but let other date windows proceed.
				for (const chunk of activeChunks) {
					chunks.splice(chunks.indexOf(chunk), 1);
					chunks.push(chunk);
				}
				console.warn(
					`[recovery] deferred ${activeChunks.length} unfinished queries; saved cursors retained`,
				);
				const backoffMs = Math.min(300_000, 5000 * 2 ** Math.min(consecutiveFailures - 1, 6));
				console.error(
					`  [round ${round}] failed (${consecutiveFailures}/${MAX_CONSECUTIVE_FAILURES} consecutive): ${
						(err as Error).message
					}`,
				);
				// Persist progress before sleeping so a Ctrl-C during the
				// backoff doesn't lose ground.
				await checkpoint(args.out, statePath, rows, state, chunks);
				if (consecutiveFailures >= MAX_CONSECUTIVE_FAILURES) {
					console.error(
						"  too many consecutive round failures; exiting. Resume by re-running this command.",
					);
					stoppedEarly = true;
					break;
				}
				console.log(`  backing off ${Math.round(backoffMs / 1000)}s before retry...`);
				await sleep(backoffMs);
				round--; // retry this round number on next iteration
				continue;
			}
			const subdivisions: SearchChunk[] = [];

			for (let i = 0; i < activeChunks.length; i++) {
				const chunk = activeChunks[i];
				const page = response[`s${i}`];
				chunk.total = page.issueCount;

				if (page.issueCount >= RESULT_CAP_PER_QUERY && chunk.cursor === null) {
					const smaller = subdivideChunk(chunk);
					if (smaller.length > 0) {
						chunk.done = true;
						state.completedQueries[chunk.query] = true;
						subdivisions.push(...smaller);
						console.log(
							`  split capped search chunk=${chunk.id} window=${chunk.window.label} ` +
								`hits=${page.issueCount} into ${smaller.length} ${smaller[0].window.level} windows`,
						);
						continue;
					}
					if (!chunk.warningLogged) {
						chunk.warningLogged = true;
						console.warn(
							`  WARNING: search chunk=${chunk.id} window=${chunk.window.label} ` +
								`has ${page.issueCount} hits and cannot be subdivided further; GitHub exposes only 1000`,
						);
					}
				}

				chunk.cursor = page.pageInfo.endCursor;
				chunk.done = !page.pageInfo.hasNextPage;
				if (chunk.done) {
					state.completedQueries[chunk.query] = true;
					// Cursor is no longer needed once a query is fully consumed.
					if (state.chunkProgress) delete state.chunkProgress[chunk.query];
				}

				for (const node of page.nodes) {
					if (rows.size >= args.limit) break;
					const row = nodeToRow(node, chunk.terms, keywords);
					if (!row) continue;
					const key = `${row.repo}#${row.number}`;
					const existing = rows.get(key);
					rows.set(key, existing ? mergeRows(existing, row) : row);
				}
			}

			if (subdivisions.length > 0) {
				applyCompletedState(subdivisions, state);
				const knownQueries = new Set(chunks.map((c) => c.query));
				chunks.push(...subdivisions.filter((c) => !knownQueries.has(c.query)));
			}
			// Always update the chunk-progress snapshot so a SIGKILL between
			// checkpoints still resumes from the latest cursors after retry.
			snapshotChunkProgress(chunks, state);
			console.log(
				`Rows: ${rows.size}/${
					args.limit === Infinity ? "all" : args.limit
				}  ${describeRateState()}`,
			);

			// Periodic progress / ETA line (rate-limited so it doesn't spam).
			const nowMs = Date.now();
			if (nowMs - lastProgressLogMs >= 60_000) {
				lastProgressLogMs = nowMs;
				const elapsedMs = nowMs - startMs;
				const ratePerSec = (rows.size - initialRows) / Math.max(1, elapsedMs / 1000);
				const remainingRows = Math.max(0, args.limit - rows.size);
				const etaMs = ratePerSec > 0 ? (remainingRows / ratePerSec) * 1000 : 0;
				const remainingChunks = chunks.filter((c) => !c.done).length;
				console.log(
					`  [progress] rounds=${round}  rows=${rows.size}/${
						args.limit === Infinity ? "all" : args.limit
					}  ` +
						`open_chunks=${remainingChunks}  rate=${ratePerSec.toFixed(2)} rows/s  ` +
						`elapsed=${formatDuration(elapsedMs)}  eta≈${formatDuration(etaMs)}`,
				);
			}

			if (round % args.checkpointEvery === 0) {
				await checkpoint(args.out, statePath, rows, state, chunks);
				console.log(`  checkpoint wrote ${rows.size} rows`);
			}
		}
	} finally {
		// Always flush — both on graceful completion and on interruption — so
		// the next run picks up exactly where this one stopped.
		await checkpoint(args.out, statePath, rows, state, chunks);
	}

	const rowCount = rows.size;
	if (rows instanceof SearchStore) {
		console.log(`[storage] exporting ${rowCount} rows to JSONL`);
		try {
			await rows.exportJsonl(args.out);
		} finally {
			rows.close();
		}
	}
	console.log(`\nDone. Wrote ${rowCount} rows to ${args.out}`);
	if (stoppedEarly) {
		console.log("Run was interrupted; rerun this command to resume from the saved cursors.");
		Deno.exitCode = 2;
	} else {
		console.log(
			"Note: patch/test_patch are null; run enrich_patches.ts separately to collect file patches.",
		);
	}
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(Deno.exitCode);
	} catch (err) {
		console.error("search_prs failed:", err);
		Deno.exit(1);
	}
}
