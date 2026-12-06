/**
 * File-system layout for the PQC candidate scraper.
 *
 *   pqc_scraping/
 *     scraper/                  ← code
 *     data/
 *       pqc_candidates.jsonl
 *
 * `PROJECT_ROOT` resolves to the directory that contains `scraper/`, so the
 * package stays self-contained no matter where commands are invoked from.
 */

import { fromFileUrl, join, resolve } from "@std/path";

/** Directory of this file: `pqc_scraping/scraper/lib`. */
const THIS_DIR = fromFileUrl(new URL(".", import.meta.url));

/** Project root: `pqc_scraping/`. */
export const PROJECT_ROOT = resolve(THIS_DIR, "..", "..");

export const DATA_DIR = join(PROJECT_ROOT, "data");

export async function ensureDir(path: string): Promise<void> {
	await Deno.mkdir(path, { recursive: true });
}
