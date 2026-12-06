/** Build patches and derived file metadata from the pull-files response. */
import type { CandidateRow } from "../models/dataset.ts";
import type {
	PatchBundle,
	PatchDerivedMetadata,
	PatchFile,
	PrLanguageSummary,
	PullFile,
} from "../models/enrichment.ts";
import { testDetectionReasons } from "./detect_tests.ts";
import { splitDiffRustAware } from "./split_hunks.ts";
import {
	fileExtension,
	isConfigFile,
	isCryptoRelevantPath,
	isDocsFile,
	isSourceFile,
	languageForFile,
} from "./classify_files.ts";

function summarizePrLanguages(files: PatchFile[]): {
	primaryLanguage: string | null;
	breakdown: PrLanguageSummary[];
} {
	const byLanguage = new Map<string, PrLanguageSummary>();

	for (const file of files) {
		const language = languageForFile(file.filename);
		if (!language) continue;
		const current = byLanguage.get(language) ?? {
			language,
			files: 0,
			additions: 0,
			deletions: 0,
			changes: 0,
		};
		current.files++;
		current.additions += Number(file.additions ?? 0);
		current.deletions += Number(file.deletions ?? 0);
		current.changes += Number(file.changes ?? 0);
		byLanguage.set(language, current);
	}

	const breakdown = [...byLanguage.values()].sort((a, b) =>
		b.changes - a.changes ||
		b.files - a.files ||
		a.language.localeCompare(b.language)
	);
	return {
		primaryLanguage: breakdown[0]?.language ?? null,
		breakdown,
	};
}

function diffHeader(file: PullFile): string {
	const oldPath = file.previous_filename ?? file.filename;
	const newPath = file.filename;
	const lines = [`diff --git a/${oldPath} b/${newPath}`];

	if (file.status === "added") {
		lines.push("new file mode 100644");
		lines.push("--- /dev/null");
		lines.push(`+++ b/${newPath}`);
	} else if (file.status === "removed") {
		lines.push("deleted file mode 100644");
		lines.push(`--- a/${oldPath}`);
		lines.push("+++ /dev/null");
	} else if (file.status === "renamed") {
		lines.push(`rename from ${oldPath}`);
		lines.push(`rename to ${newPath}`);
		lines.push(`--- a/${oldPath}`);
		lines.push(`+++ b/${newPath}`);
	} else {
		lines.push(`--- a/${oldPath}`);
		lines.push(`+++ b/${newPath}`);
	}

	return lines.join("\n");
}

function fileToDiff(file: PullFile): string | null {
	if (!file.patch) return null;
	return `${diffHeader(file)}\n${file.patch}`;
}

export function buildPatchBundle(files: PullFile[], filesTruncated: boolean): PatchBundle {
	const patchParts: string[] = [];
	const testPatchParts: string[] = [];
	const rawPatchParts: string[] = [];
	const enrichedFiles: PatchFile[] = [];
	let patchFilesMissing = 0;

	for (const file of files) {
		const testReasons = testDetectionReasons(file);
		const isTest = testReasons.length > 0;
		const diff = fileToDiff(file);

		let hunkSplit = false;
		if (diff) {
			// Shared Rust-aware classifier (see lib/split_hunks.ts): hunk-split Rust
			// source so a test-support derive can't leave the rest of the logic, and
			// route everything else whole by its test reasons.
			const routed = splitDiffRustAware(file.filename, diff, testReasons);
			if (routed.fix) patchParts.push(routed.fix);
			if (routed.test) testPatchParts.push(routed.test);
			hunkSplit = routed.hunkSplit;
			rawPatchParts.push(file.patch!);
		} else {
			patchFilesMissing++;
		}

		enrichedFiles.push({
			...file,
			is_test_file: isTest,
			test_detection_reasons: testReasons,
			patch_truncated: !file.patch,
			...(hunkSplit ? { hunk_split: true } : {}),
		});
	}

	return {
		patch: patchParts.join("\n\n"),
		test_patch: testPatchParts.join("\n\n"),
		raw_patch: rawPatchParts.join("\n\n"),
		files: enrichedFiles,
		filesTruncated,
		patchFilesMissing,
	};
}

export function buildDerivedMetadata(row: CandidateRow, bundle: PatchBundle): PatchDerivedMetadata {
	const changedFilePaths = bundle.files.map((file) => file.filename);
	const fileExtensions = [
		...new Set(changedFilePaths.map(fileExtension).filter((ext) => ext.length > 0)),
	].sort();
	const inferredLanguages = [
		...new Set(
			changedFilePaths.map(languageForFile).filter((lang): lang is string => lang !== null),
		),
	].sort();
	const prLanguages = summarizePrLanguages(bundle.files);
	const fileStatusCounts: Record<string, number> = {};

	let testFileCount = 0;
	let docsFileCount = 0;
	let sourceFileCount = 0;
	let configFileCount = 0;
	let cryptoRelevantFileCount = 0;
	let patchFileCount = 0;

	for (const file of bundle.files) {
		fileStatusCounts[file.status] = (fileStatusCounts[file.status] ?? 0) + 1;
		if (file.is_test_file) testFileCount++;
		if (isDocsFile(file.filename)) docsFileCount++;
		if (isSourceFile(file.filename)) sourceFileCount++;
		if (isConfigFile(file.filename)) configFileCount++;
		if (isCryptoRelevantPath(file.filename)) cryptoRelevantFileCount++;
		if (file.patch) patchFileCount++;
	}

	const totalPatchChars = bundle.patch.length;
	const totalTestPatchChars = bundle.test_patch.length;
	const hasPatch = totalPatchChars > 0;
	const hasTestPatch = totalTestPatchChars > 0;
	const hasTests = hasTestPatch || testFileCount > 0;
	const hasLinkedIssue = Array.isArray(row.linkedIssues) && row.linkedIssues.length > 0;
	const touchesDocsOnly = bundle.files.length > 0 && docsFileCount === bundle.files.length;
	const touchesCryptoRelevantPaths = cryptoRelevantFileCount > 0;
	const totalChangedLines = Number(row.additions ?? 0) + Number(row.deletions ?? 0);

	const noiseFlags: string[] = [];
	if (touchesDocsOnly) noiseFlags.push("docs_only");
	if (!hasTests) noiseFlags.push("no_test_changes");
	if (!hasLinkedIssue) noiseFlags.push("no_linked_issue");
	if (totalChangedLines > 5000) noiseFlags.push("too_many_changed_lines");
	if (typeof row.changedFiles === "number" && row.changedFiles > 150) {
		noiseFlags.push("too_many_changed_files");
	}
	if (row.repoIsArchived === true) noiseFlags.push("archived_repo");
	if (row.repoIsFork === true) noiseFlags.push("fork_repo");
	const primaryLanguage = typeof row.primaryLanguage === "string" ? row.primaryLanguage : null;
	if (primaryLanguage && ["Solidity", "Vyper", "Move"].includes(primaryLanguage)) {
		noiseFlags.push("likely_blockchain_repo_language");
	}

	const benchmarkSignals: string[] = [];
	if (hasLinkedIssue) benchmarkSignals.push("has_linked_issue");
	if (hasTests) benchmarkSignals.push("has_test_changes");
	if (hasPatch) benchmarkSignals.push("has_non_test_patch");
	if (touchesCryptoRelevantPaths) benchmarkSignals.push("touches_crypto_relevant_paths");
	if (totalChangedLines > 0 && totalChangedLines <= 2000) {
		benchmarkSignals.push("reasonable_patch_size");
	}
	if (bundle.patchFilesMissing === 0 && !bundle.filesTruncated) {
		benchmarkSignals.push("complete_file_patches");
	}

	return {
		changedFilePaths,
		fileExtensions,
		inferredLanguages,
		prPrimaryLanguage: prLanguages.primaryLanguage,
		prLanguageBreakdown: prLanguages.breakdown,
		fileStatusCounts,
		testFileCount,
		nonTestFileCount: bundle.files.length - testFileCount,
		docsFileCount,
		sourceFileCount,
		configFileCount,
		cryptoRelevantFileCount,
		patchFileCount,
		binaryOrMissingPatchFileCount: bundle.patchFilesMissing,
		totalPatchChars,
		totalTestPatchChars,
		hasPatch,
		hasTestPatch,
		hasTests,
		hasLinkedIssue,
		touchesDocsOnly,
		touchesCryptoRelevantPaths,
		noiseFlags,
		benchmarkSignals,
	};
}
