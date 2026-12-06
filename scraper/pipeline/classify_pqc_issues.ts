/**
 * Classify linked issues for PQC relevance.
 *
 * Reads PR rows from fetch_issues.ts output (each row has a complete
 * linkedIssues array with full bodies), runs evaluateIssue on every linked
 * issue, and writes one output row per PR with a pqc_relevant_issues array.
 *
 * No network I/O — pure compute. Re-run when keyword rules change without
 * re-fetching from GitHub.
 *
 * Run:
 *   deno task --config scraper/deno.json classify-pqc-issues
 *   deno run -A scraper/pipeline/classify_pqc_issues.ts \
 *     --in=data/pqc_candidates.with_fetched_issues.jsonl \
 *     --out=data/pqc_candidates_with_pqc_issues.jsonl \
 *     --write-rejects
 */

import { dirname, join, resolve } from "@std/path";
import { countJsonlObjects, readJsonlObjects } from "../lib/checkpoint.ts";
import { installTimestampedConsole } from "../lib/logging.ts";
import { DATA_DIR, ensureDir } from "../lib/paths.ts";
import { evaluateIssue, type IssueDecision } from "../lib/evaluate_issue.ts";
import type { CandidateRow, LinkedIssue, PqcRelevantIssue } from "../models/dataset.ts";

installTimestampedConsole();

const DEFAULT_IN_PATH = join(DATA_DIR, "pqc_candidates.with_fetched_issues.jsonl");
const DEFAULT_OUT_PATH = join(DATA_DIR, "pqc_candidates_with_pqc_issues.jsonl");
const DEFAULT_REJECTS_PATH = join(DATA_DIR, "pqc_candidates_with_pqc_issues_rejected.jsonl");
const DEFAULT_BODY_EXCERPT_CHARS = 500;

interface CliArgs {
	inPath: string;
	outPath: string;
	rejectsPath: string;
	allowGeneric: boolean;
	writeRejects: boolean;
	bodyExcerptChars: number;
	limit: number | null;
}

interface PqcClassifiedRow extends CandidateRow {
	pqcRelevantIssueCount: number;
	pqc_relevant_issues: PqcRelevantIssue[];
}

interface RejectedPqcRow extends PqcClassifiedRow {
	pqcRelevantIssueCount: 0;
	pqc_relevant_issues: [];
	rejected_linked_issues: Array<PqcRelevantIssue & { rejectReasons: string[] }>;
	rejectReasons: string[];
}

function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		inPath: DEFAULT_IN_PATH,
		outPath: DEFAULT_OUT_PATH,
		rejectsPath: DEFAULT_REJECTS_PATH,
		allowGeneric: false,
		writeRejects: false,
		bodyExcerptChars: DEFAULT_BODY_EXCERPT_CHARS,
		limit: null,
	};

	for (const arg of argv) {
		if (arg.startsWith("--in=")) args.inPath = resolve(arg.slice("--in=".length));
		else if (arg.startsWith("--out=")) args.outPath = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--rejects=")) {
			args.rejectsPath = resolve(arg.slice("--rejects=".length));
			args.writeRejects = true;
		} else if (arg === "--write-rejects") args.writeRejects = true;
		else if (arg === "--allow-generic") args.allowGeneric = true;
		else if (arg.startsWith("--body-excerpt-chars=")) {
			args.bodyExcerptChars = Number(arg.slice("--body-excerpt-chars=".length));
		} else if (arg.startsWith("--limit=")) {
			args.limit = Number(arg.slice("--limit=".length));
		} else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	if (!Number.isInteger(args.bodyExcerptChars) || args.bodyExcerptChars < 0) {
		throw new Error("--body-excerpt-chars must be a non-negative integer.");
	}
	if (args.limit !== null && (!Number.isInteger(args.limit) || args.limit < 0)) {
		throw new Error("--limit must be a non-negative integer.");
	}

	return args;
}

function printHelp(): void {
	console.log(`Classify linked issues for PQC relevance

Reads PR rows that already have a complete linkedIssues array (output of
fetch_issues.ts) and scores each issue using keyword rules. Writes one
output row per PR with a pqc_relevant_issues array. No network I/O.

Options:
  --in=PATH               Input JSONL from fetch_issues.ts. Default: ${DEFAULT_IN_PATH}
  --out=PATH              Output JSONL. Default: ${DEFAULT_OUT_PATH}
  --rejects=PATH          Also write PRs with no PQC-relevant linked issues.
                          Implies --write-rejects.
  --write-rejects         Write rejected PR rows to the default rejects path
                          (${DEFAULT_REJECTS_PATH}).
  --allow-generic         Accept issues whose only PQC evidence is a generic
                          keyword (e.g. "post-quantum"). Off by default.
  --body-excerpt-chars=N  Truncate each relevant issue's bodyExcerpt to N chars.
                          Default: ${DEFAULT_BODY_EXCERPT_CHARS}.
  --limit=N               Process at most N PR rows, useful for smoke tests.
`);
}

function buildRelevantIssue(
	row: CandidateRow,
	issue: LinkedIssue,
	decision: IssueDecision,
	bodyExcerptChars: number,
): PqcRelevantIssue {
	const body = issue.body ?? "";
	return {
		...issue,
		bodyExcerpt: body.slice(0, bodyExcerptChars),
		bodyChars: body.length,
		isCrossRepoLink: issue.repo !== row.repo,
		verifiedStrongMatches: decision.strong,
		verifiedGenericMatches: decision.generic,
	};
}

function buildClassifiedRow(
	row: CandidateRow,
	pqcRelevantIssues: PqcRelevantIssue[],
): PqcClassifiedRow {
	return {
		...row,
		pqcRelevantIssueCount: pqcRelevantIssues.length,
		pqc_relevant_issues: pqcRelevantIssues,
	};
}

function buildRejectedRow(
	row: PqcClassifiedRow,
	rejectedIssues: Array<PqcRelevantIssue & { rejectReasons: string[] }>,
): RejectedPqcRow {
	return {
		...row,
		pqcRelevantIssueCount: 0,
		pqc_relevant_issues: [],
		rejected_linked_issues: rejectedIssues,
		rejectReasons: [...new Set(rejectedIssues.flatMap((issue) => issue.rejectReasons))].sort(),
	};
}

async function writeAll(file: Deno.FsFile, bytes: Uint8Array): Promise<void> {
	let offset = 0;
	while (offset < bytes.length) {
		const written = await file.write(bytes.subarray(offset));
		if (written === 0) throw new Error("Failed to write JSONL bytes.");
		offset += written;
	}
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	const totalRows = await countJsonlObjects(args.inPath, args.limit);

	let prsRead = 0;
	let prsWithRelevantIssues = 0;
	let issuesConsidered = 0;
	let issuesKept = 0;
	let crossRepoKeptIssues = 0;
	let rejectsWritten = 0;
	const issueDedupe = new Set<string>();
	const reasonCounts = new Map<string, number>();

	console.log("=== Classify PQC linked issues ===");
	console.log(`Input:        ${args.inPath}`);
	console.log(`Output:       ${args.outPath}`);
	if (args.writeRejects) console.log(`Rejects:      ${args.rejectsPath}`);
	console.log(`Rows:         ${totalRows}`);

	await ensureDir(dirname(args.outPath));
	const encoder = new TextEncoder();
	const outFile = await Deno.open(args.outPath, { write: true, create: true, truncate: true });
	let rejectsFile: Deno.FsFile | null = null;
	if (args.writeRejects) {
		await ensureDir(dirname(args.rejectsPath));
		rejectsFile = await Deno.open(args.rejectsPath, {
			write: true,
			create: true,
			truncate: true,
		});
	}

	async function writeLine(file: Deno.FsFile, row: unknown): Promise<void> {
		await writeAll(file, encoder.encode(`${JSON.stringify(row)}\n`));
	}

	try {
		for await (const row of readJsonlObjects<CandidateRow>(args.inPath, args.limit)) {
			prsRead++;
			const label = `${row.repo}#${row.number}`;
			const linkedIssues: LinkedIssue[] = Array.isArray(row.linkedIssues) ? row.linkedIssues : [];

			if (row.issue_fetch_complete !== true) {
				// Tombstone: fetch failed or PR was unavailable. Preserve as-is with
				// empty classification — consistent with old combined-script behavior.
				await writeLine(outFile, buildClassifiedRow(row, []));
				continue;
			}

			const pqcRelevantIssues: PqcRelevantIssue[] = [];
			const rejectedIssues: Array<PqcRelevantIssue & { rejectReasons: string[] }> = [];

			for (const issue of linkedIssues) {
				issuesConsidered++;
				const decision = evaluateIssue(issue, args.allowGeneric);
				const issueRow = buildRelevantIssue(row, issue, decision, args.bodyExcerptChars);

				if (decision.keep) {
					pqcRelevantIssues.push(issueRow);
					issuesKept++;
					issueDedupe.add(`${issue.repo}#${issue.number}`);
					if (issueRow.isCrossRepoLink) crossRepoKeptIssues++;
				} else {
					for (const reason of decision.reasons) {
						reasonCounts.set(reason, (reasonCounts.get(reason) ?? 0) + 1);
					}
					rejectedIssues.push({ ...issueRow, rejectReasons: decision.reasons });
				}
			}

			const outputRow = buildClassifiedRow(row, pqcRelevantIssues);
			await writeLine(outFile, outputRow);

			if (pqcRelevantIssues.length > 0) {
				prsWithRelevantIssues++;
				console.log(
					`[${prsRead}/${totalRows}] ${label}: kept=${pqcRelevantIssues.length}/${linkedIssues.length}`,
				);
			} else if (args.writeRejects && rejectsFile) {
				await writeLine(rejectsFile, buildRejectedRow(outputRow, rejectedIssues));
				rejectsWritten++;
			}
		}
	} finally {
		outFile.close();
		rejectsFile?.close();
	}

	console.log("\nDone.");
	console.log(`PR rows read:             ${prsRead}`);
	console.log(`PRs with relevant issues: ${prsWithRelevantIssues}`);
	console.log(`Issues considered:        ${issuesConsidered}`);
	console.log(`Issues kept:              ${issuesKept}`);
	console.log(`Distinct kept issues:     ${issueDedupe.size}`);
	console.log(`Cross-repo kept issues:   ${crossRepoKeptIssues}`);
	if (args.writeRejects) console.log(`Rejects written:          ${rejectsWritten}`);
	if (reasonCounts.size > 0) {
		console.log("Reject reasons:");
		for (const [reason, count] of [...reasonCounts.entries()].sort()) {
			console.log(`  ${reason}: ${count}`);
		}
	}
	console.log(`Output:                   ${args.outPath}`);
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("classify_pqc_issues failed:", err);
		Deno.exit(1);
	}
}
