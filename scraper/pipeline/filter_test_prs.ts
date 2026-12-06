/**
 * Filter a PR JSONL dataset to rows that include test changes.
 *
 * A row is kept if any of these test signals are present:
 *   - hasTests === true
 *   - testFileCount > 0
 *   - non-empty test_patch
 *   - benchmarkSignals contains "has_test_changes"
 *   - any file has is_test_file === true
 *
 * Run:
 *   deno task --config scraper/deno.json filter-test-prs -- \
 *     --in=data/v7/pqc_candidates_long_with_pqc_issues_and_patches.jsonl
 */

import { resolve } from "@std/path";
import { AtomicJsonlWriter, readJsonlObjects } from "../lib/checkpoint.ts";
import { installTimestampedConsole } from "../lib/logging.ts";
import type { CandidateRow } from "../models/dataset.ts";

installTimestampedConsole();

const DEFAULT_IN_PATH = "data/v7/pqc_candidates_long_with_pqc_issues_and_patches.jsonl";

interface CliArgs {
	inPath: string;
	outPath: string | null;
	withoutOutPath: string | null;
}

function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		inPath: resolve(DEFAULT_IN_PATH),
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
	console.log(`Filter PR rows with test changes

Options:
  --in=PATH           Input JSONL. Default: ${DEFAULT_IN_PATH}
  --out=PATH          Output JSONL. Default: <input>.with_tests.jsonl
  --without-out=PATH  Optional output for rows without test changes.
`);
}

function defaultOutPath(inPath: string): string {
	return `${inPath.replace(/\.jsonl$/i, "")}.with_tests.jsonl`;
}

function hasTestChanges(row: CandidateRow): boolean {
	if (row.hasTests === true) return true;
	if (Number(row.testFileCount ?? 0) > 0) return true;
	if (typeof row.test_patch === "string" && row.test_patch.length > 0) return true;
	if (
		Array.isArray(row.benchmarkSignals) &&
		row.benchmarkSignals.includes("has_test_changes")
	) {
		return true;
	}
	if (Array.isArray(row.files) && row.files.some((file) => file.is_test_file === true)) {
		return true;
	}
	return false;
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);
	const outPath = args.outPath ?? defaultOutPath(args.inPath);
	const withTests = await AtomicJsonlWriter.create<CandidateRow>(outPath);
	const withoutTests = args.withoutOutPath
		? await AtomicJsonlWriter.create<CandidateRow>(args.withoutOutPath)
		: null;

	let rows = 0;
	let kept = 0;
	let dropped = 0;

	try {
		for await (const row of readJsonlObjects<CandidateRow>(args.inPath)) {
			rows++;
			if (hasTestChanges(row)) {
				await withTests.write(row);
				kept++;
			} else {
				if (withoutTests) await withoutTests.write(row);
				dropped++;
			}
		}

		await withTests.commit();
		if (withoutTests) await withoutTests.commit();
	} catch (err) {
		withTests.close();
		withoutTests?.close();
		throw err;
	}

	console.log("=== PR test-change split ===");
	console.log(`Input:        ${args.inPath}`);
	console.log(`With tests:   ${outPath}`);
	if (args.withoutOutPath) console.log(`Without:      ${args.withoutOutPath}`);
	console.log(`Rows read:    ${rows}`);
	console.log(`With tests:   ${kept}`);
	console.log(`Without:      ${dropped}`);
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("filter_test_prs failed:", err);
		Deno.exit(1);
	}
}
