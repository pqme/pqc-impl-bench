/** Issue-fetch completion policy over the shared resumable JSONL store. */
import type { CandidateRow } from "../models/dataset.ts";
import { addCompleteKeys, consolidateOutput as consolidate } from "./resume_store.ts";
export { partialPathFor, rowKey } from "./resume_store.ts";

export function hasIssueFetchData(row: CandidateRow): boolean {
	return (
		Array.isArray(row.linkedIssues) &&
		typeof row.linkedIssueCount === "number" &&
		typeof row.fetchedLinkedIssueCount === "number" &&
		typeof row.issue_fetch_complete === "boolean"
	);
}

export function addDoneKeys(path: string, keys: Set<string>): Promise<number> {
	return addCompleteKeys(path, keys, hasIssueFetchData);
}

export function consolidateOutput(
	outPath: string,
	inputPath: string,
	limit: number | null,
): Promise<{ written: number; skipped: number }> {
	return consolidate(outPath, inputPath, limit, hasIssueFetchData);
}
