/** Rate-limit state shapes and initialization; no client registry side effects. */
import type { Octokit } from "octokit";

export type Resource = "core" | "search" | "graphql";

export interface ResourceState {
	/** Calls remaining in this token's current window. */
	remaining: number;
	/** Window reset time, epoch ms. */
	resetAtMs: number;
	/** Total quota in this window (for logging). */
	limit: number;
}

const initialState = (): ResourceState => ({
	remaining: Number.POSITIVE_INFINITY,
	resetAtMs: 0,
	limit: 0,
});

export const resourceState = (): Record<Resource, ResourceState> => ({
	core: initialState(),
	search: initialState(),
	graphql: initialState(),
});

export const zeroTimes = (): Record<Resource, number> => ({
	core: 0,
	search: 0,
	graphql: 0,
});

export interface TokenState {
	index: number;
	client: Octokit;
	resources: Record<Resource, ResourceState>;
	lastRequestAtMs: Record<Resource, number>;
	cooldownUntilMs: Record<Resource, number>;
	disabled: boolean;
}

/** Number of remaining calls below which we wait for the window to reset. */
const SAFETY_FLOOR = {
	graphql: 50, // points
	search: 2, // calls
	core: 50, // requests
} as const;

export function hasEnoughQuota(
	state: TokenState,
	r: Resource,
	count: number,
	now: number,
): boolean {
	if (state.disabled) return false;
	if (state.cooldownUntilMs[r] > now) return false;

	const resource = state.resources[r];
	if (!Number.isFinite(resource.remaining)) return true; // unknown — try it.
	if (resource.resetAtMs > 0 && resource.resetAtMs <= now) return true;
	return resource.remaining - count > SAFETY_FLOOR[r];
}

export function waitNeededForToken(
	state: TokenState,
	r: Resource,
	count: number,
	now: number,
	minimumGap: number,
): number {
	if (state.disabled) return Number.POSITIVE_INFINITY;

	const gapMs = minimumGap * Math.max(1, count);
	const gapWait = state.lastRequestAtMs[r] > 0
		? Math.max(0, state.lastRequestAtMs[r] + gapMs - now)
		: 0;
	const cooldownWait = Math.max(0, state.cooldownUntilMs[r] - now);
	const resource = state.resources[r];
	const quotaLow = Number.isFinite(resource.remaining) &&
		resource.remaining - count <= SAFETY_FLOOR[r];
	const quotaWait = quotaLow
		? resource.resetAtMs > now ? resource.resetAtMs - now + 500 : 60_000
		: 0;

	return Math.max(gapWait, cooldownWait, quotaWait);
}
