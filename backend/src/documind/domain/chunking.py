import re
from collections.abc import Iterable, Iterator
from hashlib import sha256
from uuid import uuid4

from documind.domain.entities import Document, DocumentChunk, TextSection

TARGET_SIZE = 820
OVERLAP = 150
PARAGRAPH = re.compile(r"\n[ \t]*\n+")
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n(?=\s*[-•])")
SPACE = re.compile(r"\s+")


def fingerprint(content: bytes) -> str:
    return sha256(content).hexdigest()


def split_text(text: str) -> Iterator[str]:
    start = 0
    while start < len(text):
        end = min(start + TARGET_SIZE, len(text))
        if end < len(text):
            for boundary in (PARAGRAPH, SENTENCE, SPACE):
                choices = list(boundary.finditer(text, start + 680, end))
                if choices:
                    end = choices[-1].end()
                    break
        excerpt = text[start:end].strip()
        if excerpt:
            yield excerpt
        if end == len(text):
            return
        overlap_start = end - OVERLAP
        overlap_boundary = SPACE.search(text, overlap_start, min(overlap_start + 30, end))
        start = overlap_boundary.end() if overlap_boundary else overlap_start


def make_chunks(document: Document, sections: Iterable[TextSection]) -> list[DocumentChunk]:
    return [
        DocumentChunk(
            id=str(uuid4()),
            workspace_id=document.workspace_id,
            document_id=document.id,
            document_title=document.title,
            text=text,
            page_number=section.page_number,
            section_title=section.section_title,
        )
        for section in sections
        for text in split_text(section.text)
    ]
