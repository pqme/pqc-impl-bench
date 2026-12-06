/** Render accumulated analytics into the published report schema. */
import { basename } from "@std/path";
import type { IssueFileAccumulator } from "./issue_accumulator.ts";
import type { IssueAnalyticsReport, LanguageTotalsEntry, RejectAnalytics } from "./report_types.ts";
import { pct, topEntries } from "./metrics.ts";
import { DEFAULT_REPO_STAR_THRESHOLD } from "./metrics.ts";

export function buildIssueReport(
	acc: IssueFileAccumulator,
	path: string,
	stat: Deno.FileInfo,
	top: number,
	rejects: RejectAnalytics | null,
): IssueAnalyticsReport {
	const reposAboveStarThreshold =
		[...acc.repoStarsByRepo.values()].filter((stars) => stars >= DEFAULT_REPO_STAR_THRESHOLD)
			.length;

	return {
		generatedAt: new Date().toISOString(),
		source: {
			input: path,
			rejects: rejects?.path ?? null,
			top,
		},
		file: {
			path,
			fileName: basename(path),
			sizeBytes: stat.size,
			modifiedAt: stat.mtime?.toISOString() ?? null,
		},
		rows: {
			total: acc.rows,
			uniquePrs: acc.keys.size,
			duplicatePrRows: acc.duplicatePrRows,
			uniqueRepos: acc.repos.size,
			uniqueRepoOwners: acc.repoOwners.size,
		},
		repoStars: {
			threshold: DEFAULT_REPO_STAR_THRESHOLD,
			rowsWithStars: acc.rowsWithStars,
			rowsMissingStars: acc.rowsMissingStars,
			rowsAboveThreshold: acc.rowsAboveStarThreshold,
			reposWithStars: acc.repoStarsByRepo.size,
			reposMissingStars: acc.repos.size - acc.repoStarsByRepo.size,
			reposAboveThreshold: reposAboveStarThreshold,
		},
		pqcIssueFetch: {
			completeRows: acc.completeRows,
			incompleteRows: acc.incompleteRows,
			errorRows: acc.errorRows,
			rowsWithFetchedLinkedIssues: acc.rowsWithFetchedLinkedIssues,
			rowsWithRelevantIssues: acc.rowsWithRelevantIssues,
			rowsWithoutRelevantIssues: acc.rows - acc.rowsWithRelevantIssues,
			rowsWithCrossRepoRelevantIssues: acc.rowsWithCrossRepoRelevantIssues,
			rowsWhereLinkedCountDiffersFromArrayLength: acc.rowsWhereLinkedCountDiffersFromArrayLength,
			rowsWhereFetchedCountDiffersFromArrayLength: acc.rowsWhereFetchedCountDiffersFromArrayLength,
			totalLinkedIssueLinks: acc.totalLinkedIssueLinks,
			totalFetchedLinkedIssueCount: acc.totalFetchedLinkedIssueCount,
			totalDeclaredLinkedIssueCount: acc.totalDeclaredLinkedIssueCount,
			totalRelevantIssueLinks: acc.totalRelevantIssueLinks,
			distinctLinkedIssues: acc.linkedIssueKeys.size,
			distinctRelevantIssues: acc.relevantIssueKeys.size,
			distinctCrossRepoRelevantIssues: acc.crossRepoRelevantIssueKeys.size,
		},
		patchEnrichment: {
			patchFetchCompleteRows: acc.patchFetchCompleteRows,
			needsPatchFetchRows: acc.needsPatchFetchRows,
			enrichmentErrorRows: acc.enrichmentErrorRows,
			rowsWithFiles: acc.rowsWithFiles,
			rowsWithTruncatedFiles: acc.rowsWithTruncatedFiles,
			rowsWithMissingPatchFiles: acc.rowsWithMissingPatchFiles,
			rowsWithPatch: acc.rowsWithPatch,
			rowsWithTestPatch: acc.rowsWithTestPatch,
			rowsWithTests: acc.rowsWithTests,
			rowsTouchingDocsOnly: acc.rowsTouchingDocsOnly,
			rowsTouchingCryptoRelevantPaths: acc.rowsTouchingCryptoRelevantPaths,
			totalFiles: acc.totalFiles,
			totalTestFiles: acc.totalTestFiles,
			totalSourceFiles: acc.totalSourceFiles,
			totalDocsFiles: acc.totalDocsFiles,
			totalConfigFiles: acc.totalConfigFiles,
			totalCryptoRelevantFiles: acc.totalCryptoRelevantFiles,
			totalPatchChars: acc.totalPatchChars,
			totalTestPatchChars: acc.totalTestPatchChars,
		},
		totals: {
			additions: acc.additions.toJSON(),
			deletions: acc.deletions.toJSON(),
			changedLines: acc.changedLines.toJSON(),
			changedFiles: acc.changedFiles.toJSON(),
			commits: acc.commits.toJSON(),
			linkedIssuesPerPr: acc.linkedIssuesPerPr.toJSON(),
			relevantIssuesPerPr: acc.relevantIssuesPerPr.toJSON(),
			fetchedLinkedIssuesPerPr: acc.fetchedLinkedIssuesPerPr.toJSON(),
			issueBodyChars: acc.issueBodyChars.toJSON(),
			relevantIssueBodyChars: acc.relevantIssueBodyChars.toJSON(),
			patchChars: acc.patchChars.toJSON(),
			testPatchChars: acc.testPatchChars.toJSON(),
			filesPerPr: acc.filesPerPr.toJSON(),
			testFilesPerPr: acc.testFilesPerPr.toJSON(),
		},
		languageTotals: languageTotalsReport(acc),
		distributions: {
			linkedIssuesPerPr: topEntries(acc.linkedIssuesPerPrCounts, top, acc.rows),
			relevantIssuesPerPr: topEntries(acc.relevantIssuesPerPrCounts, top, acc.rows),
			fetchedLinkedIssuesPerPr: topEntries(acc.fetchedLinkedIssuesPerPrCounts, top, acc.rows),
			issueFetchError: topEntries(acc.issueFetchErrorCounts, top, acc.errorRows),
			mergeYear: topEntries(acc.mergeYearCounts, top, acc.rows),
			primaryLanguage: topEntries(acc.primaryLanguageCounts, top, acc.rows),
			prPrimaryLanguage: topEntries(acc.prPrimaryLanguageCounts, top, acc.rows),
			repoLicense: topEntries(acc.repoLicenseCounts, top, acc.rows),
			prSizeBucket: topEntries(acc.prSizeBuckets, top, acc.rows),
			changedFilesBucket: topEntries(acc.changedFilesBuckets, top, acc.rows),
			fileStatus: topEntries(acc.fileStatusCounts, top),
			fileExtension: topEntries(acc.fileExtensionCounts, top),
			inferredLanguage: topEntries(acc.inferredLanguageCounts, top),
			benchmarkSignal: topEntries(acc.benchmarkSignalCounts, top),
			noiseFlag: topEntries(acc.noiseFlagCounts, top),
			relevantIssueCreatedYear: topEntries(acc.relevantIssueCreatedYearCounts, top),
			linkedIssueRepo: topEntries(acc.linkedIssueRepoCounts, top),
			relevantIssueRepo: topEntries(acc.relevantIssueRepoCounts, top),
			relevantIssueAuthor: topEntries(acc.relevantIssueAuthorCounts, top),
			relevantIssueStrongMatch: topEntries(acc.relevantIssueStrongMatchCounts, top),
			relevantIssueGenericMatch: topEntries(acc.relevantIssueGenericMatchCounts, top),
		},
		top: {
			repos: topEntries(acc.repoCounts, top, acc.rows),
			repoOwners: topEntries(acc.repoOwnerCounts, top, acc.rows),
			authors: topEntries(acc.authorCounts, top, acc.rows),
			mergedBy: topEntries(acc.mergedByCounts, top, acc.rows),
			labels: topEntries(acc.labelCounts, top),
			searchMatchedKeywords: topEntries(acc.searchMatchedKeywordCounts, top),
			linkedIssues: topEntries(acc.linkedIssueCounts, top),
			relevantIssues: topEntries(acc.relevantIssueCounts, top),
			crossRepoRelevantIssues: topEntries(acc.crossRepoRelevantIssueCounts, top),
		},
		rejects,
	};
}

function languageTotalsReport(acc: IssueFileAccumulator): LanguageTotalsEntry[] {
	const totalFiles = [...acc.languageTotals.values()].reduce(
		(total, language) => total + language.files,
		0,
	);
	const totalChangedLines = [...acc.languageTotals.values()].reduce(
		(total, language) => total + language.changedLines,
		0,
	);

	return [...acc.languageTotals.entries()]
		.sort((a, b) =>
			b[1].changedLines - a[1].changedLines ||
			b[1].files - a[1].files ||
			a[0].localeCompare(b[0])
		)
		.map(([language, totals]) => ({
			language,
			prs: totals.prs,
			files: totals.files,
			additions: totals.additions,
			deletions: totals.deletions,
			changedLines: totals.changedLines,
			meanFilesPerPr: totals.prs > 0 ? Number((totals.files / totals.prs).toFixed(3)) : null,
			meanChangedLinesPerPr: totals.prs > 0
				? Number((totals.changedLines / totals.prs).toFixed(3))
				: null,
			meanChangedLinesPerFile: totals.files > 0
				? Number((totals.changedLines / totals.files).toFixed(3))
				: null,
			filePercent: pct(totals.files, totalFiles),
			changedLinePercent: pct(totals.changedLines, totalChangedLines),
		}));
}
