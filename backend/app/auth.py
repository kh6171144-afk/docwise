"""Local Docwise accounts and browser login sessions."""
import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import closing
from threading import BoundedSemaphore, Lock
from time import monotonic, time
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, SecretStr

from app import database

router = APIRouter(prefix="/api/auth")
COOKIE = "docwise_login"
LOGIN_SECONDS = 12 * 60 * 60
USERNAME = re.compile(r"[a-z0-9_.-]{3,32}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
PASSWORD_CHARACTERS = re.compile(r"[A-Za-z0-9.@_*&^%$#!]+")
TOKEN = re.compile(r"[0-9a-f]{64}")
PASSWORD_SLOTS = BoundedSemaphore(2)
DUMMY_SALT = secrets.token_bytes(16)
attempts = {}
attempt_lock = Lock()


class Credentials(BaseModel):
    username: str
    password: SecretStr


def hash_password(password, salt):
    if not PASSWORD_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Too many sign-in attempts. Try again shortly.")
    try:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**17, r=8, p=1,
                              maxmem=192 * 1024**2, dklen=32)
    finally:
        PASSWORD_SLOTS.release()


def limit_attempts(request: Request):
    host = request.client.host if request.client else "local"
    path = request.url.path
    now = monotonic()
    with attempt_lock:
        for key, (start, _) in list(attempts.items()):
            if now - start >= 60:
                attempts.pop(key, None)
        start, count = attempts.get((host, path), (now, 0))
        if count >= 10:
            raise HTTPException(429, "Too many attempts. Try again in a minute.")
        attempts[(host, path)] = (start, count + 1)


def same_origin(request: Request):
    origin = request.headers.get("origin")
    if origin and (
        origin == "null" or urlsplit(origin).netloc != request.headers.get("host")
    ):
        raise HTTPException(403, "This request must come from the Docwise site.")


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).digest()


def current_user(request: Request):
    token = request.cookies.get(COOKIE, "")
    if not TOKEN.fullmatch(token):
        raise HTTPException(401, "Please sign in.")
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        db.row_factory = sqlite3.Row
        user = db.execute("""
            SELECT u.id, u.username FROM users u
            JOIN login_sessions s ON s.user_id = u.id
            WHERE s.token_hash = ? AND s.expires_at > ?
        """, (token_hash(token), time())).fetchone()
    if user is None:
        raise HTTPException(401, "Your sign-in expired. Please sign in again.")
    return dict(user)


def owned_document(document_id: int, user: dict = Depends(current_user)):
    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        allowed = db.execute(
            "SELECT 1 FROM documents WHERE id = ? AND owner_id = ?", (document_id, user["id"])
        ).fetchone()
    if not allowed:
        raise HTTPException(404, "Document not found.")
    return document_id


@router.post("/signup", status_code=201, dependencies=[Depends(same_origin), Depends(limit_attempts)])
def signup(credentials: Credentials):
    username = credentials.username.strip().lower()
    password = credentials.password.get_secret_value()
    if not USERNAME.fullmatch(username):
        raise HTTPException(400, "Use 3 to 32 letters, numbers, periods, underscores or hyphens.")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise HTTPException(400, "Choose a password with 8 to 128 characters.")
    if (
        not PASSWORD_CHARACTERS.fullmatch(password)
        or len(re.findall(r"[A-Za-z]", password)) < 3
        or not re.search(r"[0-9]", password)
        or not re.search(r"[.@_*&^%$#!]", password)
    ):
        raise HTTPException(
            400,
            "Include at least 3 letters, 1 number, and 1 of these symbols: . @ _ * & ^ % $ # !. "
            "Use only letters, numbers, and these symbols.",
        )
    salt = secrets.token_bytes(16)
    digest = hash_password(password, salt)
    try:
        with closing(sqlite3.connect(database.DATABASE_PATH)) as db, db:
            db.execute("INSERT INTO users (username, salt, password_hash) VALUES (?, ?, ?)",
                       (username, salt, digest))
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "This username is already taken.") from exc
    return {"username": username}


@router.post("/login", dependencies=[Depends(same_origin), Depends(limit_attempts)])
def login(credentials: Credentials, request: Request, response: Response):
    username = credentials.username.strip().lower()
    password = credentials.password.get_secret_value()
    bad_login = HTTPException(401, "Incorrect username or password.")
    if not USERNAME.fullmatch(username) or not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise bad_login

    with closing(sqlite3.connect(database.DATABASE_PATH)) as db:
        row = db.execute("SELECT id, salt, password_hash FROM users WHERE username = ?", (username,)).fetchone()
        digest = hash_password(password, row[1] if row else DUMMY_SALT)
        if not hmac.compare_digest(digest, row[2] if row else bytes(32)) or row is None:
            raise bad_login

        token = secrets.token_hex(32)
        previous = request.cookies.get(COOKIE, "")
        with db:
            db.execute("DELETE FROM login_sessions WHERE expires_at <= ?", (time(),))
            if TOKEN.fullmatch(previous):
                db.execute("DELETE FROM login_sessions WHERE token_hash = ?", (token_hash(previous),))
            db.execute("INSERT INTO login_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                       (token_hash(token), row[0], time() + LOGIN_SECONDS))
    response.set_cookie(COOKIE, token, httponly=True, secure=request.url.scheme == "https",
                        samesite="strict", path="/api")
    return {"username": username}


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return {"username": user["username"]}


@router.post("/logout", status_code=204, dependencies=[Depends(same_origin)])
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE, "")
    if TOKEN.fullmatch(token):
        with closing(sqlite3.connect(database.DATABASE_PATH)) as db, db:
            db.execute("DELETE FROM login_sessions WHERE token_hash = ?", (token_hash(token),))
    response.delete_cookie(COOKIE, path="/api", httponly=True,
                           secure=request.url.scheme == "https", samesite="strict")
