import assert from "node:assert/strict";
import { resplitRust, splitDiffRustAware } from "./split_hunks.ts";

const MANIFEST_DIFF = [
	"diff --git a/Cargo.toml b/Cargo.toml",
	"--- a/Cargo.toml",
	"+++ b/Cargo.toml",
	"@@ -1 +1 @@",
	"-old",
	"+new",
	"",
].join("\n");

Deno.test("Cargo metadata is fix-side in the generic classifier", () => {
	const routed = splitDiffRustAware("Cargo.toml", MANIFEST_DIFF, []);

	assert.equal(routed.test, null);
	assert.equal(routed.fix, MANIFEST_DIFF);
});

Deno.test("Rust resplitting corrects a manifest previously placed test-side", () => {
	const [fix, test] = resplitRust("", MANIFEST_DIFF);

	assert.match(fix, /b\/Cargo\.toml/);
	assert.equal(test, "");
});
