import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    qdrant_url: str = os.getenv("QDRANT_URL", "http://localhost:6333")
    qdrant_api_key: str | None = os.getenv("QDRANT_API_KEY") or None
    qdrant_collection: str = os.getenv("QDRANT_COLLECTION", "pqc_specs")
    colpali_model: str = os.getenv("COLPALI_MODEL", "vidore/colqwen2-v1.0")
    colpali_revision: str = os.getenv("COLPALI_REVISION", "2b6ac8fb37f46a49e4841e599583d00ae8a20117")
    colpali_base_model: str = os.getenv("COLPALI_BASE_MODEL", "vidore/colqwen2-base")
    colpali_base_revision: str = os.getenv("COLPALI_BASE_REVISION", "9fe8a713422a7cb4ef79ca77a09b381ee2243101")
    # The harness's hash-locked copies of the final FIPS documents.
    corpus_dir: Path = Path(os.getenv("CORPUS_DIR", "../harness/specs"))
    data_dir: Path = Path(os.getenv("DATA_DIR", "./data"))
    raster_dpi: int = int(os.getenv("RASTER_DPI", "200"))

    @property
    def image_dir(self) -> Path:
        return self.data_dir / "images"


settings = Settings()
