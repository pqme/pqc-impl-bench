/**
 * Shared GitHub client.
 *
 * Goals:
 *   • Never spend a request just to check a rate limit. We piggyback on
 *     `X-RateLimit-*` headers attached to every successful response.
 *   • Sleep only when we're actually about to be throttled.
 *   • Honor `Retry-After` and `X-RateLimit-Reset` precisely on 403/429.
 *   • Track each configured token independently and proactively choose a
 *     token with available quota before waiting.
 *
 * Reads `GITHUB_TOKEN_1..GITHUB_TOKEN_10` from `pqc_scraping/.env` (or the
 * process environment).
 */

import { Octokit } from "octokit";
import { loadTokens, loadTokenStrategy } from "./github_config.ts";
import { hasEnoughQuota, resourceState, waitNeededForToken, zeroTimes } from "./github_state.ts";
import type { Resource, ResourceState, TokenState } from "./github_state.ts";
import {
	classifyResource,
	isAuthError,
	isRateLimitError,
	isTransientServerError,
	readHeader,
	resourceFromError,
	retryDelayFromError,
} from "./github_errors.ts";
import type { OctokitErrorShape } from "./github_errors.ts";

// ---------------------------------------------------------------------------
// Rate-limit state, populated from response headers — no extra requests

function updateRateStateFromHeaders(tokenIndex: number, url: string, headers: unknown): void {
	const remaining = readHeader(headers, "x-ratelimit-remaining");
	const reset = readHeader(headers, "x-ratelimit-reset");
	const limit = readHeader(headers, "x-ratelimit-limit");
	const resource = readHeader(headers, "x-ratelimit-resource");
	if (remaining === undefined || reset === undefined) return;

	const r = classifyResource(url, resource);
	const state = tokenStates[tokenIndex];
	if (!state) return;
	state.resources[r].remaining = Number(remaining);
	state.resources[r].resetAtMs = Number(reset) * 1000;
	if (limit !== undefined) state.resources[r].limit = Number(limit);
	if (state.resources[r].remaining > 0) state.cooldownUntilMs[r] = 0;
}

// ---------------------------------------------------------------------------
// Octokit construction with response hooks

const tokens = loadTokens();
const tokenStrategy = loadTokenStrategy();
let currentTokenIndex = 0;
let nextRoundRobinIndex = 0;
const tokenStates: TokenState[] = [];

function buildClient(token: string, tokenIndex: number): Octokit {
	const client = new Octokit({ auth: token });

	// Capture rate-limit headers from every REST and GraphQL response.
	// `octokit.hook.after("request", ...)` fires for both.
	client.hook.after("request", (response, options) => {
		const url = (options.url ?? options.method ?? "") as string;
		updateRateStateFromHeaders(tokenIndex, url, response.headers);
	});

	return client;
}

for (let i = 0; i < tokens.length; i++) {
	tokenStates.push({
		index: i,
		client: buildClient(tokens[i], i),
		resources: resourceState(),
		lastRequestAtMs: zeroTimes(),
		cooldownUntilMs: zeroTimes(),
		disabled: false,
	});
}

export function getOctokit(): Octokit {
	return tokenStates[currentTokenIndex].client;
}

export function tokenCount(): number {
	return tokens.length;
}

export function describeRateState(): string {
	const fmt = (label: string, s: ResourceState) => {
		const rem = Number.isFinite(s.remaining) ? s.remaining : "?";
		const lim = s.limit || "?";
		const reset = s.resetAtMs > 0
			? `reset in ${Math.max(0, Math.ceil((s.resetAtMs - Date.now()) / 1000))}s`
			: "reset ?";
		return `${label}=${rem}/${lim} (${reset})`;
	};
	const current = tokenStates[currentTokenIndex];
	return [
		`token=${currentTokenIndex + 1}/${tokens.length}`,
		`strategy=${tokenStrategy}`,
		fmt("graphql", current.resources.graphql),
		fmt("search", current.resources.search),
		fmt("core", current.resources.core),
	].join("  ");
}

function switchToken(index: number, reason: string): boolean {
	if (index === currentTokenIndex) return true;
	currentTokenIndex = index;
	console.log(`  [token] using GITHUB_TOKEN_${currentTokenIndex + 1} (${reason})`);
	return true;
}

function rotateToken(reason = "rotation"): boolean {
	if (tokens.length <= 1) return false;
	for (let offset = 1; offset < tokens.length; offset++) {
		const index = (currentTokenIndex + offset) % tokens.length;
		if (!tokenStates[index].disabled) return switchToken(index, reason);
	}
	return false;
}

function chooseRoundRobinReadyToken(r: Resource, count: number, now = Date.now()): number | null {
	for (let offset = 0; offset < tokens.length; offset++) {
		const index = (nextRoundRobinIndex + offset) % tokens.length;
		if (!hasEnoughQuota(tokenStates[index], r, count, now)) continue;
		nextRoundRobinIndex = (index + 1) % tokens.length;
		return index;
	}
	return null;
}

// ---------------------------------------------------------------------------
// Pacing — only sleep when we're about to be throttled

export function sleep(ms: number): Promise<void> {
	return new Promise((r) => setTimeout(r, ms));
}

const minGapMs: Record<Resource, number> = {
	core: 0,
	search: 2100,
	graphql: 0,
};

export function setMinimumRequestGap(resource: Resource, ms: number): void {
	if (!Number.isFinite(ms) || ms < 0) {
		throw new Error(`Minimum request gap for ${resource} must be a non-negative number.`);
	}
	minGapMs[resource] = ms;
}

/**
 * Wait until at least `count * minGapMs[r]` has passed since our last request
 * to this resource. `count` defaults to 1; pass a higher value when one HTTP
 * request consumes multiple slots (e.g. an aliased GraphQL search round
 * consumes one search-API slot per aliased query).
 */
async function paceMinimumGapForToken(state: TokenState, r: Resource, count = 1): Promise<void> {
	const gapMs = minGapMs[r] * Math.max(1, count);
	if (gapMs <= 0) return;

	const now = Date.now();
	const elapsed = now - state.lastRequestAtMs[r];
	if (state.lastRequestAtMs[r] > 0 && elapsed < gapMs) {
		await sleep(gapMs - elapsed);
	}
	state.lastRequestAtMs[r] = Date.now();
}

function chooseReadyToken(r: Resource, count: number, now = Date.now()): number | null {
	if (tokenStrategy === "round-robin") return chooseRoundRobinReadyToken(r, count, now);

	let bestIndex: number | null = null;
	let bestWait = Number.POSITIVE_INFINITY;
	let bestScore = Number.NEGATIVE_INFINITY;
	for (const state of tokenStates) {
		if (!hasEnoughQuota(state, r, count, now)) continue;
		const waitMs = waitNeededForToken(state, r, count, now, minGapMs[r]);
		const remaining = state.resources[r].remaining;
		const score = Number.isFinite(remaining) ? remaining : Number.MAX_SAFE_INTEGER - state.index;
		if (
			waitMs < bestWait ||
			(waitMs === bestWait &&
				(state.index === currentTokenIndex ||
					(bestIndex !== currentTokenIndex && score > bestScore)))
		) {
			bestWait = waitMs;
			bestScore = score;
			bestIndex = state.index;
		}
	}
	return bestIndex;
}

function soonestToken(r: Resource, count: number, now = Date.now()): {
	index: number | null;
	waitMs: number;
} {
	let bestIndex: number | null = null;
	let bestWait = Number.POSITIVE_INFINITY;
	for (const state of tokenStates) {
		const waitMs = waitNeededForToken(state, r, count, now, minGapMs[r]);
		if (waitMs < bestWait) {
			bestWait = waitMs;
			bestIndex = state.index;
		}
	}
	return { index: bestIndex, waitMs: bestWait };
}

async function paceResource(r: Resource, count = 1): Promise<void> {
	while (true) {
		const readyIndex = chooseReadyToken(r, count);
		if (readyIndex !== null) {
			switchToken(readyIndex, `${r} quota available`);
			await paceMinimumGapForToken(tokenStates[readyIndex], r, count);
			return;
		}

		const { index, waitMs } = soonestToken(r, count);
		if (index === null || !Number.isFinite(waitMs)) {
			throw new Error("No usable GitHub token is available.");
		}

		switchToken(index, `${r} reset soonest`);
		const seconds = Math.ceil(waitMs / 1000);
		console.log(`  [pace] all tokens low/cooling for ${r}; waiting ${seconds}s`);
		await sleep(waitMs);

		const state = tokenStates[index];
		if (state.resources[r].resetAtMs <= Date.now()) {
			state.resources[r].remaining = Number.POSITIVE_INFINITY;
			state.cooldownUntilMs[r] = 0;
		}
	}
}

/** Select once for a GraphQL search, then pace both quotas on that token. */
export async function paceGraphqlSearch(searchCount = 1): Promise<void> {
	const resources: [Resource, number][] = [["search", searchCount], ["graphql", 1]];
	while (true) {
		const now = Date.now();
		let chosen: number | null = null;
		let bestWait = Infinity;
		let soonest: number | null = null;
		let soonestWait = Infinity;
		for (let offset = 0; offset < tokens.length; offset++) {
			const index = tokenStrategy === "round-robin"
				? (nextRoundRobinIndex + offset) % tokens.length
				: offset;
			const state = tokenStates[index];
			const wait = Math.max(
				...resources.map(([r, count]) => waitNeededForToken(state, r, count, now, minGapMs[r])),
			);
			if (wait < soonestWait) {
				soonest = index;
				soonestWait = wait;
			}
			if (!resources.every(([r, count]) => hasEnoughQuota(state, r, count, now))) continue;
			if (tokenStrategy === "round-robin") {
				chosen = index;
				break;
			}
			if (wait < bestWait) {
				chosen = index;
				bestWait = wait;
			}
		}
		if (chosen !== null) {
			if (tokenStrategy === "round-robin") nextRoundRobinIndex = (chosen + 1) % tokens.length;
			switchToken(chosen, "search + graphql quota available");
			for (const [r, count] of resources) {
				await paceMinimumGapForToken(tokenStates[chosen], r, count);
			}
			return;
		}
		if (soonest === null || !Number.isFinite(soonestWait)) {
			throw new Error("No usable GitHub token is available.");
		}
		console.log(
			`  [pace] all tokens low/cooling for search + graphql; waiting ${
				Math.ceil(soonestWait / 1000)
			}s`,
		);
		await sleep(soonestWait);
		for (const [r] of resources) {
			const state = tokenStates[soonest];
			if (state.resources[r].resetAtMs <= Date.now()) {
				state.resources[r].remaining = Infinity;
				state.cooldownUntilMs[r] = 0;
			}
		}
	}
}

export const paceCore = (count = 1) => paceResource("core", count);
export const paceGraphql = (count = 1) => paceResource("graphql", count);
export const paceSearch = (count = 1) => paceResource("search", count);

// ---------------------------------------------------------------------------
// Retry wrapper

function markTokenRateLimited(
	tokenIndex: number,
	r: Resource,
	err: unknown,
	attempt: number,
): number {
	const waitMs = retryDelayFromError(err, attempt);
	const state = tokenStates[tokenIndex];
	state.resources[r].remaining = 0;
	state.cooldownUntilMs[r] = Math.max(state.cooldownUntilMs[r], Date.now() + waitMs);

	if (err && typeof err === "object") {
		const headers = (err as OctokitErrorShape).response?.headers ?? {};
		const reset = headers["x-ratelimit-reset"] ?? headers["X-RateLimit-Reset"];
		const limit = headers["x-ratelimit-limit"] ?? headers["X-RateLimit-Limit"];
		if (reset) state.resources[r].resetAtMs = Number(reset) * 1000;
		if (limit) state.resources[r].limit = Number(limit);
	}

	return waitMs;
}

function disableCurrentToken(reason: string): void {
	const state = tokenStates[currentTokenIndex];
	state.disabled = true;
	state.cooldownUntilMs.core = Number.POSITIVE_INFINITY;
	state.cooldownUntilMs.search = Number.POSITIVE_INFINITY;
	state.cooldownUntilMs.graphql = Number.POSITIVE_INFINITY;
	console.log(`  [token] disabled GITHUB_TOKEN_${currentTokenIndex + 1} (${reason})`);
}

/**
 * Run an Octokit call with rate-limit-aware retry. Rotates token if more than
 * one is configured; otherwise waits for the window to reset.
 */
export async function withRetry<T>(
	fn: (client: Octokit) => Promise<T>,
	{ maxAttempts, retryServerErrors = true }: { maxAttempts?: number; retryServerErrors?: boolean } =
		{},
): Promise<T> {
	let lastErr: unknown;
	const attempts = maxAttempts ?? Math.max(6, tokens.length * 3);
	for (let attempt = 0; attempt < attempts; attempt++) {
		try {
			return await fn(getOctokit());
		} catch (err) {
			lastErr = err;
			if (isAuthError(err)) {
				disableCurrentToken((err as OctokitErrorShape).message ?? "auth error");
				if (rotateToken("auth fallback")) continue;
				throw err;
			}
			if (isRateLimitError(err)) {
				const limitedToken = currentTokenIndex;
				const resource = resourceFromError(err);
				const waitMs = markTokenRateLimited(limitedToken, resource, err, attempt);
				const readyIndex = chooseReadyToken(resource, 1);
				if (readyIndex !== null && readyIndex !== limitedToken) {
					switchToken(readyIndex, `${resource} fallback`);
					// chooseReadyToken filters on quota/cooldown but NOT on the
					// per-token minimum gap. Pace the fallback token here so we
					// don't violate its gap by retrying immediately after a
					// fast back-to-back switch (mostly relevant for search,
					// which has a 2.1s floor).
					await paceMinimumGapForToken(tokenStates[readyIndex], resource, 1);
					continue;
				}
				const soonest = soonestToken(resource, 1);
				const sleepMs = Math.min(waitMs, soonest.waitMs);
				if (soonest.index !== null) switchToken(soonest.index, `${resource} reset soonest`);
				console.log(
					`  [retry] rate-limited (status ${(err as OctokitErrorShape).status}); waiting ${
						Math.ceil(
							sleepMs / 1000,
						)
					}s (attempt ${attempt + 1}/${attempts})`,
				);
				await sleep(sleepMs);
				continue;
			}
			if (isTransientServerError(err)) {
				if (!retryServerErrors) throw err;
				const waitMs = Math.min(30_000, 1000 * 2 ** attempt);
				console.log(
					`  [retry] ${(err as OctokitErrorShape).status} server error; waiting ${
						waitMs / 1000
					}s (attempt ${attempt + 1}/${attempts})`,
				);
				if (attempt > 0) rotateToken("server-error fallback");
				await sleep(waitMs);
				continue;
			}
			throw err;
		}
	}
	throw lastErr;
}
