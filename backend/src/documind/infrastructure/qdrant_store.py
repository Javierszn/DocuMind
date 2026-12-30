from collections.abc import Iterator, Sequence
from dataclasses import asdict
from pathlib import Path
from threading import RLock

from qdrant_client import QdrantClient, models

from documind.domain.entities import DocumentChunk

DIMENSIONS = 768
COLLECTION = "documind_chunks"
VECTOR = "semantic"


def match(field: str, value: str) -> models.FieldCondition:
    return models.FieldCondition(key=field, match=models.MatchValue(value=value))


def to_chunk(point: models.Record) -> DocumentChunk:
    payload = point.payload or {}
    return DocumentChunk(
        id=str(point.id),
        workspace_id=payload["workspace_id"],
        document_id=payload["document_id"],
        document_title=payload["document_title"],
        text=payload["text"],
        page_number=payload.get("page_number"),
        section_title=payload.get("section_title"),
    )


class QdrantVectorStore:
    def __init__(self, path: Path, url: str = "", api_key: str = "") -> None:
        self.client = (
            QdrantClient(url=url, api_key=api_key or None, timeout=15)
            if url
            else QdrantClient(path=str(path), force_disable_check_same_thread=True)
        )
        self.lock = RLock()
        if not self.client.collection_exists(COLLECTION):
            self.client.create_collection(
                COLLECTION,
                vectors_config={
                    VECTOR: models.VectorParams(size=DIMENSIONS, distance=models.Distance.COSINE)
                },
            )
        if url:
            fields = self.client.get_collection(COLLECTION).payload_schema
            for field in ("workspace_id", "document_id", "embedding_model"):
                if field not in fields:
                    self.client.create_payload_index(
                        COLLECTION, field, models.PayloadSchemaType.KEYWORD, wait=True
                    )

    def add(self, chunks: Sequence[DocumentChunk]) -> None:
        with self.lock:
            for offset in range(0, len(chunks), 100):
                self.client.upsert(
                    COLLECTION,
                    points=[
                        models.PointStruct(id=chunk.id, vector={}, payload=asdict(chunk))
                        for chunk in chunks[offset : offset + 100]
                    ],
                    wait=True,
                )

    def scroll(self, query_filter: models.Filter) -> Iterator[DocumentChunk]:
        with self.lock:
            offset: models.ExtendedPointId | None = None
            while True:
                points, offset = self.client.scroll(
                    COLLECTION, scroll_filter=query_filter, limit=256, offset=offset
                )
                yield from map(to_chunk, points)
                if offset is None:
                    return

    def chunks(self, workspace_id: str) -> list[DocumentChunk]:
        return list(self.scroll(models.Filter(must=[match("workspace_id", workspace_id)])))

    def missing_embeddings(self, workspace_id: str, model: str) -> list[DocumentChunk]:
        return list(
            self.scroll(
                models.Filter(
                    must=[match("workspace_id", workspace_id)],
                    must_not=[match("embedding_model", model)],
                )
            )
        )

    def set_embeddings(
        self, chunks: Sequence[DocumentChunk], model: str, vectors: Sequence[list[float]]
    ) -> None:
        with self.lock:
            # Update existing points only. A concurrent document deletion cannot resurrect them.
            self.client.update_vectors(
                COLLECTION,
                points=[
                    models.PointVectors(id=chunk.id, vector={VECTOR: vector})
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ],
                wait=True,
            )
            self.client.set_payload(
                COLLECTION,
                payload={"embedding_model": model},
                points=[chunk.id for chunk in chunks],
                wait=True,
            )

    def search(
        self, workspace_id: str, model: str, vector: list[float], limit: int
    ) -> dict[str, float]:
        with self.lock:
            result = self.client.query_points(
                COLLECTION,
                query=vector,
                using=VECTOR,
                limit=limit,
                query_filter=models.Filter(
                    must=[match("workspace_id", workspace_id), match("embedding_model", model)]
                ),
                with_payload=False,
            )
        return {str(point.id): point.score for point in result.points}

    def delete(self, workspace_id: str, document_id: str) -> None:
        with self.lock:
            self.client.delete(
                COLLECTION,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[
                            match("workspace_id", workspace_id),
                            match("document_id", document_id),
                        ]
                    )
                ),
                wait=True,
            )
