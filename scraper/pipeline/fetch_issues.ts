/**
 * Fetch all closing issues for each PR via paginated GitHub GraphQL.
 *
 * Reads PR rows from filter_linked_issues.ts output, paginates
 * closingIssuesReferences(first: 100) for each PR, and writes one row per PR
 * with a complete linkedIssues array including full issue bodies.
 *
 * This is the network-bound step. Run classify_pqc_issues.ts afterward to
 * filter for PQC-relevant issues without re-fetching from GitHub.
 *
 * Resumability: each row is durably appended to a sibling .partial.jsonl log
 * immediately after fetching. Re-running skips PRs already in the log or the
 * final output.
 *
 * Run:
 *   deno task --config scraper/deno.json fetch-issues -- --in=data/pqc_candidates.with_linked_issues.jsonl
 *   deno run -A scraper/pipeline/fetch_issues.ts \
 *     --in=data/pqc_candidates.with_linked_issues.jsonl \
 *     --out=data/pqc_candidates.with_fetched_issues.jsonl
 */

import { join, resolve } from "@std/path";
import {
	appendJsonlLine,
	countJsonlObjects,
	installInterruption,
	readJsonlObjects,
} from "../lib/checkpoint.ts";
import { describeRateState, paceGraphql, withRetry } from "../lib/github.ts";
import { installTimestampedConsole } from "../lib/logging.ts";
import { DATA_DIR } from "../lib/paths.ts";
import type { CandidateRow, LinkedIssue } from "../models/dataset.ts";

import { addDoneKeys, consolidateOutput, partialPathFor, rowKey } from "../lib/issue_store.ts";

installTimestampedConsole();

const DEFAULT_IN_PATH = join(DATA_DIR, "pqc_candidates.with_linked_issues.jsonl");
const DEFAULT_OUT_PATH = join(DATA_DIR, "pqc_candidates.with_fetched_issues.jsonl");
const PAGE_SIZE = 100;

interface CliArgs {
	inPath: string;
	outPath: string;
	limit: number | null;
}

interface PageInfo {
	hasNextPage: boolean;
	endCursor: string | null;
}

interface ClosingIssueNode {
	number: number;
	title: string;
	body: string | null;
	url: string;
	createdAt: string;
	author: { login: string } | null;
	repository: { nameWithOwner: string; url: string };
}

interface ClosingIssuesPage {
	totalCount: number;
	pageInfo: PageInfo;
	nodes: ClosingIssueNode[];
}

interface PullClosingIssuesResponse {
	repository: {
		pullRequest: {
			closingIssuesReferences: ClosingIssuesPage;
		} | null;
	} | null;
}

interface FetchedIssueRow extends CandidateRow {
	linkedIssues: LinkedIssue[];
	linkedIssueCount: number;
	fetchedLinkedIssueCount: number;
	issue_fetch_complete: boolean;
	issues_fetched_at: string;
	issue_fetch_error?: string;
}

function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		inPath: DEFAULT_IN_PATH,
		outPath: DEFAULT_OUT_PATH,
		limit: null,
	};

	for (const arg of argv) {
		if (arg.startsWith("--in=")) args.inPath = resolve(arg.slice("--in=".length));
		else if (arg.startsWith("--out=")) args.outPath = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--limit=")) args.limit = Number(arg.slice("--limit=".length));
		else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	if (args.limit !== null && (!Number.isInteger(args.limit) || args.limit < 0)) {
		throw new Error("--limit must be a non-negative integer.");
	}

	return args;
}

function printHelp(): void {
	console.log(`Fetch all linked closing issues for each PR

Paginates GitHub closingIssuesReferences and writes one row per PR with a
complete linkedIssues array (including full bodies). Run classify_pqc_issues.ts
on the output to score issues for PQC relevance without re-fetching.

Options:
  --in=PATH    Input JSONL from filter_linked_issues.ts. Default: ${DEFAULT_IN_PATH}
  --out=PATH   Output JSONL. Default: ${DEFAULT_OUT_PATH}
  --limit=N    Process at most N PR rows, useful for smoke tests.
`);
}

function splitRepo(repo: string): { owner: string; repoName: string } {
	const [owner, repoName] = repo.split("/");
	if (!owner || !repoName) throw new Error(`Invalid repo "${repo}". Expected "owner/name".`);
	return { owner, repoName };
}

function toLinkedIssue(node: ClosingIssueNode): LinkedIssue {
	return {
		repo: node.repository.nameWithOwner,
		repoUrl: node.repository.url,
		number: node.number,
		title: node.title,
		body: node.body ?? null,
		url: node.url,
		createdAt: node.createdAt,
		author: node.author?.login ?? null,
	};
}

function mergeIssueNodes(existing: LinkedIssue[], fresh: LinkedIssue[]): LinkedIssue[] {
	const seen = new Set<string>();
	const out: LinkedIssue[] = [];
	for (const issue of [...fresh, ...existing]) {
		const key = `${issue.repo}#${issue.number}`;
		if (seen.has(key)) continue;
		seen.add(key);
		out.push(issue);
	}
	return out;
}

function isMissingPrError(err: unknown): boolean {
	if (!err || typeof err !== "object") return false;
	const error = err as {
		status?: number;
		message?: string;
		errors?: Array<{ type?: string; path?: unknown[]; message?: string }>;
		response?: { errors?: Array<{ type?: string; path?: unknown[]; message?: string }> };
	};
	if (error.status === 404 || error.status === 410 || error.status === 451) return true;

	const graphQlErrors = [...(error.errors ?? []), ...(error.response?.errors ?? [])];
	return graphQlErrors.some((e) => {
		const message = (e.message ?? error.message ?? "").toLowerCase();
		const path = Array.isArray(e.path) ? e.path.join(".") : "";
		const isRepoOrPrPath = path === "repository" || path === "repository.pullRequest";
		return (
			e.type === "NOT_FOUND" ||
			message.includes("could not resolve to a repository") ||
			message.includes("could not resolve to a pullrequest") ||
			(isRepoOrPrPath && message.includes("could not resolve"))
		);
	});
}

function buildFetchedRow(
	row: CandidateRow,
	linkedIssues: LinkedIssue[],
	totalLinkedCount: number,
	fetchedAt: string,
	fetchError?: string,
): FetchedIssueRow {
	return {
		...row,
		linkedIssues,
		linkedIssueCount: totalLinkedCount,
		fetchedLinkedIssueCount: linkedIssues.length,
		issue_fetch_complete: fetchError === undefined,
		issues_fetched_at: fetchedAt,
		...(fetchError === undefined ? {} : { issue_fetch_error: fetchError }),
	};
}

async function fetchClosingIssuesPage(
	row: CandidateRow,
	cursor: string | null,
): Promise<ClosingIssuesPage> {
	const { owner, repoName } = splitRepo(row.repo);
	const query = `
		query PullClosingIssues($owner: String!, $repo: String!, $number: Int!, $cursor: String) {
			repository(owner: $owner, name: $repo) {
				pullRequest(number: $number) {
					closingIssuesReferences(first: ${PAGE_SIZE}, after: $cursor) {
						totalCount
						pageInfo { hasNextPage endCursor }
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
				}
			}
		}
	`;

	await paceGraphql();
	const response = await withRetry((client) =>
		client.graphql<PullClosingIssuesResponse>(query, {
			owner,
			repo: repoName,
			number: row.number,
			cursor,
		})
	);
	const page = response.repository?.pullRequest?.closingIssuesReferences;
	if (!page) {
		throw new Error(`GitHub GraphQL response did not include PR ${row.repo}#${row.number}.`);
	}
	return page;
}

async function fetchAllClosingIssues(row: CandidateRow): Promise<{
	issues: LinkedIssue[];
	totalCount: number;
}> {
	let cursor: string | null = null;
	let totalCount = 0;
	const issues: LinkedIssue[] = [];

	do {
		const page = await fetchClosingIssuesPage(row, cursor);
		totalCount = page.totalCount;
		issues.push(...page.nodes.map(toLinkedIssue));
		cursor = page.pageInfo.hasNextPage ? page.pageInfo.endCursor : null;
	} while (cursor !== null);

	// Keep any search-stage issues too (defensive — paginated fetch should be complete).
	return {
		issues: mergeIssueNodes(row.linkedIssues ?? [], issues),
		totalCount: Math.max(totalCount, row.linkedIssueCount ?? 0),
	};
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	const wasInterrupted = installInterruption();
	const totalRows = await countJsonlObjects(args.inPath, args.limit);
	const partialPath = partialPathFor(args.outPath);
	const doneKeys = new Set<string>();
	const finalDone = await addDoneKeys(args.outPath, doneKeys);
	const partialDone = await addDoneKeys(partialPath, doneKeys);

	let prsRead = 0;
	let prsFetched = 0;
	let prsFailed = 0;
	let prsReused = 0;
	let duplicatePrs = 0;
	let issuesFetched = 0;
	const seenPrs = new Set<string>();

	console.log("=== Fetch linked closing issues ===");
	console.log(`Input:        ${args.inPath}`);
	console.log(`Output:       ${args.outPath}`);
	console.log(`Partial log:  ${partialPath}`);
	console.log(`Rows:         ${totalRows}`);
	console.log(`Resumable from final=${finalDone} partial=${partialDone}`);

	let fatalErr: unknown = null;
	try {
		for await (const row of readJsonlObjects<CandidateRow>(args.inPath, args.limit)) {
			prsRead++;
			if (wasInterrupted()) {
				console.log(`Interrupted after ${prsRead - 1} of ${totalRows} input rows.`);
				break;
			}

			const key = rowKey(row);
			const label = `${row.repo}#${row.number}`;
			if (seenPrs.has(key)) {
				duplicatePrs++;
				continue;
			}
			seenPrs.add(key);

			if (doneKeys.has(key)) {
				prsReused++;
				console.log(`[${prsRead}/${totalRows}] reuse ${label}`);
				continue;
			}

			console.log(`[${prsRead}/${totalRows}] fetch issues for ${label}`);
			let fetched: { issues: LinkedIssue[]; totalCount: number };
			try {
				fetched = await fetchAllClosingIssues(row);
				prsFetched++;
			} catch (err) {
				if (isMissingPrError(err)) {
					prsFailed++;
					const status = (err as { status?: number }).status;
					const statusLabel = status === undefined ? "GraphQL NOT_FOUND" : `HTTP ${status}`;
					console.warn(`  ${label}: PR unavailable (${statusLabel}); writing tombstone`);
					const linkedIssues = row.linkedIssues ?? [];
					const tombstone = buildFetchedRow(
						row,
						linkedIssues,
						Math.max(row.linkedIssueCount ?? 0, linkedIssues.length),
						new Date().toISOString(),
						status === undefined ? "missing_pr" : `http_${status}`,
					);
					await appendJsonlLine(partialPath, tombstone);
					doneKeys.add(key);
					continue;
				}
				throw err;
			}

			issuesFetched += fetched.issues.length;
			const outputRow = buildFetchedRow(
				row,
				fetched.issues,
				fetched.totalCount,
				new Date().toISOString(),
			);
			await appendJsonlLine(partialPath, outputRow);
			doneKeys.add(key);
			console.log(
				`  fetched=${fetched.issues.length}/${fetched.totalCount}  ${describeRateState()}`,
			);
		}
	} catch (err) {
		fatalErr = err;
	}

	const consolidated = await consolidateOutput(args.outPath, args.inPath, args.limit);

	if (!wasInterrupted() && fatalErr === null) {
		try {
			await Deno.remove(partialPath);
		} catch {
			/* ignore — partial log may not exist if everything was reused */
		}
	}

	console.log("\nDone.");
	console.log(`PR rows read:      ${prsRead}`);
	console.log(`PRs fetched:       ${prsFetched}`);
	console.log(`PRs reused:        ${prsReused}`);
	console.log(`Duplicate PR rows: ${duplicatePrs}`);
	console.log(`PRs unavailable:   ${prsFailed}`);
	console.log(`Issues fetched:    ${issuesFetched}`);
	console.log(`Rows written:      ${consolidated.written}`);
	console.log(`Skipped for retry: ${consolidated.skipped}`);
	console.log(`Output:            ${args.outPath}`);
	if (wasInterrupted() || fatalErr !== null) {
		console.log(`Partial log retained at ${partialPath}; rerun to resume.`);
	}
	if (fatalErr !== null) throw fatalErr;
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("fetch_issues failed:", err);
		Deno.exit(1);
	}
}
