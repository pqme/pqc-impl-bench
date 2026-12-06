import assert from "node:assert/strict";
import { fetchWithSmallerPages } from "./search_retry.ts";

Deno.test("502 and timeout fall back without advancing the request cursor", async () => {
	const requests: { size: number; cursor: string }[] = [];
	const cursor = "saved-cursor";
	const result = await fetchWithSmallerPages(25, async (size) => {
		requests.push({ size, cursor });
		if (size === 25) throw Object.assign(new Error("Bad Gateway"), { status: 502 });
		if (size === 5) throw new DOMException("Timeout", "TimeoutError");
		return { nodes: ["retained-result"], cursor: "next-cursor" };
	}, () => {});
	assert.deepEqual(requests, [25, 5, 1].map((size) => ({ size, cursor })));
	assert.equal(result.pageSize, 1);
	assert.deepEqual(result.response.nodes, ["retained-result"]);
});

Deno.test("authentication and rate limits are not treated as page-size failures", async () => {
	for (const status of [401, 403, 429]) {
		let calls = 0;
		await assert.rejects(fetchWithSmallerPages(25, () => {
			calls++;
			return Promise.reject(Object.assign(new Error("request rejected"), { status }));
		}, () => {}));
		assert.equal(calls, 1);
	}
});

Deno.test("a failing single-result request remains an error for later retry", async () => {
	const calls: number[] = [];
	await assert.rejects(fetchWithSmallerPages(5, (size) => {
		calls.push(size);
		return Promise.reject(Object.assign(new Error("Bad Gateway"), { status: 502 }));
	}, () => {}));
	assert.deepEqual(calls, [5, 1]);
});
