"""Регистрация, вход, выход и текущий пользователь."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import auth
import db
import services

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    username: str
    password: str


def _set_session(resp: JSONResponse, row, request: Request) -> None:
    token = auth.create_token(row["id"], row["username"], row["role"])
    resp.set_cookie(
        auth.COOKIE_NAME,
        token,
        max_age=auth.TOKEN_TTL,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )


def _validate(payload: Credentials) -> str:
    username = payload.username.strip()
    if not auth.USERNAME_RE.fullmatch(username):
        raise HTTPException(
            400, "Имя пользователя: 3–32 символа, буквы/цифры/точка/дефис/подчёркивание"
        )
    if not (4 <= len(payload.password) <= 64):
        raise HTTPException(400, "Пароль должен быть от 4 до 64 символов")
    return username


@router.post("/register")
def register(payload: Credentials, request: Request):
    username = _validate(payload)
    if db.query_one("SELECT 1 FROM users WHERE username=?", (username,)):
        raise HTTPException(409, "Пользователь уже существует")
    salt, ph = auth.hash_password(payload.password)
    first = db.query_one("SELECT COUNT(*) AS n FROM users")["n"] == 0
    role = "admin" if first else "user"
    music_root = services.MUSIC_ROOT if first else ""
    db.execute(
        "INSERT INTO users(username, password_hash, salt, role, music_root) "
        "VALUES(?,?,?,?,?)",
        (username, ph, salt, role, music_root),
    )
    row = db.query_one(
        "SELECT id, username, role FROM users WHERE username=?", (username,)
    )
    if first:
        for table in ("library_cache", "playlists", "favorites", "play_counts", "lyrics"):
            db.execute(f"UPDATE {table} SET user_id=? WHERE user_id=0", (row["id"],))
        db.execute("UPDATE history SET user_id=? WHERE user_id=0", (row["id"],))
    else:
        services.user_root(row["id"])
    resp = JSONResponse({"ok": True, "username": row["username"], "role": row["role"]})
    _set_session(resp, row, request)
    return resp


@router.post("/login")
def login(payload: Credentials, request: Request):
    username = payload.username.strip()
    row = db.query_one(
        "SELECT id, username, role, password_hash, salt FROM users WHERE username=?",
        (username,),
    )
    if not row or not auth.verify_password(payload.password, row["salt"], row["password_hash"]):
        raise HTTPException(401, "Неверное имя пользователя или пароль")
    resp = JSONResponse({"ok": True, "username": row["username"], "role": row["role"]})
    _set_session(resp, row, request)
    return resp


@router.post("/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


@router.get("/me")
def me(request: Request):
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "Не авторизован")
    return {"id": user["uid"], "username": user["u"], "role": user.get("r", "user")}
