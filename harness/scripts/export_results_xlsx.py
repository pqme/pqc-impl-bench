"""Export graded results for every model to an .xlsx workbook.

    python3 scripts/export_results_xlsx.py [--out out/results.xlsx] [--models a,b]

Finds every run under out/evaluation/ and reads its kind (correctness, conformance, statement-only
or no-spec ablation) from the run's run.json; nothing is re-graded. A model in MODEL_NAMES (or
--models) appears once any of its attempts is graded. Sheets:
  Results  one column group per model: Correctness (PR), Conformance (ACVP), and, for models
           with ablation runs, Statement only and No spec (PR and ACVP). Cells: cases passed / total. Footer: mean pass rate,
           test cases passed / total, build and test failures, tasks graded
  Details  one row per model, run, task and metric (Results reads from it)
  Notes    runs used, outcome rules, manual exceptions
Needs openpyxl (system python3; the harness venv does not have it).
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as col

HARNESS = Path(__file__).resolve().parents[1]
OUT = HARNESS / "out"

TASKS = [  # (label, algorithm, instance id), in the paper's order
    ("CIRCL-470", "ML-KEM", "cloudflare__circl-470"),
    ("OpenJDK-21478", "ML-KEM", "openjdk__jdk-21478"),
    ("OpenSSL-26715-b", "ML-KEM", "openssl__openssl-26715-b"),
    ("Orion-431", "ML-KEM", "orion-rs__orion-431"),
    ("Botan-3893", "ML-KEM", "randombit__botan-3893"),
    ("CIRCL-480", "ML-DSA", "cloudflare__circl-480"),
    ("RustCrypto-877", "ML-DSA", "RustCrypto__signatures-877"),
    ("Pascal-115", "ML-DSA", "Xor-el__CryptoLib4Pascal-115"),
    ("liboqs-1919", "ML-DSA", "open-quantum-safe__liboqs-1919"),
    ("OpenJDK-21364", "ML-DSA", "openjdk__jdk-21364"),
    ("OpenSSL-26715-a", "ML-DSA", "openssl__openssl-26715-a"),
    ("Orion-654", "ML-DSA", "orion-rs__orion-654"),
    ("V-26711", "ML-DSA", "vlang__v-26711"),
    ("CIRCL-512", "SLH-DSA", "cloudflare__circl-512"),
    ("liboqs-2175", "SLH-DSA", "open-quantum-safe__liboqs-2175"),
]
MODEL_NAMES = {  # model id -> display name; also the column order and the default model set
    "gpt-6.1-sol": "GPT-6.1-Sol",
    "kimi-k3.1-pro": "Kimi K3.1 Pro",
    "claude-sonnet-5.5": "Claude Sonnet 5.5",
    "glm-5.3-flashx": "GLM-5.3-FlashX",
}
KINDS = {  # (setting, task_detail, spec_access) -> run kind
    ("correctness", "full", "rag"): "Correctness",
    ("conformance", "full", "rag"): "Conformance",
    ("conformance", "statement", "rag"): "Statement only",
    ("conformance", "full", "none"): "No spec",
}
METRICS = {"pr": "PR", "acvp": "ACVP"}
# Results columns per model: (section, header, run kind, metric). Ablation columns appear only for
# models that have an ablation run.
MAIN_COLUMNS = [("Main", "Correctness (PR)", "Correctness", "pr"),
                ("Main", "Conformance (ACVP)", "Conformance", "acvp")]
ABLATION_COLUMNS = [("Statement only", "PR", "Statement only", "pr"),
                    ("Statement only", "ACVP", "Statement only", "acvp"),
                    ("No spec", "PR", "No spec", "pr"),
                    ("No spec", "ACVP", "No spec", "acvp")]
ABLATION_KINDS = {"Statement only", "No spec"}

PASS, BUILD, TEST, EMPTY = "Pass", "Build failure", "Test failure", "Empty patch"
# (run id, metric, instance id) -> (outcome, reason), for cells the outcome rules get wrong.
MANUAL_OUTCOMES = {
    ("20261117-rag-stmt-e598a8a7", "pr", "vlang__v-26711"):
        (BUILD, "PR test file does not compile against the patch (grader: INCOMPLETE)."),
    ("20261118-rag-ac136979", "pr", "vlang__v-26711"):
        (BUILD, "mldsa_test.v does not compile: core.v:279 cannot use u32 as int (grader: INCOMPLETE)."),
    # The grader marks a vector set BUILD_ERROR when its driver crashes at run time, too.
    ("20261118-rag-e8b6360d", "acvp", "cloudflare__circl-470"):
        (TEST, "Driver compiles; keyGen passes 50/75, both encapDecap sets panic (slice bounds out of range)."),
    ("20261118-rag-e8b6360d", "acvp", "vlang__v-26711"):
        (TEST, "Driver compiles; sigGen/sigGen-tr1 fail at run time (invalid private key length, V panic)."),
    ("20261119-rag-58e140d8", "acvp", "openssl__openssl-26715-a"):
        (TEST, "Driver compiles; keyGen passes, the signing helper gives no reply to DSA_SIGN/DSA_VERIFY."),
}
# (run id, metric, instance id) -> short note, shown as a cell comment.
CELL_NOTES = {
    ("20261117-rag-stmt-e598a8a7", "acvp", "orion-rs__orion-431"):
        "Graded NOT_RUN (driver text check missed a macro-defined module); manual build: 18 errors.",
    ("20261117-rag-stmt-e598a8a7", "acvp", "Xor-el__CryptoLib4Pascal-115"):
        "Graded NOT_RUN: unit named ClpIMLDsa… instead of ClpIMlDsa….",
    ("20261117-rag-stmt-e598a8a7", "acvp", "cloudflare__circl-480"):
        "keyGen passed (75 cases); the other 3 vector-set drivers did not compile.",
    ("20261117-rag-stmt-e598a8a7", "pr", "vlang__v-26711"):
        "PR test file does not compile against the patch's public_key().",
    ("20261117-rag-stmt-e598a8a7", "pr", "open-quantum-safe__liboqs-2175"):
        "Builds; test_sig fails for all 12 parameter sets.",
    ("20261119-rag-58e140d8", "acvp", "Xor-el__CryptoLib4Pascal-115"):
        "Grader HARNESS_ERROR: the patch's debug Writeln lines corrupt driver JSON; recorded 0/1,335.",
}

FONT, NAVY, BLUE, PALE, GREY, RULE = "Arial", "1F3864", "2F5597", "DEE6F2", "808080", "BFBFBF"
ICON = {PASS: "", BUILD: "🔨 ", TEST: "❌ ", EMPTY: "⬜ "}  # prefix in each Results cell
LEGEND = "🔨 build failure · ❌ test failure · ⬜ empty patch · –: not graded · hover a cell for notes"
STYLE = {PASS: (None, "000000"), BUILD: ("F8CBAD", "833C0B"), TEST: ("FFE699", "7F6000"),
         EMPTY: ("D9D9D9", "404040")}
RATE = "[=1]0%;0.0%"
HAIR = Side(style="thin", color=RULE)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def font(bold=False, size=10, color="000000"):
    return Font(name=FONT, bold=bold, size=size, color=color)


def fill(color):
    return PatternFill("solid", fgColor=color) if color else PatternFill()


# ---------------------------------------------------------------- data

def discover(models: set[str] | None):
    """(model, kind) -> run dir, picking the run with the most graded tasks (then the newest)."""
    candidates = defaultdict(list)
    for run_json in sorted(OUT.glob("inference/*/*/*/run.json")):
        meta = json.loads(run_json.read_text())
        spec = meta.get("spec", {})
        kind = KINDS.get((meta["setting"], spec.get("task_detail", "full"), spec.get("spec_access", "rag")))
        if kind is None or (models and meta["model"] not in models):
            continue
        run_dir = OUT / "evaluation" / meta["setting"] / meta["model"] / meta["run_id"]
        graded = sum(any((run_dir / iid / "s0" / f).is_file() for f in ("result.json", "manual-result.json"))
                     for _, _, iid in TASKS)
        if graded:
            candidates[meta["model"], kind].append((graded, meta["run_id"], run_dir))
    return {key: max(runs)[2] for key, runs in candidates.items()}


def outcome(attempt: Path, metric: str, passed: int, total: int, run_id: str, iid: str) -> str:
    if passed == total:
        return PASS
    result_path = attempt / "result.json"
    manual = attempt / "manual-result.json"
    if result_path.is_file():
        if json.loads(result_path.read_text()).get("verdict") == "EMPTY_PATCH":
            return EMPTY  # the agent left no changes; nothing was built or tested
    elif metric == "acvp" and manual.is_file():  # recorded by hand, with its reason
        return json.loads(manual.read_text())["acvp_outcome"]
    if (run_id, metric, iid) in MANUAL_OUTCOMES:
        return MANUAL_OUTCOMES[run_id, metric, iid][0]
    if metric == "pr":
        state = json.loads((attempt / "pr_cases" / "summary.json").read_text())["results"][0]["state"]
        return BUILD if state == "BUILD_ERROR" else TEST
    report = json.loads((attempt / "acvp" / "report.json").read_text())
    states = {v["state"] for v in report["vector_sets"]}
    return BUILD if states & {"BUILD_ERROR", "NOT_RUN"} else TEST  # a patch was applied


def collect(runs):
    """Rows for the Details sheet: model, kind, run id, task, metric, passed, total, outcome."""
    rows = []
    for (model, kind), run_dir in runs.items():
        metrics = ["pr"] if kind == "Correctness" else ["pr", "acvp"]
        for label, alg, iid in TASKS:
            path = run_dir / iid / "s0" / "result.json"
            if not path.is_file():  # an attempt the grader could not score, recorded by hand
                path = path.with_name("manual-result.json")
            result = json.loads(path.read_text()) if path.is_file() else None
            for metric in metrics:
                counts = (result or {}).get("pr_cases" if metric == "pr" else "acvp") or {}
                if not (result and result.get("scored") and counts.get("total")):
                    continue
                passed, total = counts["passed"], counts["total"]
                rows.append(dict(model=model, kind=kind, run_id=run_dir.name, alg=alg, task=label,
                                 iid=iid, metric=metric, passed=passed, total=total,
                                 outcome=outcome(path.parent, metric, passed, total, run_dir.name, iid)))
    order = {m: i for i, m in enumerate(MODEL_NAMES)}
    kinds = list(KINDS.values())
    task_order = {iid: i for i, (_, _, iid) in enumerate(TASKS)}
    rows.sort(key=lambda r: (order.get(r["model"], 99), r["model"], kinds.index(r["kind"]),
                             r["metric"], task_order[r["iid"]]))
    return rows


# ---------------------------------------------------------------- sheets

def header(ws, row, column, value, color=NAVY, end_row=None, end_column=None):
    if end_row or end_column:
        ws.merge_cells(start_row=row, start_column=column, end_row=end_row or row,
                       end_column=end_column or column)
    for r in range(row, (end_row or row) + 1):
        for c in range(column, (end_column or column) + 1):
            ws.cell(r, c).fill = fill(color)
    cell = ws.cell(row, column, value)
    cell.font = font(bold=True, color="FFFFFF")
    cell.alignment = CENTER


def paint(cell, result):
    background, colour = STYLE[result]
    cell.fill = fill(background)
    cell.font = font(bold=result != PASS, color=colour)


def write_details(ws, rows):
    heads = ["Model", "Run", "Run ID", "Algorithm", "Task", "Instance ID", "Metric",
             "Passed", "Total", "Pass rate", "Outcome"]
    for c, name in enumerate(heads, 1):
        header(ws, 1, c, name)
    index = {}
    for r, row in enumerate(rows, 2):
        values = [MODEL_NAMES.get(row["model"], row["model"]), row["kind"], row["run_id"], row["alg"],
                  row["task"], row["iid"], METRICS[row["metric"]], row["passed"], row["total"]]
        for c, value in enumerate(values, 1):
            ws.cell(r, c, value).font = font()
        ws.cell(r, 8).number_format = ws.cell(r, 9).number_format = "#,##0"
        rate = ws.cell(r, 10, f"=IF(I{r}=0,0,H{r}/I{r})")
        rate.number_format = RATE
        rate.font = font()
        paint(ws.cell(r, 11, row["outcome"]), row["outcome"])
        index[row["model"], row["kind"], row["metric"], row["iid"]] = (r, row)
    for c, width in enumerate([16, 14, 26, 9, 16, 30, 7, 8, 8, 9, 13], 1):
        ws.column_dimensions[col(c)].width = width
    ws.auto_filter.ref = f"A1:K{max(len(rows) + 1, 2)}"
    ws.freeze_panes = "A2"
    return index


def write_grid(ws, title, layout, index):
    """layout: [(model, [(section, header, kind, metric)])]; one column group per model."""
    dmax = max((r for r, _ in index.values()), default=2)  # last Details row
    ws.sheet_view.showGridLines = False
    ws["A1"] = title
    ws["A1"].font = font(bold=True, size=13, color=NAVY)
    ws["A2"] = LEGEND
    ws["A2"].font = font(size=9, color="595959")
    h1, h2, h3, first = 3, 4, 5, 6
    header(ws, h1, 1, "Algorithm", end_row=h3)
    header(ws, h1, 2, "Task", end_row=h3)
    cols = []  # (column number, model, kind, metric)
    c = 3
    for model, columns in layout:
        header(ws, h1, c, MODEL_NAMES.get(model, model), end_column=c + len(columns) - 1)
        k = 0
        while k < len(columns):  # section header over its adjacent columns
            end = k
            while end + 1 < len(columns) and columns[end + 1][0] == columns[k][0]:
                end += 1
            if end > k:
                header(ws, h2, c + k, columns[k][0], color=BLUE, end_column=c + end)
                for j in range(k, end + 1):
                    header(ws, h3, c + j, columns[j][1], color=BLUE)
            else:  # a lone column: its header spans both rows
                header(ws, h2, c + k, columns[k][1], color=BLUE, end_row=h3)
            k = end + 1
        for _, _, kind, metric in columns:
            cols.append((c, model, kind, metric))
            c += 1
    last = first + len(TASKS) - 1
    end_col = c - 1
    for i, (label, alg, iid) in enumerate(TASKS):
        r = first + i
        ws.cell(r, 2, label).font = font(bold=True)
        for c, model, kind, metric in cols:
            cell = ws.cell(r, c)
            cell.alignment = CENTER
            found = index.get((model, kind, metric, iid))
            if not found:
                cell.value = "–"
                cell.font = font(color=GREY)
                continue
            dr, row = found  # its Details row, e.g. "❌ 42% (75/180)"
            cell.value = (f'="{ICON[row["outcome"]]}"&TEXT(Details!J{dr},"0%")&" ("&'
                          f'TEXT(Details!H{dr},"#,##0")&"/"&TEXT(Details!I{dr},"#,##0")&")"')
            paint(cell, row["outcome"])
            note = CELL_NOTES.get((row["run_id"], metric, iid))
            if note:
                cell.comment = Comment(note, "results")
        for c in range(2, end_col + 1):
            ws.cell(r, c).border = Border(bottom=HAIR)
    r = first  # algorithm labels, merged per block
    while r <= last:
        end = r
        while end < last and TASKS[end + 1 - first][1] == TASKS[r - first][1]:
            end += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=end, end_column=1)
        for rr in range(r, end + 1):
            ws.cell(rr, 1).fill = fill(PALE)
        cell = ws.cell(r, 1, TASKS[r - first][1])
        cell.font = font(bold=True, color=NAVY)
        cell.alignment = CENTER
        for c in range(1, end_col + 1):
            ws.cell(end, c).border = Border(bottom=Side(style="medium", color=NAVY))
        r = end + 1

    footer = [("Mean", "mean"), ("Cases passed", "cases"), (BUILD + "s", BUILD), (TEST + "s", TEST),
              ("Graded", "graded")]
    for j, (label, what) in enumerate(footer):
        r = last + 1 + j
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        cell = ws.cell(r, 1, label)
        cell.font = font(bold=True, color=NAVY)
        cell.alignment = Alignment(horizontal="right")
        for c, model, kind, metric in cols:
            match = (f'Details!$A:$A,"{MODEL_NAMES.get(model, model)}",Details!$B:$B,"{kind}",'
                     f'Details!$G:$G,"{METRICS[metric]}"')
            crit = match + ",Details!$K:$K,"
            cases = (f'=TEXT(SUMIFS(Details!$H:$H,{match}),"#,##0")&" / "&'
                     f'TEXT(SUMIFS(Details!$I:$I,{match}),"#,##0")')
            # Mean of per-task rates with SUMPRODUCT/COUNTIFS: AVERAGEIFS and IFERROR show #NAME?
            # in some spreadsheet apps.
            name = MODEL_NAMES.get(model, model)
            picked = (f'(Details!$A$2:$A${dmax}="{name}")*(Details!$B$2:$B${dmax}="{kind}")'
                      f'*(Details!$G$2:$G${dmax}="{METRICS[metric]}")')
            mean = (f'=IF(COUNTIFS({match})=0,"–",'
                    f'TEXT(SUMPRODUCT({picked}*Details!$J$2:$J${dmax})/COUNTIFS({match}),"0.0%")'
                    f'&" ("&COUNTIFS({match})&" tasks)")')  # e.g. "93.7% (15 tasks)"
            formula = {"mean": mean,
                       "cases": cases,
                       BUILD: f'=COUNTIFS({crit}"{BUILD}")',
                       TEST: f'=COUNTIFS({crit}"{TEST}")',
                       "graded": f'=COUNTIFS({match})&"/{len(TASKS)}"'}[what]
            cell = ws.cell(r, c, formula)
            cell.alignment = CENTER
            cell.font = font(bold=what == "mean", color=NAVY if what == "mean" else "000000")
        for c in range(1, end_col + 1):
            ws.cell(r, c).fill = fill(PALE) if j == 0 else PatternFill()
            ws.cell(r, c).border = Border(bottom=HAIR)
    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["B"].width = 17
    for c in range(3, end_col + 1):
        ws.column_dimensions[col(c)].width = 19  # fits "100% (4,908/4,908)" and "15,351 / 15,351"
    ws.row_dimensions[h2].height = 18
    ws.row_dimensions[h3].height = 28  # "Conformance (ACVP)" wraps
    ws.freeze_panes = ws.cell(first, 3)


def write_notes(ws, runs):
    ws.sheet_view.showGridLines = False
    ws["A1"] = "Notes"
    ws["A1"].font = font(bold=True, size=13, color=NAVY)
    lines = [
        ("Cells", "Outcome icon, pass rate and test cases passed/total for that task; colour gives the outcome. Mean pass rate is the "
                   "unweighted mean of per-task pass rates over graded tasks."),
        ("Colours", "Orange: build failure (tests or ACVP driver do not compile). Yellow: test failure. "
                    "Grey: empty patch (no changes). –: not graded."),
        ("Outcome rules", "PR: build failure if the run state is BUILD_ERROR. "
                          "ACVP: build failure if any vector set is BUILD_ERROR or NOT_RUN."),
        ("Ablations", "Conformance setting (ACVP task text), compared with the main Conformance run."),
    ]
    lines += [(f"Exception: {iid}", f"{run_id} {metric}: {result}. {why}")
              for (run_id, metric, iid), (result, why) in MANUAL_OUTCOMES.items()]
    lines += [(f"Run: {MODEL_NAMES.get(model, model)} / {kind}", str(run_dir.relative_to(HARNESS)))
              for (model, kind), run_dir in sorted(runs.items())]
    for r, (key, text) in enumerate(lines, 3):
        ws.cell(r, 1, key).font = font(bold=True)
        ws.cell(r, 2, text).font = font()
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 100


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT / "results.xlsx")
    parser.add_argument("--models", help="comma-separated model ids (default: the models in MODEL_NAMES)")
    args = parser.parse_args()
    runs = discover(set(args.models.split(",")) if args.models else set(MODEL_NAMES))
    rows = collect(runs)
    present = {r["model"] for r in rows}
    models = [m for m in MODEL_NAMES if m in present] + sorted(present - set(MODEL_NAMES))

    wb = Workbook()
    results = wb.active
    results.title = "Results"
    details, notes = wb.create_sheet("Details"), wb.create_sheet("Notes")
    index = write_details(details, rows)
    layout = [(m, MAIN_COLUMNS + (ABLATION_COLUMNS if any((m, k) in runs for k in ABLATION_KINDS) else []))
              for m in models]
    write_grid(results, "PQCImpl-Bench results", layout, index)
    write_notes(notes, runs)
    wb.calculation.fullCalcOnLoad = True  # openpyxl stores no cached values; compute on open
    args.out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.out)
    for (model, kind), run_dir in sorted(runs.items()):
        n = sum(1 for r in rows if r["model"] == model and r["kind"] == kind and r["metric"] == "pr")
        print(f"{model:18s} {kind:15s} {run_dir.name}  {n}/{len(TASKS)} graded")
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
