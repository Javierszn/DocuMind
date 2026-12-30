import logging
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from uuid import uuid4

from documind.application.conversation import CatalogReply, catalog_intro, catalog_reply
from documind.application.errors import Conflict, InvalidDocument, ProviderUnavailable
from documind.application.ports import (
    AnswerGenerator,
    Claim,
    DocumentFiles,
    EmbeddingService,
    MetadataStore,
    VectorStore,
)
from documind.application.retrieval import rank
from documind.domain.chunking import fingerprint, make_chunks
from documind.domain.entities import Citation, Document, DocumentChunk, Evidence, Mode, QueryLog

logger = logging.getLogger(__name__)
NO_ANSWER = "No encontré información suficiente en los documentos internos de este espacio."
NUMERIC_FACT = re.compile(r"\d+(?:[.,]\d+)*(?:\s*%)?")
CITATION_MARKER = re.compile(r"\[\s*\d+\s*\]")


class DeleteDocument:
    def __init__(self, metadata: MetadataStore, vectors: VectorStore, files: DocumentFiles) -> None:
        self.metadata = metadata
        self.vectors = vectors
        self.files = files
        self.lock = Lock()

    def clean(self, document: Document) -> None:
        self.vectors.delete(document.workspace_id, document.id)
        self.files.delete(document.id)
        self.metadata.remove(document.id)

    def execute(self, document_id: str) -> None:
        with self.lock:
            self.clean(self.metadata.mark_deleting(document_id))


class IngestDocument:
    def __init__(
        self,
        metadata: MetadataStore,
        vectors: VectorStore,
        files: DocumentFiles,
        deletion: DeleteDocument,
    ) -> None:
        self.metadata = metadata
        self.vectors = vectors
        self.files = files
        self.deletion = deletion

    def execute(self, workspace_id: str, filename: str, content: bytes) -> Document:
        self.metadata.workspace(workspace_id)
        digest = fingerprint(content)
        if self.metadata.has_document(workspace_id, digest):
            raise Conflict("Este archivo ya existe o se está procesando en el espacio.")
        parsed = self.files.parse(filename, content)
        document = Document(
            id=str(uuid4()),
            workspace_id=workspace_id,
            title=Path(parsed.filename).stem,
            filename=parsed.filename,
            sha256=digest,
            media_type=parsed.media_type,
            size_bytes=len(content),
            chunk_count=0,
            status="indexing",
            created_at=datetime.now(UTC),
            ocr_warning=parsed.ocr_warning,
            ocr_pages=parsed.ocr_pages,
        )
        chunks = make_chunks(document, parsed.sections)
        if not chunks:
            raise InvalidDocument("No se encontró texto extraíble en el documento.")
        document = replace(document, chunk_count=len(chunks))
        self.metadata.reserve(document)
        try:
            self.files.save(document.id, content)
            self.vectors.add(chunks)
            return self.metadata.ready(document.id)
        except Exception:
            try:
                self.deletion.clean(document)
            except Exception:
                logger.exception(
                    "Pending cleanup for document %s. Will retry on boot.", document.id
                )
            raise


def literal_quote(text: str, quote: str) -> str | None:
    quote = quote.strip()
    if len(quote) < 12:
        return None
    if quote in text:
        return quote
    # Providers may collapse line breaks; recover the original span for the citation.
    pattern = r"\s+".join(map(re.escape, quote.split()))
    match = re.search(pattern, text)
    return match[0] if match else None


class AskQuestion:
    def __init__(
        self,
        metadata: MetadataStore,
        vectors: VectorStore,
        minimum: float,
        deletion: DeleteDocument,
        embeddings: EmbeddingService | None = None,
        generator: AnswerGenerator | None = None,
    ) -> None:
        self.metadata = metadata
        self.vectors = vectors
        self.minimum = minimum
        self.deletion = deletion
        self.embeddings = embeddings
        self.generator = generator
        self.embedding_lock = Lock()

    @property
    def mode(self) -> Mode:
        return "gemini" if self.generator is not None else "local"

    def active_ids(self, workspace_id: str) -> set[str]:
        return {
            document.id
            for document in self.metadata.documents(workspace_id)
            if document.status == "ready"
        }

    def prepare_embeddings(self, workspace_id: str, active: set[str]) -> None:
        if self.embeddings is None:
            return
        with self.embedding_lock:
            missing = [
                chunk
                for chunk in self.vectors.missing_embeddings(workspace_id, self.embeddings.model)
                if chunk.document_id in active
            ]
            for offset in range(0, len(missing), 40):
                batch = missing[offset : offset + 40]
                vectors = self.embeddings.documents(batch)
                with self.deletion.lock:
                    current_ids = self.active_ids(workspace_id)
                    current_chunks: list[DocumentChunk] = []
                    current_vectors: list[list[float]] = []
                    for chunk, vector in zip(batch, vectors, strict=True):
                        if chunk.document_id in current_ids:
                            current_chunks.append(chunk)
                            current_vectors.append(vector)
                    if current_chunks:
                        self.vectors.set_embeddings(
                            current_chunks, self.embeddings.model, current_vectors
                        )

    def execute(
        self, workspace_id: str, question: str, user_id: str | None = None
    ) -> QueryLog | CatalogReply:
        self.metadata.workspace(workspace_id)
        intro = catalog_intro(question)
        if intro is not None:
            return catalog_reply(intro, self.metadata.documents(workspace_id))
        active = self.active_ids(workspace_id)
        chunks = [
            chunk for chunk in self.vectors.chunks(workspace_id) if chunk.document_id in active
        ]
        dense = None
        if chunks and self.embeddings is not None:
            self.prepare_embeddings(workspace_id, active)
            dense = self.vectors.search(
                workspace_id,
                self.embeddings.model,
                self.embeddings.question(question),
                24,
            )
        evidence = rank(question, chunks, self.minimum, dense)
        claims = self.claims(question, evidence)
        citations, verified = self.citations(claims, evidence, active)
        answer = self.render(question, citations, verified)
        with self.deletion.lock:
            if not answer or not {item.document_id for item in citations} <= self.active_ids(
                workspace_id
            ):
                citations = []
                answer = NO_ANSWER
            query = QueryLog(
                id=str(uuid4()),
                workspace_id=workspace_id,
                question=question,
                answer=answer,
                grounded=bool(citations),
                mode=self.mode,
                confidence=max((item.score for item in citations), default=0),
                citations=tuple(citations),
                created_at=datetime.now(UTC),
                user_id=user_id,
            )
            self.metadata.log_query(query)
        return query

    def claims(self, question: str, evidence: Sequence[Evidence]) -> list[Claim]:
        if not evidence:
            return []
        if self.generator is not None:
            return self.generator.generate(question, evidence)
        return [Claim(1, evidence[0].excerpt)]

    @staticmethod
    def citations(
        claims: Sequence[Claim], evidence: Sequence[Evidence], active: set[str]
    ) -> tuple[list[Citation], list[Claim]]:
        citations: dict[tuple[str, str, str], Citation] = {}
        verified: list[Claim] = []
        for claim in claims[:4]:
            if not 1 <= claim.source <= len(evidence):
                return [], []
            item = evidence[claim.source - 1]
            if item.chunk.document_id not in active:
                return [], []
            excerpt = literal_quote(item.chunk.text, claim.quote)
            if excerpt is None:
                return [], []
            key = (item.chunk.document_id, item.chunk.location, excerpt)
            if key not in citations:
                citations[key] = Citation(
                    index=len(citations) + 1,
                    document_id=item.chunk.document_id,
                    document_title=item.chunk.document_title,
                    page_or_section=item.chunk.location,
                    page_number=item.chunk.page_number,
                    section_title=item.chunk.section_title,
                    excerpt=excerpt,
                    score=round(item.score, 4),
                )
            verified.append(Claim(citations[key].index, excerpt, " ".join(claim.text.split())))
        return list(citations.values()), verified

    def render(self, question: str, citations: Sequence[Citation], claims: Sequence[Claim]) -> str:
        if self.generator is not None and claims:
            try:
                outcome = self.generator.verify(question, claims)
            except ProviderUnavailable:
                # The provider can fail after source selection. Publish only the verified quotes.
                logger.warning("Gemini could not verify the draft. Using literal excerpts.")
            else:
                if not outcome.answers_question:
                    return ""
                if outcome.supports_draft and all(safe_draft(claim) for claim in claims):
                    return "\n\n".join(
                        f"{claim.text} [{claim.source}]" for claim in dict.fromkeys(claims)
                    )
        return "\n\n".join(f"{' '.join(item.excerpt.split())} [{item.index}]" for item in citations)


def safe_draft(claim: Claim) -> bool:
    return (
        0 < len(claim.text) <= 400
        and CITATION_MARKER.search(claim.text) is None
        and set(NUMERIC_FACT.findall(claim.text)) <= set(NUMERIC_FACT.findall(claim.quote))
    )


class AnalyticsService:
    def __init__(self, metadata: MetadataStore) -> None:
        self.metadata = metadata

    def execute(self) -> dict[str, object]:
        return self.metadata.analytics()
