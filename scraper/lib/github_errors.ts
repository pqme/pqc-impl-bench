/** Interpret GitHub response headers and retryable failures. */
import type { Resource } from "./github_state.ts";

export function classifyResource(url: string, resourceHeader?: string): Resource {
	if (resourceHeader === "search" || resourceHeader === "graphql" || resourceHeader === "core") {
		return resourceHeader;
	}
	if (url.includes("/graphql")) return "graphql";
	if (url.includes("/search/")) return "search";
	return "core";
}

export function readHeader(headers: unknown, key: string): string | undefined {
	if (!headers || typeof headers !== "object") return undefined;
	const h = headers as Record<string, unknown>;
	const v = h[key] ?? h[key.toLowerCase()];
	if (typeof v === "string") return v;
	if (typeof v === "number") return String(v);
	return undefined;
}

export interface OctokitErrorShape {
	status?: number;
	message?: string;
	response?: { headers?: Record<string, string>; url?: string };
}

export function isRateLimitError(err: unknown): boolean {
	if (!err || typeof err !== "object") return false;
	const e = err as OctokitErrorShape;
	const msg = (e.message ?? "").toLowerCase();
	return (
		e.status === 403 ||
		e.status === 429 ||
		msg.includes("rate limit") ||
		msg.includes("secondary rate") ||
		msg.includes("quota")
	);
}

export function isAuthError(err: unknown): boolean {
	if (!err || typeof err !== "object") return false;
	const e = err as OctokitErrorShape;
	const msg = (e.message ?? "").toLowerCase();
	return e.status === 401 || msg.includes("bad credentials");
}

export function resourceFromError(err: unknown): Resource {
	if (err && typeof err === "object") {
		const e = err as OctokitErrorShape;
		const headers = e.response?.headers ?? {};
		const resource = headers["x-ratelimit-resource"] ?? headers["X-RateLimit-Resource"];
		return classifyResource(e.response?.url ?? "", resource);
	}
	return "core";
}

export function isTransientServerError(err: unknown): boolean {
	if (!err || typeof err !== "object") return false;
	const e = err as OctokitErrorShape;
	return e.status !== undefined && e.status >= 500 && e.status < 600;
}

/**
 * Compute how long to wait before retrying after a rate-limit error.
 * Order of preference:
 *   1. `Retry-After` header (secondary rate limit — given in seconds)
 *   2. `X-RateLimit-Reset` header (primary — given as epoch seconds)
 *   3. Exponential backoff (1s → 4s → 16s → 60s).
 */
export function retryDelayFromError(err: unknown, attempt: number): number {
	if (err && typeof err === "object") {
		const headers = (err as OctokitErrorShape).response?.headers ?? {};
		const retryAfter = headers["retry-after"] ?? headers["Retry-After"];
		if (retryAfter) {
			const n = Number(retryAfter);
			if (Number.isFinite(n) && n > 0) return Math.min(n * 1000 + 1000, 600_000);
		}
		const reset = headers["x-ratelimit-reset"] ?? headers["X-RateLimit-Reset"];
		if (reset) {
			const ms = Number(reset) * 1000 - Date.now() + 1000;
			if (ms > 0) return Math.min(ms, 600_000);
		}
	}
	return Math.min(60_000, 1000 * 4 ** attempt);
}
