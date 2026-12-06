/** Accumulate issue and file statistics in one streaming pass. */
import { languageForFile } from "../lib/classify_files.ts";
import type { CandidateFileSummary, CandidateRow } from "../models/dataset.ts";
import type { IssueAnalyticsReport, RejectAnalytics } from "./report_types.ts";
import {
	boolCount,
	bucketChangedFiles,
	bucketChangedLines,
	finiteNumber,
	inc,
	incMany,
	issueKey,
	issueLabel,
	LanguageTotals,
	mergeYear,
	NumberStats,
	rowKey,
	yearFromDate,
} from "./metrics.ts";

import { DEFAULT_REPO_STAR_THRESHOLD } from "./metrics.ts";
import { buildIssueReport } from "./issue_report.ts";

export class IssueFileAccumulator {
	rows = 0;
	keys = new Set<string>();
	repos = new Set<string>();
	repoOwners = new Set<string>();
	linkedIssueKeys = new Set<string>();
	relevantIssueKeys = new Set<string>();
	crossRepoRelevantIssueKeys = new Set<string>();
	repoStarsByRepo = new Map<string, number>();

	duplicatePrRows = 0;
	rowsWithStars = 0;
	rowsMissingStars = 0;
	rowsAboveStarThreshold = 0;
	completeRows = 0;
	incompleteRows = 0;
	errorRows = 0;
	rowsWithFetchedLinkedIssues = 0;
	rowsWithRelevantIssues = 0;
	rowsWithCrossRepoRelevantIssues = 0;
	rowsWhereLinkedCountDiffersFromArrayLength = 0;
	rowsWhereFetchedCountDiffersFromArrayLength = 0;
	totalLinkedIssueLinks = 0;
	totalFetchedLinkedIssueCount = 0;
	totalDeclaredLinkedIssueCount = 0;
	totalRelevantIssueLinks = 0;

	patchFetchCompleteRows = 0;
	needsPatchFetchRows = 0;
	enrichmentErrorRows = 0;
	rowsWithFiles = 0;
	rowsWithTruncatedFiles = 0;
	rowsWithMissingPatchFiles = 0;
	rowsWithPatch = 0;
	rowsWithTestPatch = 0;
	rowsWithTests = 0;
	rowsTouchingDocsOnly = 0;
	rowsTouchingCryptoRelevantPaths = 0;
	totalFiles = 0;
	totalTestFiles = 0;
	totalSourceFiles = 0;
	totalDocsFiles = 0;
	totalConfigFiles = 0;
	totalCryptoRelevantFiles = 0;
	totalPatchChars = 0;
	totalTestPatchChars = 0;

	additions = new NumberStats();
	deletions = new NumberStats();
	changedLines = new NumberStats();
	changedFiles = new NumberStats();
	commits = new NumberStats();
	linkedIssuesPerPr = new NumberStats();
	relevantIssuesPerPr = new NumberStats();
	fetchedLinkedIssuesPerPr = new NumberStats();
	issueBodyChars = new NumberStats();
	relevantIssueBodyChars = new NumberStats();
	patchChars = new NumberStats();
	testPatchChars = new NumberStats();
	filesPerPr = new NumberStats();
	testFilesPerPr = new NumberStats();

	repoCounts = new Map<string, number>();
	repoOwnerCounts = new Map<string, number>();
	authorCounts = new Map<string, number>();
	mergedByCounts = new Map<string, number>();
	labelCounts = new Map<string, number>();
	searchMatchedKeywordCounts = new Map<string, number>();
	linkedIssuesPerPrCounts = new Map<string, number>();
	relevantIssuesPerPrCounts = new Map<string, number>();
	fetchedLinkedIssuesPerPrCounts = new Map<string, number>();
	issueFetchErrorCounts = new Map<string, number>();
	mergeYearCounts = new Map<string, number>();
	primaryLanguageCounts = new Map<string, number>();
	prPrimaryLanguageCounts = new Map<string, number>();
	repoLicenseCounts = new Map<string, number>();
	prSizeBuckets = new Map<string, number>();
	changedFilesBuckets = new Map<string, number>();
	fileStatusCounts = new Map<string, number>();
	fileExtensionCounts = new Map<string, number>();
	inferredLanguageCounts = new Map<string, number>();
	benchmarkSignalCounts = new Map<string, number>();
	noiseFlagCounts = new Map<string, number>();
	relevantIssueCreatedYearCounts = new Map<string, number>();
	linkedIssueRepoCounts = new Map<string, number>();
	relevantIssueRepoCounts = new Map<string, number>();
	relevantIssueAuthorCounts = new Map<string, number>();
	relevantIssueStrongMatchCounts = new Map<string, number>();
	relevantIssueGenericMatchCounts = new Map<string, number>();
	linkedIssueCounts = new Map<string, number>();
	relevantIssueCounts = new Map<string, number>();
	crossRepoRelevantIssueCounts = new Map<string, number>();
	languageTotals = new Map<string, LanguageTotals>();

	add(row: CandidateRow): void {
		this.rows++;
		const key = rowKey(row);
		if (this.keys.has(key)) this.duplicatePrRows++;
		this.keys.add(key);

		if (typeof row.repo === "string") {
			this.repos.add(row.repo);
			inc(this.repoCounts, row.repo);
			if (typeof row.repoStars === "number" && Number.isFinite(row.repoStars)) {
				this.rowsWithStars++;
				if (row.repoStars >= DEFAULT_REPO_STAR_THRESHOLD) this.rowsAboveStarThreshold++;
				this.repoStarsByRepo.set(
					row.repo,
					Math.max(this.repoStarsByRepo.get(row.repo) ?? row.repoStars, row.repoStars),
				);
			} else {
				this.rowsMissingStars++;
			}
		}
		if (typeof row.repoOwner === "string") {
			this.repoOwners.add(row.repoOwner);
			inc(this.repoOwnerCounts, row.repoOwner);
		}
		inc(this.authorCounts, typeof row.author === "string" ? row.author : null);
		inc(this.mergedByCounts, typeof row.mergedBy === "string" ? row.mergedBy : null);
		incMany(this.labelCounts, row.labels);
		incMany(this.searchMatchedKeywordCounts, row.matchedKeywords);

		if ((row.pqc_issue_fetch_complete ?? row.issue_fetch_complete) === true) this.completeRows++;
		else this.incompleteRows++;
		const fetchError = row.pqc_issue_fetch_error ?? row.issue_fetch_error;
		if (typeof fetchError === "string") {
			this.errorRows++;
			inc(this.issueFetchErrorCounts, fetchError);
		}

		const linkedIssues = Array.isArray(row.linkedIssues) ? row.linkedIssues : [];
		const relevantIssues = Array.isArray(row.pqc_relevant_issues) ? row.pqc_relevant_issues : [];
		const declaredLinkedCount = typeof row.linkedIssueCount === "number"
			? row.linkedIssueCount
			: linkedIssues.length;
		const fetchedLinkedCount = typeof row.fetchedLinkedIssueCount === "number"
			? row.fetchedLinkedIssueCount
			: linkedIssues.length;
		const relevantCount = typeof row.pqcRelevantIssueCount === "number"
			? row.pqcRelevantIssueCount
			: relevantIssues.length;

		if (linkedIssues.length > 0) this.rowsWithFetchedLinkedIssues++;
		if (relevantIssues.length > 0) this.rowsWithRelevantIssues++;
		if (declaredLinkedCount !== linkedIssues.length) {
			this.rowsWhereLinkedCountDiffersFromArrayLength++;
		}
		if (fetchedLinkedCount !== linkedIssues.length) {
			this.rowsWhereFetchedCountDiffersFromArrayLength++;
		}

		this.totalLinkedIssueLinks += linkedIssues.length;
		this.totalFetchedLinkedIssueCount += fetchedLinkedCount;
		this.totalDeclaredLinkedIssueCount += declaredLinkedCount;
		this.totalRelevantIssueLinks += relevantIssues.length;
		this.linkedIssuesPerPr.add(linkedIssues.length);
		this.relevantIssuesPerPr.add(relevantCount);
		this.fetchedLinkedIssuesPerPr.add(fetchedLinkedCount);
		inc(this.linkedIssuesPerPrCounts, String(linkedIssues.length));
		inc(this.relevantIssuesPerPrCounts, String(relevantCount));
		inc(this.fetchedLinkedIssuesPerPrCounts, String(fetchedLinkedCount));

		for (const issue of linkedIssues) {
			const key = issueKey(issue);
			this.linkedIssueKeys.add(key);
			inc(this.linkedIssueRepoCounts, issue.repo);
			inc(this.linkedIssueCounts, issueLabel(issue));
			if (typeof issue.body === "string") this.issueBodyChars.add(issue.body.length);
		}

		let rowHasCrossRepoRelevant = false;
		for (const issue of relevantIssues) {
			const key = issueKey(issue);
			this.relevantIssueKeys.add(key);
			inc(this.relevantIssueRepoCounts, issue.repo);
			inc(this.relevantIssueAuthorCounts, issue.author ?? "unknown");
			inc(this.relevantIssueCreatedYearCounts, yearFromDate(issue.createdAt));
			inc(this.relevantIssueCounts, issueLabel(issue));
			incMany(this.relevantIssueStrongMatchCounts, issue.verifiedStrongMatches);
			incMany(this.relevantIssueGenericMatchCounts, issue.verifiedGenericMatches);
			this.relevantIssueBodyChars.add(issue.bodyChars);
			if (issue.isCrossRepoLink) {
				rowHasCrossRepoRelevant = true;
				this.crossRepoRelevantIssueKeys.add(key);
				inc(this.crossRepoRelevantIssueCounts, issueLabel(issue));
			}
		}
		if (rowHasCrossRepoRelevant) this.rowsWithCrossRepoRelevantIssues++;

		this.addPatchFields(row);
		this.addGenericDistributions(row);
	}

	private addPatchFields(row: CandidateRow): void {
		if (row.patch_fetch_complete === true) this.patchFetchCompleteRows++;
		if (row.needs_patch_fetch === true) this.needsPatchFetchRows++;
		if (typeof row.enrichment_error === "string") this.enrichmentErrorRows++;

		const patchLength = typeof row.patch === "string" ? row.patch.length : 0;
		const testPatchLength = typeof row.test_patch === "string" ? row.test_patch.length : 0;
		if (patchLength > 0) this.rowsWithPatch++;
		if (testPatchLength > 0) this.rowsWithTestPatch++;
		this.totalPatchChars += patchLength;
		this.totalTestPatchChars += testPatchLength;
		this.patchChars.add(patchLength);
		this.testPatchChars.add(testPatchLength);

		const files = Array.isArray(row.files) ? row.files : [];
		if (files.length > 0) this.rowsWithFiles++;
		let rowTestFiles = 0;
		let rowMissingPatchFiles = 0;
		const rowLanguages = new Set<string>();
		for (const file of files) {
			this.totalFiles++;
			const summary = file as CandidateFileSummary;
			this.addFileLanguageTotals(
				summary,
				rowLanguages,
				row.prPrimaryLanguage ?? row.primaryLanguage,
			);
			if (summary.is_test_file === true) {
				this.totalTestFiles++;
				rowTestFiles++;
			}
			if (summary.patch_truncated === true || typeof summary.patch !== "string") {
				rowMissingPatchFiles++;
			}
			inc(this.fileStatusCounts, summary.status);
		}
		if (rowTestFiles > 0) this.rowsWithTests++;
		for (const language of rowLanguages) {
			const totals = this.languageTotals.get(language);
			if (totals) totals.prs++;
		}
		if (row.filesTruncated === true) this.rowsWithTruncatedFiles++;
		if (rowMissingPatchFiles > 0 || Number(row.patchFilesMissing ?? 0) > 0) {
			this.rowsWithMissingPatchFiles++;
		}

		this.filesPerPr.add(files.length);
		this.testFilesPerPr.add(rowTestFiles);
		this.totalSourceFiles += Number(row.sourceFileCount ?? 0);
		this.totalDocsFiles += Number(row.docsFileCount ?? 0);
		this.totalConfigFiles += Number(row.configFileCount ?? 0);
		this.totalCryptoRelevantFiles += Number(row.cryptoRelevantFileCount ?? 0);
		if (boolCount(row.touchesDocsOnly)) this.rowsTouchingDocsOnly++;
		if (boolCount(row.touchesCryptoRelevantPaths)) this.rowsTouchingCryptoRelevantPaths++;
	}

	private addFileLanguageTotals(
		file: CandidateFileSummary,
		rowLanguages: Set<string>,
		fallbackLanguage: unknown,
	): void {
		const language = languageForFile(file.filename) ??
			(typeof fallbackLanguage === "string" && fallbackLanguage.length > 0
				? fallbackLanguage
				: "unknown");
		const totals = this.languageTotals.get(language) ?? new LanguageTotals();
		const additions = finiteNumber(file.additions);
		const deletions = finiteNumber(file.deletions);
		const changedLines = finiteNumber(file.changes) || additions + deletions;

		totals.files++;
		totals.additions += additions;
		totals.deletions += deletions;
		totals.changedLines += changedLines;
		this.languageTotals.set(language, totals);
		rowLanguages.add(language);
	}

	private addGenericDistributions(row: CandidateRow): void {
		const additions = row.additions ?? 0;
		const deletions = row.deletions ?? 0;
		const changedLineCount = additions + deletions;

		this.additions.add(row.additions);
		this.deletions.add(row.deletions);
		this.changedLines.add(changedLineCount);
		this.changedFiles.add(row.changedFiles);
		this.commits.add(row.commitCount);

		inc(this.mergeYearCounts, mergeYear(row));
		inc(this.primaryLanguageCounts, row.primaryLanguage ?? "unknown");
		inc(this.prPrimaryLanguageCounts, row.prPrimaryLanguage ?? "unknown");
		inc(this.repoLicenseCounts, row.repoLicenseSpdxId ?? row.repoLicenseName ?? "unknown");
		inc(this.prSizeBuckets, bucketChangedLines(changedLineCount));
		if (typeof row.changedFiles === "number") {
			inc(this.changedFilesBuckets, bucketChangedFiles(row.changedFiles));
		}
		incMany(this.fileExtensionCounts, row.fileExtensions);
		incMany(this.inferredLanguageCounts, row.inferredLanguages);
		incMany(this.benchmarkSignalCounts, row.benchmarkSignals);
		incMany(this.noiseFlagCounts, row.noiseFlags);

		if (
			(!Array.isArray(row.files) || row.files.length === 0) &&
			row.fileStatusCounts &&
			typeof row.fileStatusCounts === "object"
		) {
			for (const [status, count] of Object.entries(row.fileStatusCounts)) {
				if (typeof count === "number" && Number.isFinite(count)) {
					this.fileStatusCounts.set(status, (this.fileStatusCounts.get(status) ?? 0) + count);
				}
			}
		}
	}

	toReport(
		path: string,
		stat: Deno.FileInfo,
		top: number,
		rejects: RejectAnalytics | null,
	): IssueAnalyticsReport {
		return buildIssueReport(this, path, stat, top, rejects);
	}
}
