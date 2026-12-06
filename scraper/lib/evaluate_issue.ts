import { GENERIC_KEYWORDS, matchedKeywordsIn, STRONG_KEYWORDS } from "../keywords.ts";
import type { LinkedIssue } from "../models/dataset.ts";

export interface IssueDecision {
	keep: boolean;
	strong: string[];
	generic: string[];
	reasons: string[];
}

function buildHaystack(issue: LinkedIssue): string {
	return [issue.repo, issue.title, issue.body]
		.filter((value): value is string => typeof value === "string" && value.length > 0)
		.join("\n");
}

export function evaluateIssue(issue: LinkedIssue, allowGeneric: boolean): IssueDecision {
	const text = buildHaystack(issue);
	const strong = matchedKeywordsIn(text, STRONG_KEYWORDS).map((k) => k.term);
	const generic = matchedKeywordsIn(text, GENERIC_KEYWORDS).map((k) => k.term);
	const reasons: string[] = [];
	if (strong.length === 0) {
		if (allowGeneric && generic.length > 0) {
			// Accept generic-only — caller asked.
		} else {
			reasons.push(generic.length > 0 ? "generic_only" : "no_pqc_match");
		}
	}
	return { keep: reasons.length === 0, strong, generic, reasons };
}
