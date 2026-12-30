from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from sqlalchemy import (
    JSON,
    ForeignKey,
    UniqueConstraint,
    create_engine,
    delete,
    event,
    func,
    select,
    text,
)
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from documind.application.errors import Conflict, NotFound
from documind.domain.entities import (
    Document,
    DocumentStatus,
    Mode,
    QueryLog,
    Role,
    User,
    Workspace,
    WorkspaceMembership,
)


class Base(DeclarativeBase):
    pass


class WorkspaceRow(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    name_key: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime]

    def entity(self) -> Workspace:
        return Workspace(self.id, self.name, self.created_at.replace(tzinfo=UTC))


class DocumentRow(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("workspace_id", "sha256"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    title: Mapped[str]
    filename: Mapped[str]
    sha256: Mapped[str]
    media_type: Mapped[str]
    size_bytes: Mapped[int]
    chunk_count: Mapped[int]
    status: Mapped[DocumentStatus]
    created_at: Mapped[datetime]
    ocr_warning: Mapped[str | None]
    ocr_pages: Mapped[list[int]] = mapped_column(JSON)

    def entity(self) -> Document:
        return Document(
            self.id,
            self.workspace_id,
            self.title,
            self.filename,
            self.sha256,
            self.media_type,
            self.size_bytes,
            self.chunk_count,
            self.status,
            self.created_at.replace(tzinfo=UTC),
            self.ocr_warning,
            tuple(self.ocr_pages),
        )


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)
    full_name: Mapped[str]
    password_hash: Mapped[str]
    role: Mapped[Role]
    is_active: Mapped[bool]
    created_at: Mapped[datetime]

    def entity(self) -> User:
        return User(
            self.id,
            self.email,
            self.full_name,
            self.password_hash,
            self.role,
            self.is_active,
            self.created_at.replace(tzinfo=UTC),
        )


class WorkspaceMembershipRow(Base):
    __tablename__ = "workspace_memberships"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)


class QueryRow(Base):
    __tablename__ = "queries"

    id: Mapped[str] = mapped_column(primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    question: Mapped[str]
    answer: Mapped[str]
    grounded: Mapped[bool] = mapped_column(index=True)
    mode: Mapped[Mode]
    confidence: Mapped[float]
    citations: Mapped[list[dict[str, object]]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(index=True)
    helpful: Mapped[bool | None]
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))


class SettingRow(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(primary_key=True)


class SQLiteMetadata:
    def __init__(self, path: Path) -> None:
        self.engine = create_engine(URL.create("sqlite", database=str(path)))
        event.listen(
            self.engine,
            "connect",
            lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
        )
        with self.engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            Base.metadata.create_all(connection)
            # Additive migrations for databases created before access control and OCR.
            for table, name, definition in (
                ("documents", "ocr_warning", "TEXT"),
                ("documents", "ocr_pages", "JSON NOT NULL DEFAULT '[]'"),
                ("queries", "user_id", "TEXT REFERENCES users(id)"),
            ):
                columns = connection.exec_driver_sql(f"PRAGMA table_info({table})")
                if name not in {column[1] for column in columns}:
                    connection.exec_driver_sql(
                        f"ALTER TABLE {table} ADD COLUMN {name} {definition}"
                    )
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def workspace_ids(self, user_id: str) -> list[str]:
        with self.sessions() as session:
            return list(
                session.scalars(
                    select(WorkspaceMembershipRow.workspace_id)
                    .where(WorkspaceMembershipRow.user_id == user_id)
                    .order_by(WorkspaceMembershipRow.workspace_id)
                )
            )

    def users(self) -> list[User]:
        with self.sessions() as session:
            rows = session.scalars(select(UserRow).order_by(UserRow.created_at, UserRow.email))
            return [row.entity() for row in rows]

    def user_by_email(self, email: str) -> User | None:
        with self.sessions() as session:
            row = session.scalar(select(UserRow).where(UserRow.email == email))
            return row.entity() if row else None

    def user(self, user_id: str) -> User | None:
        with self.sessions() as session:
            row = session.get(UserRow, user_id)
            return row.entity() if row else None

    def create_user(
        self,
        email: str,
        full_name: str,
        password_hash: str,
        role: Role,
        workspace_ids: set[str],
    ) -> User:
        try:
            with self.sessions.begin() as session:
                self.validate_workspace_ids(session, workspace_ids)
                row = UserRow(
                    id=str(uuid4()),
                    email=email,
                    full_name=full_name,
                    password_hash=password_hash,
                    role=role,
                    is_active=True,
                    created_at=datetime.now(UTC),
                )
                session.add(row)
                session.flush()
                self.add_memberships(session, row.id, workspace_ids)
            return row.entity()
        except IntegrityError as exc:
            raise Conflict("Ya existe una cuenta con ese correo.") from exc

    def replace_memberships(self, user_id: str, workspace_ids: set[str]) -> User:
        with self.sessions.begin() as session:
            row = session.get(UserRow, user_id)
            if row is None:
                raise NotFound("No se encontró la cuenta solicitada.")
            if row.role == "Admin":
                raise Conflict("La cuenta Admin ya tiene acceso a todos los espacios.")
            self.validate_workspace_ids(session, workspace_ids)
            session.execute(
                delete(WorkspaceMembershipRow).where(WorkspaceMembershipRow.user_id == user_id)
            )
            self.add_memberships(session, user_id, workspace_ids)
        return row.entity()

    @staticmethod
    def validate_workspace_ids(session: Session, workspace_ids: set[str]) -> None:
        if workspace_ids:
            found = set(
                session.scalars(select(WorkspaceRow.id).where(WorkspaceRow.id.in_(workspace_ids)))
            )
            if found != workspace_ids:
                raise NotFound("Uno o más espacios seleccionados no existen.")

    @staticmethod
    def add_memberships(session: Session, user_id: str, workspace_ids: set[str]) -> None:
        session.add_all(
            WorkspaceMembershipRow(**asdict(WorkspaceMembership(user_id, workspace_id)))
            for workspace_id in sorted(workspace_ids)
        )

    def workspaces(self) -> list[Workspace]:
        with self.sessions() as session:
            rows = session.scalars(select(WorkspaceRow).order_by(WorkspaceRow.created_at))
            return [row.entity() for row in rows]

    def workspace(self, workspace_id: str) -> Workspace:
        with self.sessions() as session:
            row = session.get(WorkspaceRow, workspace_id)
            if row is None:
                raise NotFound("El espacio solicitado no existe.")
            return row.entity()

    def create_workspace(self, name: str, *, reuse: bool = False) -> Workspace:
        name = " ".join(name.split())
        name_key = name.casefold()
        try:
            with self.sessions.begin() as session:
                row = WorkspaceRow(
                    id=str(uuid4()), name=name, name_key=name_key, created_at=datetime.now(UTC)
                )
                session.add(row)
            return row.entity()
        except IntegrityError as exc:
            if reuse:
                with self.sessions() as session:
                    existing = session.scalar(
                        select(WorkspaceRow).where(WorkspaceRow.name_key == name_key)
                    )
                    if existing is not None:
                        return existing.entity()
            raise Conflict("Ya existe un espacio con ese nombre.") from exc

    def documents(self, workspace_id: str) -> list[Document]:
        with self.sessions() as session:
            rows = session.scalars(
                select(DocumentRow)
                .where(DocumentRow.workspace_id == workspace_id, DocumentRow.status != "deleting")
                .order_by(DocumentRow.created_at.desc())
            )
            return [row.entity() for row in rows]

    def unfinished(self) -> list[Document]:
        with self.sessions() as session:
            rows = session.scalars(select(DocumentRow).where(DocumentRow.status != "ready"))
            return [row.entity() for row in rows]

    def document(self, document_id: str) -> Document:
        with self.sessions() as session:
            row = session.get(DocumentRow, document_id)
            if row is None or row.status != "ready":
                raise NotFound("El documento solicitado no está disponible.")
            return row.entity()

    def document_workspace(self, document_id: str) -> str:
        with self.sessions() as session:
            row = session.get(DocumentRow, document_id)
            if row is None:
                raise NotFound("El documento solicitado no está disponible.")
            return row.workspace_id

    def has_document(self, workspace_id: str, sha256: str) -> bool:
        with self.sessions() as session:
            return (
                session.scalar(
                    select(DocumentRow.id).where(
                        DocumentRow.workspace_id == workspace_id,
                        DocumentRow.sha256 == sha256,
                    )
                )
                is not None
            )

    def reserve(self, document: Document) -> None:
        try:
            with self.sessions.begin() as session:
                session.add(DocumentRow(**asdict(document)))
        except IntegrityError as exc:
            raise Conflict("Este archivo ya existe o se está procesando en el espacio.") from exc

    def ready(self, document_id: str) -> Document:
        with self.sessions.begin() as session:
            row = session.get_one(DocumentRow, document_id)
            row.status = "ready"
        return row.entity()

    def mark_deleting(self, document_id: str) -> Document:
        with self.sessions.begin() as session:
            row = session.get(DocumentRow, document_id)
            if row is None or row.status == "indexing":
                raise NotFound("El documento solicitado no está disponible.")
            row.status = "deleting"
        return row.entity()

    def remove(self, document_id: str) -> None:
        with self.sessions.begin() as session:
            session.execute(delete(DocumentRow).where(DocumentRow.id == document_id))

    def log_query(self, query: QueryLog) -> None:
        with self.sessions.begin() as session:
            session.add(QueryRow(**asdict(query)))

    def query_access(self, query_id: str) -> tuple[str, str | None]:
        with self.sessions() as session:
            row = session.get(QueryRow, query_id)
            if row is None:
                raise NotFound("La consulta solicitada no existe.")
            return row.workspace_id, row.user_id

    def feedback(self, query_id: str, helpful: bool) -> None:
        with self.sessions.begin() as session:
            row = session.get(QueryRow, query_id)
            if row is None:
                raise NotFound("La consulta solicitada no existe.")
            row.helpful = helpful

    def analytics(self) -> dict[str, object]:
        with self.sessions() as session:
            total_documents = (
                session.scalar(
                    select(func.count())
                    .select_from(DocumentRow)
                    .where(DocumentRow.status == "ready")
                )
                or 0
            )
            total_queries, grounded = session.execute(
                select(func.count(QueryRow.id), func.count().filter(QueryRow.grounded))
            ).one()
            leaders = (
                session.execute(
                    text("""
                SELECT d.id, d.title, count(DISTINCT q.id) AS citations
                FROM queries AS q, json_each(q.citations) AS c
                JOIN documents AS d ON d.id = json_extract(c.value, '$.document_id')
                WHERE d.status = 'ready' AND q.grounded = 1
                GROUP BY d.id, d.title
                ORDER BY citations DESC, d.title, d.id
                LIMIT 10
            """)
                )
                .mappings()
                .all()
            )
            gaps = session.execute(
                select(QueryRow.id, QueryRow.question, WorkspaceRow.name, QueryRow.created_at)
                .join(WorkspaceRow, WorkspaceRow.id == QueryRow.workspace_id)
                .where(QueryRow.grounded.is_(False))
                .order_by(QueryRow.created_at.desc(), QueryRow.id)
                .limit(50)
            ).all()
        return {
            "total_documents": total_documents,
            "total_queries": total_queries,
            "grounded_rate": round(grounded / total_queries, 4) if total_queries else 0.0,
            "total_gaps": total_queries - grounded,
            "most_cited_documents": [
                {"documentId": row["id"], "documentTitle": row["title"], "count": row["citations"]}
                for row in leaders
            ],
            "knowledge_gaps": [
                {
                    "queryId": query_id,
                    "question": question,
                    "workspaceName": name,
                    "createdAt": cast(datetime, created_at).replace(tzinfo=UTC),
                }
                for query_id, question, name, created_at in gaps
            ],
        }

    def has_setting(self, key: str) -> bool:
        with self.sessions() as session:
            return session.get(SettingRow, key) is not None

    def store_setting(self, key: str) -> None:
        with self.sessions.begin() as session:
            session.merge(SettingRow(key=key))
