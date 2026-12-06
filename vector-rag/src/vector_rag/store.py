import uuid

from qdrant_client import QdrantClient, models

from .models import Page, RetrievalResult

EMBEDDING_DIM = 128


class PageStore:
    def __init__(self, url: str, api_key: str | None, collection: str):
        self.client = QdrantClient(url=url, api_key=api_key)
        self.collection = collection

    def ensure_collection(self) -> None:
        if self.client.collection_exists(self.collection):
            return
        self._create()

    def recreate_collection(self) -> None:
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self._create()

    def _create(self) -> None:
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config=models.VectorParams(
                size=EMBEDDING_DIM,
                distance=models.Distance.COSINE,
                multivector_config=models.MultiVectorConfig(
                    comparator=models.MultiVectorComparator.MAX_SIM
                ),
            ),
        )
        self.client.create_payload_index(
            self.collection, field_name="doc_id", field_schema=models.PayloadSchemaType.KEYWORD
        )

    def upsert(self, pages: list[Page], embeddings: list[list[list[float]]]) -> None:
        points = [
            models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, page.point_id)),
                vector=vector,
                payload={
                    "doc_id": page.doc_id,
                    "page_num": page.page_num,
                    "image_path": str(page.image_path),
                    "text": page.text,
                },
            )
            for page, vector in zip(pages, embeddings)
        ]
        self.client.upsert(collection_name=self.collection, points=points)

    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count

    def search(
        self, query_vector: list[list[float]], top_k: int, docs: list[str] | None = None
    ) -> list[RetrievalResult]:
        query_filter = None
        if docs is not None:
            query_filter = models.Filter(
                must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=docs))]
            )
        hits = self.client.query_points(
            collection_name=self.collection,
            query=query_vector,
            query_filter=query_filter,
            limit=top_k,
        ).points
        return [
            RetrievalResult(
                doc_id=hit.payload["doc_id"],
                page_num=hit.payload["page_num"],
                image_path=hit.payload["image_path"],
                score=hit.score,
                text=hit.payload.get("text", ""),
            )
            for hit in hits
        ]
