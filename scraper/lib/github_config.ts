/** Load token configuration for the shared GitHub client. */
import { load } from "@std/dotenv";
import { join } from "@std/path";
import { PROJECT_ROOT } from "./paths.ts";

// ---------------------------------------------------------------------------
// .env loading

try {
	await load({ envPath: join(PROJECT_ROOT, ".env"), export: true });
} catch (_err) {
	/* no .env file — fine, we'll read from the process environment */
}

export function loadTokens(): string[] {
	const tokens: string[] = [];
	for (let i = 1; i <= 10; i++) {
		const t = Deno.env.get(`GITHUB_TOKEN_${i}`);
		if (t) tokens.push(t);
	}
	if (tokens.length === 0) {
		throw new Error(
			"No GitHub tokens found. Set GITHUB_TOKEN_1 in pqc_scraping/.env (see .env.example).",
		);
	}
	return tokens;
}

type TokenStrategy = "smart" | "round-robin";

export function loadTokenStrategy(): TokenStrategy {
	const value = (Deno.env.get("GITHUB_TOKEN_STRATEGY") ?? "round-robin").trim().toLowerCase();
	if (value === "smart" || value === "round-robin") return value;
	throw new Error("GITHUB_TOKEN_STRATEGY must be either 'smart' or 'round-robin'.");
}
