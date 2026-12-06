import assert from "node:assert/strict";
import { SearchStore } from "./search_store.ts";
import type { DatasetRow } from "../models/dataset.ts";
import type { SearchState } from "../models/search.ts";
import { reviveSubdivisions, snapshotChunkProgress } from "./search_state.ts";
import { chunkKeywordTerms, makeChunksForWindow, subdivideChunk } from "./build_query.ts";

Deno.test("disk search commits rows and cursors together and discards uncommitted work", async () => {
	const dir = await Deno.makeTempDir();
	const path = `${dir}/rows.jsonl`;
	const row = (
		number: number,
	) => ({ repo: "owner/repo", number, title: `PR ${number}` } as DatasetRow);
	try {
		await Deno.writeTextFile(path, JSON.stringify(row(1)) + "\n");
		let store = await SearchStore.open(`${dir}/search.sqlite`, path);
		assert.equal(store.size, 1);
		store.set("owner/repo#2", row(2));
		const state: SearchState = { completedQueries: { first: true }, refreshSince: "2026-05-20" };
		store.checkpoint(state);
		store.set("owner/repo#3", row(3));
		store.close();
		store = await SearchStore.open(`${dir}/search.sqlite`, path);
		assert.equal(store.size, 2);
		assert.deepEqual(store.loadState(), state);
		assert.equal(store.get("owner/repo#3"), undefined);
		store.set("owner/repo#2", { ...row(2), title: "updated" });
		assert.equal(store.size, 2);
		store.checkpoint(state);
		await store.exportJsonl(path);
		assert.deepEqual(
			(await Deno.readTextFile(path)).trim().split("\n").map((line) => JSON.parse(line)),
			[row(1), { ...row(2), title: "updated" }],
		);
		store.close();
	} finally {
		await Deno.remove(dir, { recursive: true });
	}
});

Deno.test("restore daily windows omitted by legacy checkpoints, including their cursors", () => {
	const bases = chunkKeywordTerms();
	const month = makeChunksForWindow(bases.slice(0, 1), {
		start: "2026-05-01",
		end: "2026-05-31",
		label: "May",
		level: "month",
	})[0];
	const daily = subdivideChunk(month);
	daily[0].cursor = "saved-cursor";
	daily[0].pageSize = 5;
	daily[1].done = true;
	const state: SearchState = { completedQueries: { [daily[1].query]: true } };
	snapshotChunkProgress(daily, state);
	assert.equal(state.subdivisionQueries!.length, 31);
	state.subdivisionQueries = []; // Actual defect in the old May checkpoint.
	const restored = reviveSubdivisions(state, bases);
	assert.equal(restored.length, 31);
	assert.equal(restored[0].cursor, "saved-cursor");
	assert.equal(restored[0].pageSize, 5);
	assert.equal(restored[1].done, true);
});
