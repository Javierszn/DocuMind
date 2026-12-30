from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID

import bcrypt
import jwt
from email_validator import EmailNotValidError, validate_email

from documind.application.errors import Unauthorized
from documind.config import Settings

ISSUER = "documind"
AUDIENCE = "documind-api"


def email_key(value: str) -> str:
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized.casefold()
    except EmailNotValidError as exc:
        raise ValueError("Introduce un correo electrónico válido.") from exc


def password_bytes(password: str) -> bytes:
    raw = password.encode("utf-8")
    if len(password) < 12 or len(raw) > 72:
        raise ValueError("Usa al menos 12 caracteres y un máximo de 72 bytes para la contraseña.")
    return raw


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password_bytes(password), bcrypt.gensalt(rounds=12)).decode("ascii")


class Authentication:
    def __init__(self, config: Settings) -> None:
        secret = config.jwt_secret_key.get_secret_value().strip()
        if config.documind_env == "production":
            if not secret:
                raise ValueError("Configura JWT_SECRET_KEY para ejecutar DocuMind en producción.")
            if config.seed_demo:
                raise ValueError("Configura SEED_DEMO=false para ejecutar DocuMind en producción.")
        if secret and len(secret.encode("utf-8")) < 32:
            raise ValueError("JWT_SECRET_KEY debe contener al menos 32 bytes.")
        self.key = secret or token_urlsafe(48)
        self.ttl = timedelta(minutes=config.jwt_ttl_minutes)
        self.dummy_hash = bcrypt.hashpw(b"documind-unknown-user", bcrypt.gensalt(rounds=12))

    def password_matches(self, password: str, stored_hash: str | None) -> bool:
        try:
            return (
                bcrypt.checkpw(
                    password_bytes(password),
                    stored_hash.encode("ascii") if stored_hash else self.dummy_hash,
                )
                and stored_hash is not None
            )
        except ValueError:
            return False

    def issue(self, user_id: str) -> str:
        now = datetime.now(UTC)
        return jwt.encode(
            {"sub": user_id, "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + self.ttl},
            self.key,
            algorithm="HS256",
        )

    def subject(self, token: str) -> str:
        try:
            claims = jwt.decode(
                token,
                self.key,
                algorithms=["HS256"],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={"require": ["sub", "iss", "aud", "iat", "exp"]},
            )
            return str(UUID(claims["sub"]))
        except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
            raise Unauthorized("La sesión ha caducado o no es válida.") from exc
