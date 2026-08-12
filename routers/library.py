"""Библиотека: список файлов, поиск, обложки, стриминг, дубликаты, корень музыки."""

import os
import re
import shutil
import mimetypes
from collections import defaultdict
from typing import List, Optional

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response

from .deps import require_admin

import covercache
import db
import events
import scanner
import tags
import schemas
import services
import webdl

router = APIRouter(prefix="/api", tags=["library"])

MIME_BY_EXT = {
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".wma": "audio/x-ms-wma",
    ".wav": "audio/wav",
}

FOLDER_COVER_NAMES = (
    "cover.jpg", "cover.jpeg", "cover.png", "cover.webp",
    "folder.jpg", "folder.jpeg", "folder.png",
)

COVER_CACHE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}
PLAYLIST_COVER_HEADERS = {"Cache-Control": "public, max-age=86400"}


@router.get("/files")
def list_files(
    request: Request,
    folder: Optional[str] = Query(None),
    limit: int = Query(250, ge=1, le=500),
    offset: int = Query(0, ge=0),
    sort: str = Query("title"),
):
    """Список треков и плейлистов (подпапок первого уровня) из кеша БД.

    Параметры `limit` и `offset` позволяют подгружать записи чанками при
    виртуализации списка.
    """
    uid = services.current_user(request)
    services.ensure_scanned(uid)

    if folder:
        where_sql = "WHERE user_id=? AND folder=?"
        params = (uid, folder)
    else:
        where_sql = "WHERE user_id=?"
        params = (uid,)

    if sort == "added":
        order_sql = "ORDER BY mtime_ns DESC, title COLLATE NOCASE"
    else:
        order_sql = "ORDER BY title COLLATE NOCASE"

    total = db.query_one(
        f"SELECT COUNT(*) AS c FROM library_cache {where_sql}",
        params,
    )["c"]

    rows = db.query(
        f"SELECT * FROM library_cache {where_sql} {order_sql} LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )

    folders = db.query(
        "SELECT DISTINCT folder FROM library_cache "
        "WHERE user_id=? AND folder!='' ORDER BY folder",
        (uid,),
    )
    tracks = [services.row_to_track(r) for r in rows]
    return {
        "tracks": tracks,
        "folders": [r["folder"] for r in folders],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(tracks) < total,
    }


@router.get("/search")
def search(q: str = Query(...), request: Request = None):
    """Поиск по тегам, пути и текстам песен. Возвращает сгруппированные
    результаты: исполнители, альбомы и треки (до 100)."""
    uid = services.current_user(request)
    services.ensure_scanned(uid)
    needle = (q or "").strip().casefold()
    if not needle:
        return {"results": [], "artists": [], "albums": [], "total_tracks": 0}
    lyric_rows = {
        r["path"]: r["content"]
        for r in db.query("SELECT path, content FROM lyrics WHERE user_id=?", (uid,))
    }
    rows = db.query("SELECT * FROM library_cache WHERE user_id=?", (uid,))
    results = []
    artists = {}
    albums = {}
    album_cover = {}
    total = 0
    for r in rows:
        title = (r["title"] or "").casefold()
        artist = (r["artist"] or "").casefold()
        album = (r["album"] or "").casefold()
        genre = (r["genre"] or "").casefold()
        path = (r["path"] or "").casefold()
        hit = needle in title or needle in artist or needle in album or needle in genre or needle in path
        hit_lyrics = False
        if not hit:
            lr = lyric_rows.get(r["path"])
            if lr and needle in lr.casefold():
                hit_lyrics = True
                hit = True
        if not hit:
            continue
        total += 1
        if not hit_lyrics:
            aname = r["artist"] or "Неизвестный"
            if needle in artist:
                artists[aname] = artists.get(aname, 0) + 1
            if needle in album and r["album"]:
                key = (aname, r["album"])
                albums[key] = albums.get(key, 0) + 1
                if key not in album_cover and r["has_cover"]:
                    album_cover[key] = r["path"]
        if len(results) < 100:
            t = services.row_to_track(r)
            t["lyrics_match"] = hit_lyrics
            results.append(t)
    artist_list = [
        {"name": n, "tracks": c}
        for n, c in sorted(artists.items(), key=lambda x: (-x[1], x[0].casefold()))
    ]
    album_list = [
        {"artist": a, "album": b, "tracks": c, "cover": album_cover.get((a, b))}
        for (a, b), c in sorted(albums.items(), key=lambda x: (-x[1], x[0][1].casefold()))
    ]
    return {
        "results": results,
        "artists": artist_list[:12],
        "albums": album_list[:12],
        "total_tracks": total,
    }


@router.post("/rescan")
def rescan(request: Request):
    """Полное пересканирование библиотек всех пользователей."""
    require_admin(request)
    results = [services._run_scan("rescan", uid) for uid in services.user_ids()]
    if any(r is None for r in results):
        return {"status": "busy"}
    return {"status": "ok", "users": len(results)}


@router.get("/library/version")
def library_version(request: Request):
    """Лёгкий маркер состояния библиотеки для детекта изменений клиентом."""
    uid = services.current_user(request)
    r = db.query_one(
        "SELECT COUNT(*) AS n, COALESCE(MAX(mtime_ns), 0) AS mt "
        "FROM library_cache WHERE user_id=?",
        (uid,),
    )
    return {"version": f"{r['n']}:{r['mt']}"}


@router.get("/cover/{file_path:path}")
def get_cover(file_path: str, request: Request, size: str = "original"):
    """Возвращает обложку альбома.

    size=thumb/medium — производная WebP-обложка (генерация один раз, кэш на диске);
    size=original или без параметра — оригинальная обложка из тегов/кэша.
    """
    uid = services.current_user(request)
    full = services.safe_path(file_path, uid)
    if size in covercache.COVER_SIZES:
        cached = covercache.ensure_derived(full, size)
        if cached:
            return FileResponse(cached, media_type="image/webp", headers=COVER_CACHE_HEADERS)
    cached = covercache.cached_cover(full)
    if cached:
        return FileResponse(cached, headers=COVER_CACHE_HEADERS)
    data, mime = tags.read_cover_art(full)
    if data:
        cached = covercache.store_cover(full, data, mime)
        if cached:
            return FileResponse(cached, media_type=mime, headers=COVER_CACHE_HEADERS)
        return Response(content=data, media_type=mime, headers=COVER_CACHE_HEADERS)
    raise HTTPException(status_code=404, detail="Обложка не найдена")


@router.get("/playlist_cover/{pid}")
def get_playlist_cover(pid: int, request: Request):
    """Обложка плейлиста: cover.jpg для папки-плейлиста, иначе обложка первого трека."""
    uid = services.current_user(request)
    p = services.get_playlist_or_404(pid, uid)
    if p["folder"]:
        try:
            dirpath = services.safe_path(p["folder"], uid)
            if os.path.isdir(dirpath):
                for name in FOLDER_COVER_NAMES:
                    fp = os.path.join(dirpath, name)
                    if os.path.isfile(fp):
                        mime = mimetypes.guess_type(fp)[0] or "image/jpeg"
                        return FileResponse(fp, media_type=mime, headers=PLAYLIST_COVER_HEADERS)
        except HTTPException:
            pass
    if p["folder"]:
        row = db.query_one(
            "SELECT path FROM library_cache WHERE user_id=? AND folder=? "
            "ORDER BY title LIMIT 1",
            (uid, p["folder"]),
        )
    else:
        row = db.query_one(
            """
            SELECT t.path FROM playlist_tracks pt
            JOIN library_cache t ON t.path = pt.path
            WHERE pt.playlist_id=? ORDER BY pt.position LIMIT 1
            """,
            (pid,),
        )
    if row:
        try:
            full = services.safe_path(row["path"], uid)
            cached = covercache.cached_cover(full)
            if cached:
                return FileResponse(cached, headers=PLAYLIST_COVER_HEADERS)
            data, mime = tags.read_cover_art(full)
            if data:
                cached = covercache.store_cover(full, data, mime)
                if cached:
                    return FileResponse(cached, media_type=mime, headers=PLAYLIST_COVER_HEADERS)
                return Response(content=data, media_type=mime, headers=PLAYLIST_COVER_HEADERS)
        except HTTPException:
            pass
    raise HTTPException(status_code=404, detail="Обложка не найдена")


@router.get("/stream/{file_path:path}")
def stream_track(file_path: str, request: Request):
    """Потоковая передача аудио с поддержкой range."""
    uid = services.current_user(request)
    full = services.safe_path(file_path, uid)
    if not os.path.isfile(full):
        raise HTTPException(status_code=404, detail="Файл не найден")

    size = os.path.getsize(full)
    mime = MIME_BY_EXT.get(os.path.splitext(full)[1].lower(), "audio/mpeg")

    range_header = request.headers.get("range")
    if range_header:
        m = re.match(r"bytes=(\d*)-(\d*)", range_header)
        if not m:
            raise HTTPException(status_code=416, detail="Некорректный Range", headers={"Content-Range": f"bytes */{size}"})

        start_s, end_s = m.group(1), m.group(2)
        if start_s == "":
            if end_s == "":
                raise HTTPException(status_code=416, detail="Некорректный Range", headers={"Content-Range": f"bytes */{size}"})
            suffix = int(end_s)
            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(start_s)
            if start >= size:
                raise HTTPException(status_code=416, detail="Некорректный Range", headers={"Content-Range": f"bytes */{size}"})
            end = int(end_s) if end_s else size - 1
            end = min(end, size - 1)

        chunk_size = end - start + 1
        with open(full, "rb") as f:
            f.seek(start)
            data = f.read(chunk_size)

        return Response(
            content=data,
            media_type=mime,
            status_code=206,
            headers={
                "Content-Range": f"bytes {start}-{end}/{size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(chunk_size),
            }
        )

    return FileResponse(
        full,
        media_type=mime,
        filename=os.path.basename(full)
    )


def find_duplicates(rows, playlists_by_path):
    """Группирует треки по (название, исполнитель) и длительности ±2 с.

    Для строк «Исполнитель - Название» в одной строке (например, скачанные
    из интернета файлы без тегов исполнителя) исполнитель/название
    извлекаются автоматически."""
    by_key = defaultdict(list)
    for r in rows:
        eff_a, eff_t = webdl.split_artist_title(r["title"], r["artist"])
        key = (services._norm(eff_t), services._norm(eff_a))
        if key[0]:
            by_key[key].append((r, eff_t, eff_a))

    groups = []
    for items in by_key.values():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: x[0]["duration"] or 0)
        clusters = []
        for m, eff_t, eff_a in items:
            if clusters and (m["duration"] or 0) - (clusters[-1][0][0]["duration"] or 0) <= 2:
                clusters[-1].append((m, eff_t, eff_a))
            else:
                clusters.append([(m, eff_t, eff_a)])
        for cl in clusters:
            if len(cl) < 2:
                continue
            members_out = []
            for r, eff_t, eff_a in cl:
                members_out.append({
                    "path": r["path"],
                    "filename": r["filename"],
                    "folder": r["folder"],
                    "album": r["album"],
                    "title": r["title"],
                    "artist": r["artist"],
                    "duration": r["duration"],
                    "size_kb": r["size_kb"],
                    "has_cover": bool(r["has_cover"]),
                    "playlists": playlists_by_path.get(r["path"], []),
                    "score": float(r["size"]) + (1000000 if r["has_cover"] else 0),
                })
            members_out.sort(key=lambda m: -m["score"])
            groups.append({
                "title": cl[0][1],
                "artist": cl[0][2],
                "count": len(cl),
                "members": members_out,
            })
    groups.sort(key=lambda g: -g["count"])
    return groups


@router.get("/duplicates")
def duplicates(request: Request):
    """Находит дубликаты: одинаковые исполнитель+название и длительность."""
    uid = services.current_user(request)
    rows = db.query("SELECT * FROM library_cache WHERE user_id=?", (uid,))
    pl = db.query(
        "SELECT pt.path AS path, pl.name AS name FROM playlist_tracks pt "
        "JOIN playlists pl ON pl.id = pt.playlist_id "
        "WHERE pl.user_id=?",
        (uid,),
    )
    playlists_by_path = {}
    for r in pl:
        playlists_by_path.setdefault(r["path"], []).append(r["name"])
    return {"groups": find_duplicates(rows, playlists_by_path)}


@router.get("/musicsync_path")
def get_musicsync_path(request: Request):
    """Возвращает папку с музыкой текущего пользователя."""
    uid = services.current_user(request)
    return {"path": services.user_root(uid)}


@router.post("/musicsync_path")
def set_musicsync_path(payload: schemas.MusicPathUpdate, request: Request):
    """Меняет папку с музыкой (только администратор; у остальных она закреплена за аккаунтом)."""
    require_admin(request)
    from pathlib import Path
    uid = services.current_user(request)
    p = payload.path.strip().strip('"').strip("'")
    if not p:
        raise HTTPException(status_code=400, detail="Путь не указан")

    base = services.user_root(uid)
    candidate = Path(p)
    if not candidate.is_absolute():
        candidate = Path(base) / p

    if not candidate.is_dir():
        raise HTTPException(status_code=400, detail="Папка не найдена")

    new_root = str(candidate.resolve())
    db.execute("UPDATE users SET music_root=? WHERE id=?", (new_root, uid))
    db.execute("DELETE FROM library_cache WHERE user_id=?", (uid,))
    db.execute("DELETE FROM lyrics WHERE user_id=?", (uid,))
    db.set_setting(f"last_scan:{uid}", "")
    if uid == services.admin_uid():
        services.MUSIC_ROOT = new_root
        tags.clear_cache()
        services.save_config({"music_path": new_root})
    events.hub.emit("library_updated", user_id=uid)
    return {"path": new_root}


@router.get("/folders")
def list_subfolders():
    """Список подпапок главной папки с музыкой (кандидатов в плейлисты)."""
    if not os.path.isdir(services.MUSIC_ROOT):
        return {"folders": []}
    return {"folders": sorted(
        d.name for d in os.scandir(services.MUSIC_ROOT)
        if d.is_dir() and d.name != scanner.TRASH_NAME
    )}


@router.get("/browse")
def browse(path: Optional[str] = Query(None)):
    """Обзор файловой системы для выбора папки с музыкой."""
    if not path:
        if os.name == "nt":
            import string
            drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.isdir(f"{d}:\\")]
            return {"path": "", "is_root": True, "subdirs": drives}
        return {"path": "", "is_root": True, "subdirs": ["/"]}
    if not os.path.isdir(path):
        raise HTTPException(status_code=400, detail="Папка не найдена")
    try:
        subdirs = sorted(d.name for d in os.scandir(path) if d.is_dir())
    except OSError:
        subdirs = []
    return {"path": path, "is_root": False, "subdirs": subdirs}


@router.get("/musicsync_folder")
def get_musicsync_folder(request: Request):
    """Возвращает имя папки-библиотеки текущего пользователя."""
    uid = services.current_user(request)
    return {"folder": os.path.basename(services.user_root(uid))}


AUDIO_EXTENSIONS = {".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".wav", ".webm"}


@router.post("/upload")
async def upload_files(request: Request, files: List[UploadFile] = File(...)):
    """Загружает аудиофайлы с устройства в библиотеку текущего пользователя."""
    uid = services.current_user(request)
    root = services.user_root(uid)
    saved, errors = [], []
    for f in files:
        name = os.path.basename((f.filename or "").replace("\\", "/")).strip()
        ext = os.path.splitext(name)[1].lower()
        if not name or ext not in AUDIO_EXTENSIONS:
            errors.append({"name": name, "error": "Неподдерживаемый тип файла"})
            continue
        stem, e = os.path.splitext(name)
        dest = os.path.join(root, name)
        i = 2
        while os.path.exists(dest):
            dest = os.path.join(root, f"{stem} ({i}){e}")
            i += 1
        try:
            with open(dest, "wb") as out:
                shutil.copyfileobj(f.file, out)
            saved.append(os.path.basename(dest))
        except Exception as exc:
            errors.append({"name": name, "error": str(exc)})
    if saved:
        try:
            services._run_scan("upload", uid)
        except Exception:
            pass
    return {"saved": saved, "errors": errors}
