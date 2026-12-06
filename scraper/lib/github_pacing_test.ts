import assert from "node:assert/strict";

// Isolate the client registry from real credentials. No API calls are made.
for (let i = 1; i <= 10; i++) Deno.env.set(`GITHUB_TOKEN_${i}`, "");
Deno.env.set("GITHUB_TOKEN_1", "test-token-a");
Deno.env.set("GITHUB_TOKEN_2", "test-token-b");
Deno.env.set("GITHUB_TOKEN_STRATEGY", "round-robin");
const { getOctokit, paceGraphqlSearch, setMinimumRequestGap } = await import("./github.ts");

Deno.test("GraphQL search alternates actual clients with exactly two tokens", async () => {
	setMinimumRequestGap("search", 0);
	setMinimumRequestGap("graphql", 0);
	const clients = [];
	for (let i = 0; i < 6; i++) {
		await paceGraphqlSearch();
		clients.push(getOctokit());
	}
	assert.notEqual(clients[0], clients[1]);
	for (let i = 2; i < clients.length; i++) assert.equal(clients[i], clients[i % 2]);
});
