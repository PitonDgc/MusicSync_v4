"""Исполнители: страница, аватарки, переименование."""

import os
import uuid

from fastapi import APIRouter, HTTPException, Query, Request

import db
import metainfo
import schemas
import services
import tags

router = APIRouter(prefix="/api", tags=["artist"])


@router.get("/artist")
def artist_page(name: str = Query(""), request: Request = None):
    """Страница исполнителя: треки, альбомы, аватарка."""
    uid = services.current_user(request)
    prim, matched = services.resolve_artist(name, uid)
    if not prim:
        raise HTTPException(status_code=404, detail="Исполнитель не найден")
    tracks = services.artist_tracks_for(matched, uid)
    avatar = ""
    meta = db.query_one("SELECT avatar FROM artist_meta WHERE name=?", (prim,))
    if meta and meta["avatar"]:
        avatar = meta["avatar"]
    by_album = {}
    for t in tracks:
        key = t["album"] or "Без альбома"
        if key not in by_album:
            by_album[key] = {"name": key, "year": 0, "track_count": 0, "cover_path": None}
        a = by_album[key]
        a["track_count"] += 1
        if t["year"] and not a["year"]:
            a["year"] = t["year"]
        if a["cover_path"] is None and t["has_cover"]:
            a["cover_path"] = t["path"]
    albums = list(by_album.values())
    albums.sort(key=lambda a: (a["name"] == "Без альбома", a["name"].casefold()))
    return {
        "name": prim,
        "artist_strings": matched,
        "avatar": avatar,
        "stats": {"tracks": len(tracks), "albums": len([a for a in albums if a["name"] != "Без альбома"])},
        "tracks": tracks,
        "albums": albums,
    }


@router.get("/artist/avatar/search")
def search_artist_avatar_web(name: str = Query(""), request: Request = None):
    """Ищет фотографии исполнителя в интернете."""
    uid = services.current_user(request)
    prim, _ = services.resolve_artist(name, uid)
    if not prim:
        raise HTTPException(status_code=404, detail="Исполнитель не найден")
    results = []
    try:
        results.extend(metainfo.artist_search(prim))
    except Exception as exc:
        print(f"[artist] search error: {exc}")
    return {"results": results}


@router.post("/artist/avatar")
def set_artist_avatar(payload: schemas.ArtistAvatarUpdate, request: Request):
    """Скачивает и сохраняет аватарку исполнителя."""
    uid = services.current_user(request)
    prim, _ = services.resolve_artist(payload.name, uid)
    if not prim:
        raise HTTPException(status_code=404, detail="Исполнитель не найден")
    try:
        data = metainfo.download_image(payload.avatar_url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Не удалось скачать изображение: {exc}")
    fname = f"{uuid.uuid4().hex[:16]}.jpg"
    path = services.ARTIST_AVATAR_DIR / fname
    path.write_bytes(data)
    url = f"/static/artists/{fname}"
    db.execute(
        "INSERT INTO artist_meta(name, avatar) VALUES(?, ?) "
        "ON CONFLICT(name) DO UPDATE SET avatar=excluded.avatar",
        (prim, url),
    )
    return {"status": "ok", "avatar": url}


@router.post("/artist/rename")
def rename_artist(payload: schemas.ArtistRenameRequest, request: Request):
    """Переименовывает исполнителя во всех файлах и кеше."""
    uid = services.current_user(request)
    prim, matched = services.resolve_artist(payload.name, uid)
    if not prim:
        raise HTTPException(status_code=404, detail="Исполнитель не найден")
    new_name = (payload.new_name or "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="Новое имя пустое")
    old_avatar = ""
    meta = db.query_one("SELECT avatar FROM artist_meta WHERE name=?", (prim,))
    if meta:
        old_avatar = meta["avatar"] or ""
    renamed = 0
    for a in matched:
        rows = db.query(
            "SELECT path FROM library_cache WHERE user_id=? AND artist=?", (uid, a)
        )
        for r in rows:
            full = services.safe_path(r["path"], uid)
            if not os.path.isfile(full):
                continue
            tags.clear_cache()
            err = tags.write_metadata(full, artist=new_name)
            if err:
                continue
            db.execute(
                "UPDATE library_cache SET artist=? WHERE user_id=? AND path=?",
                (new_name, uid, r["path"]),
            )
            renamed += 1
    if old_avatar:
        db.execute(
            "INSERT INTO artist_meta(name, avatar) VALUES(?, ?) "
            "ON CONFLICT(name) DO UPDATE SET avatar=excluded.avatar",
            (new_name, old_avatar),
        )
        db.execute("DELETE FROM artist_meta WHERE name=?", (prim,))
    if not renamed:
        raise HTTPException(status_code=400, detail="Не удалось переименовать ни одного файла")
    return {"status": "ok", "renamed": renamed, "name": new_name}
