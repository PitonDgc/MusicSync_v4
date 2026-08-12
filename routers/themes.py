"""Темы оформления: CRUD пользовательских тем + экспорт/импорт.

Встроенные темы (Тёмная/Светлая) живут на клиенте (static/js/app.js),
здесь хранятся только созданные пользователем. Темы привязаны к аккаунту:
каждый пользователь видит и редактирует только свои.
"""

import re

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import db
import services
import themes as themes_store

router = APIRouter(prefix="/api/themes", tags=["themes"])

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Токены, которые могут быть заданы темой. Значения — hex-цвета;
# для теней допускается любое безопасное CSS-выражение.
_ALLOWED_KEYS = {
    "--bg-app", "--bg-surface", "--bg-elevated", "--bg-control", "--bg-hover",
    "--text-primary", "--text-secondary", "--text-muted",
    "--accent", "--accent-2", "--btn-primary-bg",
    "--slider-track", "--slider-thumb",
    "--success", "--danger", "--warning",
    "--radius", "--radius-lg", "--shadow", "--shadow-lg",
}

_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


class Theme(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=60)
    scheme: str = "dark"
    vars: dict = Field(default_factory=dict)


def _validate(theme: Theme):
    if not _ID_RE.match(theme.id):
        raise HTTPException(400, "Недопустимый id темы")
    if theme.scheme not in ("dark", "light"):
        raise HTTPException(400, "scheme должен быть dark или light")
    if not isinstance(theme.vars, dict):
        raise HTTPException(400, "vars должен быть объектом")
    for key, value in theme.vars.items():
        if key not in _ALLOWED_KEYS:
            raise HTTPException(400, f"Недопустимый токен: {key}")
        if not isinstance(value, str) or not value or len(value) > 200:
            raise HTTPException(400, f"Недопустимое значение для {key}")
        if any(ch in value for ch in "{};<>"):
            raise HTTPException(400, f"Недопустимое значение для {key}")
        if key.startswith("--shadow"):
            if not (value.startswith("0 ") or value.startswith("inset")):
                raise HTTPException(400, f"Недопустимое значение для {key}")
        elif not _HEX_RE.match(value):
            raise HTTPException(400, f"Цвет {key} должен быть hex")


@router.get("")
def list_themes(request: Request):
    uid = services.current_user(request)
    if uid == services.admin_uid():
        themes_store.migrate_legacy(uid)
    return themes_store.load_themes(uid)


@router.post("")
def upsert_theme(theme: Theme, request: Request):
    uid = services.current_user(request)
    _validate(theme)
    themes = themes_store.load_themes(uid)
    for i, t in enumerate(themes):
        if t.get("id") == theme.id:
            themes[i] = theme.model_dump()
            break
    else:
        themes.append(theme.model_dump())
    themes_store.save_themes(uid, themes)
    return theme.model_dump()


@router.delete("/{theme_id}")
def delete_theme(theme_id: str, request: Request):
    uid = services.current_user(request)
    themes = themes_store.load_themes(uid)
    remaining = [t for t in themes if t.get("id") != theme_id]
    if len(remaining) == len(themes):
        raise HTTPException(404, "Тема не найдена")
    themes_store.save_themes(uid, remaining)
    return {"ok": True}


@router.get("/export")
def export_themes(request: Request):
    uid = services.current_user(request)
    return {"themes": themes_store.load_themes(uid)}


@router.post("/import")
def import_themes(payload: dict, request: Request):
    uid = services.current_user(request)
    raw = payload.get("themes")
    if not isinstance(raw, list):
        raise HTTPException(400, "Ожидается {\"themes\": [...]}")
    valid = []
    for item in raw:
        if not isinstance(item, dict):
            raise HTTPException(400, "Каждая тема должна быть объектом")
        try:
            theme = Theme(**item)
        except Exception:
            raise HTTPException(400, "Некорректные данные темы")
        _validate(theme)
        valid.append(theme.model_dump())
    themes = themes_store.load_themes(uid)
    by_id = {t.get("id"): i for i, t in enumerate(themes)}
    for item in valid:
        if item["id"] in by_id:
            themes[by_id[item["id"]]] = item
        else:
            themes.append(item)
    themes_store.save_themes(uid, themes)
    return {"imported": len(valid), "themes": themes}


class ActiveTheme(BaseModel):
    theme_id: str = Field(..., min_length=1, max_length=64)


@router.get("/active")
def get_active_theme(request: Request):
    """Текущая тема пользователя (своя для каждого аккаунта)."""
    uid = services.current_user(request)
    row = db.query_one("SELECT active_theme FROM users WHERE id=?", (uid,))
    return {"theme_id": row["active_theme"] if row else "dark"}


@router.post("/active")
def set_active_theme(payload: ActiveTheme, request: Request):
    """Сохраняет выбранную тему пользователя."""
    uid = services.current_user(request)
    db.execute("UPDATE users SET active_theme=? WHERE id=?", (payload.theme_id, uid))
    return {"ok": True, "theme_id": payload.theme_id}
