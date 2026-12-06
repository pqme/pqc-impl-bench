from PIL import Image

from .config import Settings
from .embeddings import ColQwen2Embedder
from .rasterize import rasterize_corpus
from .store import PageStore

BATCH_SIZE = 1


def ingest(settings: Settings) -> int:
    pages = rasterize_corpus(settings.corpus_dir, settings.image_dir, settings.raster_dpi)

    embedder = ColQwen2Embedder(settings)
    store = PageStore(settings.qdrant_url, settings.qdrant_api_key, settings.qdrant_collection)
    store.recreate_collection()  # a fresh index each time, so stale pages never linger

    for i in range(0, len(pages), BATCH_SIZE):
        batch = pages[i : i + BATCH_SIZE]
        images = [Image.open(p.image_path) for p in batch]
        embeddings = embedder.embed_images(images)
        store.upsert(batch, embeddings)

    return len(pages)
