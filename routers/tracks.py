"""Треки: информация, тексты, метаданные, обложки, корзина."""

import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from .deps import require_admin

import db
import events
import lyrics
import metainfo
import schemas
import services
import tags

router = APIRouter(prefix="/api", tags=["tracks"])


@router.post("/track/{file_path:path}/trash")
def trash_track(file_path: str, payload: Optional[schemas.TrashRequest] = None, request: Request = None):
    """Перемещает трек в папку «Корзина», чистит записи в БД и,
    если указан replace_with, сохраняет членство плейлистов за выжившим треком."""
    require_admin(request)
    uid = services.current_user(request)
    full = services.safe_path(file_path, uid)
    file_missing = not os.path.isfile(full)

    affected = services.affected_playlists(file_path, uid)

    if payload and payload.replace_with and payload.replace_with != file_path:
        if db.query_one(
            "SELECT 1 FROM library_cache WHERE user_id=? AND path=?",
            (uid, payload.replace_with),
        ):
            for pid in affected:
                pl = db.query_one("SELECT folder FROM playlists WHERE id=?", (pid,))
                if pl and pl["folder"] and db.query_one(
                    "SELECT 1 FROM library_cache WHERE user_id=? AND path=? AND folder=?",
                    (uid, payload.replace_with, pl["folder"]),
                ):
                    continue
                if not db.query_one(
                    "SELECT 1 FROM playlist_tracks WHERE playlist_id=? AND path=?",
                    (pid, payload.replace_with),
                ):
                    m = db.query_one(
                        "SELECT COALESCE(MAX(position), -1) AS m FROM playlist_tracks WHERE playlist_id=?",
                        (pid,),
                    )
                    db.execute(
                        "INSERT INTO playlist_tracks(playlist_id, path, position) VALUES(?,?,?)",
                        (pid, payload.replace_with, m["m"] + 1),
                    )

    if file_missing:
        services.forget_track(file_path, uid)
        return {"status": "ok", "trashed": None, "file_missing": True}

    trashed = services.trash_file(file_path, uid)
    return {"status": "ok", "trashed": trashed}


@router.get("/track/{file_path:path}/playlists")
def track_playlists(file_path: str, request: Request):
    """ID плейлистов, в которые добавлен трек (виртуальных; папки считаются на клиенте)."""
    uid = services.current_user(request)
    rows = db.query(
        "SELECT pt.playlist_id FROM playlist_tracks pt "
        "JOIN playlists pl ON pl.id = pt.playlist_id "
        "WHERE pt.path=? AND pl.user_id=?",
        (file_path, uid),
    )
    return {"playlist_ids": [r["playlist_id"] for r in rows]}


@router.post("/track/{file_path:path}/move")
def move_track(file_path: str, payload: Optional[schemas.MoveRequest] = None, request: Request = None):
    """Переносит файл трека в папку target_folder (по умолчанию — корень библиотеки)
    и обновляет все ссылки на путь: плейлисты, избранное, историю, тексты, счётчики."""
    require_admin(request)
    uid = services.current_user(request)
    full = services.safe_path(file_path, uid)
    if not os.path.isfile(full):
        raise HTTPException(status_code=404, detail="Файл не найден")

    target = ""
    if payload and payload.target_folder:
        target = payload.target_folder.strip().strip("/\\").replace("\\", "/")
        parts = [p for p in target.split("/") if p and p not in (".", "..")]
        if not parts or target.endswith(".."):
            raise HTTPException(status_code=400, detail="Некорректная папка назначения")
        target = "/".join(parts)

    new_rel = services.move_file(file_path, target, uid)
    return {"status": "ok", "path": new_rel}


@router.get("/track/{file_path:path}/info")
def track_info(file_path: str, request: Request):
    """Полная информация о треке: теги, треки альбома/артиста, рекомендации."""
    uid = services.current_user(request)
    r = services.get_track_row(file_path, uid)
    track = services.row_to_track(r)

    if r["album"]:
        album_tracks = db.query(
            "SELECT * FROM library_cache WHERE user_id=? AND album=? AND path!=? "
            "ORDER BY track_no, title",
            (uid, r["album"], file_path),
        )
    else:
        album_tracks = db.query(
            "SELECT * FROM library_cache WHERE user_id=? AND album=? AND artist=? AND path!=? "
            "ORDER BY track_no, title",
            (uid, r["album"], r["artist"], file_path),
        )
    prim_artist = services.primary_artist(r["artist"])
    artist_tracks = db.query(
        "SELECT * FROM library_cache WHERE user_id=? AND LOWER(artist) = LOWER(?) "
        "ORDER BY album, track_no, title",
        (uid, prim_artist),
    )
    if r["genre"]:
        recs = db.query(
            """
            SELECT t.*, COALESCE(pc.count, 0) AS plays
            FROM library_cache t
            LEFT JOIN play_counts pc ON pc.user_id = t.user_id AND pc.path = t.path
            WHERE t.user_id = ?
              AND t.path != ?
              AND t.genre != ''
              AND INSTR(LOWER(t.artist), LOWER(?)) = 0
            ORDER BY
              CASE WHEN LOWER(t.genre) = LOWER(?) THEN 0
                   WHEN INSTR(LOWER(t.genre), LOWER(?)) > 0
                     OR INSTR(LOWER(?), LOWER(t.genre)) > 0 THEN 1
                   ELSE 2 END,
              COALESCE(pc.count, 0) DESC
            LIMIT 20
            """,
            (uid, file_path, prim_artist, r["genre"], r["genre"], r["genre"]),
        )
    else:
        recs = db.query(
            """
            SELECT t.*, COALESCE(pc.count, 0) AS plays
            FROM library_cache t
            LEFT JOIN play_counts pc ON pc.user_id = t.user_id AND pc.path = t.path
            WHERE t.user_id = ?
              AND t.path != ?
              AND INSTR(LOWER(t.artist), LOWER(?)) = 0
            ORDER BY COALESCE(pc.count, 0) DESC
            LIMIT 20
            """,
            (uid, file_path, prim_artist),
        )
    favorite = db.query_one(
        "SELECT 1 FROM favorites WHERE user_id=? AND path=?", (uid, file_path)
    )

    return {
        "track": track,
        "album": {
            "name": r["album"] or "Неизвестный альбом",
            "artist": r["artist"],
            "tracks": [services.row_to_track(x) for x in album_tracks],
        },
        "artist": {
            "name": r["artist"] or "Неизвестный исполнитель",
            "tracks": [services.row_to_track(x) for x in artist_tracks],
        },
        "recommendations": [services.row_to_track(x) for x in recs],
        "favorite": bool(favorite),
    }


@router.get("/track/{file_path:path}/lyrics")
def get_lyrics(file_path: str, request: Request):
    """Возвращает текст (синхронизированный или обычный)."""
    uid = services.current_user(request)
    full = services.safe_path(file_path, uid)
    if not os.path.isfile(full):
        raise HTTPException(status_code=404, detail="Файл не найден")
    data = lyrics.load_lyrics(full, file_path, uid)
    if data is None:
        return {"synced": False, "text": None, "source": None}
    return data


@router.put("/track/{file_path:path}/lyrics")
def put_lyrics(file_path: str, payload: schemas.LyricsUpdate, request: Request):
    """Сохраняет текст пользователя в БД."""
    uid = services.current_user(request)
    services.get_track_row(file_path, uid)
    result = lyrics.save_lyrics(file_path, payload.text, uid)
    events.hub.emit("lyrics_updated", path=file_path, user_id=uid)
    return result


@router.get("/track/{file_path:path}/lyrics/search")
def search_lyrics_web(file_path: str, artist: str = Query(""), title: str = Query(""),
                      request: Request = None):
    """Ищет варианты текста в интернете (Lyrics.ovh → LRCLIB → Genius)."""
    uid = services.current_user(request)
    services.get_track_row(file_path, uid)
    variants = metainfo.lyrics_variants(artist or None, title or None)
    if not variants:
        raise HTTPException(status_code=404, detail="Текст не найден в сети")
    return {"artist": artist, "title": title, "variants": variants}


def _merge_meta(*lists):
    """Объединяет списки кандидатов из разных источников, убирая дубли по (артист, название)."""
    seen = set()
    out = []
    for lst in lists:
        for item in lst or []:
            key = (services._norm(item.get("artist") or ""), services._norm(item.get("title") or ""))
            if not key[0] and not key[1]:
                continue
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
    return out


@router.get("/track/{file_path:path}/metadata/search")
def search_metadata_web(file_path: str, q: str = Query(""), request: Request = None):
    """Ищет метаданные и обложку в интернете (iTunes → Deezer → Genius)."""
    uid = services.current_user(request)
    r = services.get_track_row(file_path, uid)
    query = q.strip()
    if not query:
        query = " ".join(x for x in (r["artist"], r["title"]) if x).strip()
        if not query:
            query = os.path.splitext(r["filename"])[0]
    results = []
    for fn in (metainfo.itunes_search, metainfo.deezer_search, metainfo.genius_search):
        try:
            results.extend(fn(query))
        except Exception as exc:
            print(f"[metadata] {fn.__name__} error: {exc}")
    return {"results": _merge_meta(results)}


@router.get("/track/{file_path:path}/cover/search")
def search_cover_web(file_path: str, q: str = Query(""), request: Request = None):
    """Ищет обложки альбомов в интернете (iTunes → Deezer → Genius).
    Если по альбому пусто — повторяет поиск по «артист + название»."""
    uid = services.current_user(request)
    r = services.get_track_row(file_path, uid)
    q_in = q.strip()
    query = q_in or " ".join(x for x in (r["album"], r["artist"]) if x).strip()
    if not query:
        query = " ".join(x for x in (r["artist"], r["title"]) if x).strip()
    results = []
    for fn in (metainfo.itunes_album_search, metainfo.deezer_album_search, metainfo.genius_album_search):
        try:
            results.extend(fn(query))
        except Exception as exc:
            print(f"[cover] {fn.__name__} error: {exc}")
    if not q_in and not results and (r["artist"] or r["title"]):
        fallback = " ".join(x for x in (r["artist"], r["title"]) if x).strip()
        for fn in (metainfo.itunes_album_search, metainfo.deezer_album_search, metainfo.genius_album_search):
            try:
                results.extend(fn(fallback))
            except Exception as exc:
                print(f"[cover] {fn.__name__} fallback error: {exc}")
    return {"results": _merge_meta(results)}


@router.post("/track/{file_path:path}/metadata")
def apply_metadata(file_path: str, payload: schemas.MetadataUpdate, request: Request):
    """Записывает метаданные и/или обложку в файл и обновляет кеш БД."""
    uid = services.current_user(request)
    full = services.safe_path(file_path, uid)
    if not os.path.isfile(full):
        raise HTTPException(status_code=404, detail="Файл не найден")

    tags.clear_cache()
    fields = {}
    if payload.title is not None:
        fields["title"] = payload.title
    if payload.artist is not None:
        fields["artist"] = payload.artist
    if payload.album is not None:
        fields["album"] = payload.album
    if payload.genre is not None:
        fields["genre"] = payload.genre
    if payload.year is not None:
        fields["year"] = payload.year
    if payload.track_no is not None:
        fields["track_no"] = payload.track_no

    if fields:
        err = tags.write_metadata(full, **fields)
        if err:
            raise HTTPException(status_code=400, detail=f"Не удалось записать теги: {err}")

    if payload.cover_url:
        try:
            data = metainfo.download_image(payload.cover_url)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Не удалось скачать обложку: {exc}")
        err = tags.write_cover(full, data)
        if err:
            raise HTTPException(status_code=400, detail=f"Не удалось записать обложку: {err}")

    m = tags.read_tags(full)
    cover, _ = tags.read_cover_art(full)
    db.execute(
        "UPDATE library_cache SET title=?, artist=?, album=?, genre=?, year=?, track_no=?, has_cover=? "
        "WHERE user_id=? AND path=?",
        (m["title"], m["artist"], m["album"], m["genre"], m["year"], m["track_no"],
         1 if cover else 0, uid, file_path),
    )
    track = db.query_one(
        "SELECT * FROM library_cache WHERE user_id=? AND path=?", (uid, file_path)
    )
    if track:
        events.hub.emit("track_updated", track=services.row_to_track(track), user_id=uid)
    return {"status": "ok", "track": services.row_to_track(track) if track else None}
