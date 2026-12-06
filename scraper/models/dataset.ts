export interface LinkedIssue {
	repo: string;
	repoUrl: string;
	number: number;
	title: string;
	body: string | null;
	url: string;
	createdAt: string;
	author: string | null;
}

export interface PqcRelevantIssue extends LinkedIssue {
	bodyExcerpt?: string;
	bodyChars: number;
	isCrossRepoLink: boolean;
	verifiedStrongMatches: string[];
	verifiedGenericMatches: string[];
}

export interface PrComment {
	body: string | null;
	createdAt?: string;
	author: string | null;
}

export interface PrReview {
	body: string;
	state: string;
	submittedAt: string | null;
	author: string | null;
}

export interface CandidateFileSummary {
	filename?: string;
	status?: string;
	additions?: number;
	deletions?: number;
	changes?: number;
	previous_filename?: string;
	patch?: string;
	is_test_file?: boolean;
	patch_truncated?: boolean;
}

/**
 * Flexible row shape shared across pipeline stages. Search rows, filtered
 * rows, enriched rows, rejects, and shortlist outputs are all additive
 * variants of this base JSONL record.
 */
export interface CandidateRow {
	repo: string;
	number: number;
	repoUrl?: string;
	repoOwner?: string;
	primaryLanguage?: string | null;
	repoIsArchived?: boolean;
	repoIsFork?: boolean;
	repoStars?: number;
	repoForks?: number;
	repoPushedAt?: string | null;
	repoCreatedAt?: string;
	repoUpdatedAt?: string;
	repoLicenseSpdxId?: string | null;
	repoLicenseName?: string | null;
	instance_id?: string;
	base_commit?: string | null;
	patch?: string | null;
	test_patch?: string | null;
	raw_patch?: string | null;
	problem_statement?: string;
	hints_text?: string;
	created_at?: string;
	version?: null;
	FAIL_TO_PASS?: string[];
	PASS_TO_PASS?: string[];
	prUrl?: string;
	title?: string;
	body?: string | null;
	author?: string | null;
	createdAt?: string;
	updatedAt?: string;
	closedAt?: string | null;
	mergedAt?: string | null;
	matchedKeywords?: string[];
	/** Legacy: previous schema named this `searchKeywords`. Both are tolerated. */
	searchKeywords?: string[];
	chunkKeywords?: string[];
	additions?: number;
	deletions?: number;
	changedFiles?: number;
	baseRefName?: string | null;
	baseRefOid?: string | null;
	headRefName?: string | null;
	headRefOid?: string | null;
	mergeCommitOid?: string | null;
	baseRepository?: string | null;
	baseRepositoryUrl?: string | null;
	headRepository?: string | null;
	headRepositoryUrl?: string | null;
	isCrossRepository?: boolean;
	mergedBy?: string | null;
	commitCount?: number;
	labelCount?: number;
	commentCount?: number;
	reviewCount?: number;
	linkedIssueCount?: number;
	fetchedLinkedIssueCount?: number;
	pqcRelevantIssueCount?: number;
	pqc_relevant_issues?: PqcRelevantIssue[];
	pqc_issue_fetch_complete?: boolean;
	pqc_issues_fetched_at?: string;
	pqc_issue_fetch_error?: string;
	issue_fetch_complete?: boolean;
	issues_fetched_at?: string;
	issue_fetch_error?: string;
	labels?: string[];
	linkedIssues?: LinkedIssue[];
	comments?: PrComment[];
	reviews?: PrReview[];
	needs_patch_fetch?: boolean;
	patch_fetch_complete?: boolean;
	patches_fetched_at?: string;
	files?: CandidateFileSummary[];
	filesTruncated?: boolean;
	patchFilesMissing?: number;
	enrichment_error?: string;
	verifiedStrongMatches?: string[];
	verifiedGenericMatches?: string[];
	rejectReasons?: string[];
	dropReasons?: string[];
	prPrimaryLanguage?: string | null;
	prLanguageBreakdown?: Array<{
		language: string;
		files: number;
		additions: number;
		deletions: number;
		changes: number;
	}>;
	inferredLanguages?: string[];
	fileExtensions?: string[];
	noiseFlags?: string[];
	benchmarkSignals?: string[];
	[key: string]: unknown;
}

export interface DatasetRow extends CandidateRow {
	repoUrl: string;
	repoOwner: string;
	primaryLanguage: string | null;
	repoIsArchived: boolean;
	repoIsFork: boolean;
	repoStars: number;
	repoForks: number;
	repoPushedAt: string | null;
	repoCreatedAt: string;
	repoUpdatedAt: string;
	repoLicenseSpdxId: string | null;
	repoLicenseName: string | null;
	instance_id: string;
	base_commit: string | null;
	patch: null;
	test_patch: null;
	problem_statement: string;
	hints_text: string;
	created_at: string;
	version: null;
	FAIL_TO_PASS: string[];
	PASS_TO_PASS: string[];
	prUrl: string;
	title: string;
	body: string | null;
	author: string | null;
	createdAt: string;
	updatedAt: string;
	closedAt: string | null;
	mergedAt: string | null;
	matchedKeywords: string[];
	chunkKeywords: string[];
	additions: number;
	deletions: number;
	changedFiles: number;
	baseRefName: string | null;
	baseRefOid: string | null;
	headRefName: string | null;
	headRefOid: string | null;
	mergeCommitOid: string | null;
	baseRepository: string | null;
	baseRepositoryUrl: string | null;
	headRepository: string | null;
	headRepositoryUrl: string | null;
	isCrossRepository: boolean;
	mergedBy: string | null;
	commitCount: number;
	labelCount: number;
	commentCount: number;
	reviewCount: number;
	linkedIssueCount: number;
	fetchedLinkedIssueCount: number;
	labels: string[];
	linkedIssues: LinkedIssue[];
	comments: PrComment[];
	reviews: PrReview[];
	needs_patch_fetch: true;
}

export interface FilteredCandidateRow extends CandidateRow {
	verifiedStrongMatches: string[];
	verifiedGenericMatches: string[];
}

export interface RejectedCandidateRow extends FilteredCandidateRow {
	rejectReasons: string[];
}

export interface DroppedCandidateRow extends CandidateRow {
	dropReasons: string[];
}
