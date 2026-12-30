from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr, field_validator

from documind.application.errors import Conflict, Forbidden, Unauthorized
from documind.config import Settings
from documind.domain.entities import Role, User
from documind.infrastructure.auth import Authentication, email_key, hash_password, password_bytes
from documind.infrastructure.database import SQLiteMetadata

DEMO_USERS: tuple[tuple[str, str, str, Role, str | None], ...] = (
    ("admin@documind.demo", "Administración DocuMind", "DemoAdmin!2026", "Admin", None),
    (
        "rh@documind.demo",
        "Edición de Recursos Humanos",
        "DemoEditor!2026",
        "Editor",
        "Operaciones y RH",
    ),
    ("lector@documind.demo", "Lectura de Seguridad", "DemoLector!2026", "Reader", "Seguridad y TI"),
)
DEMO_EMAILS = frozenset(account[0] for account in DEMO_USERS)


class Credentials(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=72)


class CreateUserInput(Credentials):
    full_name: str = Field(min_length=2, max_length=120)
    role: Role
    workspace_ids: list[UUID] = Field(default_factory=list)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, email: str) -> str:
        return email_key(email)

    @field_validator("password")
    @classmethod
    def validate_password(cls, password: SecretStr) -> SecretStr:
        password_bytes(password.get_secret_value())
        return password

    @field_validator("full_name", mode="before")
    @classmethod
    def normalize_name(cls, name: object) -> object:
        return " ".join(name.split()) if isinstance(name, str) else name


class AssignWorkspacesInput(BaseModel):
    workspace_ids: list[UUID]


class Profile(BaseModel):
    id: str
    email: str
    full_name: str
    role: Role
    workspace_ids: list[str]


class UserOutput(Profile):
    is_active: bool
    created_at: datetime


class LoginOutput(BaseModel):
    access_token: str
    token_type: str = "bearer"
    profile: Profile


@dataclass(frozen=True)
class Access:
    user: User
    workspace_ids: frozenset[str]

    @property
    def admin(self) -> bool:
        return self.user.role == "Admin"

    def allows(self, workspace_id: str) -> bool:
        return self.admin or workspace_id in self.workspace_ids

    def require_workspace(self, workspace_id: str) -> None:
        if not self.allows(workspace_id):
            raise Forbidden("Tu cuenta no tiene acceso a este espacio.")

    def require_admin(self) -> None:
        if not self.admin:
            raise Forbidden("Esta acción requiere una cuenta Admin.")

    def require_document_write(self) -> None:
        if self.user.role == "Reader":
            raise Forbidden("Tu rol permite consultar y descargar documentos.")


class Identity:
    def __init__(self, metadata: SQLiteMetadata, auth: Authentication, demo_enabled: bool) -> None:
        self.metadata = metadata
        self.auth = auth
        self.demo_enabled = demo_enabled

    def enabled(self, user: User) -> bool:
        return user.is_active and (self.demo_enabled or user.email not in DEMO_EMAILS)

    def access(self, token: str) -> Access:
        user = self.metadata.user(self.auth.subject(token))
        if user is None or not self.enabled(user):
            raise Unauthorized("La sesión ha caducado o la cuenta no está activa.")
        assigned = self.metadata.workspace_ids(user.id) if user.role != "Admin" else []
        return Access(user, frozenset(assigned))

    def profile(self, user: User) -> Profile:
        return Profile(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            workspace_ids=(
                [workspace.id for workspace in self.metadata.workspaces()]
                if user.role == "Admin"
                else self.metadata.workspace_ids(user.id)
            ),
        )

    def user_output(self, user: User) -> UserOutput:
        return UserOutput(
            **self.profile(user).model_dump(),
            is_active=self.enabled(user),
            created_at=user.created_at,
        )

    def login(self, data: Credentials) -> LoginOutput:
        try:
            user = self.metadata.user_by_email(email_key(data.email))
        except ValueError:
            user = None
        valid = self.auth.password_matches(
            data.password.get_secret_value(),
            user.password_hash if user else None,
        )
        if user is None or not valid or not self.enabled(user):
            raise Unauthorized("El correo o la contraseña no son válidos.")
        return LoginOutput(access_token=self.auth.issue(user.id), profile=self.profile(user))


def seed_accounts(metadata: SQLiteMetadata, config: Settings) -> None:
    admin_email = config.documind_admin_email.strip()
    admin_password = config.documind_admin_password.get_secret_value()
    if bool(admin_email) != bool(admin_password):
        raise ValueError("Configura el correo y la contraseña de la cuenta Admin inicial.")
    if admin_email:
        email = email_key(admin_email)
        if email in DEMO_EMAILS:
            raise ValueError("La cuenta Admin inicial requiere un correo fuera de la demo.")
        existing = metadata.user_by_email(email)
        if existing is None:
            metadata.create_user(
                email, "Administración DocuMind", hash_password(admin_password), "Admin", set()
            )
        elif existing.role != "Admin" or not existing.is_active:
            raise ValueError("El correo inicial ya pertenece a una cuenta que no es Admin activa.")

    if config.seed_demo:
        spaces = {item.name: item.id for item in metadata.workspaces()}
        for email, full_name, password, role, workspace_name in DEMO_USERS:
            if metadata.user_by_email(email) is None:
                workspace_ids = {spaces[workspace_name]} if workspace_name else set()
                metadata.create_user(email, full_name, hash_password(password), role, workspace_ids)


def identity(request: Request) -> Identity:
    return cast(Identity, request.app.state.identity)


IdentityService = Annotated[Identity, Depends(identity)]
bearer = HTTPBearer(auto_error=False)


def current_access(
    request: Request,
    service: IdentityService,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Access:
    cached = getattr(request.state, "access", None)
    if isinstance(cached, Access):
        return cached
    if credentials is None:
        raise Unauthorized("Inicia sesión para continuar.")
    return service.access(credentials.credentials)


Principal = Annotated[Access, Depends(current_access)]
router = APIRouter(prefix="/api")


@router.get("/auth/demo")
def demo_status(service: IdentityService) -> dict[str, bool]:
    return {"enabled": service.demo_enabled}


@router.post("/auth/login")
def login(data: Credentials, service: IdentityService, response: Response) -> LoginOutput:
    response.headers["Cache-Control"] = "no-store"
    return service.login(data)


@router.get("/auth/me")
def me(access: Principal, service: IdentityService) -> Profile:
    return service.profile(access.user)


@router.get("/users")
def list_users(access: Principal, service: IdentityService) -> list[UserOutput]:
    access.require_admin()
    return [service.user_output(user) for user in service.metadata.users()]


@router.post("/users", status_code=201)
def create_user(data: CreateUserInput, access: Principal, service: IdentityService) -> UserOutput:
    access.require_admin()
    if data.email in DEMO_EMAILS:
        raise Conflict("El correo está reservado para una cuenta demo.")
    user = service.metadata.create_user(
        data.email,
        data.full_name,
        hash_password(data.password.get_secret_value()),
        data.role,
        {str(workspace_id) for workspace_id in data.workspace_ids}
        if data.role != "Admin"
        else set(),
    )
    return service.user_output(user)


@router.patch("/users/{user_id}/workspaces")
def assign_workspaces(
    user_id: UUID,
    data: AssignWorkspacesInput,
    access: Principal,
    service: IdentityService,
) -> UserOutput:
    access.require_admin()
    user = service.metadata.replace_memberships(
        str(user_id),
        {str(workspace_id) for workspace_id in data.workspace_ids},
    )
    return service.user_output(user)
