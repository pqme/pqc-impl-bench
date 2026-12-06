/** Analytics output schema and rejected input records. */
import type { CandidateRow, PqcRelevantIssue } from "../models/dataset.ts";

export interface CounterEntry {
	key: string;
	count: number;
	percent: number;
}

export interface NumericSummary {
	count: number;
	sum: number;
	min: number | null;
	max: number | null;
	mean: number | null;
}

export interface LanguageTotalsEntry {
	language: string;
	prs: number;
	files: number;
	additions: number;
	deletions: number;
	changedLines: number;
	meanFilesPerPr: number | null;
	meanChangedLinesPerPr: number | null;
	meanChangedLinesPerFile: number | null;
	filePercent: number;
	changedLinePercent: number;
}

export interface IssueAnalyticsReport {
	generatedAt: string;
	source: {
		input: string;
		rejects: string | null;
		top: number;
	};
	file: {
		path: string;
		fileName: string;
		sizeBytes: number;
		modifiedAt: string | null;
	};
	rows: {
		total: number;
		uniquePrs: number;
		duplicatePrRows: number;
		uniqueRepos: number;
		uniqueRepoOwners: number;
	};
	repoStars: {
		threshold: number;
		rowsWithStars: number;
		rowsMissingStars: number;
		rowsAboveThreshold: number;
		reposWithStars: number;
		reposMissingStars: number;
		reposAboveThreshold: number;
	};
	pqcIssueFetch: {
		completeRows: number;
		incompleteRows: number;
		errorRows: number;
		rowsWithFetchedLinkedIssues: number;
		rowsWithRelevantIssues: number;
		rowsWithoutRelevantIssues: number;
		rowsWithCrossRepoRelevantIssues: number;
		rowsWhereLinkedCountDiffersFromArrayLength: number;
		rowsWhereFetchedCountDiffersFromArrayLength: number;
		totalLinkedIssueLinks: number;
		totalFetchedLinkedIssueCount: number;
		totalDeclaredLinkedIssueCount: number;
		totalRelevantIssueLinks: number;
		distinctLinkedIssues: number;
		distinctRelevantIssues: number;
		distinctCrossRepoRelevantIssues: number;
	};
	patchEnrichment: {
		patchFetchCompleteRows: number;
		needsPatchFetchRows: number;
		enrichmentErrorRows: number;
		rowsWithFiles: number;
		rowsWithTruncatedFiles: number;
		rowsWithMissingPatchFiles: number;
		rowsWithPatch: number;
		rowsWithTestPatch: number;
		rowsWithTests: number;
		rowsTouchingDocsOnly: number;
		rowsTouchingCryptoRelevantPaths: number;
		totalFiles: number;
		totalTestFiles: number;
		totalSourceFiles: number;
		totalDocsFiles: number;
		totalConfigFiles: number;
		totalCryptoRelevantFiles: number;
		totalPatchChars: number;
		totalTestPatchChars: number;
	};
	totals: {
		additions: NumericSummary;
		deletions: NumericSummary;
		changedLines: NumericSummary;
		changedFiles: NumericSummary;
		commits: NumericSummary;
		linkedIssuesPerPr: NumericSummary;
		relevantIssuesPerPr: NumericSummary;
		fetchedLinkedIssuesPerPr: NumericSummary;
		issueBodyChars: NumericSummary;
		relevantIssueBodyChars: NumericSummary;
		patchChars: NumericSummary;
		testPatchChars: NumericSummary;
		filesPerPr: NumericSummary;
		testFilesPerPr: NumericSummary;
	};
	languageTotals: LanguageTotalsEntry[];
	distributions: {
		linkedIssuesPerPr: CounterEntry[];
		relevantIssuesPerPr: CounterEntry[];
		fetchedLinkedIssuesPerPr: CounterEntry[];
		issueFetchError: CounterEntry[];
		mergeYear: CounterEntry[];
		primaryLanguage: CounterEntry[];
		prPrimaryLanguage: CounterEntry[];
		repoLicense: CounterEntry[];
		prSizeBucket: CounterEntry[];
		changedFilesBucket: CounterEntry[];
		fileStatus: CounterEntry[];
		fileExtension: CounterEntry[];
		inferredLanguage: CounterEntry[];
		benchmarkSignal: CounterEntry[];
		noiseFlag: CounterEntry[];
		relevantIssueCreatedYear: CounterEntry[];
		linkedIssueRepo: CounterEntry[];
		relevantIssueRepo: CounterEntry[];
		relevantIssueAuthor: CounterEntry[];
		relevantIssueStrongMatch: CounterEntry[];
		relevantIssueGenericMatch: CounterEntry[];
	};
	top: {
		repos: CounterEntry[];
		repoOwners: CounterEntry[];
		authors: CounterEntry[];
		mergedBy: CounterEntry[];
		labels: CounterEntry[];
		searchMatchedKeywords: CounterEntry[];
		linkedIssues: CounterEntry[];
		relevantIssues: CounterEntry[];
		crossRepoRelevantIssues: CounterEntry[];
	};
	rejects: RejectAnalytics | null;
}

export interface RejectAnalytics {
	path: string;
	rows: number;
	totalRejectedIssueLinks: number;
	rejectReason: CounterEntry[];
	rejectedIssueRepo: CounterEntry[];
	rejectedIssueStrongMatch: CounterEntry[];
	rejectedIssueGenericMatch: CounterEntry[];
	rejectedIssuesPerPr: CounterEntry[];
}

export interface RejectedIssueLike extends PqcRelevantIssue {
	rejectReasons?: string[];
}

export interface RejectedRow extends CandidateRow {
	rejected_linked_issues?: RejectedIssueLike[];
}
