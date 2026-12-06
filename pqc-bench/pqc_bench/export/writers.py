"""Writing the CSV mirror and the Excel workbook."""

from __future__ import annotations

import csv
from pathlib import Path
def write_csvs(
    out_dir: Path,
    sheets: dict[str, list[dict]],
    summaries: dict[str, list[tuple]],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Remove files from previously enabled sheets so the CSV mirror reflects the
    # current sheet selection rather than retaining stale exports.
    for old_csv in out_dir.glob("*.csv"):
        old_csv.unlink()
    # Flatten each summary tab to a key/value CSV. Preserve the historical
    # lowercase summary.csv filename for the all-instances Summary tab.
    for name, summary in summaries.items():
        filename = "summary.csv" if name == "Summary" else f"{name}.csv"
        with open(out_dir / filename, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            for title, pairs in summary:
                w.writerow([title, ""])
                for label, value in pairs:
                    w.writerow([label, value])
                w.writerow([])
    for name, rows in sheets.items():
        if not rows:
            continue
        with open(out_dir / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()),
                               lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


def write_xlsx(
    out_path: Path,
    sheets: dict[str, list[dict]],
    summaries: dict[str, list[tuple]],
) -> bool:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        return False

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF")
    title_font = Font(bold=True, size=12, color="1F4E78")

    wb = Workbook()

    # --- Summary sheets ---
    def add_summary(name: str, summary: list[tuple], *, active: bool = False):
        ws = wb.active if active else wb.create_sheet(name)
        ws.title = name
        ws["A1"] = f"pqc-bench {name.lower()}"
        ws["A1"].font = Font(bold=True, size=14)
        row_i = 3
        for title, pairs in summary:
            ws.cell(row_i, 1, title).font = title_font
            row_i += 1
            for label, value in pairs:
                ws.cell(row_i, 1, str(label))
                ws.cell(row_i, 2, value)
                row_i += 1
            row_i += 1
        ws.column_dimensions["A"].width = 44
        ws.column_dimensions["B"].width = 16

    for index, (name, summary) in enumerate(summaries.items()):
        add_summary(name, summary, active=index == 0)

    # --- table sheets ---
    def add_table(name: str, rows: list[dict]):
        sh = wb.create_sheet(name)
        if not rows:
            sh["A1"] = "(none)"
            return
        cols = list(rows[0].keys())
        for c, col in enumerate(cols, 1):
            cell = sh.cell(1, c, col)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="top")
        for r, row in enumerate(rows, 2):
            for c, col in enumerate(cols, 1):
                val = row.get(col)
                sh.cell(r, c, ", ".join(val) if isinstance(val, list) else val)
        sh.freeze_panes = "A2"
        sh.auto_filter.ref = sh.dimensions
        if name == "Methodology":
            for cells in sh.iter_rows(min_row=2):
                cells[1].alignment = Alignment(wrap_text=True, vertical="top")
                sh.row_dimensions[cells[0].row].height = 65
        # column widths (capped)
        for c, col in enumerate(cols, 1):
            width = max(len(str(col)), *(len(str(row.get(col, ""))) for row in rows)) + 2
            sh.column_dimensions[get_column_letter(c)].width = min(width, 60)

    for name, rows in sheets.items():
        add_table(name, rows)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return True


# ------------------------------------------------------------------------ main
