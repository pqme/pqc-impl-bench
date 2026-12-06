/**
 * Resumability primitives shared by the search and enrichment stages.
 *
 *   • `appendJsonlLine(path, row)` — durably append one row to a JSONL log.
 *     We open in append mode for each call and let the OS provide ordering
 *     across writes within a single process. The file becomes the source of
 *     truth between checkpoints, so a Ctrl-C never wastes more than the
 *     in-flight row.
 *
 *   • `readJsonlObjects(path)` — stream JSONL rows without loading the whole
 *     file into memory.
 *
 *   • `readJsonlMap(path, keyOf)` — read a JSONL into a Map keyed by `keyOf`.
 *     Tolerates a missing or partially-written final line (we drop lines
 *     that don't parse, on the assumption that they were interrupted writes).
 *
 *   • `writeJsonlAtomic(path, rows)` — write to `path.tmp` then rename. On
 *     POSIX, rename(2) over the same filesystem is atomic, so a SIGKILL or
 *     power loss leaves either the old file or the new one — never a
 *     half-written one.
 *
 *   • `installInterruption()` — install a SIGINT handler so the script can
 *     finish its current step and exit cleanly. Returns a `wasInterrupted()`
 *     thunk callers can poll between steps.
 */

import { dirname } from "@std/path";
import { ensureDir } from "./paths.ts";

const ENCODER = new TextEncoder();
const NEWLINE = ENCODER.encode("\n");

async function writeAll(file: Deno.FsFile, bytes: Uint8Array): Promise<void> {
	let offset = 0;
	while (offset < bytes.length) {
		const written = await file.write(bytes.subarray(offset));
		if (written === 0) throw new Error("Failed to write JSONL bytes.");
		offset += written;
	}
}

/**
 * Append a single JSONL row durably. Opens the file in append mode for each
 * call (cheap on macOS/Linux); the kernel handles ordering and we don't
 * keep a long-lived handle that could leak a partial line on crash.
 */
export async function appendJsonlLine<T>(path: string, row: T): Promise<void> {
	await ensureDir(dirname(path));
	const file = await Deno.open(path, { append: true, create: true });
	try {
		await writeAll(file, ENCODER.encode(JSON.stringify(row)));
		await writeAll(file, NEWLINE);
	} finally {
		file.close();
	}
}

export interface ReadJsonlOptions {
	missingOk?: boolean;
}

/**
 * Stream JSONL rows. Tolerates malformed lines by logging and skipping them,
 * which matches the pipeline's append-only/resumable file model.
 */
export async function* readJsonlObjects<T>(
	path: string,
	limit: number | null = null,
	options: ReadJsonlOptions = {},
): AsyncGenerator<T> {
	let file: Deno.FsFile;
	try {
		file = await Deno.open(path, { read: true });
	} catch (err) {
		if (options.missingOk && err instanceof Deno.errors.NotFound) return;
		throw err;
	}

	const decoder = new TextDecoder();
	const buffer = new Uint8Array(1024 * 1024);
	let pending = "";
	let count = 0;

	const parseLine = (line: string): T | null => {
		if (!line.trim()) return null;
		try {
			return JSON.parse(line) as T;
		} catch (err) {
			console.warn(`  skipping malformed JSONL line in ${path}: ${(err as Error).message}`);
			return null;
		}
	};

	try {
		while (limit === null || count < limit) {
			const n = await file.read(buffer);
			if (n === null) break;

			pending += decoder.decode(buffer.subarray(0, n), { stream: true });
			const lines = pending.split("\n");
			pending = lines.pop() ?? "";

			for (const line of lines) {
				const row = parseLine(line);
				if (row === null) continue;
				yield row;
				count++;
				if (limit !== null && count >= limit) break;
			}
		}

		if (limit === null || count < limit) {
			pending += decoder.decode();
			const row = parseLine(pending);
			if (row !== null) yield row;
		}
	} finally {
		file.close();
	}
}

export async function countJsonlObjects(
	path: string,
	limit: number | null = null,
	options: ReadJsonlOptions = {},
): Promise<number> {
	let count = 0;
	for await (const _row of readJsonlObjects<unknown>(path, limit, options)) count++;
	return count;
}

/**
 * Read a JSONL file into a Map keyed by `keyOf(row)`. Tolerates a missing
 * file (returns empty map) and lines that fail to parse (logs and skips).
 *
 * If the same key appears multiple times — e.g. the same PR was enriched
 * twice during separate runs — the last occurrence wins, matching the
 * "append-only log, latest entry is current truth" model.
 */
export async function readJsonlMap<T>(
	path: string,
	keyOf: (row: T) => string,
): Promise<Map<string, T>> {
	const out = new Map<string, T>();
	for await (const row of readJsonlObjects<T>(path, null, { missingOk: true })) {
		out.set(keyOf(row), row);
	}
	return out;
}

export class AtomicJsonlWriter<T> {
	readonly path: string;
	readonly tmpPath: string;
	readonly file: Deno.FsFile;
	count = 0;

	private constructor(path: string, file: Deno.FsFile) {
		this.path = path;
		this.tmpPath = `${path}.tmp`;
		this.file = file;
	}

	static async create<T>(path: string): Promise<AtomicJsonlWriter<T>> {
		await ensureDir(dirname(path));
		const file = await Deno.open(`${path}.tmp`, { write: true, create: true, truncate: true });
		return new AtomicJsonlWriter<T>(path, file);
	}

	async write(row: T): Promise<void> {
		await writeAll(this.file, ENCODER.encode(JSON.stringify(row)));
		await writeAll(this.file, NEWLINE);
		this.count++;
	}

	async commit(): Promise<void> {
		this.file.close();
		await Deno.rename(this.tmpPath, this.path);
	}

	close(): void {
		this.file.close();
	}
}

/**
 * Write rows to `path` atomically: stage in `path.tmp`, then rename. The
 * rename is atomic on POSIX as long as both paths are on the same fs.
 */
export async function writeJsonlAtomic<T>(path: string, rows: Iterable<T>): Promise<void> {
	await ensureDir(dirname(path));
	const tmp = `${path}.tmp`;
	const file = await Deno.open(tmp, { write: true, create: true, truncate: true });
	try {
		for (const row of rows) {
			await writeAll(file, ENCODER.encode(JSON.stringify(row)));
			await writeAll(file, NEWLINE);
		}
	} finally {
		file.close();
	}
	await Deno.rename(tmp, path);
}

/** Format milliseconds as a compact human duration: "150ms" "12s" "5m30s" "2h15m" "1d04h". */
export function formatDuration(ms: number): string {
	if (!Number.isFinite(ms) || ms < 0) return "?";
	if (ms < 1000) return `${Math.round(ms)}ms`;
	const s = Math.floor(ms / 1000);
	if (s < 60) return `${s}s`;
	const m = Math.floor(s / 60);
	const rs = s % 60;
	if (m < 60) return `${m}m${rs.toString().padStart(2, "0")}s`;
	const h = Math.floor(m / 60);
	const rm = m % 60;
	if (h < 24) return `${h}h${rm.toString().padStart(2, "0")}m`;
	const d = Math.floor(h / 24);
	const rh = h % 24;
	return `${d}d${rh.toString().padStart(2, "0")}h`;
}

/**
 * Install a SIGINT handler that lets callers finish the current step before
 * exiting. The first Ctrl-C flips a flag; the second forces an immediate
 * exit so the user can always escape if a "current step" itself wedges.
 *
 * Returns a `wasInterrupted()` thunk callers can poll between steps. The
 * SIGINT listener stays installed for the life of the process, which is
 * fine for these CLI scripts.
 */
export function installInterruption(): () => boolean {
	let interrupted = false;
	let secondAttempt = false;

	const handler = () => {
		if (!interrupted) {
			interrupted = true;
			console.error(
				"\n^C received. Finishing current step then exiting cleanly. Press ^C again to force exit.",
			);
			return;
		}
		if (!secondAttempt) {
			secondAttempt = true;
			console.error("Second ^C — forcing exit.");
			Deno.exit(130);
		}
	};

	Deno.addSignalListener("SIGINT", handler);
	// SIGTERM (e.g. systemd, Docker stop): treat the same as Ctrl-C.
	try {
		Deno.addSignalListener("SIGTERM", handler);
	} catch {
		// SIGTERM listener is unsupported on Windows; SIGINT is enough there.
	}
	return () => interrupted;
}
