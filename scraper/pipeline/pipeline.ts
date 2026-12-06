/**
 * Full PQC pipeline:
 *   1. search_prs.ts            keyword search → candidates JSONL
 *   2. filter_linked_issues.ts  keep PRs that have linked closing issues
 *   3. fetch_issues.ts          paginate all closing issues, store full bodies
 *   4. classify_pqc_issues.ts   score fetched issues for PQC relevance (no network)
 *   5. enrich_patches.ts        fetch file patches via GitHub REST API
 *   6. filter_test_prs.ts       keep PRs whose patch touches test files
 *
 * Run:
 *   deno task --config scraper/deno.json pipeline -- --limit=200000 --from-year=2012 --to-year=2026
 *   deno run -A scraper/pipeline/pipeline.ts --limit=250 --since=2023-01-01
 */

import { join, resolve } from "@std/path";
import { installTimestampedConsole } from "../lib/logging.ts";
import { DATA_DIR } from "../lib/paths.ts";

installTimestampedConsole();

const DEFAULT_CANDIDATES_PATH = join(DATA_DIR, "pqc_candidates.jsonl");
const DEFAULT_LINKED_ISSUES_PATH = join(DATA_DIR, "pqc_candidates.with_linked_issues.jsonl");
const DEFAULT_FETCHED_ISSUES_PATH = join(DATA_DIR, "pqc_candidates.with_fetched_issues.jsonl");
const DEFAULT_PQC_ISSUES_PATH = join(DATA_DIR, "pqc_candidates_with_pqc_issues.jsonl");
const DEFAULT_PQC_ISSUES_REJECTS_PATH = join(
	DATA_DIR,
	"pqc_candidates_with_pqc_issues_rejected.jsonl",
);
const DEFAULT_ENRICHED_PATH = join(
	DATA_DIR,
	"pqc_candidates_with_pqc_issues_and_patches.jsonl",
);
const DEFAULT_WITH_TESTS_PATH = join(
	DATA_DIR,
	"pqc_candidates_with_pqc_issues_and_patches.with_tests.jsonl",
);
const DEFAULT_WITHOUT_TESTS_PATH = join(
	DATA_DIR,
	"pqc_candidates_with_pqc_issues_and_patches.without_tests.jsonl",
);

interface CliArgs {
	// search
	limit: number;
	since: string | null;
	until: string | null;
	fromYear: number | null;
	toYear: number | null;
	year: number | null;
	noWindowing: boolean;
	richSearch: boolean;
	graphqlDelayMs: number;
	searchesPerRequest: number | null;
	searchPageSize: number | null;
	// paths
	candidatesOut: string;
	linkedIssuesOut: string;
	fetchedIssuesOut: string;
	pqcIssuesOut: string;
	pqcIssuesRejectsOut: string;
	enrichedOut: string;
	withTestsOut: string;
	withoutTestsOut: string;
	// issue fetch / classify
	allowGeneric: boolean;
	writeRejects: boolean;
	// enrich
	restDelayMs: number;
	forceEnrich: boolean;
	keepRaw: boolean;
	enrichLimit: number | null;
	// skip flags
	skipSearch: boolean;
	skipLinkedIssues: boolean;
	skipFetchIssues: boolean;
	skipClassifyIssues: boolean;
	skipEnrich: boolean;
	skipTestFilter: boolean;
}

function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		limit: 100,
		since: null,
		until: null,
		fromYear: null,
		toYear: null,
		year: null,
		noWindowing: false,
		richSearch: false,
		graphqlDelayMs: 2000,
		searchesPerRequest: null,
		searchPageSize: null,
		candidatesOut: DEFAULT_CANDIDATES_PATH,
		linkedIssuesOut: DEFAULT_LINKED_ISSUES_PATH,
		fetchedIssuesOut: DEFAULT_FETCHED_ISSUES_PATH,
		pqcIssuesOut: DEFAULT_PQC_ISSUES_PATH,
		pqcIssuesRejectsOut: DEFAULT_PQC_ISSUES_REJECTS_PATH,
		enrichedOut: DEFAULT_ENRICHED_PATH,
		withTestsOut: DEFAULT_WITH_TESTS_PATH,
		withoutTestsOut: DEFAULT_WITHOUT_TESTS_PATH,
		allowGeneric: false,
		writeRejects: false,
		restDelayMs: 750,
		forceEnrich: false,
		keepRaw: true,
		enrichLimit: null,
		skipSearch: false,
		skipLinkedIssues: false,
		skipFetchIssues: false,
		skipClassifyIssues: false,
		skipEnrich: false,
		skipTestFilter: false,
	};

	for (const arg of argv) {
		if (arg.startsWith("--limit=")) args.limit = Number(arg.slice("--limit=".length));
		else if (arg.startsWith("--since=")) args.since = arg.slice("--since=".length);
		else if (arg.startsWith("--until=")) args.until = arg.slice("--until=".length);
		else if (arg.startsWith("--from-year=")) {
			args.fromYear = Number(arg.slice("--from-year=".length));
		} else if (arg.startsWith("--to-year=")) {
			args.toYear = Number(arg.slice("--to-year=".length));
		} else if (arg.startsWith("--year=")) {
			args.year = Number(arg.slice("--year=".length));
		} else if (arg.startsWith("--candidates-out=")) {
			args.candidatesOut = resolve(arg.slice("--candidates-out=".length));
		} else if (arg.startsWith("--linked-issues-out=")) {
			args.linkedIssuesOut = resolve(arg.slice("--linked-issues-out=".length));
		} else if (arg.startsWith("--fetched-issues-out=")) {
			args.fetchedIssuesOut = resolve(arg.slice("--fetched-issues-out=".length));
		} else if (arg.startsWith("--pqc-issues-out=")) {
			args.pqcIssuesOut = resolve(arg.slice("--pqc-issues-out=".length));
		} else if (arg.startsWith("--pqc-issues-rejects-out=")) {
			args.pqcIssuesRejectsOut = resolve(arg.slice("--pqc-issues-rejects-out=".length));
		} else if (arg.startsWith("--out=")) {
			args.enrichedOut = resolve(arg.slice("--out=".length));
		} else if (arg.startsWith("--with-tests-out=")) {
			args.withTestsOut = resolve(arg.slice("--with-tests-out=".length));
		} else if (arg.startsWith("--without-tests-out=")) {
			args.withoutTestsOut = resolve(arg.slice("--without-tests-out=".length));
		} else if (arg.startsWith("--enrich-limit=")) {
			args.enrichLimit = Number(arg.slice("--enrich-limit=".length));
		} else if (arg.startsWith("--graphql-delay-ms=")) {
			args.graphqlDelayMs = Number(arg.slice("--graphql-delay-ms=".length));
		} else if (arg.startsWith("--rest-delay-ms=")) {
			args.restDelayMs = Number(arg.slice("--rest-delay-ms=".length));
		} else if (arg.startsWith("--searches-per-request=")) {
			args.searchesPerRequest = Number(arg.slice("--searches-per-request=".length));
		} else if (arg.startsWith("--search-page-size=")) {
			args.searchPageSize = Number(arg.slice("--search-page-size=".length));
		} else if (arg === "--no-windowing") args.noWindowing = true;
		else if (arg === "--rich-search") args.richSearch = true;
		else if (arg === "--allow-generic") args.allowGeneric = true;
		else if (arg === "--write-rejects") args.writeRejects = true;
		else if (arg === "--force-enrich") args.forceEnrich = true;
		else if (arg === "--no-keep-raw") args.keepRaw = false;
		else if (arg === "--skip-search") args.skipSearch = true;
		else if (arg === "--skip-linked-issues") args.skipLinkedIssues = true;
		else if (arg === "--skip-fetch-issues") args.skipFetchIssues = true;
		else if (arg === "--skip-classify-issues") args.skipClassifyIssues = true;
		else if (arg === "--skip-pqc-issues") {
			args.skipFetchIssues = true;
			args.skipClassifyIssues = true;
		} else if (arg === "--skip-enrich") args.skipEnrich = true;
		else if (arg === "--skip-test-filter") args.skipTestFilter = true;
		else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	if (!Number.isInteger(args.limit) || args.limit <= 0) {
		throw new Error("--limit must be a positive integer.");
	}
	if (!Number.isFinite(args.graphqlDelayMs) || args.graphqlDelayMs < 0) {
		throw new Error("--graphql-delay-ms must be a non-negative number.");
	}
	if (!Number.isFinite(args.restDelayMs) || args.restDelayMs < 0) {
		throw new Error("--rest-delay-ms must be a non-negative number.");
	}
	if (args.enrichLimit !== null && (!Number.isInteger(args.enrichLimit) || args.enrichLimit <= 0)) {
		throw new Error("--enrich-limit must be a positive integer.");
	}
	if (
		args.searchesPerRequest !== null &&
		(!Number.isInteger(args.searchesPerRequest) || args.searchesPerRequest <= 0)
	) {
		throw new Error("--searches-per-request must be a positive integer.");
	}
	if (
		args.searchPageSize !== null &&
		(!Number.isInteger(args.searchPageSize) || args.searchPageSize <= 0 ||
			args.searchPageSize > 100)
	) {
		throw new Error("--search-page-size must be an integer from 1 to 100.");
	}

	return args;
}

function printHelp(): void {
	console.log(`PQC full pipeline

Steps:
  1. search_prs.ts            keyword search → candidates
  2. filter_linked_issues.ts  keep PRs with linked closing issues
  3. fetch_issues.ts          paginate all closing issues, store full bodies
  4. classify_pqc_issues.ts   score fetched issues for PQC relevance (no network)
  5. enrich_patches.ts        fetch file patches via GitHub REST API
  6. filter_test_prs.ts       keep PRs that touch test files

Search options:
  --limit=N                  Candidate search limit. Default: 100.
  --since=YYYY-MM-DD         Only PRs merged on or after this date.
  --until=YYYY-MM-DD         Only PRs merged on or before this date.
  --from-year=YYYY           Start year for date-windowed search.
  --to-year=YYYY             End year for date-windowed search.
  --year=YYYY                Search a single year.
  --no-windowing             Use one open-ended search (may hit GitHub's 1000-result cap).
  --rich-search              Fetch comments/reviews/labels during search.
  --graphql-delay-ms=N       Minimum wait between GraphQL requests. Default: 2000.
  --searches-per-request=N   Max aliased searches per GraphQL request.
  --search-page-size=N       Results per aliased search page, 1-100.

Path options:
  --candidates-out=PATH          Search output.          Default: ${DEFAULT_CANDIDATES_PATH}
  --linked-issues-out=PATH       After step 2.           Default: ${DEFAULT_LINKED_ISSUES_PATH}
  --fetched-issues-out=PATH      After step 3.           Default: ${DEFAULT_FETCHED_ISSUES_PATH}
  --pqc-issues-out=PATH          After step 4.           Default: ${DEFAULT_PQC_ISSUES_PATH}
  --pqc-issues-rejects-out=PATH  Rejects from step 4.   Default: ${DEFAULT_PQC_ISSUES_REJECTS_PATH}
  --out=PATH                     After step 5.           Default: ${DEFAULT_ENRICHED_PATH}
  --with-tests-out=PATH          Final output.           Default: ${DEFAULT_WITH_TESTS_PATH}
  --without-tests-out=PATH       Dropped rows.           Default: ${DEFAULT_WITHOUT_TESTS_PATH}

Issue fetch/classify options:
  --allow-generic            Keep generic-only PQC issue matches.
  --write-rejects            Write PRs with no PQC-relevant issues to rejects file.

Enrich options:
  --rest-delay-ms=N          Minimum wait between REST requests. Default: 750.
  --enrich-limit=N           Enrich at most N rows.
  --force-enrich             Re-fetch patches even if already present.
  --no-keep-raw              Do not store rawPullFiles in enriched rows.

Skip flags (resume at a later step):
  --skip-search              Reuse --candidates-out and continue.
  --skip-linked-issues       Reuse --linked-issues-out and continue.
  --skip-fetch-issues        Reuse --fetched-issues-out and continue.
  --skip-classify-issues     Reuse --pqc-issues-out and continue.
  --skip-pqc-issues          Alias for --skip-fetch-issues --skip-classify-issues.
  --skip-enrich              Stop after writing --pqc-issues-out.
  --skip-test-filter         Stop after enrichment, skip the test-patch filter.
`);
}

async function runStep(name: string, args: string[]): Promise<void> {
	console.log(`\n=== ${name} ===`);
	console.log(args.join(" "));

	const command = new Deno.Command(Deno.execPath(), {
		args,
		stdout: "inherit",
		stderr: "inherit",
		stdin: "inherit",
	});
	const status = await command.output();
	if (!status.success) {
		throw new Error(`${name} failed with exit code ${status.code}`);
	}
}

async function main(): Promise<void> {
	const args = parseArgs(Deno.args);

	console.log("=== PQC full pipeline ===");
	console.log(`Candidates:      ${args.candidatesOut}`);
	console.log(`Linked issues:   ${args.linkedIssuesOut}`);
	console.log(`Fetched issues:  ${args.fetchedIssuesOut}`);
	console.log(`PQC issues:      ${args.pqcIssuesOut}`);
	if (args.writeRejects) console.log(`Rejects:         ${args.pqcIssuesRejectsOut}`);
	console.log(`Enriched:        ${args.enrichedOut}`);
	console.log(`With tests:      ${args.withTestsOut}`);

	if (!args.skipSearch) {
		const searchArgs = [
			"run",
			"-A",
			"scraper/pipeline/search_prs.ts",
			`--limit=${args.limit}`,
			`--out=${args.candidatesOut}`,
			`--graphql-delay-ms=${args.graphqlDelayMs}`,
		];
		if (args.since) searchArgs.push(`--since=${args.since}`);
		if (args.until) searchArgs.push(`--until=${args.until}`);
		if (args.fromYear !== null) searchArgs.push(`--from-year=${args.fromYear}`);
		if (args.toYear !== null) searchArgs.push(`--to-year=${args.toYear}`);
		if (args.year !== null) searchArgs.push(`--year=${args.year}`);
		if (args.noWindowing) searchArgs.push("--no-windowing");
		if (args.richSearch) searchArgs.push("--rich");
		if (args.searchesPerRequest !== null) {
			searchArgs.push(`--searches-per-request=${args.searchesPerRequest}`);
		}
		if (args.searchPageSize !== null) {
			searchArgs.push(`--search-page-size=${args.searchPageSize}`);
		}
		await runStep("search PRs", searchArgs);
	}

	if (!args.skipLinkedIssues) {
		await runStep("filter linked issues", [
			"run",
			"-A",
			"scraper/pipeline/filter_linked_issues.ts",
			`--in=${args.candidatesOut}`,
			`--out=${args.linkedIssuesOut}`,
		]);
	}

	if (!args.skipFetchIssues) {
		const fetchArgs = [
			"run",
			"-A",
			"scraper/pipeline/fetch_issues.ts",
			`--in=${args.linkedIssuesOut}`,
			`--out=${args.fetchedIssuesOut}`,
		];
		if (args.enrichLimit !== null) fetchArgs.push(`--limit=${args.enrichLimit}`);
		await runStep("fetch linked issues", fetchArgs);
	}

	if (!args.skipClassifyIssues) {
		const classifyArgs = [
			"run",
			"-A",
			"scraper/pipeline/classify_pqc_issues.ts",
			`--in=${args.fetchedIssuesOut}`,
			`--out=${args.pqcIssuesOut}`,
		];
		if (args.enrichLimit !== null) classifyArgs.push(`--limit=${args.enrichLimit}`);
		if (args.allowGeneric) classifyArgs.push("--allow-generic");
		if (args.writeRejects) classifyArgs.push(`--rejects=${args.pqcIssuesRejectsOut}`);
		await runStep("classify PQC issues", classifyArgs);
	}

	if (!args.skipEnrich) {
		const enrichArgs = [
			"run",
			"-A",
			"scraper/pipeline/enrich_patches.ts",
			`--in=${args.pqcIssuesOut}`,
			`--out=${args.enrichedOut}`,
			`--rest-delay-ms=${args.restDelayMs}`,
		];
		if (args.enrichLimit !== null) enrichArgs.push(`--limit=${args.enrichLimit}`);
		if (args.forceEnrich) enrichArgs.push("--force");
		if (args.keepRaw) enrichArgs.push("--keep-raw");
		await runStep("enrich patches", enrichArgs);

		if (!args.skipTestFilter) {
			const testArgs = [
				"run",
				"-A",
				"scraper/pipeline/filter_test_prs.ts",
				`--in=${args.enrichedOut}`,
				`--out=${args.withTestsOut}`,
				`--without-out=${args.withoutTestsOut}`,
			];
			await runStep("filter PRs with test changes", testArgs);
		}
	}

	console.log("\nPipeline complete.");
}

if (import.meta.main) {
	try {
		await main();
		Deno.exit(0);
	} catch (err) {
		console.error("pipeline failed:", err);
		Deno.exit(1);
	}
}
