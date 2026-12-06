/**
 * Stream analytics for the linked-issue PQC dataset produced by pipeline.ts.
 *
 * Run:
 *   deno task --config scraper/deno.json analytics -- \
 *     --in=data/v7/pqc_candidates_long_with_pqc_issues_and_patches.jsonl \
 *     --rejects=data/v7/pqc_candidates_long_with_pqc_issues_rejected.jsonl
 */

import { dirname, resolve } from "@std/path";
import { readJsonlObjects } from "../lib/checkpoint.ts";
import { installTimestampedConsole } from "../lib/logging.ts";
import { ensureDir } from "../lib/paths.ts";
import type { CandidateRow } from "../models/dataset.ts";

import { IssueFileAccumulator } from "./issue_accumulator.ts";
import { analyzeRejects } from "./rejects.ts";

installTimestampedConsole();

const DEFAULT_IN_PATH = "data/v7/pqc_candidates_long_with_pqc_issues_and_patches.jsonl";
const DEFAULT_TOP = 25;

interface CliArgs {
	inPath: string;
	rejectsPath: string | null;
	outPath: string | null;
	top: number;
}

function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		inPath: resolve(DEFAULT_IN_PATH),
		rejectsPath: null,
		outPath: null,
		top: DEFAULT_TOP,
	};

	for (const arg of argv) {
		if (arg.startsWith("--in=")) args.inPath = resolve(arg.slice("--in=".length));
		else if (arg.startsWith("--rejects=")) {
			args.rejectsPath = resolve(arg.slice("--rejects=".length));
		} else if (arg.startsWith("--out=")) args.outPath = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--top=")) args.top = Number(arg.slice("--top=".length));
		else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		} else if (!arg.startsWith("--")) {
			args.inPath = resolve(arg);
		}
	}

	if (!Number.isInteger(args.top) || args.top <= 0) {
		throw new Error("--top must be a positive integer.");
	}
	return args;
}

function printHelp(): void {
	console.log(`PQC linked-issue dataset analytics

Usage:
  deno task --config scraper/deno.json analytics -- --in=${DEFAULT_IN_PATH}
  deno run -A scraper/analysis/analyze.ts \\
    --in=data/v7/pqc_candidates_long_with_pqc_issues_and_patches.jsonl \\
    --rejects=data/v7/pqc_candidates_long_with_pqc_issues_rejected.jsonl

Options:
  --in=PATH       Input JSONL from pipeline.ts.
                  Default: ${DEFAULT_IN_PATH}
  --rejects=PATH  Optional rejects JSONL from --write-rejects.
  --out=PATH      Output JSON report. Default: <input>.analytics.json
  --top=N         Number of top counter entries to retain. Default: ${DEFAULT_TOP}.
`);
}

async function writeJsonAtomic(path: string, value: unknown): Promise<void> {
	await ensureDir(dirname(path));
	const tmp = `${path}.tmp`;
	await Deno.writeTextFile(tmp, `${JSON.stringify(value, null, 2)}\n`);
	await Deno.rename(tmp, path);
}

function defaultOutPath(args: CliArgs): string {
	return args.outPath ?? `${args.inPath}.analytics.json`;
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	const stat = await Deno.stat(args.inPath);
	const acc = new IssueFileAccumulator();

	console.log(`Analyzing PQC issue dataset: ${args.inPath}`);
	for await (const row of readJsonlObjects<CandidateRow>(args.inPath)) acc.add(row);

	const rejects = await analyzeRejects(args.rejectsPath, args.top);
	const report = acc.toReport(args.inPath, stat, args.top, rejects);
	const outPath = defaultOutPath(args);
	await writeJsonAtomic(outPath, report);

	console.log(
		`  rows=${report.rows.total} unique_prs=${report.rows.uniquePrs} ` +
			`linked_issue_links=${report.pqcIssueFetch.totalLinkedIssueLinks} ` +
			`relevant_issue_links=${report.pqcIssueFetch.totalRelevantIssueLinks}`,
	);
	console.log(`Wrote PQC issue analytics report: ${outPath}`);
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("analyze failed:", err);
		Deno.exit(1);
	}
}
