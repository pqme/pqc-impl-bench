/** Shared resume mechanics; each workflow supplies its own completion policy. */
import { dirname } from "@std/path";
import { ensureDir } from "./paths.ts";
import { readJsonlObjects } from "./checkpoint.ts";
import type { CandidateRow } from "../models/dataset.ts";

type Completion = (row: CandidateRow) => boolean;

export function rowKey(row: CandidateRow): string {
	if (typeof row.instance_id === "string") return row.instance_id;
	return `${row.repo}#${row.number}`;
}

export function partialPathFor(outPath: string): string {
	return `${outPath}.partial.jsonl`;
}

interface IndexedRow<T> {
	row: T;
	index: number;
}

async function* readJsonlIndexed<T>(path: string): AsyncGenerator<IndexedRow<T>> {
	let index = 0;
	for await (const row of readJsonlObjects<T>(path, null, { missingOk: true })) {
		index++;
		yield { row, index };
	}
}

export async function addCompleteKeys(
	path: string,
	keys: Set<string>,
	isComplete: Completion,
): Promise<number> {
	let count = 0;
	for await (const row of readJsonlObjects<CandidateRow>(path, null, { missingOk: true })) {
		if (!isComplete(row)) continue;
		keys.add(rowKey(row));
		count++;
	}
	return count;
}

async function inputKeySet(inputPath: string, limit: number | null): Promise<Set<string>> {
	const keys = new Set<string>();
	for await (const row of readJsonlObjects<CandidateRow>(inputPath, limit)) {
		keys.add(rowKey(row));
	}
	return keys;
}

async function latestLineIndex(
	path: string,
	allowedKeys: Set<string>,
	isComplete: Completion,
): Promise<Map<string, number>> {
	const latest = new Map<string, number>();
	for await (const { row, index } of readJsonlIndexed<CandidateRow>(path)) {
		const key = rowKey(row);
		if (!allowedKeys.has(key) || !isComplete(row)) continue;
		latest.set(key, index);
	}
	return latest;
}

async function writeAll(file: Deno.FsFile, bytes: Uint8Array): Promise<void> {
	let offset = 0;
	while (offset < bytes.length) {
		const written = await file.write(bytes.subarray(offset));
		if (written === 0) throw new Error("Failed to write JSONL bytes.");
		offset += written;
	}
}

export async function consolidateOutput(
	outPath: string,
	inputPath: string,
	limit: number | null,
	isComplete: Completion,
	normalize: (row: CandidateRow) => CandidateRow = (row) => row,
): Promise<{ written: number; skipped: number }> {
	const allowedKeys = await inputKeySet(inputPath, limit);
	const partialPath = partialPathFor(outPath);
	const partialLatest = await latestLineIndex(partialPath, allowedKeys, isComplete);
	const finalLatest = await latestLineIndex(outPath, allowedKeys, isComplete);

	await ensureDir(dirname(outPath));
	const tmp = `${outPath}.tmp`;
	const file = await Deno.open(tmp, { write: true, create: true, truncate: true });
	const encoder = new TextEncoder();
	let written = 0;

	try {
		for await (const { row, index } of readJsonlIndexed<CandidateRow>(outPath)) {
			const key = rowKey(row);
			if (!allowedKeys.has(key)) continue;
			if (partialLatest.has(key)) continue;
			if (finalLatest.get(key) !== index) continue;
			await writeAll(file, encoder.encode(`${JSON.stringify(normalize(row))}\n`));
			written++;
		}
		for await (const { row, index } of readJsonlIndexed<CandidateRow>(partialPath)) {
			const key = rowKey(row);
			if (!allowedKeys.has(key)) continue;
			if (partialLatest.get(key) !== index) continue;
			await writeAll(file, encoder.encode(`${JSON.stringify(normalize(row))}\n`));
			written++;
		}
	} finally {
		file.close();
	}

	await Deno.rename(tmp, outPath);
	return { written, skipped: allowedKeys.size - written };
}
