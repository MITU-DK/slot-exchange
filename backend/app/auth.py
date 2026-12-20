import os
import secrets

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.requests import HTTPConnection
from google.auth import exceptions
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, SecretStr

router = APIRouter(prefix="/auth")
SESSION = "__Host-slot-session"
NONCE = "__Host-slot-nonce"
LIFETIME = 3600


def signer() -> URLSafeTimedSerializer:
    secret = os.getenv("SESSION_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "Session signing is not configured")
    return URLSafeTimedSerializer(secret, salt="slot-exchange-session")


def client_id() -> str:
    value = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    if not value:
        raise HTTPException(503, "Google sign-in is not configured")
    return value


def identity(request: HTTPConnection) -> tuple[str, str | None] | None:
    cookie = request.cookies.get(SESSION)
    if not cookie:
        return None
    try:
        value = signer().loads(cookie, max_age=LIFETIME)
    except BadData:
        return None
    if isinstance(value, str):
        return value, None
    if isinstance(value, dict) and isinstance(value.get("sub"), str) and isinstance(value.get("email"), str):
        return value["sub"], value["email"]
    return None


def subject(request: HTTPConnection) -> str | None:
    account = identity(request)
    return account[0] if account else None


def workspace_email(claims: dict) -> str | None:
    email = claims.get("email")
    domain = claims.get("hd")
    if claims.get("email_verified") is not True or not isinstance(email, str) or not isinstance(domain, str):
        return None
    if not domain or email.count("@") != 1 or email.split("@")[1].lower() != domain.lower():
        return None
    return email.lower()


def can_create(owner: str) -> bool:
    return owner in {v.strip() for v in os.getenv("ORGANIZER_SUBJECTS", "").split(",") if v.strip()}


def current_user(request: Request) -> str:
    owner = subject(request)
    if not owner:
        raise HTTPException(401, "Sign in to access this round")
    return owner


class Credential(BaseModel):
    credential: SecretStr


@router.get("/session")
def session(request: Request, response: Response) -> dict[str, str | bool]:
    response.headers["Cache-Control"] = "no-store"
    if account := identity(request):
        owner, email = account
        result = {"subject": owner, "can_create": can_create(owner)}
        if email:
            result["workspace_email"] = email
        return result
    signer()
    # Tabs share cookies. Keep an outstanding challenge until login or expiry.
    nonce = request.cookies.get(NONCE)
    if not nonce:
        nonce = secrets.token_urlsafe(32)
        response.set_cookie(NONCE, nonce, max_age=300, secure=True, httponly=True, samesite="strict")
    return {"client_id": client_id(), "nonce": nonce}


@router.post("/google", status_code=204)
def login(body: Credential, request: Request, response: Response) -> None:
    nonce = request.cookies.get(NONCE)
    if not nonce or request.headers.get("X-Login-Nonce") != nonce:
        raise HTTPException(403, "Restart sign-in")
    try:
        claims = id_token.verify_oauth2_token(
            body.credential.get_secret_value(), GoogleRequest(), client_id()
        )
    except exceptions.TransportError as error:
        raise HTTPException(503, "Google verification unavailable") from error
    except (ValueError, KeyError, exceptions.GoogleAuthError) as error:
        raise HTTPException(401, "Invalid Google credential") from error
    owner = claims.get("sub")
    if claims.get("nonce") != nonce or not isinstance(owner, str) or not owner.strip():
        raise HTTPException(401, "Invalid Google credential")
    email = workspace_email(claims)
    principal = {"sub": owner, "email": email} if email else owner
    response.delete_cookie(NONCE, secure=True)
    response.set_cookie(
        SESSION, signer().dumps(principal), max_age=LIFETIME,
        secure=True, httponly=True, samesite="strict",
    )


@router.delete("/session", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(SESSION, secure=True)
    response.delete_cookie(NONCE, secure=True)
