from .config import Settings
from .embeddings import ColQwen2Embedder
from .models import RetrievalResult
from .store import PageStore

_embedder: ColQwen2Embedder | None = None


def _get_embedder(settings: Settings) -> ColQwen2Embedder:
    global _embedder
    if _embedder is None:
        _embedder = ColQwen2Embedder(settings)
    return _embedder


def query(
    settings: Settings, text: str, top_k: int = 5, docs: list[str] | None = None
) -> list[RetrievalResult]:
    embedder = _get_embedder(settings)
    store = PageStore(settings.qdrant_url, settings.qdrant_api_key, settings.qdrant_collection)

    [query_vector] = embedder.embed_queries([text])
    return store.search(query_vector, top_k, docs)
