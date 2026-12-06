/** Numeric summaries and distribution helpers shared by analytics reports. */
import type { CandidateRow } from "../models/dataset.ts";
import type { CounterEntry, NumericSummary } from "./report_types.ts";

export function rowKey(row: CandidateRow): string {
	if (typeof row.instance_id === "string" && row.instance_id.length > 0) return row.instance_id;
	return `${row.repo}#${row.number}`;
}

export function pct(n: number, total: number): number {
	if (total === 0) return 0;
	return Number(((n / total) * 100).toFixed(3));
}

export function inc(map: Map<string, number>, key: string | null | undefined): void {
	if (!key) return;
	map.set(key, (map.get(key) ?? 0) + 1);
}

export function incMany(map: Map<string, number>, values: unknown): void {
	if (!Array.isArray(values)) return;
	for (const value of values) {
		if (typeof value === "string" && value.length > 0) inc(map, value);
	}
}

export function topEntries(
	map: Map<string, number>,
	top: number,
	denominator?: number,
): CounterEntry[] {
	const total = denominator ?? [...map.values()].reduce((acc, count) => acc + count, 0);
	return [...map.entries()]
		.sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
		.slice(0, top)
		.map(([key, count]) => ({ key, count, percent: pct(count, total) }));
}

export function mergeYear(row: CandidateRow): string | null {
	const stamp = row.mergedAt ?? row.closedAt ?? row.createdAt ?? row.created_at;
	return typeof stamp === "string" && stamp.length >= 4 ? stamp.slice(0, 4) : null;
}

export function yearFromDate(value: string | null | undefined): string | null {
	return typeof value === "string" && value.length >= 4 ? value.slice(0, 4) : null;
}

export function issueKey(issue: { repo: string; number: number }): string {
	return `${issue.repo}#${issue.number}`;
}

export function issueLabel(issue: { repo: string; number: number; title?: string }): string {
	const title = typeof issue.title === "string" && issue.title.length > 0 ? ` ${issue.title}` : "";
	return `${issue.repo}#${issue.number}${title}`;
}

export function bucketChangedLines(n: number): string {
	if (n <= 50) return "0-50";
	if (n <= 200) return "51-200";
	if (n <= 500) return "201-500";
	if (n <= 1000) return "501-1000";
	if (n <= 5000) return "1001-5000";
	return ">5000";
}

export function bucketChangedFiles(n: number): string {
	if (n <= 1) return "0-1";
	if (n <= 5) return "2-5";
	if (n <= 20) return "6-20";
	if (n <= 50) return "21-50";
	if (n <= 150) return "51-150";
	return ">150";
}

export function boolCount(value: unknown): boolean {
	return value === true;
}

export function finiteNumber(value: unknown): number {
	return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

export class NumberStats {
	count = 0;
	sum = 0;
	min: number | null = null;
	max: number | null = null;

	add(value: unknown): void {
		if (typeof value !== "number" || !Number.isFinite(value)) return;
		this.count++;
		this.sum += value;
		this.min = this.min === null ? value : Math.min(this.min, value);
		this.max = this.max === null ? value : Math.max(this.max, value);
	}

	toJSON(): NumericSummary {
		return {
			count: this.count,
			sum: this.sum,
			min: this.min,
			max: this.max,
			mean: this.count > 0 ? Number((this.sum / this.count).toFixed(3)) : null,
		};
	}
}

export class LanguageTotals {
	prs = 0;
	files = 0;
	additions = 0;
	deletions = 0;
	changedLines = 0;
}

export const DEFAULT_REPO_STAR_THRESHOLD = 100;
