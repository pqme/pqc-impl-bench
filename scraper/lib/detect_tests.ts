import { languageForFile } from "./classify_files.ts";
import type { PullFile } from "../models/enrichment.ts";

export function isTestFile(path: string): boolean {
	const p = path.toLowerCase();
	const padded = `/${p}`;
	const file = p.split("/").at(-1) ?? p;

	return (
		padded.includes("/test/") ||
		padded.includes("/tests/") ||
		padded.includes("/testing/") ||
		padded.includes("/__tests__/") ||
		padded.includes("/integration_test/") ||
		padded.includes("/integration_tests/") ||
		padded.includes("/integration-tests/") ||
		padded.includes("/fuzz/") ||
		padded.includes("/fuzzing/") ||
		padded.includes("/fuzzer/") ||
		padded.includes("/tests-") ||
		padded.includes("/test-") ||
		padded.includes("-tests/") ||
		file.startsWith("test_") ||
		file.startsWith("test-") ||
		file.endsWith("_test.py") ||
		file.endsWith("_test.go") ||
		file.endsWith("_test.rs") ||
		file.endsWith("_test.c") ||
		file.endsWith("_test.cc") ||
		file.endsWith("_test.cpp") ||
		file.endsWith("_tests.rs") ||
		file.endsWith("_tests.c") ||
		file.endsWith("_tests.cc") ||
		file.endsWith("_tests.cpp") ||
		file.endsWith("_spec.rb") ||
		file.endsWith("_test.rb") ||
		file.endsWith(".bats") ||
		(file.includes("test") && file.endsWith(".cmake")) ||
		file.endsWith(".test.js") ||
		file.endsWith(".test.jsx") ||
		file.endsWith(".test.ts") ||
		file.endsWith(".test.tsx") ||
		file.endsWith(".test.cjs") ||
		file.endsWith(".test.mjs") ||
		file.endsWith(".spec.js") ||
		file.endsWith(".spec.jsx") ||
		file.endsWith(".spec.ts") ||
		file.endsWith(".spec.tsx") ||
		file.endsWith(".spec.cjs") ||
		file.endsWith(".spec.mjs")
	);
}

function addedPatchLines(patch: string | undefined): string[] {
	if (!patch) return [];
	return patch
		.split("\n")
		.filter((line) => line.startsWith("+") && !line.startsWith("+++"))
		.map((line) => line.slice(1).trim());
}

function hasRustInlineTestMarker(file: PullFile): boolean {
	if (languageForFile(file.filename) !== "Rust") return false;
	const addedLines = addedPatchLines(file.patch);
	if (addedLines.length === 0) return false;

	let sawCfgTest = false;
	for (const line of addedLines) {
		if (/^#\[\s*test\s*\]/.test(line)) return true;
		if (/^#\[\s*[\w:]+::test(?:\s*\([^)]*\))?\s*\]/.test(line)) return true;
		if (/^#\[\s*cfg\s*\(\s*test\s*\)\s*\]/.test(line)) sawCfgTest = true;
		if (/^mod\s+tests\b/.test(line) && sawCfgTest) return true;
		if (/\b(?:proptest|quickcheck|rstest)!\s*\{?/.test(line)) return true;
	}

	return false;
}

function hasPythonInlineTestMarker(file: PullFile): boolean {
	if (languageForFile(file.filename) !== "Python") return false;
	return addedPatchLines(file.patch).some((line) =>
		/^(?:async\s+)?def\s+test_[\w_]*\s*\(/.test(line) ||
		/^class\s+\w*Test\w*\s*\([^)]*(?:unittest\.)?TestCase/.test(line) ||
		/^@pytest\.mark\./.test(line) ||
		/\b(?:pytest|unittest)\./.test(line) ||
		line.startsWith(">>>")
	);
}

function hasJvmInlineTestMarker(file: PullFile): boolean {
	const language = languageForFile(file.filename);
	if (!["Java", "Kotlin", "Scala"].includes(language ?? "")) return false;
	return addedPatchLines(file.patch).some((line) =>
		/^@(?:[\w.]+\.)?(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b/.test(
			line,
		) ||
		/^import\s+org\.junit\./.test(line) ||
		/^import\s+org\.assertj\./.test(line) ||
		/^import\s+org\.scalatest\./.test(line) ||
		/\b(?:test|property)\s*\(\s*["']/.test(line)
	);
}

function hasJavaScriptInlineTestMarker(file: PullFile): boolean {
	const language = languageForFile(file.filename);
	if (!["JavaScript", "TypeScript"].includes(language ?? "")) return false;
	return addedPatchLines(file.patch).some((line) =>
		/^(?:describe|it|test)(?:\.(?:only|skip|each|concurrent|serial|todo))*\s*\(/.test(line) ||
		/^import\s+.*\b(?:describe|it|test|expect)\b.*\bfrom\s+["'](?:vitest|jest|@jest\/globals|node:test)["']/
			.test(line)
	);
}

function hasRubyInlineTestMarker(file: PullFile): boolean {
	if (languageForFile(file.filename) !== "Ruby") return false;
	return addedPatchLines(file.patch).some((line) =>
		/^(?:describe|context)\s+["'\w]/.test(line) ||
		/^it\s+["']/.test(line) ||
		/^class\s+\w+Test\s*<\s*(?:Minitest::Test|Test::Unit::TestCase)/.test(line) ||
		/\bRSpec\.describe\b/.test(line)
	);
}

function hasCppInlineTestMarker(file: PullFile): boolean {
	const language = languageForFile(file.filename);
	if (
		!["C", "C++", "C/C++ Header", "C++ Header", "Objective-C", "Objective-C++"].includes(
			language ?? "",
		)
	) {
		return false;
	}
	return addedPatchLines(file.patch).some((line) =>
		/^(?:TEST|TEST_F|TEST_P|TYPED_TEST|TYPED_TEST_P|TEST_CASE|SCENARIO|BOOST_AUTO_TEST_CASE|BOOST_FIXTURE_TEST_CASE|TEST_METHOD)\s*\(/
			.test(line) ||
		/^#\s*include\s+[<"].*(?:gtest|gmock|catch2|boost\/test|criterion).*?[>"]/.test(line) ||
		/^@interface\s+\w+\s*:\s*XCTestCase\b/.test(line)
	);
}

function hasCSharpInlineTestMarker(file: PullFile): boolean {
	if (languageForFile(file.filename) !== "C#") return false;
	return addedPatchLines(file.patch).some((line) =>
		/^\[(?:Test|Fact|Theory|TestMethod|DataTestMethod|TestCase|TestCaseSource)(?:\(|\])/.test(
			line,
		) ||
		/^using\s+(?:NUnit\.Framework|Xunit|Microsoft\.VisualStudio\.TestTools\.UnitTesting);/.test(
			line,
		)
	);
}

function hasPhpInlineTestMarker(file: PullFile): boolean {
	if (languageForFile(file.filename) !== "PHP") return false;
	return addedPatchLines(file.patch).some((line) =>
		/^(?:public\s+)?function\s+test\w+\s*\(/.test(line) ||
		/^#\[\s*Test\s*\]/.test(line) ||
		/\bextends\s+TestCase\b/.test(line)
	);
}

function hasElixirInlineTestMarker(file: PullFile): boolean {
	if (languageForFile(file.filename) !== "Elixir") return false;
	return addedPatchLines(file.patch).some((line) =>
		/^use\s+ExUnit\.Case\b/.test(line) ||
		/^test\s+["']/.test(line) ||
		/^describe\s+["']/.test(line)
	);
}

function hasSwiftInlineTestMarker(file: PullFile): boolean {
	if (languageForFile(file.filename) !== "Swift") return false;
	return addedPatchLines(file.patch).some((line) =>
		/^import\s+XCTest\b/.test(line) ||
		/^final\s+class\s+\w+Tests?\s*:\s*XCTestCase\b/.test(line) ||
		/^func\s+test\w+\s*\(/.test(line)
	);
}

export function inlineTestMarkerReason(file: PullFile): string | null {
	if (hasRustInlineTestMarker(file)) return "rust_inline_marker";
	if (hasPythonInlineTestMarker(file)) return "python_inline_marker";
	if (hasJvmInlineTestMarker(file)) return "jvm_inline_marker";
	if (hasJavaScriptInlineTestMarker(file)) return "js_ts_inline_marker";
	if (hasRubyInlineTestMarker(file)) return "ruby_inline_marker";
	if (hasCppInlineTestMarker(file)) return "c_cpp_inline_marker";
	if (hasCSharpInlineTestMarker(file)) return "csharp_inline_marker";
	if (hasPhpInlineTestMarker(file)) return "php_inline_marker";
	if (hasElixirInlineTestMarker(file)) return "elixir_inline_marker";
	if (hasSwiftInlineTestMarker(file)) return "swift_inline_marker";
	return null;
}

export function testDetectionReasons(file: PullFile): string[] {
	const reasons: string[] = [];
	if (isTestFile(file.filename)) reasons.push("path");
	const inlineReason = inlineTestMarkerReason(file);
	if (inlineReason) reasons.push(inlineReason);
	return reasons;
}
