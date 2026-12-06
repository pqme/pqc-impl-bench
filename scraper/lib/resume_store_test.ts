import assert from "node:assert/strict";
import { join } from "@std/path";
import { consolidateOutput } from "./resume_store.ts";
import * as patches from "./patch_store.ts";
import type { CandidateRow } from "../models/dataset.ts";

Deno.test("resume limits input, retains raw data on request, and creates output directories", async () => {
	const dir = await Deno.makeTempDir();
	try {
		const input = join(dir, "input.jsonl");
		const output = join(dir, "nested/output.jsonl");
		const rows = [1, 2].map((number) => ({
			repo: "example/crypto",
			number,
			patch_fetch_complete: true,
			rawPullFiles: [{ filename: "raw" }],
		}));
		await Deno.writeTextFile(input, rows.map((r) => JSON.stringify(r)).join("\n"));
		assert.deepEqual(await patches.consolidateOutput(output, input, 1, true), {
			written: 0,
			skipped: 1,
		});
		await Deno.writeTextFile(
			output + ".partial.jsonl",
			rows.map((r) => JSON.stringify(r)).join("\n"),
		);
		assert.deepEqual(await patches.consolidateOutput(output, input, 1, true), {
			written: 1,
			skipped: 0,
		});
		const saved = JSON.parse(await Deno.readTextFile(output));
		assert.equal(saved.number, 1);
		assert.deepEqual(saved.rawPullFiles, rows[0].rawPullFiles);
		assert.equal(saved.needs_patch_fetch, false);
	} finally {
		await Deno.remove(dir, { recursive: true });
	}
});

Deno.test("failed consolidation never replaces the existing final output", async () => {
	const dir = await Deno.makeTempDir();
	try {
		const input = join(dir, "input.jsonl");
		const output = join(dir, "output.jsonl");
		const raw = JSON.stringify({ repo: "example/crypto", number: 1 }) + "\n";
		await Deno.writeTextFile(input, raw);
		await Deno.writeTextFile(output, raw);
		await assert.rejects(
			consolidateOutput(output, input, null, () => true, (_row: CandidateRow) => {
				throw new Error("normalization failed");
			}),
			/normalization failed/,
		);
		assert.equal(await Deno.readTextFile(output), raw);
		await assert.rejects(patches.consolidateOutput(output, input + ".missing", null, true));
		assert.equal(await Deno.readTextFile(output), raw);
	} finally {
		await Deno.remove(dir, { recursive: true });
	}
});
