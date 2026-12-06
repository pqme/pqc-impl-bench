/** Retry a timed-out search at the same cursor with fewer results. */
export function isSearchCapacityError(error: unknown): boolean {
	if (!error || typeof error !== "object") return false;
	const e = error as { status?: number; name?: string; message?: string };
	return [500, 502, 503, 504].includes(e.status ?? 0) ||
		["TimeoutError", "AbortError"].includes(e.name ?? "") ||
		/timed?\s*out|timeout|aborted/i.test(e.message ?? "");
}

export async function fetchWithSmallerPages<T>(
	pageSize: number,
	request: (size: number) => Promise<T>,
	onFallback: (from: number, to: number) => void,
): Promise<{ response: T; pageSize: number }> {
	let size = pageSize;
	while (true) {
		try {
			return { response: await request(size), pageSize: size };
		} catch (error) {
			if (size === 1 || !isSearchCapacityError(error)) throw error;
			const smaller = size > 5 ? 5 : 1;
			onFallback(size, smaller);
			size = smaller;
		}
	}
}
