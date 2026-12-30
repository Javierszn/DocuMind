from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Mode = Literal["local", "gemini"]
DocumentStatus = Literal["indexing", "ready", "deleting"]
Role = Literal["Admin", "Editor", "Reader"]


@dataclass(frozen=True, slots=True)
class User:
    id: str
    email: str
    full_name: str
    password_hash: str
    role: Role
    is_active: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class WorkspaceMembership:
    user_id: str
    workspace_id: str


@dataclass(frozen=True, slots=True)
class Workspace:
    id: str
    name: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Document:
    id: str
    workspace_id: str
    title: str
    filename: str
    sha256: str
    media_type: str
    size_bytes: int
    chunk_count: int
    status: DocumentStatus
    created_at: datetime
    ocr_warning: str | None = None
    ocr_pages: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class TextSection:
    text: str
    page_number: int | None = None
    section_title: str | None = None


@dataclass(frozen=True, slots=True)
class DocumentChunk:
    id: str
    workspace_id: str
    document_id: str
    document_title: str
    text: str
    page_number: int | None
    section_title: str | None

    @property
    def location(self) -> str:
        if self.page_number is not None:
            return f"Página {self.page_number}"
        return self.section_title or "Documento completo"


@dataclass(frozen=True, slots=True)
class Evidence:
    chunk: DocumentChunk
    excerpt: str
    score: float


@dataclass(frozen=True, slots=True)
class Citation:
    index: int
    document_id: str
    document_title: str
    page_or_section: str
    page_number: int | None
    section_title: str | None
    excerpt: str
    score: float


@dataclass(frozen=True, slots=True)
class QueryLog:
    id: str
    workspace_id: str
    question: str
    answer: str
    grounded: bool
    mode: Mode
    confidence: float
    citations: tuple[Citation, ...]
    created_at: datetime
    helpful: bool | None = None
    user_id: str | None = None
