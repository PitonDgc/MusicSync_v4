"""Общие хелперы и разделяемое состояние приложения.

Здесь собираются функции, которые используются сразу несколькими роутерами
(безопасные пути, конвертация строк БД, плейлистные хелперы, фоновый скан),
а также глобальный корень музыки MUSIC_ROOT.
"""

import os
import re
import json
import time
import difflib
import threading
from pathlib import Path

from fastapi import HTTPException

import db
import scanner
import events

BASE_DIR = Path(__file__).resolve().parent

CONFIG_FILE = Path(os.environ.get("MUSIC_CONFIG", BASE_DIR / "config.json"))


def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(data):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


_env_root = os.environ.get("MUSIC_ROOT")
if _env_root:
    MUSIC_ROOT = _env_root
else:
    MUSIC_ROOT = load_config().get("music_path") or str(Path.home() / "Music")
os.makedirs(MUSIC_ROOT, exist_ok=True)

USERS_DIR = Path(os.environ.get("MUSIC_USERS", load_config().get("users_dir") or BASE_DIR / "users"))

ARTIST_AVATAR_DIR = Path(os.environ.get("MUSIC_ARTISTS", BASE_DIR / "static" / "artists"))
ARTIST_AVATAR_DIR.mkdir(parents=True, exist_ok=True)


def current_user(request) -> int:
    """Возвращает uid из JWT-токена (проставлен middleware'ом)."""
    user = getattr(request.state, "user", None)
    if not user or "uid" not in user:
        raise HTTPException(status_code=401, detail="Не авторизован")
    return user["uid"]


def admin_uid():
    """UID первого (админского) пользователя; None, если пользователей нет."""
    row = db.query_one("SELECT id FROM users ORDER BY id LIMIT 1")
    return row["id"] if row else None


def user_root(uid: int) -> str:
    """Абсолютный корень музыкальной библиотеки пользователя.

    Если у пользователя ещё не задан корень (миграция/легаси): первый юзер
    (админ) получает глобальный MUSIC_ROOT, остальные — USERS_DIR/<uid>/music."""
    row = db.query_one("SELECT music_root FROM users WHERE id=?", (uid,))
    root = row["music_root"] if row else ""
    if not root:
        admin = admin_uid()
        if admin is not None and uid == admin:
            root = MUSIC_ROOT
        else:
            root = str(USERS_DIR / str(uid) / "music")
        db.execute("UPDATE users SET music_root=? WHERE id=?", (root, uid))
    os.makedirs(root, exist_ok=True)
    return root


def user_ids():
    """Список id всех пользователей."""
    return [r["id"] for r in db.query("SELECT id FROM users ORDER BY id")]


def safe_path(file_path: str, user_id: int) -> str:
    """Преобразует относительный путь в абсолютный внутри библиотеки пользователя.

    Защищает от path traversal (../), symlink/junction-выхода за корень,
    UNC-путей и регистрозависимых обходов на Windows."""
    root = os.path.abspath(user_root(user_id))
    full = os.path.normpath(os.path.join(root, file_path.replace("/", os.sep)))
    try:
        if os.path.commonpath([root, full]) != root:
            raise HTTPException(status_code=404, detail="Файл не найден")
    except ValueError:
        raise HTTPException(status_code=404, detail="Файл не найден")
    real_root = os.path.realpath(root)
    real_full = os.path.realpath(full)
    try:
        if os.path.commonpath([real_root, real_full]) != real_root:
            raise HTTPException(status_code=404, detail="Файл не найден")
    except ValueError:
        raise HTTPException(status_code=404, detail="Файл не найден")
    return full


def _norm(s):
    return re.sub(r"[\W_]+", "", (s or "").casefold())


def _artist_ok(lib_norm, web_norm):
    """Сравнивает нормализованных исполнителей: точно, вхождением или близко."""
    if not web_norm:
        return True
    if lib_norm == web_norm:
        return True
    if len(lib_norm) >= 3 and (lib_norm in web_norm or web_norm in lib_norm):
        return True
    return difflib.SequenceMatcher(None, lib_norm, web_norm).ratio() >= 0.6


def _title_ok(lib_norm, web_norm):
    """Гибкое сравнение названий: точно, вхождением или близко по схожести."""
    if not lib_norm or not web_norm:
        return False
    if lib_norm == web_norm:
        return True
    if len(lib_norm) >= 4 and lib_norm in web_norm:
        return True
    if len(web_norm) >= 4 and web_norm in lib_norm:
        return True
    return difflib.SequenceMatcher(None, lib_norm, web_norm).ratio() >= 0.75


def ensure_scanned(user_id: int):
    if not db.get_setting(f"last_scan:{user_id}"):
        scanner.scan(user_root(user_id), user_id)


def primary_artist(artist: str) -> str:
    if not artist:
        return ""
    part = re.split(r",\s*|\s+(?:feat\.?|ft\.?|featuring)\s+|\s+&\s*", artist, flags=re.IGNORECASE, maxsplit=1)[0]
    return part.strip()


def resolve_artist(name: str, user_id: int):
    """Возвращает (primary_name, [artist-строки из кеша пользователя, совпадающие по primary]).
    Совпадение по primary-имени без учёта регистра.
    Если в кеше нет ни одного файла с таким исполнителем — (None, [])."""
    prim = primary_artist(name)
    if not prim:
        return None, []
    rows = db.query(
        "SELECT DISTINCT artist FROM library_cache WHERE user_id=? AND artist != ''",
        (user_id,),
    )
    matched = []
    for r in rows:
        a = r["artist"]
        if primary_artist(a).casefold() == prim.casefold():
            matched.append(a)
    return (prim, matched) if matched else (None, [])


def artist_tracks_for(matched: list, user_id: int):
    if not matched:
        return []
    q = ",".join("?" for _ in matched)
    rows = db.query(
        "SELECT * FROM library_cache WHERE user_id=? AND artist IN (" + q + ") "
        "ORDER BY album, track_no, title",
        (user_id, *matched),
    )
    return [row_to_track(x) for x in rows]


def row_to_track(r):
    return {
        "path": r["path"],
        "filename": r["filename"],
        "folder": r["folder"],
        "title": r["title"],
        "artist": r["artist"],
        "album": r["album"],
        "genre": r["genre"],
        "year": r["year"],
        "track_no": r["track_no"],
        "duration": r["duration"],
        "size_kb": r["size_kb"],
        "has_cover": bool(r["has_cover"]),
        "added_at": r["added_at"],
        "mtime_ns": r["mtime_ns"],
        "bitrate": r["bitrate"],
        "sample_rate": r["sample_rate"],
        "bits_per_sample": r["bits_per_sample"],
    }


def get_track_row(file_path: str, user_id: int):
    ensure_scanned(user_id)
    r = db.query_one("SELECT * FROM library_cache WHERE user_id=? AND path=?", (user_id, file_path))
    if r is None:
        raise HTTPException(status_code=404, detail="Трек не найден в библиотеке")
    return r


def emit_track_event(kind, paths, user_id):
    """Шлёт события по путям с полными данными треков из БД (только для своего юзера)."""
    if not paths:
        return
    q = ",".join("?" for _ in paths)
    rows = db.query(
        "SELECT * FROM library_cache WHERE user_id=? AND path IN (" + q + ")",
        (user_id, *paths),
    )
    by_path = {r["path"]: row_to_track(r) for r in rows}
    for p in paths:
        if p in by_path:
            events.hub.emit(kind, track=by_path[p], user_id=user_id)
        elif kind == "track_removed":
            events.hub.emit("track_removed", path=p, user_id=user_id)


# ===== Фоновый скан библиотеки =====

AUTO_SCAN_SECONDS = 10
_scan_lock = threading.Lock()


def _run_scan(tag, user_id: int):
    """Выполняет скан библиотеки пользователя под общим замком;
    если скан уже идёт — пропускает."""
    if not _scan_lock.acquire(blocking=False):
        return None
    try:
        result = scanner.scan(user_root(user_id), user_id)
        if result:
            emit_track_event("track_added", result.get("added_paths", []), user_id)
            emit_track_event("track_updated", result.get("updated_paths", []), user_id)
            emit_track_event("track_removed", result.get("removed_paths", []), user_id)
        return result
    except Exception as exc:
        print(f"[{tag}] error: {exc}")
        return None
    finally:
        _scan_lock.release()


def _startup_scan():
    """Инкрементальный скан при старте всех пользователей, чтобы новые
    плейлисты/треки появлялись без ручного пересканирования."""
    for uid in user_ids():
        _run_scan("startup-scan", uid)


def _auto_scan_loop():
    """Периодический инкрементальный скан всех пользователей: подхватывает
    новые файлы без перезапуска сервера."""
    while True:
        time.sleep(AUTO_SCAN_SECONDS)
        for uid in user_ids():
            _run_scan("auto-scan", uid)


# ===== Хелперы плейлистов =====

def get_playlist_or_404(pid: int, user_id: int):
    p = db.query_one(
        "SELECT id, name, folder, created_at FROM playlists WHERE id=? AND user_id=?",
        (pid, user_id),
    )
    if p is None:
        raise HTTPException(status_code=404, detail="Плейлист не найден")
    return p


def playlist_row_to_dict(r):
    return {
        "id": r["id"],
        "name": r["name"],
        "folder": r["folder"] or None,
        "is_folder": bool(r["folder"]),
        "created_at": r["created_at"],
    }


def playlist_member_paths(pid: int, folder, user_id: int):
    """Уникальные пути треков плейлиста пользователя: нативные (папка) + виртуальные ссылки."""
    paths = set()
    if folder:
        for r in db.query(
            "SELECT path FROM library_cache WHERE user_id=? AND folder=?", (user_id, folder)
        ):
            paths.add(r["path"])
    for r in db.query("SELECT path FROM playlist_tracks WHERE playlist_id=?", (pid,)):
        paths.add(r["path"])
    return paths


def affected_playlists(file_path: str, user_id: int):
    """Возвращает id плейлистов пользователя, затронутых удалением трека."""
    affected = []
    for r in db.query(
        "SELECT id, folder FROM playlists WHERE user_id=?", (user_id,)
    ):
        if r["folder"]:
            if db.query_one(
                "SELECT 1 FROM library_cache WHERE user_id=? AND path=? AND folder=?",
                (user_id, file_path, r["folder"]),
            ):
                affected.append(r["id"])
                continue
        if db.query_one(
            "SELECT 1 FROM playlist_tracks WHERE playlist_id=? AND path=?",
            (r["id"], file_path),
        ):
            affected.append(r["id"])
    return affected


def forget_track(file_path: str, user_id: int):
    """Удаляет все записи трека из БД (без перемещения файла) и шлёт событие."""
    db.execute("DELETE FROM library_cache WHERE user_id=? AND path=?", (user_id, file_path))
    db.execute(
        "DELETE FROM playlist_tracks WHERE path=? AND playlist_id IN "
        "(SELECT id FROM playlists WHERE user_id=?)",
        (file_path, user_id),
    )
    db.execute("DELETE FROM lyrics WHERE user_id=? AND path=?", (user_id, file_path))
    db.execute("DELETE FROM favorites WHERE user_id=? AND path=?", (user_id, file_path))
    db.execute("DELETE FROM history WHERE user_id=? AND path=?", (user_id, file_path))
    db.execute("DELETE FROM play_counts WHERE user_id=? AND path=?", (user_id, file_path))
    events.hub.emit("track_removed", path=file_path, user_id=user_id)


def trash_file(file_path: str, user_id: int):
    """Перемещает файл трека в «Корзину» и чистит записи БД.
    Возвращает имя файла в Корзине. Файл должен существовать."""
    root = user_root(user_id)
    trash_dir = os.path.join(root, scanner.TRASH_NAME)
    os.makedirs(trash_dir, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(file_path))
    dest = os.path.join(trash_dir, os.path.basename(file_path))
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(trash_dir, f"{base} ({n}){ext}")
        n += 1
    os.replace(safe_path(file_path, user_id), dest)
    forget_track(file_path, user_id)
    return os.path.basename(dest)


def move_file(file_path: str, target_folder: str, user_id: int):
    """Переносит файл трека в папку (по умолчанию — корень библиотеки пользователя)
    и обновляет все ссылки на путь: плейлисты, избранное, историю, тексты, счётчики.
    Возвращает новый относительный путь. Файл должен существовать."""
    root = user_root(user_id)
    full = safe_path(file_path, user_id)
    dest_dir = os.path.join(root, target_folder.replace("/", os.sep))
    os.makedirs(dest_dir, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(full))
    dest = os.path.join(dest_dir, os.path.basename(full))
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(dest_dir, f"{base} ({n}){ext}")
        n += 1
    os.replace(full, dest)

    new_rel = os.path.relpath(dest, root).replace("\\", "/")
    new_name = os.path.basename(dest)
    db.execute(
        "UPDATE library_cache SET path=?, filename=?, folder=? WHERE user_id=? AND path=?",
        (new_rel, new_name, target_folder, user_id, file_path),
    )
    db.execute(
        "UPDATE lyrics SET path=? WHERE user_id=? AND path=?",
        (new_rel, user_id, file_path),
    )
    db.execute(
        "UPDATE favorites SET path=? WHERE user_id=? AND path=?",
        (new_rel, user_id, file_path),
    )
    db.execute(
        "UPDATE history SET path=? WHERE user_id=? AND path=?",
        (new_rel, user_id, file_path),
    )
    db.execute(
        "UPDATE play_counts SET path=? WHERE user_id=? AND path=?",
        (new_rel, user_id, file_path),
    )
    db.execute(
        "UPDATE playlist_tracks SET path=? WHERE path=? AND playlist_id IN "
        "(SELECT id FROM playlists WHERE user_id=?)",
        (new_rel, file_path, user_id),
    )

    events.hub.emit("track_removed", path=file_path, user_id=user_id)
    row = db.query_one(
        "SELECT * FROM library_cache WHERE user_id=? AND path=?", (user_id, new_rel)
    )
    if row:
        events.hub.emit("track_added", track=row_to_track(row), user_id=user_id)
    return new_rel
