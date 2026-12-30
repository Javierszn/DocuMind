from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import Depends, FastAPI, File, Form, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from pydantic.alias_generators import to_camel
from starlette.middleware.base import RequestResponseEndpoint

from documind.application.conversation import CatalogReply
from documind.application.errors import (
    Conflict,
    FileTooLarge,
    Forbidden,
    InvalidDocument,
    NotFound,
    ProviderUnavailable,
    ScannedPDF,
    Unauthorized,
)
from documind.application.use_cases import (
    AnalyticsService,
    AskQuestion,
    DeleteDocument,
    IngestDocument,
)
from documind.config import Settings
from documind.domain.entities import DocumentStatus, Mode
from documind.identity import (
    Identity,
    Principal,
    bearer,
    current_access,
    identity,
    router,
    seed_accounts,
)
from documind.infrastructure.auth import Authentication
from documind.infrastructure.database import SQLiteMetadata
from documind.infrastructure.files import MAX_FILE_SIZE, LocalFiles
from documind.infrastructure.gemini import Gemini
from documind.infrastructure.qdrant_store import QdrantVectorStore


class APIModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, from_attributes=True)


class WorkspaceInput(APIModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=90)


class WorkspaceOutput(APIModel):
    id: str
    name: str
    created_at: datetime


class DocumentOutput(APIModel):
    id: str
    workspace_id: str
    title: str
    filename: str
    size_bytes: int
    chunk_count: int
    status: DocumentStatus
    created_at: datetime
    ocr_warning: str | None
    ocr_pages: list[int]


class AskInput(APIModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    workspace_id: UUID
    question: str = Field(min_length=3, max_length=1200)


class CitationOutput(APIModel):
    index: int
    document_id: str
    document_title: str
    page_or_section: str
    page_number: int | None
    section_title: str | None
    excerpt: str
    score: float


class AskOutput(APIModel):
    query_id: str | None
    kind: Literal["query", "catalog"] = "query"
    answer: str
    grounded: bool
    mode: Mode
    confidence: float
    citations: list[CitationOutput]


class FeedbackInput(APIModel):
    helpful: StrictBool


@dataclass(frozen=True)
class Services:
    metadata: SQLiteMetadata
    files: LocalFiles
    vectors: QdrantVectorStore
    ingest: IngestDocument
    ask: AskQuestion
    delete: DeleteDocument
    analytics: AnalyticsService


def seed(metadata: SQLiteMetadata, ingestion: IngestDocument) -> None:
    if metadata.has_setting("demo-v1"):
        return
    operations = metadata.create_workspace("Operaciones y RH", reuse=True)
    security = metadata.create_workspace("Seguridad y TI", reuse=True)
    for workspace, filename in (
        (operations, "Política de Viáticos y Reembolsos.md"),
        (operations, "Manual de Vacaciones y Permisos.md"),
        (security, "Guía de Seguridad y Accesos.md"),
    ):
        try:
            content = files("documind").joinpath("demo", filename).read_bytes()
            ingestion.execute(workspace.id, filename, content)
        except Conflict:
            # A previous startup may have finished indexing before recording the seed marker.
            continue
    metadata.store_setting("demo-v1")


def services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


Service = Annotated[Services, Depends(services)]


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        auth = Authentication(config)
        data_dir = config.documind_data_dir.resolve()
        data_dir.mkdir(parents=True, exist_ok=True)
        metadata = SQLiteMetadata(data_dir / "documind.db")
        vectors = QdrantVectorStore(
            data_dir / "qdrant", config.qdrant_url.strip(), config.qdrant_api_key.get_secret_value()
        )
        key = config.gemini_api_key.get_secret_value().strip()
        gemini = (
            Gemini(key, config.gemini_embedding_model, config.gemini_generation_model)
            if key
            else None
        )
        originals = LocalFiles(data_dir / "files", gemini)
        deletion = DeleteDocument(metadata, vectors, originals)
        ingestion = IngestDocument(metadata, vectors, originals, deletion)
        try:
            for document in metadata.unfinished():
                deletion.clean(document)
            if config.seed_demo:
                seed(metadata, ingestion)
            seed_accounts(metadata, config)
            app.state.identity = Identity(metadata, auth, config.seed_demo)
            app.state.services = Services(
                metadata,
                originals,
                vectors,
                ingestion,
                AskQuestion(
                    metadata, vectors, config.min_relevance_score, deletion, gemini, gemini
                ),
                deletion,
                AnalyticsService(metadata),
            )
            yield
        finally:
            if gemini is not None:
                gemini.client.close()
            vectors.client.close()
            metadata.engine.dispose()

    app = FastAPI(title="DocuMind", version="0.1.0", lifespan=lifespan)
    errors = {
        NotFound: 404,
        Conflict: 409,
        InvalidDocument: 422,
        FileTooLarge: 413,
        ProviderUnavailable: 503,
        ScannedPDF: 422,
        Unauthorized: 401,
        Forbidden: 403,
    }

    async def explain_error(_request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, ScannedPDF):
            return JSONResponse(
                {
                    "type": "about:blank",
                    "title": "PDF escaneado",
                    "status": 422,
                    "detail": str(error),
                },
                status_code=422,
                media_type="application/problem+json",
            )
        headers = {"WWW-Authenticate": "Bearer"} if isinstance(error, Unauthorized) else None
        return JSONResponse(
            {"detail": str(error)}, status_code=errors[type(error)], headers=headers
        )

    for error_type in errors:
        app.add_exception_handler(error_type, explain_error)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> Response:
        if request.url.path.rstrip("/") in {"/api/auth/login", "/api/users"}:
            return JSONResponse({"detail": "Revisa los datos de la cuenta."}, status_code=422)
        return await request_validation_exception_handler(request, error)

    @app.middleware("http")
    async def enforce_session(request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path.rstrip("/")
        if not path.startswith("/api/"):
            return await call_next(request)
        public = {("POST", "/api/auth/login"), ("GET", "/api/auth/demo")}
        if (request.method, path) not in public and request.method != "OPTIONS":
            # Authenticate before even reading a request body (including multipart uploads).
            try:
                credentials = await bearer(request)
                request.state.access = await run_in_threadpool(
                    current_access,
                    request,
                    identity(request),
                    credentials,
                )
            except Unauthorized as error:
                return await explain_error(request, error)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
        expose_headers=["Content-Disposition"],
    )
    app.include_router(router)

    @app.get("/health")
    def health(services: Service) -> dict[str, str]:
        return {"status": "ok", "mode": services.ask.mode}

    @app.get("/api/workspaces")
    def list_workspaces(services: Service, access: Principal) -> list[WorkspaceOutput]:
        return [
            WorkspaceOutput.model_validate(item)
            for item in services.metadata.workspaces()
            if access.allows(item.id)
        ]

    @app.post("/api/workspaces", status_code=201)
    def create_workspace(
        data: WorkspaceInput, services: Service, access: Principal
    ) -> WorkspaceOutput:
        access.require_admin()
        return WorkspaceOutput.model_validate(services.metadata.create_workspace(data.name))

    @app.get("/api/documents")
    def list_documents(
        workspace_id: Annotated[UUID, Query(alias="workspaceId")],
        services: Service,
        access: Principal,
    ) -> list[DocumentOutput]:
        access.require_workspace(str(workspace_id))
        services.metadata.workspace(str(workspace_id))
        return [
            DocumentOutput.model_validate(item)
            for item in services.metadata.documents(str(workspace_id))
        ]

    @app.post("/api/documents", status_code=201)
    async def upload(
        workspace_id: Annotated[UUID, Form(alias="workspaceId")],
        file: Annotated[UploadFile, File()],
        services: Service,
        access: Principal,
    ) -> DocumentOutput:
        access.require_document_write()
        access.require_workspace(str(workspace_id))
        content = await file.read(MAX_FILE_SIZE + 1)
        if len(content) > MAX_FILE_SIZE:
            raise FileTooLarge("El archivo supera el límite de 15 MB.")
        item = await run_in_threadpool(
            services.ingest.execute, str(workspace_id), file.filename or "", content
        )
        return DocumentOutput.model_validate(item)

    @app.get("/api/documents/{document_id}/file")
    def download(document_id: UUID, services: Service, access: Principal) -> FileResponse:
        document = services.metadata.document(str(document_id))
        access.require_workspace(document.workspace_id)
        path = services.files.path(document.id)
        if not path.is_file():
            raise NotFound("El archivo original no está disponible.")
        return FileResponse(path, filename=document.filename, media_type=document.media_type)

    @app.delete("/api/documents/{document_id}", status_code=204)
    def delete_document(document_id: UUID, services: Service, access: Principal) -> Response:
        access.require_document_write()
        access.require_workspace(services.metadata.document_workspace(str(document_id)))
        services.delete.execute(str(document_id))
        return Response(status_code=204)

    @app.post("/api/ask")
    def ask(data: AskInput, services: Service, access: Principal) -> AskOutput:
        access.require_workspace(str(data.workspace_id))
        query = services.ask.execute(str(data.workspace_id), data.question, access.user.id)
        if isinstance(query, CatalogReply):
            return AskOutput(
                kind="catalog",
                query_id=None,
                answer=query.answer,
                grounded=False,
                mode=services.ask.mode,
                confidence=0,
                citations=[],
            )
        return AskOutput(
            query_id=query.id,
            answer=query.answer,
            grounded=query.grounded,
            mode=query.mode,
            confidence=query.confidence,
            citations=[CitationOutput.model_validate(item) for item in query.citations],
        )

    @app.post("/api/queries/{query_id}/feedback", status_code=204)
    def feedback(
        query_id: UUID, data: FeedbackInput, services: Service, access: Principal
    ) -> Response:
        workspace, owner = services.metadata.query_access(str(query_id))
        access.require_workspace(workspace)
        if not access.admin and owner != access.user.id:
            raise Forbidden("Solo puedes enviar feedback sobre tus propias consultas.")
        services.metadata.feedback(str(query_id), data.helpful)
        return Response(status_code=204)

    @app.get("/api/analytics")
    def analytics(services: Service, access: Principal) -> dict[str, object]:
        access.require_admin()
        return services.analytics.execute()

    return app


app = create_app()
