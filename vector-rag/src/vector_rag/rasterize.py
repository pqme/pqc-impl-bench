from pathlib import Path

import pymupdf as fitz

from .models import Page


def rasterize_pdf(pdf_path: Path, out_dir: Path, dpi: int) -> list[Page]:
    doc_id = pdf_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    zoom = dpi / 72
    matrix = fitz.Matrix(zoom, zoom)

    pages = []
    with fitz.open(pdf_path) as doc:
        for i, page in enumerate(doc, start=1):
            image_path = out_dir / f"{doc_id}_p{i}.png"
            if not image_path.exists():
                pix = page.get_pixmap(matrix=matrix)
                pix.save(image_path)
            # The agent reads text, so each page's extracted text is stored with its embedding.
            text = page.get_text("text", sort=True)
            pages.append(Page(doc_id=doc_id, page_num=i, image_path=image_path, text=text))
    return pages


def rasterize_corpus(corpus_dir: Path, out_dir: Path, dpi: int) -> list[Page]:
    pages = []
    for pdf_path in sorted(corpus_dir.glob("*.pdf")):
        pages.extend(rasterize_pdf(pdf_path, out_dir, dpi))
    return pages
