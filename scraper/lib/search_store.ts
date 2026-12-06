/** Disk-backed search rows and cursors, committed together at each checkpoint. */
import { DatabaseSync } from "node:sqlite";
import { dirname, resolve } from "@std/path";
import { readJsonlObjects, writeJsonlAtomic } from "./checkpoint.ts";
import type { DatasetRow } from "../models/dataset.ts";
import type { SearchState } from "../models/search.ts";

export class SearchStore {
	private constructor(private db: DatabaseSync, public size: number) {}

	static async open(path: string, source: string): Promise<SearchStore> {
		await Deno.mkdir(dirname(path), { recursive: true });
		const db = new DatabaseSync(path);
		db.exec(`
			PRAGMA journal_mode=WAL;
			PRAGMA synchronous=FULL;
			PRAGMA cache_size=-32768;
			CREATE TABLE IF NOT EXISTS rows (key TEXT PRIMARY KEY, repo TEXT, number INTEGER, body TEXT NOT NULL);
			CREATE INDEX IF NOT EXISTS row_order ON rows(repo, number);
			CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
		`);
		try {
			const initialized = db.prepare("SELECT value FROM metadata WHERE key='source'").get();
			if (initialized && initialized.value !== resolve(source)) {
				throw new Error(
					"Search database belongs to another output JSONL; use a separate --sqlite path.",
				);
			}
			if (!initialized) {
				// An interrupted import is replayed from the unchanged source JSONL.
				db.exec("DELETE FROM rows; BEGIN IMMEDIATE");
				const insert = db.prepare("INSERT OR REPLACE INTO rows VALUES (?, ?, ?, ?)");
				let count = 0;
				for await (const row of readJsonlObjects<DatasetRow>(source, null, { missingOk: true })) {
					insert.run(`${row.repo}#${row.number}`, row.repo, row.number, JSON.stringify(row));
					if (++count % 1000 === 0) db.exec("COMMIT; BEGIN IMMEDIATE");
					if (count % 10000 === 0) console.log(`[storage] imported ${count} rows`);
				}
				db.prepare("INSERT INTO metadata VALUES ('source', ?)").run(resolve(source));
				db.exec("COMMIT");
			}
			const count = db.prepare("SELECT count(*) AS n FROM rows").get()!;
			db.exec("BEGIN IMMEDIATE");
			return new SearchStore(db, Number(count.n));
		} catch (error) {
			db.close();
			throw error;
		}
	}

	get(key: string): DatasetRow | undefined {
		const row = this.db.prepare("SELECT body FROM rows WHERE key=?").get(key);
		return row ? JSON.parse(String(row.body)) : undefined;
	}

	set(key: string, row: DatasetRow): void {
		const inserted = this.db.prepare("INSERT OR IGNORE INTO rows VALUES (?, ?, ?, ?)")
			.run(key, row.repo, row.number, JSON.stringify(row));
		if (inserted.changes) this.size++;
		else this.db.prepare("UPDATE rows SET body=? WHERE key=?").run(JSON.stringify(row), key);
	}

	loadState(): SearchState | null {
		const row = this.db.prepare("SELECT value FROM metadata WHERE key='state'").get();
		return row ? JSON.parse(String(row.value)) : null;
	}

	checkpoint(state: SearchState): void {
		this.db.prepare("INSERT OR REPLACE INTO metadata VALUES ('state', ?)")
			.run(JSON.stringify(state));
		this.db.exec("COMMIT; BEGIN IMMEDIATE");
	}

	async exportJsonl(path: string): Promise<void> {
		const db = this.db;
		function* rows(): Generator<DatasetRow> {
			for (const row of db.prepare("SELECT body FROM rows ORDER BY repo, number").iterate()) {
				yield JSON.parse(String(row.body));
			}
		}
		await writeJsonlAtomic(path, rows());
	}

	close(): void {
		// Only a checkpoint advances durable rows and cursors; discard pending work.
		this.db.exec("ROLLBACK");
		this.db.close();
	}
}
