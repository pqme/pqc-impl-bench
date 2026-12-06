/** Paginated GraphQL search requests and response validation. */
import { paceGraphqlSearch, withRetry } from "./github.ts";
import { buildGraphqlQuery } from "./build_query.ts";
import { fetchWithSmallerPages } from "./search_retry.ts";
import type { SearchPage } from "../models/github.ts";
import type { SearchChunk } from "../models/search.ts";

async function fetchSearchRoundOnce(
	chunks: SearchChunk[],
	pageSize: number,
	rich: boolean,
): Promise<Record<string, SearchPage>> {
	const query = buildGraphqlQuery(chunks, rich);
	const variables: Record<string, unknown> = { pageSize };
	for (let i = 0; i < chunks.length; i++) {
		variables[`q${i}`] = chunks[i].query;
		variables[`cursor${i}`] = chunks[i].cursor;
	}

	// Each aliased search counts against GitHub's per-user "30 searches per
	// minute" budget — even though they share one HTTP request. Consume one
	// search slot per aliased query before issuing the round so we never
	// exceed the cap.
	// Select the token once; separate selectors would rotate twice per request.
	await paceGraphqlSearch(chunks.length);

	const response = await withRetry((client) =>
		client.graphql<Record<string, SearchPage>>(query, {
			...variables,
			request: { signal: AbortSignal.timeout(25000) },
		}), { retryServerErrors: false });
	if (!isRecord(response)) {
		throw new Error("GitHub GraphQL returned an empty search response.");
	}

	for (let i = 0; i < chunks.length; i++) {
		const alias = `s${i}`;
		if (!isSearchPage(response[alias])) {
			throw new Error(`GitHub GraphQL response is missing search alias ${alias}.`);
		}
	}

	return response;
}

export async function fetchSearchRound(
	chunks: SearchChunk[],
	pageSize: number,
	rich: boolean,
): Promise<Record<string, SearchPage>> {
	// Fetch aliases separately so one expensive PR cannot invalidate other pages.
	const response: Record<string, SearchPage> = {};
	for (const [index, chunk] of chunks.entries()) {
		const initialSize = Math.min(pageSize, chunk.pageSize ?? pageSize);
		const result = await fetchWithSmallerPages(
			initialSize,
			(size) => fetchSearchRoundOnce([chunk], size, rich),
			(from, to) =>
				console.warn(
					`[recovery] request failed; retrying the same cursor with ${to} results instead of ${from}: ${chunk.query}`,
				),
		);
		chunk.pageSize = result.pageSize;
		response[`s${index}`] = result.response.s0;
	}
	return response;
}

function isRecord(value: unknown): value is Record<string, unknown> {
	return value !== null && typeof value === "object";
}

function isSearchPage(value: unknown): value is SearchPage {
	if (!isRecord(value)) return false;
	if (typeof value.issueCount !== "number") return false;
	if (!Array.isArray(value.nodes)) return false;
	if (!isRecord(value.pageInfo)) return false;
	return (
		(value.pageInfo.endCursor === null || typeof value.pageInfo.endCursor === "string") &&
		typeof value.pageInfo.hasNextPage === "boolean"
	);
}
