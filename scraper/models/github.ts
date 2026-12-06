export interface AuthorNode {
	login: string;
}

export interface TextNode {
	body: string | null;
	createdAt?: string;
	author?: AuthorNode | null;
}

export interface SearchPRNode {
	__typename?: string;
	number?: number;
	title?: string;
	body?: string | null;
	url?: string;
	createdAt?: string;
	updatedAt?: string;
	closedAt?: string | null;
	mergedAt?: string | null;
	author?: AuthorNode | null;
	repository?: {
		nameWithOwner: string;
		url: string;
		owner: { login: string };
		primaryLanguage?: { name: string } | null;
		isArchived: boolean;
		isFork: boolean;
		stargazerCount: number;
		forkCount: number;
		pushedAt: string | null;
		createdAt: string;
		updatedAt: string;
		licenseInfo?: { spdxId: string | null; name: string } | null;
	};
	baseRepository?: { nameWithOwner: string; url: string } | null;
	headRepository?: { nameWithOwner: string; url: string } | null;
	additions?: number;
	deletions?: number;
	changedFiles?: number;
	baseRefName?: string;
	baseRefOid?: string;
	headRefName?: string;
	headRefOid?: string;
	mergeCommit?: {
		oid: string;
		parents: { nodes: Array<{ oid: string }> };
	} | null;
	mergedBy?: AuthorNode | null;
	commits?: { totalCount: number };
	labels?: { totalCount: number; nodes: Array<{ name: string }> };
	comments?: { totalCount: number; nodes?: TextNode[] };
	reviews?: {
		totalCount: number;
		nodes?: Array<{
			body: string;
			state: string;
			submittedAt: string | null;
			author: AuthorNode | null;
		}>;
	};
	closingIssuesReferences?: {
		totalCount: number;
		nodes: Array<{
			number: number;
			title: string;
			body?: string | null;
			url: string;
			createdAt?: string;
			author?: AuthorNode | null;
			repository: { nameWithOwner: string; url: string };
		}>;
	};
}

export interface SearchPage {
	issueCount: number;
	nodes: SearchPRNode[];
	pageInfo: { endCursor: string | null; hasNextPage: boolean };
}
