export interface PullFile {
	filename: string;
	status: string;
	additions: number;
	deletions: number;
	changes: number;
	sha: string;
	blob_url?: string;
	raw_url?: string;
	contents_url?: string;
	previous_filename?: string;
	patch?: string;
}

export interface PatchFile extends PullFile {
	patch_truncated: boolean;
	is_test_file: boolean;
	test_detection_reasons?: string[];
	// True when this file's diff was split across patch and test_patch at the
	// hunk level (co-located tests, e.g. Rust `#[cfg(test)]` in a src/ file).
	hunk_split?: boolean;
}

export interface PatchBundle {
	patch: string;
	test_patch: string;
	raw_patch: string;
	files: PatchFile[];
	filesTruncated: boolean;
	patchFilesMissing: number;
}

export interface PrLanguageSummary {
	language: string;
	files: number;
	additions: number;
	deletions: number;
	changes: number;
}

export interface PatchDerivedMetadata {
	changedFilePaths: string[];
	fileExtensions: string[];
	inferredLanguages: string[];
	prPrimaryLanguage: string | null;
	prLanguageBreakdown: PrLanguageSummary[];
	fileStatusCounts: Record<string, number>;
	testFileCount: number;
	nonTestFileCount: number;
	docsFileCount: number;
	sourceFileCount: number;
	configFileCount: number;
	cryptoRelevantFileCount: number;
	patchFileCount: number;
	binaryOrMissingPatchFileCount: number;
	totalPatchChars: number;
	totalTestPatchChars: number;
	hasPatch: boolean;
	hasTestPatch: boolean;
	hasTests: boolean;
	hasLinkedIssue: boolean;
	touchesDocsOnly: boolean;
	touchesCryptoRelevantPaths: boolean;
	noiseFlags: string[];
	benchmarkSignals: string[];
}
