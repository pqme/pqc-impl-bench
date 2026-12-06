import { type Keyword, KEYWORDS } from "../keywords.ts";
import type { SearchChunk, SearchWindow } from "../models/search.ts";

const SEARCH_QUERY_MAX_CHARS = 240;
const MAX_TERMS_PER_SEARCH = 6;

export type BaseChunk = { id: number; terms: string[]; baseQuery: string };

export interface WindowArgs {
	prState?: "merged" | "closed";
	noWindowing: boolean;
	since: string | null;
	until: string | null;
	fromYear: number;
	toYear: number;
}

function quoteTerm(term: string): string {
	return `"${term.replaceAll('"', '\\"')}"`;
}

function dateQualifier(window: SearchWindow, field: "merged" | "closed" = "merged"): string | null {
	if (window.start && window.end) return `${field}:${window.start}..${window.end}`;
	if (window.start) return `${field}:>=${window.start}`;
	if (window.end) return `${field}:<=${window.end}`;
	return null;
}

function makeBaseSearchQuery(terms: string[], prState: "merged" | "closed"): string {
	const parts = [
		"is:pr",
		...(prState === "merged" ? ["is:merged"] : []),
		"is:closed",
		"in:title,body,comments",
		`(${terms.map(quoteTerm).join(" OR ")})`,
	];
	return parts.join(" ");
}

function makeSearchQuery(baseQuery: string, window: SearchWindow): string {
	const parts = [baseQuery];
	const dates = dateQualifier(window, baseQuery.includes("is:merged") ? "merged" : "closed");
	if (dates) parts.push(dates);
	return parts.join(" ");
}

function maxDate(a: string, b: string | null): string {
	if (!b) return a;
	return a > b ? a : b;
}

function minDate(a: string, b: string | null): string {
	if (!b) return a;
	return a < b ? a : b;
}

function formatUtcDate(date: Date): string {
	const yyyy = date.getUTCFullYear();
	const mm = String(date.getUTCMonth() + 1).padStart(2, "0");
	const dd = String(date.getUTCDate()).padStart(2, "0");
	return `${yyyy}-${mm}-${dd}`;
}

function lastDayOfMonth(year: number, month: number): string {
	const date = new Date(Date.UTC(year, month, 0));
	return formatUtcDate(date);
}

function quarterWindows(window: SearchWindow): SearchWindow[] {
	if (!window.start || !window.end) return [];
	const year = window.start.slice(0, 4);
	const quarters = [
		[`${year}-01-01`, `${year}-03-31`],
		[`${year}-04-01`, `${year}-06-30`],
		[`${year}-07-01`, `${year}-09-30`],
		[`${year}-10-01`, `${year}-12-31`],
	] as const;
	return quarters
		.map(([start, end]) => ({
			start: maxDate(start, window.start),
			end: minDate(end, window.end),
			label: `${maxDate(start, window.start)}..${minDate(end, window.end)}`,
			level: "quarter" as const,
		}))
		.filter((w) => w.start <= w.end);
}

function monthWindows(window: SearchWindow): SearchWindow[] {
	if (!window.start || !window.end) return [];
	const year = window.start.slice(0, 4);
	const out: SearchWindow[] = [];
	for (let month = 1; month <= 12; month++) {
		const mm = String(month).padStart(2, "0");
		const start = maxDate(`${year}-${mm}-01`, window.start);
		const end = minDate(lastDayOfMonth(Number(year), month), window.end);
		if (start <= end) {
			out.push({ start, end, label: `${start}..${end}`, level: "month" });
		}
	}
	return out;
}

function dayWindows(window: SearchWindow): SearchWindow[] {
	if (!window.start || !window.end) return [];
	const out: SearchWindow[] = [];
	const endMs = Date.parse(`${window.end}T00:00:00Z`);
	let currentMs = Date.parse(`${window.start}T00:00:00Z`);

	while (currentMs <= endMs) {
		const date = formatUtcDate(new Date(currentMs));
		out.push({ start: date, end: date, label: date, level: "day" });
		currentMs += 24 * 60 * 60 * 1000;
	}

	return out;
}

export function chunkKeywordTerms(
	keywords: Keyword[] = KEYWORDS,
	prState: "merged" | "closed" = "merged",
): BaseChunk[] {
	const chunks: BaseChunk[] = [];
	let current: string[] = [];

	for (const keyword of keywords) {
		const next = [...current, keyword.term];
		if (
			current.length > 0 &&
			(next.length > MAX_TERMS_PER_SEARCH ||
				makeBaseSearchQuery(next, prState).length > SEARCH_QUERY_MAX_CHARS)
		) {
			chunks.push({
				id: chunks.length,
				terms: current,
				baseQuery: makeBaseSearchQuery(current, prState),
			});
			current = [keyword.term];
		} else {
			current = next;
		}
	}

	if (current.length > 0) {
		chunks.push({
			id: chunks.length,
			terms: current,
			baseQuery: makeBaseSearchQuery(current, prState),
		});
	}

	return chunks;
}

export function windowsForArgs(args: WindowArgs): SearchWindow[] {
	if (args.noWindowing) {
		return [{
			start: args.since,
			end: args.until,
			label: dateQualifier(
				{ start: args.since, end: args.until, label: "all", level: "all" },
				args.prState,
			) ??
				"all",
			level: "all",
		}];
	}

	const windows: SearchWindow[] = [];
	for (let year = args.fromYear; year <= args.toYear; year++) {
		const start = maxDate(`${year}-01-01`, args.since);
		const end = minDate(`${year}-12-31`, args.until);
		if (start && end && start > end) continue;
		windows.push({
			start,
			end,
			label: `${start ?? `${year}-01-01`}..${end ?? `${year}-12-31`}`,
			level: "year",
		});
	}
	return windows;
}

export function makeChunksForWindow(
	baseChunks: BaseChunk[],
	window: SearchWindow,
): SearchChunk[] {
	return baseChunks.map((chunk) => ({
		id: chunk.id,
		terms: chunk.terms,
		baseQuery: chunk.baseQuery,
		query: makeSearchQuery(chunk.baseQuery, window),
		cursor: null,
		done: false,
		total: null,
		window,
		warningLogged: false,
	}));
}

export function subdivideChunk(chunk: SearchChunk): SearchChunk[] {
	const windows = chunk.window.level === "year"
		? quarterWindows(chunk.window)
		: chunk.window.level === "quarter"
		? monthWindows(chunk.window)
		: chunk.window.level === "month"
		? dayWindows(chunk.window)
		: [];

	return windows.map((window) => ({
		id: chunk.id,
		terms: chunk.terms,
		baseQuery: chunk.baseQuery,
		query: makeSearchQuery(chunk.baseQuery, window),
		cursor: null,
		done: false,
		total: null,
		window,
		warningLogged: false,
	}));
}

export function buildGraphqlQuery(chunks: SearchChunk[], rich: boolean): string {
	const vars = chunks.map((_, i) => `$q${i}: String!, $cursor${i}: String`).join(", ");
	const richFields = rich
		? `
					labels(first: 25) { totalCount nodes { name } }
					comments(first: 20) {
						totalCount
						nodes { body createdAt author { login } }
					}
					reviews(first: 20) {
						totalCount
						nodes { body state submittedAt author { login } }
					}
					closingIssuesReferences(first: 10) {
						totalCount
						nodes {
							number
							title
							body
							url
							createdAt
							author { login }
							repository { nameWithOwner url }
						}
					}
		`
		: `
					labels(first: 25) { totalCount nodes { name } }
					comments(first: 1) { totalCount }
					reviews(first: 1) { totalCount }
					closingIssuesReferences(first: 3) {
						totalCount
						nodes {
							number
							title
							url
							repository { nameWithOwner url }
						}
					}
		`;
	const searches = chunks.map((_, i) => `
		s${i}: search(query: $q${i}, type: ISSUE, first: $pageSize, after: $cursor${i}) {
			issueCount
			nodes {
				... on PullRequest {
					__typename
					number
					title
					body
					url
					createdAt
					updatedAt
					closedAt
					mergedAt
					author { login }
					repository {
						nameWithOwner
						url
						owner { login }
						primaryLanguage { name }
						isArchived
						isFork
						stargazerCount
						forkCount
						pushedAt
						createdAt
						updatedAt
						licenseInfo { spdxId name }
					}
					baseRepository { nameWithOwner url }
					headRepository { nameWithOwner url }
					additions
					deletions
					changedFiles
					baseRefName
					baseRefOid
					headRefName
					headRefOid
					mergeCommit {
						oid
						parents(first: 2) { nodes { oid } }
					}
					mergedBy { login }
					commits(first: 1) { totalCount }
					${richFields}
				}
			}
			pageInfo { endCursor hasNextPage }
		}
	`).join("\n");

	return `
		query SearchPqc($pageSize: Int!, ${vars}) {
			${searches}
		}
	`;
}
