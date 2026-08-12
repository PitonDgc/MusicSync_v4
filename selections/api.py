"""FastAPI-роутер модуля «Подборки» (ТЗ 10.5)."""
import json
import os
import re
import threading

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from routers.deps import require_admin

import services
from . import config as selections_config
from . import db as sdb
from . import generator
from . import live

router = APIRouter(prefix="/api/selections", tags=["selections"])

_MIME_BY_EXT = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/opus",
    ".wav": "audio/wav", ".webm": "audio/webm",
}


class BlacklistArtistRequest(BaseModel):
    name: str


class BlacklistTrackRequest(BaseModel):
    title: str
    artist: str = ""


class GenerateRequest(BaseModel):
    date: str = ""


def _track_dict(r):
    return {
        "id": r["id"], "date": r["date"], "position": r["position"],
        "is_discovery": bool(r["is_discovery"]), "category": r["category"],
        "title": r["title"], "artist": r["artist"], "album": r["album"],
        "duration": r["duration"], "year": r["year"], "cover_url": r["cover_url"],
        "source": r["source"],
        "downloaded": bool(r["downloaded"]),
        "has_local": bool(r["local_path"]),
        "source_url": r["source_url"] or "",
        "playable": bool(r["local_path"]) or bool(r["source_url"]),
    }


def _album_dict(r):
    if r is None:
        return None
    return {
        "date": r["date"], "album_key": r["album_key"], "title": r["title"],
        "artist": r["artist"], "year": r["year"], "description": r["description"],
        "cover_url": r["cover_url"], "category": r["category"],
        "tracks": _parse_json(r["tracks_json"]),
    }


def _artist_dict(r):
    if r is None:
        return None
    return {
        "date": r["date"], "artist_key": r["artist_key"], "name": r["name"],
        "description": r["description"], "country": r["country"],
        "genres": _parse_json(r["genres"]), "image_url": r["image_url"],
        "category": r["category"],
        "tracks": _parse_json(r["tracks_json"]),
    }


def _parse_json(text):
    if not text:
        return []
    try:
        val = json.loads(text)
        return val if isinstance(val, list) else []
    except (ValueError, TypeError):
        return []


def _day_dict(r):
    return {
        "date": r["date"], "status": r["status"],
        "generated_at": r["generated_at"], "error": r["error"],
    }


# ===== Данные =====

@router.get("/days")
def days(limit: int = Query(7, ge=1, le=31)):
    rows = sdb.list_days(limit=limit)
    out = []
    for r in rows:
        d = _day_dict(r)
        d["tracks_count"] = len(sdb.tracks_for(r["date"]))
        d["has_album"] = sdb.get_album(r["date"]) is not None
        d["has_artist"] = sdb.get_artist(r["date"]) is not None
        out.append(d)
    return {"days": out}


@router.get("/tracks/{date}")
def tracks(date: str):
    if sdb.get_day(date) is None:
        raise HTTPException(status_code=404, detail="День не найден")
    return {"date": date, "tracks": [_track_dict(r) for r in sdb.tracks_for(date)]}


@router.get("/albums/{date}")
def albums(date: str):
    if sdb.get_day(date) is None:
        raise HTTPException(status_code=404, detail="День не найден")
    return {"date": date, "album": _album_dict(sdb.get_album(date))}


@router.get("/artists/{date}")
def artists(date: str):
    if sdb.get_day(date) is None:
        raise HTTPException(status_code=404, detail="День не найден")
    return {"date": date, "artist": _artist_dict(sdb.get_artist(date))}


@router.get("/status")
def status():
    cfg = selections_config.load()
    return {
        "active": generator.active_dates(),
        "days": [_day_dict(r) for r in sdb.list_days(limit=cfg["history_days"] + 1)],
        "config": {k: cfg[k] for k in cfg if k != "category_weights"},
        "category_weights": cfg.get("category_weights", {}),
        "staging_dir": selections_config.staging_dir(),
    }


# ===== Генерация =====

@router.post("/generate")
def generate(request: Request, payload: GenerateRequest = None):
    date = payload.date if payload else ""
    res = generator.start_generation(date)
    return res


# ===== Чёрные списки =====

@router.get("/blacklist")
def blacklist():
    return {
        "artists": [dict(r) for r in sdb.blacklist_artists()],
        "tracks": [dict(r) for r in sdb.blacklist_tracks()],
    }


@router.post("/blacklist/artist")
def blacklist_artist_add(payload: BlacklistArtistRequest, request: Request):
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Пустое имя")
    sdb.add_blacklist_artist(name)
    live.emit_updated()
    return {"status": "ok"}


@router.delete("/blacklist/artist/{key:path}")
def blacklist_artist_remove(key: str, request: Request):
    sdb.remove_blacklist_artist(key)
    live.emit_updated()
    return {"status": "ok"}


@router.post("/blacklist/track")
def blacklist_track_add(payload: BlacklistTrackRequest, request: Request):
    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Пустое название")
    sdb.add_blacklist_track(title, payload.artist or "")
    live.emit_updated()
    return {"status": "ok"}


@router.delete("/blacklist/track/{key:path}")
def blacklist_track_remove(key: str, request: Request):
    sdb.remove_blacklist_track(key)
    live.emit_updated()
    return {"status": "ok"}


# ===== Прослушивание (стрим предзагруженного файла) =====

def _resolve_local(kind, a, b):
    if kind == "track":
        row = sdb.get_track(int(a))
        return row["local_path"] if row else ""
    if kind == "album":
        row = sdb.get_album(a)
        tracks = _parse_json(row["tracks_json"]) if row else []
    elif kind == "artist":
        row = sdb.get_artist(a)
        tracks = _parse_json(row["tracks_json"]) if row else []
    else:
        return ""
    try:
        idx = int(b)
    except (TypeError, ValueError):
        return ""
    if 0 <= idx < len(tracks):
        return (tracks[idx] or {}).get("local_path") or ""
    return ""


@router.get("/stream/{kind}/{a}/{b:path}")
def stream(kind: str, a: str, b: str, request: Request):
    local = _resolve_local(kind, a, b)
    try:
        full = generator._validate_staging_path(local)
    except ValueError:
        raise HTTPException(status_code=404, detail="Файл не найден")

    size = os.path.getsize(full)
    mime = _MIME_BY_EXT.get(os.path.splitext(full)[1].lower(), "audio/mpeg")

    range_header = request.headers.get("range")
    if range_header:
        m = re.match(r"bytes=(\d*)-(\d*)", range_header)
        if not m:
            raise HTTPException(status_code=416, detail="Некорректный Range",
                                headers={"Content-Range": f"bytes */{size}"})
        start_s, end_s = m.group(1), m.group(2)
        if start_s == "":
            if end_s == "":
                raise HTTPException(status_code=416, detail="Некорректный Range",
                                    headers={"Content-Range": f"bytes */{size}"})
            start = max(0, size - int(end_s))
            end = size - 1
        else:
            start = int(start_s)
            if start >= size:
                raise HTTPException(status_code=416, detail="Некорректный Range",
                                    headers={"Content-Range": f"bytes */{size}"})
            end = int(end_s) if end_s else size - 1
            end = min(end, size - 1)
        chunk_size = end - start + 1
        with open(full, "rb") as f:
            f.seek(start)
            data = f.read(chunk_size)
        return Response(
            content=data, media_type=mime, status_code=206,
            headers={
                "Content-Range": f"bytes {start}-{end}/{size}",
                "Accept-Ranges": "bytes", "Content-Length": str(chunk_size),
            },
        )
    return FileResponse(full, media_type=mime, filename=os.path.basename(full))


# ===== Действия =====

def _find_track_or_404(track_id):
    try:
        tid = int(track_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=404, detail="Трек не найден")
    row = sdb.get_track(tid)
    if row is None:
        raise HTTPException(status_code=404, detail="Трек не найден")
    return row


@router.post("/track/{track_id}/download")
def track_download(track_id: str, request: Request):
    """Переносит предзагруженный трек в общую библиотеку."""
    require_admin(request)
    row = _find_track_or_404(track_id)
    if row["downloaded"]:
        raise HTTPException(status_code=409, detail="Трек уже в библиотеке")
    if not row["local_path"]:
        raise HTTPException(status_code=400, detail="Нет предзагруженного файла")
    threading.Thread(
        target=generator._move_to_library,
        args=(row["id"], row["date"], row["local_path"], row["artist"], row["title"]),
        daemon=True,
    ).start()
    return {"status": "started"}


@router.post("/track/{track_id}/blacklist")
def track_blacklist(track_id: str, request: Request):
    """🚫 Не рекомендовать: в чёрный список + удалить предзагруженный файл."""
    require_admin(request)
    row = _find_track_or_404(track_id)
    sdb.add_blacklist_track(row["title"], row["artist"])
    generator.delete_staged(row["local_path"])
    sdb.delete_track(row["id"])
    live.emit_updated(day=row["date"])
    return {"status": "ok"}


def _block_artist_row(kind, date, name, local_paths):
    if name:
        sdb.add_blacklist_artist(name)
    for p in local_paths:
        generator.delete_staged(p)
    if kind == "album":
        sdb.db.execute("DELETE FROM selection_albums WHERE date=?", (date,))
    else:
        sdb.db.execute("DELETE FROM selection_artists WHERE date=?", (date,))
    live.emit_updated(day=date)


@router.post("/album/{date}/download")
def album_download(date: str, request: Request):
    """Переносит все предзагруженные треки альбома в общую библиотеку."""
    require_admin(request)
    row = sdb.get_album(date)
    if row is None:
        raise HTTPException(status_code=404, detail="Альбом не найден")
    threading.Thread(target=generator.download_album, args=(date,), daemon=True).start()
    return {"status": "started"}


@router.post("/artist/{date}/download")
def artist_download(date: str, request: Request):
    """Переносит все предзагруженные треки исполнителя в общую библиотеку."""
    require_admin(request)
    row = sdb.get_artist(date)
    if row is None:
        raise HTTPException(status_code=404, detail="Исполнитель не найден")
    threading.Thread(target=generator.download_artist, args=(date,), daemon=True).start()
    return {"status": "started"}


@router.post("/album/{date}/blacklist")
def album_blacklist(date: str, request: Request):
    require_admin(request)
    row = sdb.get_album(date)
    if row is None:
        raise HTTPException(status_code=404, detail="Альбом не найден")
    paths = [t.get("local_path") for t in _parse_json(row["tracks_json"])]
    _block_artist_row("album", date, row["artist"], paths)
    return {"status": "ok"}


@router.post("/artist/{date}/blacklist")
def artist_blacklist(date: str, request: Request):
    require_admin(request)
    row = sdb.get_artist(date)
    if row is None:
        raise HTTPException(status_code=404, detail="Исполнитель не найден")
    paths = [t.get("local_path") for t in _parse_json(row["tracks_json"])]
    _block_artist_row("artist", date, row["name"], paths)
    return {"status": "ok"}


def _asset_tracks(kind: str, date: str):
    """Возвращает (tracks, save_fn) для трека альбома/исполнителя."""
    if kind == "album":
        row = sdb.get_album(date)
        if row is None:
            raise HTTPException(status_code=404, detail="Альбом не найден")
        return _parse_json(row["tracks_json"]), lambda t: sdb.update_album_tracks(date, t)
    if kind == "artist":
        row = sdb.get_artist(date)
        if row is None:
            raise HTTPException(status_code=404, detail="Исполнитель не найден")
        return _parse_json(row["tracks_json"]), lambda t: sdb.update_artist_tracks(date, t)
    raise HTTPException(status_code=404, detail="Неизвестный раздел")


def _asset_index(kind: str, date: str, idx: str):
    try:
        i = int(idx)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Неверный индекс трека")
    tracks, _ = _asset_tracks(kind, date)
    if not (0 <= i < len(tracks)):
        raise HTTPException(status_code=404, detail="Трек не найден")
    return i, tracks


@router.post("/asset/{kind}/{date}/{idx}/download")
def asset_download(kind: str, date: str, idx: str, request: Request):
    """Переносит один предзагруженный трек альбома/исполнителя в общую библиотеку."""
    require_admin(request)
    i, tracks = _asset_index(kind, date, idx)
    entry = tracks[i]
    local = entry.get("local_path") or ""
    if not local:
        raise HTTPException(status_code=400, detail="Нет предзагруженного файла")
    _, save = _asset_tracks(kind, date)

    def _worker():
        rel = generator._move_file_to_library(
            local, entry.get("artist") or "", entry.get("title") or "")
        if rel is None:
            return
        entry["local_path"] = ""
        try:
            i2, tracks2 = _asset_index(kind, date, idx)
        except HTTPException:
            return
        if 0 <= i2 < len(tracks2):
            tracks2[i2] = entry
            save(tracks2)
        admin = services.admin_uid()
        if admin is not None:
            services._run_scan("selections-download", admin)
        live.emit_updated(day=date)

    threading.Thread(target=_worker, daemon=True).start()
    return {"status": "started"}


@router.post("/asset/{kind}/{date}/{idx}/blacklist")
def asset_blacklist(kind: str, date: str, idx: str, request: Request):
    """🚫 Не рекомендовать один трек альбома/исполнителя."""
    require_admin(request)
    i, tracks = _asset_index(kind, date, idx)
    entry = tracks.pop(i)
    sdb.add_blacklist_track(entry.get("title") or "", entry.get("artist") or "")
    generator.delete_staged(entry.get("local_path") or "")
    _, save = _asset_tracks(kind, date)
    save(tracks)
    live.emit_updated(day=date)
    return {"status": "ok"}


@router.post("/replace")
def replace_day(request: Request, payload: GenerateRequest = None):
    """Удалить подборку по дате и запустить генерацию."""
    require_admin(request)
    import datetime
    date = payload.date if payload else ""
    date = date or datetime.date.today().isoformat()
    if date in generator.active_dates():
        return {"status": "busy", "date": date}
    _clean_staged_for_date(date)
    results = generator.start_generation(date)
    live.emit_updated(day=date)
    return results


def _clean_staged_for_date(date):
    for r in sdb.tracks_for(date):
        generator.delete_staged(r["local_path"] or "")
    for name in ("album", "artist"):
        row = getattr(sdb, f"get_{name}")(date)
        if row:
            for t in (tracks := _parse_json(row["tracks_json"])):
                generator.delete_staged(t.get("local_path") or "")
    sdb.db.execute("DELETE FROM selection_albums WHERE date=?", (date,))
    sdb.db.execute("DELETE FROM selection_artists WHERE date=?", (date,))
    sdb.delete_day(date)
    _remove_day_folder(date)


def _remove_day_folder(date):
    """Удаляет папку дня «ДД_ММ» в корневой папке подборок (если есть)."""
    import shutil
    shutil.rmtree(generator.day_dir(date), ignore_errors=True)


@router.delete("/days/{date}")
def delete_day(date: str, request: Request):
    """Удалить подборку дня вместе с папкой «ДД_ММ» и файлами."""
    if date in generator.active_dates():
        return {"status": "busy", "date": date}
    if sdb.get_day(date) is None:
        raise HTTPException(status_code=404, detail="День не найден")
    _clean_staged_for_date(date)
    live.emit_updated(day=date)
    return {"status": "ok", "date": date}
