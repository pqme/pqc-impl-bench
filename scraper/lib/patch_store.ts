/** Patch-fetch completion and raw-data policy over the shared JSONL store. */
import type { CandidateRow } from "../models/dataset.ts";
import { addCompleteKeys, consolidateOutput as consolidate } from "./resume_store.ts";
export { partialPathFor, rowKey } from "./resume_store.ts";

export function hasFetchedPatchData(row: CandidateRow): boolean {
	return (
		row.patch_fetch_complete === true ||
		row.needs_patch_fetch === false ||
		(Array.isArray(row.files) &&
			typeof row.patch === "string" &&
			typeof row.test_patch === "string")
	);
}

export function normalizeFetchedRow(row: CandidateRow, keepRaw: boolean): CandidateRow {
	const { rawPullFiles: _rawPullFiles, ...withoutRaw } = row;
	const normalized: CandidateRow = keepRaw ? row : withoutRaw;

	if (!hasFetchedPatchData(row)) return normalized;

	return {
		...normalized,
		patch_fetch_complete: true,
		needs_patch_fetch: false,
	};
}

export function addFetchedKeys(path: string, keys: Set<string>): Promise<number> {
	return addCompleteKeys(path, keys, hasFetchedPatchData);
}

export function consolidateOutput(
	outPath: string,
	inputPath: string,
	limit: number | null,
	keepRaw: boolean,
): Promise<{ written: number; skipped: number }> {
	return consolidate(
		outPath,
		inputPath,
		limit,
		hasFetchedPatchData,
		(row) => normalizeFetchedRow(row, keepRaw),
	);
}
