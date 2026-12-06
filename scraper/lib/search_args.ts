/** Search command options and validation. */
import { join, resolve } from "@std/path";
import { DATA_DIR } from "./paths.ts";

const DEFAULT_LIMIT = 100;
const DEFAULT_OUT_PATH = join(DATA_DIR, "pqc_candidates.jsonl");
const DEFAULT_START_YEAR = 2015;
const CURRENT_YEAR = new Date().getUTCFullYear();
const DEFAULT_SEARCHES_PER_REQUEST = 3;
const DEFAULT_SEARCH_PAGE_SIZE = 25;

interface CliArgs {
	prState: "merged" | "closed";
	keywordProfile: string;
	limit: number;
	out: string;
	statePath: string | null;
	sqlite: string | null;
	refreshSince: string | null;
	since: string | null;
	until: string | null;
	fromYear: number;
	toYear: number;
	noWindowing: boolean;
	rich: boolean;
	checkpointEvery: number;
	searchesPerRequest: number;
	searchPageSize: number;
	graphqlDelayMs: number;
}

export function parseArgs(argv: string[]): CliArgs {
	const args: CliArgs = {
		prState: "merged",
		keywordProfile: "all",
		limit: DEFAULT_LIMIT,
		out: DEFAULT_OUT_PATH,
		statePath: null,
		sqlite: null,
		refreshSince: null,
		since: null,
		until: null,
		fromYear: DEFAULT_START_YEAR,
		toYear: CURRENT_YEAR,
		noWindowing: false,
		rich: false,
		checkpointEvery: 5,
		searchesPerRequest: DEFAULT_SEARCHES_PER_REQUEST,
		searchPageSize: DEFAULT_SEARCH_PAGE_SIZE,
		graphqlDelayMs: 2000,
	};

	for (const arg of argv) {
		if (arg.startsWith("--pr-state=")) {
			const value = arg.slice("--pr-state=".length);
			if (value !== "merged" && value !== "closed") {
				throw new Error("--pr-state must be merged or closed.");
			}
			args.prState = value;
		} else if (arg.startsWith("--keyword-profile=")) {
			args.keywordProfile = arg.slice("--keyword-profile=".length);
		} else if (arg.startsWith("--limit=")) {
			args.limit = arg === "--limit=all" ? Infinity : Number(arg.slice("--limit=".length));
		} else if (arg.startsWith("--out=")) args.out = resolve(arg.slice("--out=".length));
		else if (arg.startsWith("--sqlite=")) args.sqlite = resolve(arg.slice("--sqlite=".length));
		else if (arg.startsWith("--refresh-since=")) {
			args.refreshSince = arg.slice("--refresh-since=".length);
		} else if (arg.startsWith("--state=")) args.statePath = resolve(arg.slice("--state=".length));
		else if (arg.startsWith("--since=")) args.since = arg.slice("--since=".length);
		else if (arg.startsWith("--until=")) args.until = arg.slice("--until=".length);
		else if (arg.startsWith("--from-year=")) {
			args.fromYear = Number(arg.slice("--from-year=".length));
		} else if (arg.startsWith("--to-year=")) {
			args.toYear = Number(arg.slice("--to-year=".length));
		} else if (arg.startsWith("--year=")) {
			const year = Number(arg.slice("--year=".length));
			args.fromYear = year;
			args.toYear = year;
		} else if (arg === "--no-windowing") args.noWindowing = true;
		else if (arg === "--rich") args.rich = true;
		else if (arg.startsWith("--checkpoint-every=")) {
			args.checkpointEvery = Number(arg.slice("--checkpoint-every=".length));
		} else if (arg.startsWith("--searches-per-request=")) {
			args.searchesPerRequest = Number(arg.slice("--searches-per-request=".length));
		} else if (arg.startsWith("--search-page-size=")) {
			args.searchPageSize = Number(arg.slice("--search-page-size=".length));
		} else if (arg.startsWith("--graphql-delay-ms=")) {
			args.graphqlDelayMs = Number(arg.slice("--graphql-delay-ms=".length));
		} else if (arg === "--help" || arg === "-h") {
			printHelp();
			Deno.exit(0);
		}
	}

	if (!["all", "nist-standard"].includes(args.keywordProfile)) {
		throw new Error("--keyword-profile must be all or nist-standard.");
	}
	if (args.limit !== Infinity && (!Number.isInteger(args.limit) || args.limit <= 0)) {
		throw new Error("--limit must be a positive integer or all.");
	}
	if (!Number.isInteger(args.fromYear) || !Number.isInteger(args.toYear)) {
		throw new Error("--from-year and --to-year must be integers.");
	}
	if (args.fromYear > args.toYear) {
		throw new Error("--from-year must be <= --to-year.");
	}
	if (!Number.isInteger(args.checkpointEvery) || args.checkpointEvery <= 0) {
		throw new Error("--checkpoint-every must be a positive integer.");
	}
	if (!Number.isInteger(args.searchesPerRequest) || args.searchesPerRequest <= 0) {
		throw new Error("--searches-per-request must be a positive integer.");
	}
	if (
		!Number.isInteger(args.searchPageSize) ||
		args.searchPageSize <= 0 ||
		args.searchPageSize > 100
	) {
		throw new Error("--search-page-size must be an integer from 1 to 100.");
	}
	if (!Number.isFinite(args.graphqlDelayMs) || args.graphqlDelayMs < 0) {
		throw new Error("--graphql-delay-ms must be a non-negative number.");
	}
	return args;
}

function printHelp(): void {
	console.log(`PQC PR search

Options:
  --pr-state=merged|closed
                        Default: merged. Closed includes merged and unmerged PRs;
                        date filters use closed: instead of merged:. Use a separate output.
  --keyword-profile=all|nist-standard
                        Keyword scope. Default: all. Use a separate output for each profile.
  --limit=N             Maximum unique PR rows (or all). Default: ${DEFAULT_LIMIT}
  --out=PATH            Output JSONL path. Default: ${DEFAULT_OUT_PATH}
  --state=PATH          Search resume state path. Default: <out>.state.json
  --sqlite=PATH         Keep rows and cursors in SQLite, avoiding RAM growth.
                        JSONL is exported on exit; SQLite is current during the run.
  --refresh-since=DATE  Revisit saved queries ending on/after DATE once per date value.
                        Use this to catch up after an old scrape, preserving existing rows.
  --since=YYYY-MM-DD    Merge/closure date on or after this date.
  --until=YYYY-MM-DD    Merge/closure date on or before this date.
  --from-year=YYYY      Start year for date-windowed search. Default: ${DEFAULT_START_YEAR}
  --to-year=YYYY        End year for date-windowed search. Default: ${CURRENT_YEAR}
  --year=YYYY           Search one year.
  --no-windowing        Use one open-ended search; may hit GitHub's 1000-result cap.
  --rich                Fetch comments, reviews, labels, and linked issue bodies during search.
                        Default is a cheaper metadata pass.
  --checkpoint-every=N  Write output and state every N GraphQL rounds. Default: 5.
  --searches-per-request=N
                        Max aliased searches per GraphQL request. Default: ${DEFAULT_SEARCHES_PER_REQUEST}.
  --search-page-size=N  Results per aliased search page, 1-100. Default: ${DEFAULT_SEARCH_PAGE_SIZE}.
  --graphql-delay-ms=N  Minimum wait between GraphQL requests. Default: 2000.
`);
}
