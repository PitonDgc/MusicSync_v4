"""Хранение пользовательских тем: themes.json на каждого пользователя.

Каждый пользователь хранит свои темы отдельно в
USERS_DIR/<user_id>/themes.json. Файл читается на GET и перезаписывается
атомарно на POST/DELETE под threading-локом.
"""

import json
import os
import threading
from pathlib import Path

import services

_LEGACY_FILE = Path(os.environ.get("MUSIC_THEMES", services.BASE_DIR / "themes.json"))

_locks = {}
_locks_guard = threading.Lock()


def _lock_for(path):
    with _locks_guard:
        lock = _locks.get(path)
        if lock is None:
            lock = threading.Lock()
            _locks[path] = lock
        return lock


def themes_file(uid):
    return services.USERS_DIR / str(uid) / "themes.json"


def load_themes(uid):
    path = themes_file(uid)
    with _lock_for(path):
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
        except (OSError, ValueError):
            pass
        return []


def save_themes(uid, themes):
    path = themes_file(uid)
    with _lock_for(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(themes, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(path)


def migrate_legacy(uid):
    """Переносит темы из старого общего themes.json в личный файл пользователя."""
    if not _LEGACY_FILE.exists():
        return
    path = themes_file(uid)
    if path.exists():
        return
    try:
        data = json.loads(_LEGACY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(data, list) and data:
        save_themes(uid, data)
