from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Page:
    doc_id: str
    page_num: int
    image_path: Path
    text: str = ""

    @property
    def point_id(self) -> str:
        return f"{self.doc_id}_p{self.page_num}"


@dataclass(frozen=True)
class RetrievalResult:
    doc_id: str
    page_num: int
    image_path: Path
    score: float
    text: str = ""
