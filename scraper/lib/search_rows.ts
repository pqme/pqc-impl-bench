/** Convert and merge search results without losing previously collected detail. */
import { type Keyword, KEYWORDS, matchedKeywordsIn } from "../keywords.ts";
import type { DatasetRow } from "../models/dataset.ts";
import type { SearchPRNode } from "../models/github.ts";

function textParts(...parts: Array<string | null | undefined>): string {
	return parts.filter((p): p is string => Boolean(p && p.trim())).join("\n\n");
}

function matchedKeywordsFor(node: SearchPRNode, keywords: Keyword[]): string[] {
	const commentText = node.comments?.nodes?.map((c) => c.body ?? "").join("\n") ?? "";
	const issueText = node.closingIssuesReferences?.nodes
		.map((issue) => `${issue.title}\n${issue.body ?? ""}`)
		.join("\n") ?? "";
	const labelText = node.labels?.nodes.map((l) => l.name).join("\n") ?? "";
	// Include the repo path so context-required keywords (Kyber, Dilithium)
	// can satisfy their context check when the repo itself supplies it
	// (e.g. `open-quantum-safe/liboqs` → matches `liboqs` in PQC_CONTEXT).
	const repoPath = node.repository?.nameWithOwner ?? "";
	const haystack = textParts(repoPath, node.title, node.body, commentText, issueText, labelText);
	return matchedKeywordsIn(haystack, keywords).map((keyword) => keyword.term);
}

function instanceId(repo: string, number: number): string {
	return `${repo.replaceAll("/", "__")}-${number}`;
}

function problemStatement(node: SearchPRNode): string {
	const linkedIssue = node.closingIssuesReferences?.nodes[0];
	if (linkedIssue) return textParts(linkedIssue.title, linkedIssue.body);
	return textParts(node.title, node.body);
}

function hintsText(node: SearchPRNode): string {
	const comments = node.comments?.nodes?.map((c) => c.body).filter(Boolean) ?? [];
	const reviews = node.reviews?.nodes?.map((r) => r.body).filter(Boolean) ?? [];
	return [...comments, ...reviews].join("\n\n");
}

export function nodeToRow(
	node: SearchPRNode,
	chunkKeywords: string[],
	keywords: Keyword[] = KEYWORDS,
): DatasetRow | null {
	if (
		node.__typename !== "PullRequest" ||
		!node.repository ||
		node.number === undefined ||
		node.title === undefined ||
		node.url === undefined ||
		node.createdAt === undefined
	) {
		return null;
	}

	const parentOids = node.mergeCommit?.parents.nodes.map((p) => p.oid) ?? [];
	// Only a real two-parent merge commit has parents[0] == the base-branch tip
	// (the true base the PR branched from). Rebase/squash/fast-forward merges
	// produce a single-parent (or no) "merge commit" whose parent is one of the
	// PR's own replayed commits — already containing the PR's changes — so using
	// it as base_commit makes the diff un-appliable. For those, fall back to
	// baseRefOid (the PR's target-branch SHA), which is the correct base.
	const mergeParentBase = parentOids.length >= 2 ? parentOids[0] : null;
	const baseCommit = mergeParentBase ?? node.baseRefOid ?? null;
	const matchedKeywords = matchedKeywordsFor(node, keywords);
	const labels = node.labels?.nodes.map((label) => label.name) ?? [];
	const comments = node.comments?.nodes?.map((comment) => ({
		body: comment.body,
		createdAt: comment.createdAt,
		author: comment.author?.login ?? null,
	})) ?? [];
	const reviews = node.reviews?.nodes?.map((review) => ({
		body: review.body,
		state: review.state,
		submittedAt: review.submittedAt,
		author: review.author?.login ?? null,
	})) ?? [];
	const linkedIssues = node.closingIssuesReferences?.nodes.map((issue) => ({
		repo: issue.repository.nameWithOwner,
		repoUrl: issue.repository.url,
		number: issue.number,
		title: issue.title,
		body: issue.body ?? null,
		url: issue.url,
		createdAt: issue.createdAt ?? "",
		author: issue.author?.login ?? null,
	})) ?? [];
	const baseRepository = node.baseRepository?.nameWithOwner ?? node.repository.nameWithOwner;
	const headRepository = node.headRepository?.nameWithOwner ?? null;

	return {
		repo: node.repository.nameWithOwner,
		repoUrl: node.repository.url,
		repoOwner: node.repository.owner.login,
		primaryLanguage: node.repository.primaryLanguage?.name ?? null,
		repoIsArchived: node.repository.isArchived,
		repoIsFork: node.repository.isFork,
		repoStars: node.repository.stargazerCount,
		repoForks: node.repository.forkCount,
		repoPushedAt: node.repository.pushedAt,
		repoCreatedAt: node.repository.createdAt,
		repoUpdatedAt: node.repository.updatedAt,
		repoLicenseSpdxId: node.repository.licenseInfo?.spdxId ?? null,
		repoLicenseName: node.repository.licenseInfo?.name ?? null,
		instance_id: instanceId(node.repository.nameWithOwner, node.number),
		base_commit: baseCommit,
		patch: null,
		test_patch: null,
		problem_statement: problemStatement(node),
		hints_text: hintsText(node),
		created_at: node.createdAt,
		version: null,
		FAIL_TO_PASS: [],
		PASS_TO_PASS: [],
		number: node.number,
		prUrl: node.url,
		title: node.title,
		body: node.body ?? null,
		author: node.author?.login ?? null,
		createdAt: node.createdAt,
		updatedAt: node.updatedAt ?? node.createdAt,
		closedAt: node.closedAt ?? null,
		mergedAt: node.mergedAt ?? null,
		matchedKeywords,
		chunkKeywords,
		additions: node.additions ?? 0,
		deletions: node.deletions ?? 0,
		changedFiles: node.changedFiles ?? 0,
		baseRefName: node.baseRefName ?? null,
		baseRefOid: node.baseRefOid ?? null,
		headRefName: node.headRefName ?? null,
		headRefOid: node.headRefOid ?? null,
		mergeCommitOid: node.mergeCommit?.oid ?? null,
		baseRepository,
		baseRepositoryUrl: node.baseRepository?.url ?? node.repository.url,
		headRepository,
		headRepositoryUrl: node.headRepository?.url ?? null,
		isCrossRepository: headRepository !== null && headRepository !== baseRepository,
		mergedBy: node.mergedBy?.login ?? null,
		commitCount: node.commits?.totalCount ?? 0,
		labelCount: node.labels?.totalCount ?? labels.length,
		commentCount: node.comments?.totalCount ?? comments.length,
		reviewCount: node.reviews?.totalCount ?? reviews.length,
		linkedIssueCount: node.closingIssuesReferences?.totalCount ?? linkedIssues.length,
		fetchedLinkedIssueCount: linkedIssues.length,
		labels,
		linkedIssues,
		comments,
		reviews,
		needs_patch_fetch: true,
	};
}

export function mergeRows(existing: DatasetRow, fresh: DatasetRow): DatasetRow {
	const linkedIssues = unionBy(
		existing.linkedIssues,
		fresh.linkedIssues,
		(issue) => `${issue.repo}#${issue.number}`,
	);
	const comments = unionBy(
		existing.comments,
		fresh.comments,
		(comment) => `${comment.createdAt ?? ""}:${comment.author ?? ""}:${comment.body ?? ""}`,
	);
	const reviews = unionBy(
		existing.reviews,
		fresh.reviews,
		(review) => `${review.submittedAt ?? ""}:${review.author ?? ""}:${review.state}:${review.body}`,
	);

	return {
		...existing,
		// Prefer the freshly-computed base_commit: the derivation was corrected
		// (true-merge parent vs baseRefOid), so a re-scrape must overwrite a stale
		// value rather than preserve it. Fall back to existing only when fresh is
		// null (e.g. a partial fetch without mergeCommit/baseRefOid).
		base_commit: fresh.base_commit ?? existing.base_commit,
		problem_statement: existing.problem_statement || fresh.problem_statement,
		hints_text: existing.hints_text || fresh.hints_text,
		matchedKeywords: [...new Set([...existing.matchedKeywords, ...fresh.matchedKeywords])]
			.sort(),
		chunkKeywords: [...new Set([...existing.chunkKeywords, ...fresh.chunkKeywords])].sort(),
		labels: [...new Set([...existing.labels, ...fresh.labels])].sort(),
		labelCount: Math.max(existing.labelCount, fresh.labelCount),
		commentCount: Math.max(existing.commentCount, fresh.commentCount),
		reviewCount: Math.max(existing.reviewCount, fresh.reviewCount),
		linkedIssueCount: Math.max(existing.linkedIssueCount, fresh.linkedIssueCount),
		fetchedLinkedIssueCount: linkedIssues.length,
		commitCount: Math.max(existing.commitCount, fresh.commitCount),
		linkedIssues,
		comments,
		reviews,
	};
}

function unionBy<T>(a: T[], b: T[], keyOf: (item: T) => string): T[] {
	const seen = new Set<string>();
	const out: T[] = [];
	for (const item of [...a, ...b]) {
		const key = keyOf(item);
		if (seen.has(key)) continue;
		seen.add(key);
		out.push(item);
	}
	return out;
}
