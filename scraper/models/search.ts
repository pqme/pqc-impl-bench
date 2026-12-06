export interface SearchWindow {
	start: string | null;
	end: string | null;
	label: string;
	level: "all" | "year" | "quarter" | "month" | "day";
}

export interface SearchChunk {
	/** Successful reduced page size, retained across checkpoints. */
	pageSize?: number;
	id: number;
	terms: string[];
	baseQuery: string;
	query: string;
	cursor: string | null;
	done: boolean;
	total: number | null;
	window: SearchWindow;
	warningLogged: boolean;
}

export interface ChunkProgress {
	pageSize?: number;
	cursor: string | null;
	total: number | null;
}

export interface SearchState {
	/** A one-time catch-up reset; repeating the same invocation resumes it. */
	refreshSince?: string;
	completedQueries: Record<string, true>;
	/**
	 * Live chunks and queued subdivisions keyed by query so they survive
	 * process restarts.
	 */
	chunkProgress?: Record<string, ChunkProgress>;
	/** Subdivisions discovered at runtime, restored verbatim on resume. */
	subdivisionQueries?: string[];
	/** Window snapshots needed to reconstruct subdivided chunks. */
	queryWindows?: Record<string, SearchWindow>;
	queryTerms?: Record<string, string[]>;
}
