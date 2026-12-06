import type { BaseChunk } from "./build_query.ts";
import type { ChunkProgress, SearchChunk, SearchState, SearchWindow } from "../models/search.ts";

export function snapshotChunkProgress(chunks: SearchChunk[], state: SearchState): void {
	const progress: Record<string, ChunkProgress> = {};
	const windows: Record<string, SearchWindow> = {};
	const terms: Record<string, string[]> = {};
	const subdivisions: string[] = [];

	for (const chunk of chunks) {
		// Once a chunk is fully consumed, completedQueries already records it;
		// keep cursor info for any chunk that still has work left.
		if (!chunk.done) {
			progress[chunk.query] = {
				cursor: chunk.cursor,
				total: chunk.total,
				pageSize: chunk.pageSize,
			};
		}
		windows[chunk.query] = chunk.window;
		terms[chunk.query] = chunk.terms;
		// Year-level chunks are deterministic from CLI args; record only the
		// runtime-generated quarter/month subdivisions.
		if (["quarter", "month", "day"].includes(chunk.window.level)) {
			subdivisions.push(chunk.query);
		}
	}

	state.chunkProgress = progress;
	state.queryWindows = windows;
	state.queryTerms = terms;
	state.subdivisionQueries = [...new Set(subdivisions)];
}

export function reviveSubdivisions(state: SearchState, baseChunks: BaseChunk[]): SearchChunk[] {
	const baseQueryByTerms = new Map<string, BaseChunk>();
	for (const chunk of baseChunks) baseQueryByTerms.set(chunk.terms.join("|"), chunk);

	const out: SearchChunk[] = [];
	const queries = new Set([
		...(state.subdivisionQueries ?? []),
		...Object.keys(state.queryWindows ?? {}),
	]);
	for (const query of queries) {
		const window = state.queryWindows?.[query];
		const terms = state.queryTerms?.[query];
		if (!window || !terms || !["quarter", "month", "day"].includes(window.level)) continue;
		const base = baseQueryByTerms.get(terms.join("|"));
		if (!base) continue;
		out.push({
			id: base.id,
			terms,
			baseQuery: base.baseQuery,
			query,
			cursor: state.chunkProgress?.[query]?.cursor ?? null,
			pageSize: state.chunkProgress?.[query]?.pageSize,
			done: state.completedQueries[query] === true,
			total: state.chunkProgress?.[query]?.total ?? null,
			window,
			warningLogged: false,
		});
	}
	return out;
}

/** A saved result pool cannot be reused for a different merge/closure scope. */
export function assertPrStateScope(state: SearchState, prState: "merged" | "closed"): void {
	const queries = new Set([
		...Object.keys(state.completedQueries),
		...Object.keys(state.chunkProgress ?? {}),
		...Object.keys(state.queryWindows ?? {}),
	]);
	for (const query of queries) {
		if (query.includes("is:merged") !== (prState === "merged")) {
			throw new Error(
				"Saved search uses a different PR state; use a separate output/state/database.",
			);
		}
	}
}
