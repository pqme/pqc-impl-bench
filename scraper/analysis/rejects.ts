/** Summarize rejected linked issues without loading the dataset in memory. */
import { readJsonlObjects } from "../lib/checkpoint.ts";
import { inc, incMany, topEntries } from "./metrics.ts";
import type { RejectAnalytics, RejectedRow } from "./report_types.ts";

class RejectAccumulator {
	rows = 0;
	totalRejectedIssueLinks = 0;
	rejectReasonCounts = new Map<string, number>();
	rejectedIssueRepoCounts = new Map<string, number>();
	rejectedIssueStrongMatchCounts = new Map<string, number>();
	rejectedIssueGenericMatchCounts = new Map<string, number>();
	rejectedIssuesPerPrCounts = new Map<string, number>();

	add(row: RejectedRow): void {
		this.rows++;
		const issues = Array.isArray(row.rejected_linked_issues) ? row.rejected_linked_issues : [];
		this.totalRejectedIssueLinks += issues.length;
		inc(this.rejectedIssuesPerPrCounts, String(issues.length));
		incMany(this.rejectReasonCounts, row.rejectReasons);
		for (const issue of issues) {
			inc(this.rejectedIssueRepoCounts, issue.repo);
			incMany(this.rejectedIssueStrongMatchCounts, issue.verifiedStrongMatches);
			incMany(this.rejectedIssueGenericMatchCounts, issue.verifiedGenericMatches);
			incMany(this.rejectReasonCounts, issue.rejectReasons);
		}
	}

	toReport(path: string, top: number): RejectAnalytics {
		return {
			path,
			rows: this.rows,
			totalRejectedIssueLinks: this.totalRejectedIssueLinks,
			rejectReason: topEntries(this.rejectReasonCounts, top),
			rejectedIssueRepo: topEntries(this.rejectedIssueRepoCounts, top),
			rejectedIssueStrongMatch: topEntries(this.rejectedIssueStrongMatchCounts, top),
			rejectedIssueGenericMatch: topEntries(this.rejectedIssueGenericMatchCounts, top),
			rejectedIssuesPerPr: topEntries(this.rejectedIssuesPerPrCounts, top, this.rows),
		};
	}
}

export async function analyzeRejects(
	path: string | null,
	top: number,
): Promise<RejectAnalytics | null> {
	if (path === null) return null;
	const acc = new RejectAccumulator();
	for await (const row of readJsonlObjects<RejectedRow>(path)) acc.add(row);
	return acc.toReport(path, top);
}
