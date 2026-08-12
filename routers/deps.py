"""Общие проверки для API-роутов."""

from fastapi import HTTPException, Request


def require_admin(request: Request) -> None:
    """Только для администратора; остальные получают 403."""
    user = getattr(request.state, "user", None)
    if not user or user.get("r") != "admin":
        raise HTTPException(403, "Требуются права администратора")
