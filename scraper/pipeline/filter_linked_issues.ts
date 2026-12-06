/**
 * Split any pipeline JSONL into rows with and without linked closing issues.
 *
 * This is useful when you want analytics or downstream evaluation only over
 * PRs where GitHub exposed at least one issue the PR closes/fixes/resolves.
 *
 * Run:
 *   deno task --config scraper/deno.json linked-issues -- --in=data/v7/pqc_candidates_long.jsonl
 */

import { join, resolve } from "@std/path";
import { AtomicJsonlWriter, readJsonlObjects } from "../lib/checkpoint.ts";
import { installTimestampedConsole } from "../lib/logging.ts";
import { DATA_DIR } from "../lib/paths.ts";
import type { CandidateRow } from "../models/dataset.ts";

installTimestampedConsole();

const DEFAULT_IN_PATH = join(DATA_DIR, "pqc_candidates_long.jsonl");

interface CliArgs {
	inPath: string;
	outPath: string | null;
	withoutOutPath: string | null;
}

function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		inPath: DEFAULT_IN_PATH,
		outPath: null,
		withoutOutPath: null,
	};

	for (const arg of argv) {
		if (arg.startsWith("--in=")) args.inPath = resolve(arg.slice("--in=".length));
		else if (arg.startsWith("--out=")) args.outPath = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--without-out=")) {
			args.withoutOutPath = resolve(arg.slice("--without-out=".length));
		} else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	return args;
}

function printHelp(): void {
	console.log(`Filter rows with linked issues

Options:
  --in=PATH           Input JSONL. Default: ${DEFAULT_IN_PATH}
  --out=PATH          Rows with linkedIssues. Default: <input>.with_linked_issues.jsonl
  --without-out=PATH  Optional output for rows without linkedIssues.
`);
}

function defaultOutPath(inPath: string): string {
	return `${inPath.replace(/\.jsonl$/i, "")}.with_linked_issues.jsonl`;
}

function hasLinkedIssue(row: CandidateRow): boolean {
	return Array.isArray(row.linkedIssues) && row.linkedIssues.length > 0;
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	const outPath = args.outPath ?? defaultOutPath(args.inPath);
	const withLinked = await AtomicJsonlWriter.create<CandidateRow>(outPath);
	const withoutLinked = args.withoutOutPath
		? await AtomicJsonlWriter.create<CandidateRow>(args.withoutOutPath)
		: null;

	let rows = 0;
	let kept = 0;
	let dropped = 0;

	try {
		for await (const row of readJsonlObjects<CandidateRow>(args.inPath)) {
			rows++;
			if (hasLinkedIssue(row)) {
				await withLinked.write(row);
				kept++;
			} else {
				if (withoutLinked) await withoutLinked.write(row);
				dropped++;
			}
		}

		await withLinked.commit();
		if (withoutLinked) await withoutLinked.commit();
	} catch (err) {
		withLinked.close();
		withoutLinked?.close();
		throw err;
	}

	console.log("=== Linked issue split ===");
	console.log(`Input:        ${args.inPath}`);
	console.log(`With issues:  ${outPath}`);
	if (args.withoutOutPath) console.log(`Without:      ${args.withoutOutPath}`);
	console.log(`Rows read:    ${rows}`);
	console.log(`With issues:  ${kept}`);
	console.log(`Without:      ${dropped}`);
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("filter_linked_issues failed:", err);
		Deno.exit(1);
	}
}
