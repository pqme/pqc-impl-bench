export function fileExtension(path: string): string {
	const file = path.toLowerCase().split("/").at(-1) ?? path.toLowerCase();
	const index = file.lastIndexOf(".");
	if (index <= 0 || index === file.length - 1) return "";
	return file.slice(index + 1);
}

export function languageForFile(path: string | undefined): string | null {
	if (!path) return null;
	const file = path.toLowerCase().split("/").at(-1) ?? path.toLowerCase();
	const ext = fileExtension(path);
	if (file === "cmakelists.txt" || ext === "cmake") return "CMake";
	if (file === "makefile" || file.endsWith(".mk") || ext === "mk") return "Make";
	if (file === "dockerfile" || file.startsWith("dockerfile.")) return "Dockerfile";
	if (file === "go.mod" || file === "go.sum") return "Go";
	if (file === "cargo.toml" || file === "cargo.lock") return "Rust";
	if (file === "package.json" || file === "package-lock.json") return "JavaScript";
	if (file === "pyproject.toml" || file === "requirements.txt") return "Python";
	const byExt: Record<string, string> = {
		am: "Automake",
		asm: "Assembly",
		bzl: "Starlark",
		c: "C",
		h: "C/C++ Header",
		cc: "C++",
		cfg: "Config",
		clj: "Clojure",
		cljc: "Clojure",
		cljs: "ClojureScript",
		conf: "Config",
		hh: "C++ Header",
		cpp: "C++",
		cxx: "C++",
		hpp: "C++ Header",
		hxx: "C++ Header",
		css: "CSS",
		ec: "EasyCrypt",
		rs: "Rust",
		go: "Go",
		gradle: "Gradle",
		java: "Java",
		kt: "Kotlin",
		kts: "Kotlin",
		py: "Python",
		rb: "Ruby",
		js: "JavaScript",
		jsx: "JavaScript",
		json: "JSON",
		ts: "TypeScript",
		tsx: "TypeScript",
		swift: "Swift",
		m: "Objective-C",
		mm: "Objective-C++",
		cs: "C#",
		fs: "F#",
		fsi: "F#",
		fsx: "F#",
		fst: "F*",
		fsti: "F*",
		scala: "Scala",
		sc: "Scala",
		erl: "Erlang",
		ex: "Elixir",
		exs: "Elixir",
		hs: "Haskell",
		html: "HTML",
		lua: "Lua",
		ml: "OCaml",
		mli: "OCaml",
		mll: "OCaml",
		mly: "OCaml",
		mod: "Go",
		php: "PHP",
		pl: "Perl",
		pm: "Perl",
		proto: "Protocol Buffers",
		ps1: "PowerShell",
		psd1: "PowerShell",
		psm1: "PowerShell",
		sh: "Shell",
		bash: "Shell",
		zig: "Zig",
		sol: "Solidity",
		vy: "Vyper",
		move: "Move",
		nix: "Nix",
		patch: "Patch",
		md: "Markdown",
		markdown: "Markdown",
		mdx: "Markdown",
		rst: "reStructuredText",
		adoc: "AsciiDoc",
		toml: "TOML",
		xml: "XML",
		yaml: "YAML",
		yml: "YAML",
		jsonc: "JSON",
		v: "Verilog",
		vh: "Verilog",
		s: "Assembly",
		S: "Assembly",
		sv: "SystemVerilog",
	};
	return byExt[ext] ?? null;
}

export function isDocsFile(path: string): boolean {
	const p = path.toLowerCase();
	const file = p.split("/").at(-1) ?? p;
	return (
		p.startsWith("docs/") ||
		p.includes("/docs/") ||
		p.startsWith("doc/") ||
		p.includes("/doc/") ||
		p.includes("/documentation/") ||
		file === "readme" ||
		file.startsWith("readme.") ||
		file === "changelog" ||
		file.startsWith("changelog.") ||
		file.endsWith(".md") ||
		file.endsWith(".mdx") ||
		file.endsWith(".rst") ||
		file.endsWith(".adoc") ||
		file.endsWith(".txt")
	);
}

export function isConfigFile(path: string): boolean {
	const p = path.toLowerCase();
	const file = p.split("/").at(-1) ?? p;
	return (
		file === "cmakelists.txt" ||
		file === "makefile" ||
		file === "dockerfile" ||
		file.endsWith(".cmake") ||
		file.endsWith(".mk") ||
		file.endsWith(".toml") ||
		file.endsWith(".yaml") ||
		file.endsWith(".yml") ||
		file.endsWith(".json") ||
		file.endsWith(".ini") ||
		file.endsWith(".cfg") ||
		file.endsWith(".conf")
	);
}

export function isSourceFile(path: string): boolean {
	const ext = fileExtension(path);
	return [
		"c",
		"h",
		"cc",
		"hh",
		"cpp",
		"cxx",
		"hpp",
		"rs",
		"go",
		"java",
		"kt",
		"py",
		"rb",
		"js",
		"jsx",
		"ts",
		"tsx",
		"swift",
		"m",
		"mm",
		"cs",
		"scala",
		"erl",
		"ex",
		"exs",
		"php",
		"sh",
		"bash",
		"zig",
	].includes(ext);
}

export function isCryptoRelevantPath(path: string): boolean {
	const p = path.toLowerCase();
	return [
		"crypto",
		"crypt",
		"tls",
		"ssl",
		"x509",
		"cert",
		"kem",
		"sig",
		"signature",
		"provider",
		"oqs",
		"mlkem",
		"ml-kem",
		"mldsa",
		"ml-dsa",
		"kyber",
		"dilithium",
		"sphincs",
		"slh-dsa",
		"pqc",
		"post-quantum",
		"quantum",
	].some((needle) => p.includes(needle));
}
